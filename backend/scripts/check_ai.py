"""
Run on YOUR machine to check the real AI backends before a demo:

    cd backend
    python scripts/check_ai.py

Reads .env. Checks: local embedding model loads and ranks sensibly, and the
Gemini key works. Uses ~2 Gemini requests.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "papermind.settings")
import django  # noqa: E402

django.setup()
from core import ai  # noqa: E402

from django.conf import settings  # noqa: E402

env_path = Path(settings.BASE_DIR) / ".env"
print(f".env found at {env_path}: {env_path.exists()}")
try:
    import dotenv  # noqa: F401
    print("python-dotenv installed: True")
except ImportError:
    print("python-dotenv installed: False  -> pip install -r requirements.txt")
print(f"EMBEDDING_BACKEND={ai.EMBEDDING_BACKEND}  LLM_BACKEND={ai.LLM_BACKEND}  model={ai.GEMINI_MODEL}")
print(f"DATABASE={settings.DATABASES['default']['ENGINE'].rsplit('.', 1)[-1]}  USE_PGVECTOR={settings.USE_PGVECTOR}")
if ai.EMBEDDING_BACKEND != "local" or ai.LLM_BACKEND != "gemini":
    print("\nWARNING: running on the OFFLINE test backends -- your .env was not applied.")

docs = ["Parameterized queries prevent SQL injection attacks.",
        "Cross-site scripting is mitigated by escaping output.",
        "Tomatoes grow best in full sun."]
q = "How do I stop SQL injection?"
vecs = ai.embed_texts(docs)
qv = ai.embed_query(q)
print(f"embedding dim = {len(qv)} (expected 384)")
ranked = sorted(zip(docs, (ai.cosine(qv, v) for v in vecs)), key=lambda x: -x[1])
for d, s in ranked:
    print(f"  {s:.3f}  {d}")
ok = ranked[0][0] == docs[0] and ranked[0][1] > ranked[1][1]
print("  ->", "OK" if ok else "UNEXPECTED ranking")

if ai.LLM_BACKEND == "gemini":
    ctx = [{"text": docs[0], "paper_title": "Security notes", "page_no": 3}]
    print("\nGemini answer:\n ", ai.answer_question(q, ctx))
    print("\nGemini summary:\n ", ai.summarize(" ".join(docs * 5)))
else:
    print("\n(LLM_BACKEND is not 'gemini' -- skipped the API check)")
