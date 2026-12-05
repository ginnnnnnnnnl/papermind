"""
Vector retrieval.

Isolation contract: `search()` takes a queryset of papers the CALLER HAS
ALREADY AUTHORISED (e.g. Paper.objects.filter(user=request.user)). It never
widens that set -- it filters chunks to those papers *before* ranking, so
another user's chunk can't appear even as a low-ranked result.
"""
from django.conf import settings

from . import ai
from .models import Chunk


def search(allowed_papers, question, k=5):
    """Return up to k dicts: {chunk, score} ranked by cosine similarity."""
    qvec = ai.embed_query(question)
    chunks = Chunk.objects.filter(
        paper__in=allowed_papers.filter(status="ready"),
        embedding_model=ai.embedding_model_id(),  # never compare across vector spaces
    ).select_related("paper")

    if getattr(settings, "USE_PGVECTOR", False):
        from pgvector.django import CosineDistance
        ranked = chunks.annotate(dist=CosineDistance("embedding", qvec)).order_by("dist")[:k]
        return [{"chunk": c, "score": round(1 - float(c.dist), 4)} for c in ranked]

    # SQLite fallback: rank in Python (fine for smoke tests, not for scale).
    scored = [{"chunk": c, "score": round(ai.cosine(qvec, c.embedding), 4)} for c in chunks]
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:k]
