# PaperMind backend (Django + DRF + Celery + pgvector)

Upload research PDFs → background processing (parse → chunk → embed → summarize)
→ ask questions grounded in your own papers (RAG). Research groups can share
collections, discuss them in threaded comments, and moderate those comments.

## Apps

| App | What |
|---|---|
| `core/` | auth, papers, processing pipeline, retrieval, personal Q&A |
| `collab/` | research groups, shared collections, comments, reports, moderation |

Key files:

```
core/ai.py          all model calls (embeddings + LLM), swappable by env var
core/retrieval.py   vector search over an ALREADY-AUTHORISED set of papers
core/tasks.py       Celery pipeline + reliability table (read the docstring)
core/fields.py      EmbeddingField: pgvector vector(384) on Postgres, JSON on SQLite
collab/access.py    the isolation boundary for group data (non-members -> 404)
core/management/commands/sweep_stuck_papers.py   recovers lost/dead tasks
core/management/commands/reembed_chunks.py       after changing embedding model
scripts/check_ai.py check that your Gemini key + local embeddings work
```

## Option A: quick smoke test (SQLite, nothing else to install)

```bash
python -m venv venv
venv\Scripts\activate            # Windows   (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py test            # 59 tests
run_backend.bat                  # Windows (or: CELERY_TASK_ALWAYS_EAGER=True python manage.py runserver)
```

With no `.env`, the app uses the offline backends (`EMBEDDING_BACKEND=hash`,
`LLM_BACKEND=fake`): everything works, but answers are extractive and retrieval
is keyword-ish. Good for tests, not for a demo.

## Option B: full stack (Postgres + pgvector + Redis)

```bash
docker compose up -d                       # Postgres 16 + pgvector, Redis
copy .env.example .env                     # then edit .env (see below)
python manage.py migrate                   # creates the pgvector extension + HNSW index
python scripts/check_ai.py                 # verify embeddings + Gemini BEFORE uploading
python manage.py createsuperuser           # for /admin/ moderation

run_worker.bat                             # terminal 1  (Linux: celery -A papermind worker -l info)
python manage.py runserver                 # terminal 2
run_sweeper.bat                            # every few minutes (Task Scheduler / cron)
```

`.env`:

```
LLM_BACKEND=gemini
GEMINI_API_KEY=...            # https://aistudio.google.com -> Get API key. Never commit .env
GEMINI_MODEL=gemini-flash-latest
EMBEDDING_BACKEND=local       # all-MiniLM-L6-v2 via fastembed, ~90 MB download on first use
POSTGRES_DB=papermind
POSTGRES_PASSWORD=papermind
POSTGRES_HOST=localhost
```

If you switch `EMBEDDING_BACKEND` after papers exist, run
`python manage.py reembed_chunks` (retrieval ignores chunks from another model).

Gemini free tier: low per-day request limits, and Google may use free-tier
prompts to improve its products. Don't upload confidential/unpublished papers
while on the free tier.

## API

Auth: `POST /api/auth/register/`, `/login/`, `/refresh/`, `/logout/` (JWT; rotated
refresh tokens are blacklisted).

| Personal library | |
|---|---|
| `GET/POST /api/papers/` | list / upload (PDF only, ≤ 20 MB, magic bytes checked) |
| `GET/PATCH/DELETE /api/papers/<id>/` | |
| `GET /api/papers/<id>/status/` | polled by the UI |
| `GET /api/papers/<id>/file/` | the PDF (ownership-checked; there is no public /media/) |
| `POST /api/papers/<id>/reprocess/` | retry a failed paper |
| `POST /api/query/` `{question, paper_ids?}` | RAG over your own ready papers → `{answer, sources[]}` |
| `/api/notes/` | notes CRUD (no UI yet) |

| Research groups | who |
|---|---|
| `GET/POST /api/groups/` | your groups / create (you become owner) |
| `GET/PATCH/DELETE /api/groups/<id>/` | members / owner / owner |
| `GET/POST /api/groups/<id>/members/` | members / owner adds by `username` |
| `DELETE /api/groups/<id>/members/<user_id>/` | owner removes, or yourself = leave |
| `GET/POST /api/groups/<id>/collections/` | members |
| `GET /api/groups/<id>/moderation/` | owner: comments with open reports |
| `GET/PATCH/DELETE /api/collections/<id>/` | members / creator or owner |
| `GET/POST /api/collections/<id>/papers/` | list shared / share **your own** paper `{paper_id}` |
| `DELETE /api/collections/<id>/papers/<paper_id>/` | sharer, paper owner, or group owner |
| `GET /api/collections/<id>/papers/<paper_id>/file/` | members, while shared |
| `GET/POST /api/collections/<id>/comments/` | members; `{body, parent?, paper?}` |
| `POST /api/collections/<id>/query/` | RAG over the collection's shared papers only |
| `PATCH/DELETE /api/comments/<id>/` | author (delete erases the text, row stays as "[deleted]"; kept while under an open report) |
| `POST /api/comments/<id>/report/` | any member except the author |
| `POST /api/comments/<id>/hide/` · `/unhide/` · `/dismiss_reports/` | group owner |

Site admins moderate everything at `/admin/` → Comments (filter "Has open reports",
action "Hide selected comments").

Anything outside your own data/groups returns **404**, never 403.

## Tests

```bash
python manage.py test                     # SQLite
# Postgres: set POSTGRES_* in .env first, same command
```

`core/tests/test_isolation.py`, `collab/tests.py` (isolation; every negative case has
a positive control), `core/tests/test_pipeline.py` (end-to-end, validation,
reliability), `core/tests/test_ai.py` (what reaches the LLM), `core/tests/test_auth.py`.
