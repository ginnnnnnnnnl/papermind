# PaperMind

A web app for reading research papers with an AI helper. You upload PDFs, PaperMind
summarises and indexes them, and then you can ask questions about your own papers.
Every answer cites the paper and page it came from. Research groups can share papers
in collections, discuss them, ask and answer questions, and moderate comments.

This was a two-person team project for a full-stack development course in my master's
program (2026).

![Library with a paper ready](docs/screenshots/01_library_paper_ready.png)

## Features

- **Personal library:** upload a PDF, watch it go from *queued* to *processing* to *ready*.
- **Ask your papers (RAG):** questions are answered only from your own papers, with page citations.
- **Research groups:** share papers into collections, chat with the AI about the shared papers.
- **Discussion and Q&A:** threaded comments, questions with accepted answers, edit history.
- **Moderation:** members report comments, the group owner hides or dismisses them.
- **Privacy:** anything outside your own data or your groups returns 404.

| Ask your library | Ask a shared collection |
|---|---|
| ![](docs/screenshots/02_library_chat_with_sources.png) | ![](docs/screenshots/04_collection_chat.png) |

## Tech stack

- **Backend:** Django, Django REST Framework, JWT auth
- **Background jobs:** Celery + Redis (parse, chunk, embed, summarise)
- **Database:** PostgreSQL with pgvector (HNSW index), or SQLite for a quick start
- **AI:** Google Gemini for answers and summaries, MiniLM embeddings (fastembed, runs locally)
- **Frontend:** React + Vite
- **Tests:** about 100 Django tests, including user-acceptance tests (`docs/UAT.md`)

```
backend/    Django API, Celery tasks, tests        -> backend/README.md
frontend/   React app                              -> frontend/README.md
docs/       acceptance tests and screenshots
```

## Run it locally (Windows, quick start with SQLite)

```bat
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py test
run_backend.bat
```

After `copy`, open `backend\.env` and paste your own Gemini API key. The backend runs at http://127.0.0.1:8000.

In a second terminal:

```bat
cd frontend
npm install
npm run dev
```

Then open http://localhost:5173.

Without a Gemini key the app still runs, using simple offline stand-ins for the AI parts.
For the full setup (PostgreSQL + pgvector, Redis, Celery worker) see `backend/README.md`.

## Team

- **Moe Pyae Pyae Kyaw (Iris):** system design, React frontend, REST API, Celery
  processing pipeline, RAG answers with citations, and deployment with Docker.
- **Narathip Thammachot (Gin):** data model (papers, vector chunks, groups, comments and
  versions) on PostgreSQL + pgvector, user interviews, and analysis of interview and
  evaluation results.

## Notes

- Claude (Anthropic) was used as a coding assistant during development.
- Gemini's free tier may use prompts to improve Google's products, so don't upload
  confidential papers while using a free key.
