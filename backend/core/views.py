"""
Core API views.

Isolation rule (Section 5.3.2): every queryset starts from
`self.request.user`. No endpoint accepts a client-supplied user_id, and
client-supplied paper ids are always intersected with the caller's own
papers before use. A paper you don't own is a 404, never a 403, so ids
can't be enumerated.
"""
from django.db import transaction
from django.http import FileResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from . import ai, retrieval
from .models import Note, Paper, QueryLog
from .serializers import (
    MeSerializer, NoteSerializer, PaperSerializer, PaperUploadSerializer, QueryLogSerializer,
)
from .tasks import enqueue_processing

MAX_QUESTION_CHARS = 1000


class QueryThrottle(UserRateThrottle):
    """Each question costs an LLM call (quota/money): cap per user."""
    scope = "query"


class PaperViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = PaperSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        # THE isolation boundary for papers. get_object() on this queryset
        # raises Http404 for someone else's id.
        return Paper.objects.filter(user=self.request.user).select_related("summary")

    def get_serializer_class(self):
        if self.action == "create":
            return PaperUploadSerializer
        return PaperSerializer

    def perform_create(self, serializer):
        paper = serializer.save(user=self.request.user, status="queued")
        # Enqueue only after the Paper row is committed (Section 5.2.4), and
        # never let a broker outage turn a saved upload into a 500.
        transaction.on_commit(lambda: enqueue_processing(paper.id))

    def perform_destroy(self, paper):
        # Deleting a paper must remove the stored PDF too, not only the rows
        # (chunks, embeddings and summary go via CASCADE). Delete the file only
        # after the transaction commits, so a rollback never loses a file.
        stored = paper.file
        paper.delete()
        if stored:
            transaction.on_commit(lambda: stored.delete(save=False))

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        out = PaperSerializer(serializer.instance, context={"request": request})
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        """GET /api/papers/<id>/file/ -- the ONLY way to download a PDF."""
        paper = self.get_object()  # 404 if not yours
        return FileResponse(
            paper.file.open("rb"),
            content_type="application/pdf",
            as_attachment=False,
            filename=paper.file.name.rsplit("/", 1)[-1],
        )

    @action(detail=True, methods=["post"])
    def reprocess(self, request, pk=None):
        """POST /api/papers/<id>/reprocess/ -- retry a failed paper."""
        paper = self.get_object()
        moved = Paper.objects.filter(pk=paper.pk, status="failed").update(
            status="queued", error_message="", attempts=0, status_changed_at=timezone.now(),
        )
        if not moved:
            return Response({"detail": "Only failed papers can be reprocessed."}, status=409)
        transaction.on_commit(lambda: enqueue_processing(paper.pk))
        paper.refresh_from_db()
        return Response(PaperSerializer(paper, context={"request": request}).data, status=202)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def paper_status(request, pk):
    """GET /api/papers/<id>/status/ -- polled by the frontend progress indicator."""
    paper = Paper.objects.filter(user=request.user, pk=pk).first()
    if paper is None:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response({"id": paper.id, "status": paper.status, "error_message": paper.error_message})


class NoteViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = NoteSerializer

    def get_queryset(self):
        return Note.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


def _parse_paper_ids(raw):
    if raw in (None, "", []):
        return None
    if not isinstance(raw, list):
        raw = [raw]
    try:
        return [int(x) for x in raw]
    except (TypeError, ValueError):
        raise ValueError("paper_ids must be a list of integers.")


SINGLE_PAPER_K = 5      # asking one paper: its 5 best passages
MULTI_PAPER_MAX = 8     # asking several papers: at most 8 passages in total
PER_PAPER_MAX = 2       # ...and at most 2 from any one paper
POOL_K = 40             # how many candidates to look at before choosing
RELEVANCE_FLOOR = 0.5   # a paper needs at least half the top score to get in


