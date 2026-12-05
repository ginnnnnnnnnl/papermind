"""
Research-group API. All lookups go through collab/access.py, so anything
outside the caller's groups is a 404.

Roles:
  member -> read the group, create collections, share OWN papers, comment, report
  owner  -> + add/remove members, edit/delete group, moderate comments
"""
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from core.models import Paper, QueryLog, public_profile
from core.serializers import QueryLogSerializer
from core.views import MAX_QUESTION_CHARS, QueryThrottle, _parse_paper_ids, answer_over, history_response

from .access import (
    is_group_owner, membership_or_404, my_groups, visible_collections, visible_comments,
)
from .models import Collection, CollectionPaper, Comment, CommentReport, CommentVersion, Membership
from .serializers import (
    CollectionSerializer, CommentSerializer, GroupSerializer, MemberSerializer,
    SharedPaperSerializer,
)


class CommentThrottle(UserRateThrottle):
    scope = "comment"


class LookupThrottle(UserRateThrottle):
    """Finding people by email must not become a way to test thousands of
    addresses for accounts."""
    scope = "lookup"


def find_user(query):
    """An email finds by email (case-insensitive); anything else is a username."""
    query = (query or "").strip()
    if not query:
        return None
    if "@" in query:
        return User.objects.filter(email__iexact=query).exclude(email="").first()
    return User.objects.filter(username=query).first()


def require_owner(user, group):
    if not is_group_owner(user, group):
        raise PermissionDenied("Only the group owner can do this.")


# ------------------------------------------------------------------ groups

class GroupViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = GroupSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return my_groups(self.request.user).order_by("name").distinct()

    @transaction.atomic
    def perform_create(self, serializer):
        group = serializer.save(created_by=self.request.user)
        Membership.objects.create(group=group, user=self.request.user, role=Membership.OWNER)

    def perform_update(self, serializer):
        require_owner(self.request.user, serializer.instance)
        serializer.save()

    def perform_destroy(self, group):
        require_owner(self.request.user, group)
        group.delete()

    # --- members
    @action(detail=True, methods=["get", "post"])
    def members(self, request, pk=None):
        group = self.get_object()
        if request.method == "GET":
            qs = group.memberships.select_related("user__profile").order_by("-role", "user__username")
            return Response(MemberSerializer(qs, many=True).data)

        require_owner(request.user, group)
        # Add by the id from the preview card, or directly by email / username.
        user_id = request.data.get("user_id")
        if user_id not in (None, ""):
            try:
                user = User.objects.filter(pk=int(user_id)).first()
            except (TypeError, ValueError):
                return Response({"detail": "user_id must be a number."}, status=400)
        else:
            user = find_user(request.data.get("email") or request.data.get("username"))
        if user is None:
            return Response({"detail": "No PaperMind account matches that."}, status=404)
        try:
            m = Membership.objects.create(group=group, user=user, role=Membership.MEMBER)
        except IntegrityError:
            return Response({"detail": "Already a member."}, status=409)
        return Response(MemberSerializer(m).data, status=201)

    @action(detail=True, methods=["get"], url_path="member-lookup", throttle_classes=[LookupThrottle])
    def member_lookup(self, request, pk=None):
        """
        GET /api/groups/<id>/member-lookup/?q=<email or username>
        Owner only. Returns the person's public profile so the owner can check
        it is the right person before adding them (like adding a collaborator
        on GitHub). The email itself is never returned.
        """
        group = self.get_object()
        require_owner(request.user, group)
        user = find_user(request.query_params.get("q"))
        if user is None:
            return Response({"detail": "No PaperMind account matches that."}, status=404)
        data = public_profile(user)
        data["already_member"] = group.memberships.filter(user=user).exists()
        return Response(data)

    @action(detail=True, methods=["delete"], url_path=r"members/(?P<user_id>\d+)")
    def remove_member(self, request, pk=None, user_id=None):
        """Owner removes someone, or anyone removes themself (= leave)."""
        group = self.get_object()
        user_id = int(user_id)
        leaving = user_id == request.user.id
        if not leaving:
            require_owner(request.user, group)
        m = get_object_or_404(Membership, group=group, user_id=user_id)
        if m.role == Membership.OWNER and \
                group.memberships.filter(role=Membership.OWNER).count() == 1:
            return Response({"detail": "The last owner can't leave; delete the group instead."},
                            status=409)
        with transaction.atomic():
            # Ownership rule: your papers leave with you.
            CollectionPaper.objects.filter(collection__group=group, paper__user_id=user_id).delete()
            m.delete()
        return Response(status=204)

    # --- collections
    @action(detail=True, methods=["get", "post"])
    def collections(self, request, pk=None):
        group = self.get_object()
        if request.method == "GET":
            return Response(CollectionSerializer(group.collections.all(), many=True).data)
        ser = CollectionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ser.save(group=group, created_by=request.user)
        return Response(ser.data, status=201)

    # --- moderation queue
    @action(detail=True, methods=["get"])
    def moderation(self, request, pk=None):
        group = self.get_object()
        require_owner(request.user, group)
        qs = (Comment.objects.filter(collection__group=group)
              .filter(reports__resolved=False).distinct()
              .select_related("author", "collection", "hidden_by"))
        ctx = {"request": request}
        return Response([
            {**CommentSerializer(c, context=ctx).data,
             "collection": {"id": c.collection_id, "name": c.collection.name},
             "reports": [{"reporter": r.reporter.username, "reason": r.reason}
                         for r in c.reports.filter(resolved=False).select_related("reporter")]}
            for c in qs
        ])


