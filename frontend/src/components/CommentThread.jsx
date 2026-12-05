import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import Author from "./Author.jsx";

/**
 * Threaded discussion + Q&A forum for a collection.
 * - Top-level posts can be asked as a QUESTION; direct replies are ANSWERS,
 *   and the asker (or the group owner) can accept one.
 * - Reply / edit (with version history) / delete / report / moderate.
 */
export default function CommentThread({ collectionId, papers, isOwner }) {
  const [comments, setComments] = useState([]);
  const [error, setError] = useState("");
  const [view, setView] = useState("all"); // "all" | "qa"

  async function load() {
    try {
      setComments(await api.listComments(collectionId, view === "qa"));
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
  }, [collectionId, view]);

  // Flat list from the API -> tree by parent id.
  const childrenOf = useMemo(() => {
    const map = new Map();
    for (const c of comments) {
      const key = c.parent ?? "root";
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(c);
    }
    return map;
  }, [comments]);

  const paperTitle = (id) => papers.find((p) => p.paper_id === id)?.title;
  const questionCount = comments.filter((c) => c.is_question).length;

  // Returns true on success, so callers (e.g. the composer) only clear their
  // text once the server accepted it.
  async function act(fn) {
    setError("");
    try {
      await fn();
      await load();
      return true;
    } catch (err) {
      setError(err.message);
      return false;
    }
  }

  return (
    <div className="card">
      <div className="row-between">
        <h2>Ask the group: Discussion &amp; Q&amp;A</h2>
        <div className="tabs">
          <button className={view === "all" ? "tab active" : "tab"} onClick={() => setView("all")}>All</button>
          <button className={view === "qa" ? "tab active" : "tab"} onClick={() => setView("qa")}>
            Questions{view === "qa" && questionCount ? ` (${questionCount})` : ""}
          </button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      <Composer papers={papers} allowQuestion defaultQuestion={view === "qa"}
                onSubmit={(body, paper, isQuestion) =>
                  act(() => api.postComment(collectionId, body, null, paper, isQuestion))} />
      {comments.length === 0 && (
        <p className="muted">
          {view === "qa" ? "No questions yet. Ask the group something about these papers."
                         : "No comments yet. Start the literature review discussion."}
        </p>
      )}
      <div className="thread">
        {(childrenOf.get("root") || []).map((c) => (
          <CommentNode key={c.id} c={c} childrenOf={childrenOf} depth={0} isOwner={isOwner}
                       paperTitle={paperTitle} act={act} collectionId={collectionId} question={null} />
        ))}
      </div>
    </div>
  );
}

function Composer({ papers, onSubmit, placeholder = "Write a comment…", autoFocus, onCancel,
                    allowQuestion = false, defaultQuestion = false }) {
  const [body, setBody] = useState("");
  const [paper, setPaper] = useState("");
  const [isQuestion, setIsQuestion] = useState(defaultQuestion);
  useEffect(() => setIsQuestion(defaultQuestion), [defaultQuestion]);
  return (
    <form
      className="composer"
      onSubmit={async (e) => {
        e.preventDefault();
        // Keep the text if the server rejects it, so it can be fixed and re-sent.
        const ok = await onSubmit(body.trim(), paper ? Number(paper) : null, isQuestion);
        if (ok !== false) {
          setBody("");
          setPaper("");
          setIsQuestion(defaultQuestion);
        }
      }}
    >
      <textarea value={body} onChange={(e) => setBody(e.target.value)}
                placeholder={isQuestion ? "Ask the group a question…" : placeholder}
                maxLength={5000} rows={2} autoFocus={autoFocus} />
      <div className="composer-actions">
        {allowQuestion && (
          <label className="checkbox">
            <input type="checkbox" checked={isQuestion} onChange={(e) => setIsQuestion(e.target.checked)} />
            Ask as a question
          </label>
        )}
        {papers && papers.length > 0 && (
          <select value={paper} onChange={(e) => setPaper(e.target.value)}>
            <option value="">About the whole collection</option>
            {papers.map((p) => (
              <option key={p.paper_id} value={p.paper_id}>About: {p.title || "Untitled"}</option>
            ))}
          </select>
        )}
        {onCancel && <button type="button" className="link-button" onClick={onCancel}>Cancel</button>}
        <button type="submit" disabled={!body.trim()}>{isQuestion ? "Ask" : "Post"}</button>
      </div>
    </form>
  );
}

function History({ commentId, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.commentHistory(commentId).then(setData).catch((e) => setError(e.message));
  }, [commentId]);
  return (
    <div className="history">
      <div className="row-between">
        <strong className="small">Edit history</strong>
        <button className="link-button" onClick={onClose}>Close</button>
      </div>
      {error && <p className="error small">{error}</p>}
      {data?.versions.map((v) => (
        <div key={v.number} className="history-item">
          <span className="badge">{v.current ? "current" : `v${v.number}`}</span>{" "}
          <span className="muted small">{new Date(v.created_at).toLocaleString()}</span>
          <p className="comment-body">{v.body}</p>
        </div>
      ))}
    </div>
  );
}

