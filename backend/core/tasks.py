"""
Async processing pipeline: parse -> chunk -> embed -> summarize.

This is the Celery side of the workflow in Section 5.1.3 of the proposal.

Task-delivery reliability (advisor feedback: "clarify task-delivery
reliability"). Each failure mode and what handles it:

| Failure                                   | Handling                                        |
|-------------------------------------------|-------------------------------------------------|
| Broker (Redis) down at upload time        | enqueue_processing() logs it, paper stays       |
|                                           | `queued`; sweep_stuck_papers re-enqueues it     |
| Same task delivered twice                 | claim_paper(): atomic queued->processing UPDATE;|
|                                           | only one worker wins, the other exits           |
| Worker killed mid-task                    | acks_late + reject_on_worker_lost re-deliver;   |
|                                           | if still stuck, the sweeper resets it after     |
|                                           | PROCESSING_TIMEOUT                              |
| Transient error (embedding/LLM timeout)   | self.retry() with exponential backoff           |
| Retries exhausted                         | paper marked `failed` (it used to stay          |
|                                           | `processing` forever)                           |
| Corrupt / non-PDF file                    | marked `failed` immediately, no retry           |
| Stale retry after paper already finished  | guarded UPDATEs only move processing->terminal  |
| Pathological PDF hangs the parser         | soft/hard time limits; bounded by MAX_ATTEMPTS  |
"""
import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from . import ai

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


# ---------- status helpers (all guarded, single-statement UPDATEs) ----------

def _set_status(paper_id, from_status, to_status, error_message=None):
    """Move paper from `from_status` to `to_status` atomically. Returns True if it moved."""
    from .models import Paper
    fields = {"status": to_status, "status_changed_at": timezone.now()}
    if error_message is not None:
        fields["error_message"] = error_message[:2000]
    return Paper.objects.filter(pk=paper_id, status=from_status).update(**fields) == 1


def claim_paper(paper_id):
    """queued -> processing. Exactly one concurrent caller can win this."""
    from django.db.models import F
    from .models import Paper
    return Paper.objects.filter(pk=paper_id, status="queued").update(
        status="processing", status_changed_at=timezone.now(), attempts=F("attempts") + 1,
    ) == 1


def enqueue_processing(paper_id):
    """
    Send the Celery task. Called via transaction.on_commit, i.e. AFTER the
    upload's HTTP transaction committed -- so if the broker is down we must
    not raise (the user would get a 500 for an upload that actually saved).
    The paper stays `queued` and sweep_stuck_papers picks it up later.
    """
    try:
        process_paper.delay(paper_id)
    except Exception:  # kombu OperationalError, connection refused, ...
        logger.exception("Could not enqueue paper %s; sweeper will retry", paper_id)


# ---------- pipeline steps ----------

def _extract_pages(file_path):
    """Return a list of (page_no, text). Raises ValueError for unreadable PDFs."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(file_path)
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    except Exception as exc:
        raise ValueError(f"Could not parse PDF: {exc}") from exc


def _chunk_pages(pages, chunk_words=180, overlap=40):
    """
    Word-window chunks that remember which page they started on (so answers
    can cite "p. 4").

    Size: MiniLM embeds at most 256 TOKENS and silently drops the rest.
    English averages ~1.3 tokens/word (more for technical text), so 180 words
    is ~240 tokens and is embedded in full. (It used to be 250 words ~ 330
    tokens, leaving ~20-word gaps between chunks that search could never find.)
    """
    for page_no, text in pages:
        words = text.split()
        step = chunk_words - overlap
        for start in range(0, max(len(words), 1), step):
            piece = " ".join(words[start:start + chunk_words]).strip()
            if piece:
                yield page_no, piece
            if start + chunk_words >= len(words):
                break


@shared_task(
    bind=True,
    max_retries=MAX_RETRIES,
    acks_late=True,               # ack only after the task finishes ...
    reject_on_worker_lost=True,   # ... so a killed worker's task is re-delivered
    soft_time_limit=300,          # pathological/malicious PDF: raise inside the task
    time_limit=360,               # ... and hard-kill if it ignores that
)
def process_paper(self, paper_id):
    from .models import Chunk, Paper, Summary

    paper = Paper.objects.filter(pk=paper_id).first()
    if paper is None:
        logger.warning("process_paper: Paper %s no longer exists", paper_id)
        return

    # First attempt must win the claim; a retry of *this* task is already
    # holding the paper in `processing`, so it may continue.
    is_retry = self.request.retries > 0
    if not is_retry and not claim_paper(paper_id):
        logger.info("process_paper: paper %s already claimed/finished (%s)", paper_id, paper.status)
        return
    if is_retry and paper.status != "processing":
        return

    try:
        pages = _extract_pages(paper.file.path)
    except ValueError as exc:
        _set_status(paper_id, "processing", "failed", str(exc))
        return

    full_text = "\n".join(t for _, t in pages).strip()
    if not full_text:
        _set_status(paper_id, "processing", "failed",
                    "No extractable text (scanned/image-only PDF?)")
        return

    try:
        chunks = list(_chunk_pages(pages))
        vectors = ai.embed_texts([c[1] for c in chunks])
        summary = ai.summarize(full_text)
        with transaction.atomic():
            paper.chunks.all().delete()  # idempotent on retry
            Chunk.objects.bulk_create([
                Chunk(paper=paper, text=text, embedding=vec, page_no=page_no,
                      embedding_model=ai.embedding_model_id())
                for (page_no, text), vec in zip(chunks, vectors)
            ])
            Summary.objects.update_or_create(
                paper=paper, defaults={"abstract_summary": summary, "section_summaries": {}},
            )
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            logger.exception("process_paper: giving up on paper %s", paper_id)
            _set_status(paper_id, "processing", "failed",
                        f"Processing failed after {self.max_retries + 1} attempts: {exc}")
            return
        logger.warning("process_paper: paper %s failed (%s), retrying", paper_id, exc)
        raise self.retry(exc=exc, countdown=10 * 2 ** self.request.retries)

    _set_status(paper_id, "processing", "ready", error_message="")
