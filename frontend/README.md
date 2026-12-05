# PaperMind Frontend (React + Vite)

A minimal React frontend for the PaperMind backend: login/register, upload a
paper, watch its processing status update live, and ask questions across
your library. It is built against the API in `core/urls.py` / `core/views.py`.

## What's here

```
src/
  api.js                 fetch wrapper: JWT storage + refresh, every API call
  App.jsx                login gate, "My library" | "Research groups" tabs
  components/
    Login.jsx            login + register
    UploadForm.jsx       PDF upload
    PaperList.jsx        library; polls /status/ while queued/processing; open PDF; retry failed
    ChatBox.jsx          reusable RAG chat that shows sources (library + collections)
    Groups.jsx           my groups + create
    GroupView.jsx        collections, members, moderation queue (owners)
    CollectionView.jsx   shared papers, share/unshare, "Ask this collection", discussion
    CommentThread.jsx    threaded comments: reply/edit/delete/report/hide
```

PDFs are opened with `fetch` + a blob URL because the file endpoints need the
JWT header (there is deliberately no public `/media/` URL).

## Running it

You need the backend running first (see the backend README). Quickest path,
no Postgres/Redis required:

```bash
# terminal 1: backend
cd backend
run_backend.bat        # or see backend/README.md for the full stack

# terminal 2: frontend
cd frontend
npm install
npm run dev
```

Then open the URL Vite prints (usually http://localhost:5173).

## CORS

The backend and frontend run on different origins in dev
(`localhost:8000` vs `localhost:5173`), so the browser blocks requests
unless the backend explicitly allows it. The backend zip you have already
includes this (`django-cors-headers`, configured in `papermind/settings.py`
via `CORS_ALLOWED_ORIGINS`). If you're working from an older copy of the
backend without it:

```bash
pip install django-cors-headers
```

```python
# papermind/settings.py
INSTALLED_APPS = [
    ...,
    "corsheaders",
    "rest_framework",
    "core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",   # add right after SecurityMiddleware
    ...,
]
CORS_ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
```

## Auth storage

JWTs are kept in `sessionStorage` (cleared when the tab closes), not
`localStorage` -- a reasonable default for a student project, though a
production app would want htt­pOnly cookies instead to reduce XSS exposure.
`api.js` automatically retries a request once with a refreshed access token
if it gets a 401, matching the `ROTATE_REFRESH_TOKENS` behavior in the
backend's `SIMPLE_JWT` settings.

## Status polling

`PaperList.jsx` polls `GET /api/papers/<id>/status/` every 2 seconds, but
only for papers still `queued` or `processing` -- once a paper reaches
`ready` or `failed`, polling for it stops automatically.

## Known limitations

- No tag / note UI, no BibTeX export.
- Library chat searches the whole library (the API already supports `paper_ids`).
- Comments refresh on your own actions, not live (no websockets).
- `VITE_API_URL` overrides the backend URL (default `http://127.0.0.1:8000`).