# ------------------------------------------------------------- collections

class CollectionViewSet(mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                        mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = CollectionSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return visible_collections(self.request.user).select_related("group", "created_by")

    def _require_creator_or_owner(self, collection):
        if collection.created_by_id != self.request.user.id:
            require_owner(self.request.user, collection.group)

    def perform_update(self, serializer):
        self._require_creator_or_owner(serializer.instance)
        # versioning for collections: current version + who changed it last
        serializer.save(updated_by=self.request.user, updated_at=timezone.now())

    def perform_destroy(self, collection):
        self._require_creator_or_owner(collection)
        collection.delete()

    # --- shared papers
    @action(detail=True, methods=["get", "post"])
    def papers(self, request, pk=None):
        collection = self.get_object()
        if request.method == "GET":
            links = collection.links.select_related("paper__user", "paper__summary", "added_by")
            return Response(SharedPaperSerializer(links, many=True).data)

        # Share: only YOUR OWN paper. Someone else's id -> 404 (not "forbidden").
        paper = Paper.objects.filter(pk=request.data.get("paper_id"), user=request.user).first()
        if paper is None:
            raise Http404
        link, created = CollectionPaper.objects.get_or_create(
            collection=collection, paper=paper, defaults={"added_by": request.user})
        return Response(SharedPaperSerializer(link).data, status=201 if created else 200)

    def _link_or_404(self, collection, paper_id):
        return get_object_or_404(
            CollectionPaper.objects.select_related("paper"), collection=collection, paper_id=paper_id)

    @action(detail=True, methods=["delete"], url_path=r"papers/(?P<paper_id>\d+)")
    def unshare(self, request, pk=None, paper_id=None):
        collection = self.get_object()
        link = self._link_or_404(collection, paper_id)
        if request.user.id not in (link.added_by_id, link.paper.user_id):
            require_owner(request.user, collection.group)
        link.delete()
        return Response(status=204)

    @action(detail=True, methods=["get"], url_path=r"papers/(?P<paper_id>\d+)/file")
    def paper_file(self, request, pk=None, paper_id=None):
        """Members can read a PDF only while it is shared into this collection."""
        link = self._link_or_404(self.get_object(), paper_id)
        f = link.paper.file
        return FileResponse(f.open("rb"), content_type="application/pdf",
                            filename=f.name.rsplit("/", 1)[-1])

    # --- discussion
    @action(detail=True, methods=["get", "post"], throttle_classes=[CommentThrottle])
    def comments(self, request, pk=None):
        collection = self.get_object()
        ctx = {"request": request, "collection": collection}
        if request.method == "GET":
            qs = collection.comments.select_related("author__profile", "hidden_by", "collection__group")
            if request.query_params.get("paper"):
                qs = qs.filter(paper_id=request.query_params["paper"])
            if request.query_params.get("questions"):
                # Q&A view: the questions and every reply under them
                qs = qs.filter(Q(is_question=True) | Q(parent__is_question=True))
            return Response(CommentSerializer(qs, many=True, context=ctx).data)
        ser = CommentSerializer(data=request.data, context=ctx)
        ser.is_valid(raise_exception=True)
        ser.save(collection=collection, author=request.user)
        return Response(ser.data, status=201)

    # --- RAG over the collection
    @action(detail=True, methods=["post"], throttle_classes=[QueryThrottle])
    def query(self, request, pk=None):
        collection = self.get_object()
        question = (request.data.get("question") or "").strip()
        if not question or len(question) > MAX_QUESTION_CHARS:
            return Response({"detail": f"question is required (max {MAX_QUESTION_CHARS} chars)."},
                            status=400)
        try:
            paper_ids = _parse_paper_ids(request.data.get("paper_ids"))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        allowed = Paper.objects.filter(collection_links__collection=collection)
        if paper_ids is not None:
            # "Ask about this paper": intersected with the collection, so an id
            # that isn't shared here (e.g. someone's private paper) adds nothing.
            allowed = allowed.filter(pk__in=paper_ids)
        try:
            log = answer_over(allowed, question, request.user, paper_scope=paper_ids,
                              collection=collection)
        except Exception as exc:
            return Response({"detail": f"The AI service failed: {exc}"}, status=502)
        return Response(QueryLogSerializer(log).data, status=201)

    @action(detail=True, methods=["get"], url_path="query/history")
    def query_history(self, request, pk=None):
        """GET /api/collections/<id>/query/history/ -- YOUR questions in this
        collection (other members' questions stay private to them)."""
        collection = self.get_object()
        return history_response(QueryLog.objects.filter(user=request.user, collection=collection))


# ---------------------------------------------------------------- comments

class CommentEditSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=5000)