function CommentNode({ c, childrenOf, depth, isOwner, paperTitle, act, collectionId, question }) {
  const [mode, setMode] = useState(null); // null | "reply" | "edit" | "history"
  const [editBody, setEditBody] = useState(c.body);
  const replies = childrenOf.get(c.id) || [];
  const gone = c.is_deleted || (c.is_hidden && !isOwner);
  // This comment is an answer if its parent is a question.
  const isAnswer = !!question;
  const isAccepted = isAnswer && question.accepted_answer === c.id;
  const canAccept = isAnswer && (question.is_mine || isOwner) && !c.is_deleted && !c.is_hidden;
  const canSeeHistory = c.version_count > 0 && (c.is_mine || isOwner) && !c.is_deleted;

  return (
    <div className={`comment ${c.is_hidden ? "is-hidden" : ""} ${c.is_question ? "is-question" : ""}
                     ${isAccepted ? "is-accepted" : ""}`}
         style={{ marginLeft: Math.min(depth, 4) * 20 }}>
      <div className="comment-meta">
        {c.is_question && (
          <span className={c.accepted_answer ? "badge badge-ready" : "badge badge-question"}>
            {c.accepted_answer ? "✓ Answered" : "Question"}
          </span>
        )}
        {isAccepted && <span className="badge badge-ready">✓ Accepted answer</span>}
        <Author name={c.author} profile={c.author_profile} />
        <span className="muted small">{new Date(c.created_at).toLocaleString()}</span>
        {c.edited_at && (canSeeHistory ? (
          <button className="link-button small" onClick={() => setMode(mode === "history" ? null : "history")}>
            (edited · {c.version_count + 1} versions)
          </button>
        ) : (
          <span className="muted small">(edited)</span>
        ))}
        {c.paper && paperTitle(c.paper) && <span className="badge">re: {paperTitle(c.paper)}</span>}
        {c.is_hidden && <span className="badge badge-failed">hidden</span>}
        {/* Owner sees a deleted comment's text only while it's kept for review
            (it was deleted while reported). Say so, so it isn't mistaken for a
            failed delete. Everyone else just sees "[deleted]". */}
        {isOwner && c.moderation?.deleted_by_author && c.body !== "[deleted]" && (
          <span className="badge badge-processing">deleted by author · kept for review</span>
        )}
        {isOwner && c.moderation?.open_reports > 0 && (
          <span className="badge badge-processing">{c.moderation.open_reports} report(s)</span>
        )}
      </div>

      {mode === "edit" ? (
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            act(() => api.editComment(c.id, editBody.trim())).then((ok) => ok && setMode(null));
          }}
        >
          <textarea value={editBody} onChange={(e) => setEditBody(e.target.value)} rows={2} />
          <div className="composer-actions">
            <button type="button" className="link-button" onClick={() => setMode(null)}>Cancel</button>
            <button type="submit" disabled={!editBody.trim()}>Save</button>
          </div>
        </form>
      ) : (
        <p className={`comment-body ${gone ? "muted" : ""}`}>{c.body}</p>
      )}
      {mode === "history" && <History commentId={c.id} onClose={() => setMode(null)} />}
      {isOwner && c.is_hidden && c.moderation?.hidden_reason && (
        <p className="muted small">Hidden by {c.moderation.hidden_by}: {c.moderation.hidden_reason}</p>
      )}

      {!gone && (mode === null || mode === "history") && (
        <div className="comment-actions">
          <button className="link-button" onClick={() => setMode("reply")}>
            {c.is_question ? "Answer" : "Reply"}
          </button>
          {canAccept && (
            <button className="link-button"
                    onClick={() => act(() => api.acceptAnswer(question.id, isAccepted ? null : c.id))}>
              {isAccepted ? "Unaccept" : "Accept answer"}
            </button>
          )}
          {c.is_mine && !c.is_hidden && (
            <>
              <button className="link-button" onClick={() => { setEditBody(c.body); setMode("edit"); }}>Edit</button>
              <button className="link-button"
                      onClick={() => confirm("Delete your comment?") && act(() => api.deleteComment(c.id))}>
                Delete
              </button>
            </>
          )}
          {!c.is_mine && !c.is_hidden && (
            <button className="link-button"
                    onClick={() => {
                      const reason = prompt("Why are you reporting this comment?");
                      if (reason !== null) act(() => api.reportComment(c.id, reason));
                    }}>
              Report
            </button>
          )}
          {isOwner && (c.is_hidden ? (
            <button className="link-button" onClick={() => act(() => api.unhideComment(c.id))}>Unhide</button>
          ) : (
            <button className="link-button danger"
                    onClick={() => {
                      const reason = prompt("Hide this comment from members. Reason (optional):");
                      if (reason !== null) act(() => api.hideComment(c.id, reason));
                    }}>
              Hide
            </button>
          ))}
        </div>
      )}

      {mode === "reply" && (
        <Composer placeholder={c.is_question ? `Answer ${c.author}'s question…` : `Reply to ${c.author}…`}
                  autoFocus onCancel={() => setMode(null)}
                  onSubmit={async (body) => {
                    const ok = await act(() => api.postComment(collectionId, body, c.id, null, false));
                    if (ok) setMode(null);
                    return ok;
                  }} />
      )}

      {replies.map((r) => (
        <CommentNode key={r.id} c={r} childrenOf={childrenOf} depth={depth + 1} isOwner={isOwner}
                     paperTitle={paperTitle} act={act} collectionId={collectionId}
                     question={c.is_question ? c : null} />
      ))}
    </div>
  );
}