def diversify(pool, limit=MULTI_PAPER_MAX, per_paper=PER_PAPER_MAX, floor=RELEVANCE_FLOOR):
    """
    Pick passages so that one paper can't fill every slot.

    Plain top-5 is unfair across papers: if one paper has many pages on the
    topic it takes all 5 slots and the answer only talks about that paper.
    Here every paper that is relevant enough gets its best passage first
    (round 1), then each gets a second one (round 2), up to `limit`.
    A paper whose best passage scores below `floor` x the overall best is
    left out, so a question about one specific paper isn't padded with
    unrelated papers. `pool` must be sorted best first.
    """
    if not pool:
        return []
    top = pool[0]["score"]
    by_paper = {}
    for h in pool:
        by_paper.setdefault(h["chunk"].paper_id, []).append(h)
    papers = [hs for hs in by_paper.values() if hs[0]["score"] >= top * floor]
    picked = []
    for rnd in range(per_paper):
        for hs in papers:  # papers keep their order of best score
            if len(hs) > rnd and len(picked) < limit:
                picked.append(hs[rnd])
    picked.sort(key=lambda h: h["score"], reverse=True)
    return picked


def pick_passages(allowed_papers, question):
    if allowed_papers.count() <= 1:
        return retrieval.search(allowed_papers, question, k=SINGLE_PAPER_K)
    return diversify(retrieval.search(allowed_papers, question, k=POOL_K))


def answer_over(allowed_papers, question, user, paper_scope=None, collection=None):
    """Shared by personal search and group-collection search (`collection` set)."""
    hits = pick_passages(allowed_papers, question)
    contexts = [
        {"text": h["chunk"].text, "paper_title": h["chunk"].paper.title or "Untitled",
         "page_no": h["chunk"].page_no}
        for h in hits
    ]
    # Summaries ONLY of papers the hits came from -- hits are already limited to
    # `allowed_papers`, so this can't pull in another user's summary.
    summaries = {}
    for h in hits:
        paper = h["chunk"].paper
        s = getattr(paper, "summary", None)
        if s and s.abstract_summary and len(summaries) < 5:
            summaries.setdefault(paper.title or "Untitled", s.abstract_summary)
    answer = ai.answer_question(question, contexts, summaries)
    sources = [
        {"n": i, "chunk_id": h["chunk"].id, "paper_id": h["chunk"].paper_id,
         "paper_title": h["chunk"].paper.title, "page_no": h["chunk"].page_no,
         "score": h["score"]}
        for i, h in enumerate(hits, 1)
    ]
    return QueryLog.objects.create(
        user=user, collection=collection, question=question, paper_scope=paper_scope or [],
        answer=answer, sources=sources,
    )


HISTORY_LIMIT = 20


def history_response(logs):
    """The newest HISTORY_LIMIT questions, returned oldest first for display."""
    recent = list(logs.order_by("-created_at", "-id")[:HISTORY_LIMIT])
    return Response(QueryLogSerializer(reversed(recent), many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def query_history_view(request):
    """
    GET /api/query/history/ -- your recent library questions and answers, so
    the chat survives logging out (progress-report plan: "chat history after
    login"). Only your own, only the library chat (collection is NULL).
    """
    return history_response(QueryLog.objects.filter(user=request.user, collection__isnull=True))


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def me_view(request):
    """GET/PATCH /api/me/ -- your email and public profile (display name,
    affiliation, short bio). Nobody else can read or change these here."""
    if request.method == "GET":
        return Response(MeSerializer(request.user).data)
    ser = MeSerializer(request.user, data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    ser.save()
    return Response(ser.data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([QueryThrottle])
def query_view(request):
    """
    POST /api/query/ {"question": str, "paper_ids": [int]?}

    Retrieval is restricted to the caller's own READY papers, optionally
    narrowed to `paper_ids`. Ids the caller doesn't own are silently
    dropped (intersection), so passing someone else's id leaks nothing.
    """
    question = (request.data.get("question") or "").strip()
    if not question:
        return Response({"detail": "question is required."}, status=400)
    if len(question) > MAX_QUESTION_CHARS:
        return Response({"detail": f"question too long (max {MAX_QUESTION_CHARS} chars)."}, status=400)
    try:
        paper_ids = _parse_paper_ids(request.data.get("paper_ids"))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)

    allowed = Paper.objects.filter(user=request.user)
    if paper_ids is not None:
        allowed = allowed.filter(pk__in=paper_ids)

    try:
        log = answer_over(allowed, question, request.user, paper_scope=paper_ids)
    except Exception as exc:  # LLM/quota errors shouldn't be an opaque 500
        return Response({"detail": f"The AI service failed: {exc}"}, status=502)
    return Response(QueryLogSerializer(log).data, status=201)