class CommentViewSet(mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = CommentSerializer
    http_method_names = ["get", "patch", "delete", "post", "options"]

    def get_queryset(self):
        return visible_comments(self.request.user).select_related("collection__group", "author__profile")

    def _out(self, comment):
        ctx = {"request": self.request, "collection": comment.collection}
        return Response(CommentSerializer(comment, context=ctx).data)

    def partial_update(self, request, *args, **kwargs):
        c = self.get_object()
        if c.author_id != request.user.id:
            raise PermissionDenied("You can only edit your own comments.")
        if c.is_hidden or c.is_deleted:
            return Response({"detail": "This comment can no longer be edited."}, status=409)
        ser = CommentEditSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        new_body = ser.validated_data["body"].strip()
        if not new_body:
            return Response({"body": ["Comment can't be empty."]}, status=400)
        if new_body != c.body:
            try:
                c.save_new_body(new_body, request.user)  # keeps the old text as a version
            except IntegrityError:
                # Two edits raced for the same version number: refuse cleanly.
                return Response({"detail": "This comment was edited at the same time. "
                                           "Reload and try again."}, status=409)
        return self._out(c)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        """
        GET /api/comments/<id>/history/ -- every version, oldest first.
        Visible to the AUTHOR and the GROUP OWNER only: other members just
        see "(edited)", so fixing a typo doesn't broadcast your first draft.
        """
        c = self.get_object()
        if c.author_id != request.user.id:
            require_owner(request.user, c.collection.group)
        versions = [
            {"number": v.number, "body": v.body, "edited_by": v.edited_by.username if v.edited_by else None,
             "created_at": v.created_at}
            for v in c.versions.select_related("edited_by")
        ]
        current = {"number": len(versions) + 1, "body": c.body, "current": True,
                   "created_at": c.edited_at or c.created_at}
        return Response({"comment_id": c.id, "versions": versions + [current]})

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        """
        POST /api/comments/<question_id>/accept/ {"answer_id": id | null}
        The person who asked (or the group owner) marks one reply as THE answer.
        """
        q = self.get_object()
        if not q.is_question:
            return Response({"detail": "Only questions can have an accepted answer."}, status=400)
        if q.author_id != request.user.id:
            require_owner(request.user, q.collection.group)
        answer_id = request.data.get("answer_id")
        if answer_id in (None, ""):
            q.accepted_answer = None
        else:
            answer = Comment.objects.filter(pk=answer_id, parent=q,
                                            is_deleted=False, is_hidden=False).first()
            if answer is None:
                return Response({"detail": "Answer not found under this question."}, status=400)
            q.accepted_answer = answer
        q.save(update_fields=["accepted_answer"])
        return self._out(q)

    def destroy(self, request, *args, **kwargs):
        """
        Author deletes their comment. The row stays (replies keep their place),
        the text is erased -- unless the comment has open reports, in which case
        it is kept until the group owner reviews it (dismiss -> erased now,
        hide -> kept as moderation evidence).
        """
        c = self.get_object()
        if c.author_id != request.user.id:
            raise PermissionDenied("You can only delete your own comments.")
        c.is_deleted = True
        c.save(update_fields=["is_deleted"])
        Comment.objects.filter(accepted_answer=c).update(accepted_answer=None)
        c.erase_if_deleted()
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def hide(self, request, pk=None):
        c = self.get_object()
        require_owner(request.user, c.collection.group)
        c.is_hidden, c.hidden_by, c.hidden_at = True, request.user, timezone.now()
        c.hidden_reason = (request.data.get("reason") or "")[:300]
        c.save(update_fields=["is_hidden", "hidden_by", "hidden_at", "hidden_reason"])
        c.reports.update(resolved=True)
        Comment.objects.filter(accepted_answer=c).update(accepted_answer=None)
        return self._out(c)

    @action(detail=True, methods=["post"])
    def unhide(self, request, pk=None):
        c = self.get_object()
        require_owner(request.user, c.collection.group)
        c.is_hidden = False
        c.save(update_fields=["is_hidden"])
        return self._out(c)

    @action(detail=True, methods=["post"])
    def dismiss_reports(self, request, pk=None):
        c = self.get_object()
        require_owner(request.user, c.collection.group)
        c.reports.update(resolved=True)
        c.erase_if_deleted()  # author had deleted it while under review -> erase now
        return self._out(c)

    @action(detail=True, methods=["post"])
    def report(self, request, pk=None):
        c = self.get_object()
        if c.author_id == request.user.id:
            return Response({"detail": "You can't report your own comment."}, status=400)
        if c.is_deleted:
            return Response({"detail": "This comment was deleted."}, status=409)
        _, created = CommentReport.objects.get_or_create(
            comment=c, reporter=request.user,
            defaults={"reason": (request.data.get("reason") or "")[:300]})
        return Response({"detail": "Reported." if created else "Already reported."},
                        status=201 if created else 200)
