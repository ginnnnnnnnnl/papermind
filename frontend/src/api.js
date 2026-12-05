// Talks to the Django backend from core/urls.py + papermind/urls.py.
// Base URL points at the dev server started with:
//   CELERY_TASK_ALWAYS_EAGER=True python manage.py runserver
// Local dev: Django on :8000. Docker deployment builds with VITE_API_URL=""
// so requests go to /api/... on the same address (nginx forwards them).
const BASE_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

let accessToken = null;
let refreshToken = null;

function loadTokens() {
  accessToken = sessionStorage.getItem("pm_access");
  refreshToken = sessionStorage.getItem("pm_refresh");
}
function saveTokens(access, refresh) {
  if (refresh === undefined) refresh = refreshToken;
  accessToken = access;
  refreshToken = refresh;
  sessionStorage.setItem("pm_access", access);
  sessionStorage.setItem("pm_refresh", refresh);
}
function clearTokens() {
  accessToken = null;
  refreshToken = null;
  sessionStorage.removeItem("pm_access");
  sessionStorage.removeItem("pm_refresh");
  sessionStorage.removeItem("pm_user");
  // chat histories (ChatBox) belong to the logged-out user
  for (const k of Object.keys(sessionStorage)) {
    if (k.startsWith("pm_chat_")) sessionStorage.removeItem(k);
  }
}
loadTokens();

async function request(path, { method = "GET", body, isForm = false, auth = true, retry = true } = {}) {
  const headers = {};
  if (!isForm) headers["Content-Type"] = "application/json";
  if (auth && accessToken) headers["Authorization"] = `Bearer ${accessToken}`;

  const resp = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
  });

  // Access token expired -- refresh once and retry, matching the
  // ROTATE_REFRESH_TOKENS behavior in papermind/settings.py (Sec. 5.3.1).
  if (resp.status === 401 && auth && refreshToken && retry) {
    const refreshed = await refreshAccessToken();
    if (refreshed) return request(path, { method, body, isForm, auth, retry: false });
  }

  let data = null;
  try {
    data = await resp.json();
  } catch {
    /* no JSON body (e.g. 204) */
  }
  if (!resp.ok) {
    if (resp.status === 401 && auth) {
      throw new Error("Your session has expired. Please log in again.");
    }
    throw new Error(errorMessage(data, resp.status));
  }
  return data;
}

// DRF errors come as {detail: "..."} or {field: ["msg", ...]} -- make them readable.
function errorMessage(data, status) {
  if (!data) return `HTTP ${status}`;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) return data.detail.join(" ");
  const entries = Object.entries(data);
  const text = (v) => (Array.isArray(v) ? v.join(" ") : String(v));
  // One field (e.g. {"body": ["..."]}) -> just the message, no "body:" prefix.
  if (entries.length === 1) return text(entries[0][1]);
  return entries.map(([k, v]) => `${k}: ${text(v)}`).join("; ");
}

// PDFs need the JWT header, so a plain <a href> can't download them.
// Fetch as a blob and open it in a new tab instead. `page` jumps to a cited
// page: browsers' PDF viewers honour "#page=N" (Chrome, Edge, Firefox).
async function openPdf(path, page) {
  const win = window.open("", "_blank"); // open synchronously so popup blockers allow it
  let resp = await fetch(`${BASE_URL}${path}`, { headers: { Authorization: `Bearer ${accessToken}` } });
  if (resp.status === 401 && refreshToken && (await refreshAccessToken())) {
    resp = await fetch(`${BASE_URL}${path}`, { headers: { Authorization: `Bearer ${accessToken}` } });
  }
  if (!resp.ok) {
    win?.close();
    throw new Error(resp.status === 404 ? "File not found or no access." : `HTTP ${resp.status}`);
  }
  const url = URL.createObjectURL(await resp.blob());
  if (win) win.location.href = page ? `${url}#page=${page}` : url;
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// Only ONE refresh may run at a time. Several requests often fail with 401
// together (e.g. a page loading 3 things at once); if each refreshed on its
// own, the first would rotate the refresh token and the rest would send the
// now-blacklisted old one -- and fail.
let refreshInFlight = null;

function refreshAccessToken() {
  if (!refreshInFlight) {
    refreshInFlight = doRefresh().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

async function doRefresh() {
  const usedRefresh = refreshToken;
  try {
    const resp = await fetch(`${BASE_URL}/api/auth/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh: usedRefresh }),
    });
    if (!resp.ok) throw new Error("refresh failed");
    const data = await resp.json();
    // ROTATE_REFRESH_TOKENS=True: the server sends a NEW refresh token and,
    // with BLACKLIST_AFTER_ROTATION, the old one stops working -- keep the new one.
    saveTokens(data.access, data.refresh || usedRefresh);
    return true;
  } catch {
    // The refresh token is expired or was already used -- typically because
    // this tab was DUPLICATED (both tabs got a copy of the same single-use
    // token) or the 7-day session ended. Log out cleanly and tell the user,
    // instead of leaving a tab that looks logged in but sends no token.
    clearTokens();
    window.dispatchEvent(new CustomEvent("pm:session-expired"));
    return false;
  }
}

const json = (method, body) => ({ method, body });

export const api = {
  isAuthenticated: () => !!accessToken,
  username: () => sessionStorage.getItem("pm_user") || "",

  register: (username, password, email = "") =>
    request("/api/auth/register/", { method: "POST", body: { username, password, email }, auth: false }),

  // ---- your account and public profile
  me: () => request("/api/me/"),
  updateMe: (fields) => request("/api/me/", json("PATCH", fields)),

  async login(username, password) {
    const data = await request("/api/auth/login/", { method: "POST", body: { username, password }, auth: false });
    saveTokens(data.access, data.refresh);
    sessionStorage.setItem("pm_user", username);
    return data;
  },

  async logout() {
    // Revoke the refresh token server-side; clear locally even if that fails.
    try {
      if (refreshToken) await request("/api/auth/logout/", { method: "POST", body: { refresh: refreshToken }, retry: false });
    } catch {
      /* already expired / offline */
    }
    clearTokens();
  },

  // ---- personal library
  listPapers: () => request("/api/papers/"),
  uploadPaper(title, file) {
    const form = new FormData();
    form.append("title", title);
    form.append("file", file);
    return request("/api/papers/", { method: "POST", body: form, isForm: true });
  },
  getPaperStatus: (id) => request(`/api/papers/${id}/status/`),
  deletePaper: (id) => request(`/api/papers/${id}/`, json("DELETE")),
  reprocessPaper: (id) => request(`/api/papers/${id}/reprocess/`, json("POST")),
  openPaperFile: (id, page) => openPdf(`/api/papers/${id}/file/`, page),
  askQuestion: (question, paperIds) =>
    request("/api/query/", json("POST", paperIds?.length ? { question, paper_ids: paperIds } : { question })),
  libraryHistory: () => request("/api/query/history/"),

  // ---- research groups
  listGroups: () => request("/api/groups/"),
  createGroup: (name, description) => request("/api/groups/", json("POST", { name, description })),
  getGroup: (id) => request(`/api/groups/${id}/`),
  deleteGroup: (id) => request(`/api/groups/${id}/`, json("DELETE")),
  listMembers: (gid) => request(`/api/groups/${gid}/members/`),
  // who: {user_id} from the preview card, or {email} / {username}
  addMember: (gid, who) => request(`/api/groups/${gid}/members/`, json("POST", who)),
  lookupMember: (gid, q) => request(`/api/groups/${gid}/member-lookup/?q=${encodeURIComponent(q)}`),
  removeMember: (gid, userId) => request(`/api/groups/${gid}/members/${userId}/`, json("DELETE")),
  listCollections: (gid) => request(`/api/groups/${gid}/collections/`),
  createCollection: (gid, name, description) =>
    request(`/api/groups/${gid}/collections/`, json("POST", { name, description })),
  moderationQueue: (gid) => request(`/api/groups/${gid}/moderation/`),

  // ---- collections
  getCollection: (cid) => request(`/api/collections/${cid}/`),
  deleteCollection: (cid) => request(`/api/collections/${cid}/`, json("DELETE")),
  listSharedPapers: (cid) => request(`/api/collections/${cid}/papers/`),
  sharePaper: (cid, paperId) => request(`/api/collections/${cid}/papers/`, json("POST", { paper_id: paperId })),
  unsharePaper: (cid, paperId) => request(`/api/collections/${cid}/papers/${paperId}/`, json("DELETE")),
  openSharedFile: (cid, paperId, page) => openPdf(`/api/collections/${cid}/papers/${paperId}/file/`, page),
  askCollection: (cid, question, paperIds) =>
    request(`/api/collections/${cid}/query/`,
            json("POST", paperIds?.length ? { question, paper_ids: paperIds } : { question })),
  collectionHistory: (cid) => request(`/api/collections/${cid}/query/history/`),

  // ---- comments
  listComments: (cid, questionsOnly) =>
    request(`/api/collections/${cid}/comments/${questionsOnly ? "?questions=1" : ""}`),
  postComment: (cid, body, parent, paper, isQuestion = false) =>
    request(`/api/collections/${cid}/comments/`, json("POST", { body, parent, paper, is_question: isQuestion })),
  commentHistory: (id) => request(`/api/comments/${id}/history/`),
  acceptAnswer: (questionId, answerId) =>
    request(`/api/comments/${questionId}/accept/`, json("POST", { answer_id: answerId })),
  renameCollection: (cid, name) => request(`/api/collections/${cid}/`, json("PATCH", { name })),
  editComment: (id, body) => request(`/api/comments/${id}/`, json("PATCH", { body })),
  deleteComment: (id) => request(`/api/comments/${id}/`, json("DELETE")),
  reportComment: (id, reason) => request(`/api/comments/${id}/report/`, json("POST", { reason })),
  hideComment: (id, reason) => request(`/api/comments/${id}/hide/`, json("POST", { reason })),
  unhideComment: (id) => request(`/api/comments/${id}/unhide/`, json("POST")),
  dismissReports: (id) => request(`/api/comments/${id}/dismiss_reports/`, json("POST")),
};
