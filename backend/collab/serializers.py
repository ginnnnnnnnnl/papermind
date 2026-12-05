from rest_framework import serializers

from core.models import Paper, public_profile

from .access import is_group_owner
from .models import Collection, CollectionPaper, Comment, Membership, ResearchGroup

HIDDEN_PLACEHOLDER = "[This comment was hidden by a moderator]"
DELETED_PLACEHOLDER = "[deleted]"


class GroupSerializer(serializers.ModelSerializer):
    my_role = serializers.SerializerMethodField()
    member_count = serializers.IntegerField(source="memberships.count", read_only=True)

    class Meta:
        model = ResearchGroup
        fields = ["id", "name", "description", "created_at", "my_role", "member_count"]
        read_only_fields = ["created_at"]

    def get_my_role(self, group):
        user = self.context["request"].user
        m = group.memberships.filter(user=user).first()
        return m.role if m else None


class MemberSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    profile = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["user_id", "username", "role", "joined_at", "profile"]

    def get_profile(self, m):
        # display name, affiliation and bio -- never the email
        return public_profile(m.user)


class CollectionSerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)
    updated_by = serializers.CharField(source="updated_by.username", read_only=True, default=None)
    paper_count = serializers.IntegerField(source="links.count", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = Collection
        fields = ["id", "group", "group_name", "name", "description", "created_by",
                  "created_at", "updated_by", "updated_at", "paper_count"]
        read_only_fields = ["group", "created_at", "updated_at"]


class SharedPaperSerializer(serializers.ModelSerializer):
    """
    What OTHER group members see of a shared paper: deliberately narrower
    than PaperSerializer (no error_message, no tags, no notes).
    """
    paper_id = serializers.IntegerField(source="paper.id")
    title = serializers.CharField(source="paper.title")
    status = serializers.CharField(source="paper.status")
    owner = serializers.CharField(source="paper.user.username")
    summary = serializers.SerializerMethodField()
    added_by = serializers.CharField(source="added_by.username")

    class Meta:
        model = CollectionPaper
        fields = ["paper_id", "title", "status", "owner", "summary", "added_by", "added_at"]

    def get_summary(self, link):
        s = getattr(link.paper, "summary", None)
        return s.abstract_summary if s else ""


class CommentSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)
    author_profile = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()
    # moderator-only fields are filled in to_representation
    class Meta:
        model = Comment
        fields = ["id", "parent", "paper", "author", "author_profile", "body", "created_at", "edited_at",
                  "is_deleted", "is_hidden", "is_mine", "is_question", "accepted_answer",
                  "version_count"]
        read_only_fields = ["created_at", "edited_at", "is_deleted", "is_hidden",
                            "accepted_answer"]
        extra_kwargs = {"parent": {"required": False}, "paper": {"required": False},
                        "is_question": {"required": False}}

    version_count = serializers.SerializerMethodField()

    def get_version_count(self, c):
        # number of PREVIOUS versions; 0 = never edited
        return c.versions.count()

    def get_author_profile(self, c):
        return public_profile(c.author)

    def get_is_mine(self, c):
        return c.author_id == self.context["request"].user.id

    def _is_moderator(self, comment):
        cache = self.context.setdefault("_mod_cache", {})
        gid = comment.collection.group_id
        if gid not in cache:
            cache[gid] = is_group_owner(self.context["request"].user, comment.collection.group)
        return cache[gid]

    def to_representation(self, c):
        data = super().to_representation(c)
        moderator = self._is_moderator(c)
        if c.is_deleted and not (moderator and c.body):
            # Erased, or not a moderator: nobody sees deleted text. A moderator
            # still sees it while it's kept for review (deleted under a report).
            data["body"] = DELETED_PLACEHOLDER
        elif c.is_hidden and not moderator:
            data["body"] = HIDDEN_PLACEHOLDER
        if moderator:
            data["moderation"] = {
                "hidden_reason": c.hidden_reason,
                "hidden_by": c.hidden_by.username if c.hidden_by else None,
                "open_reports": c.reports.filter(resolved=False).count(),
                "deleted_by_author": c.is_deleted,
            }
        return data

    def validate_body(self, body):
        body = body.strip()
        if not body:
            raise serializers.ValidationError("Comment can't be empty.")
        return body

    def validate(self, attrs):
        collection = self.context["collection"]
        parent = attrs.get("parent")
        paper = attrs.get("paper")
        # A reply must stay inside the same collection thread...
        if parent is not None and parent.collection_id != collection.id:
            raise serializers.ValidationError({"parent": "Comment not found."})
        # ...and a paper reference must be a paper actually shared there.
        if paper is not None and not collection.links.filter(paper=paper).exists():
            raise serializers.ValidationError({"paper": "Paper not found in this collection."})
        # Only a top-level post can be a question; replies are its answers.
        if attrs.get("is_question") and parent is not None:
            raise serializers.ValidationError({"is_question": "A reply can't be a question."})
        return attrs

    def get_fields(self):
        fields = super().get_fields()
        # Restrict the id choices DRF will even look up to safe querysets.
        collection = self.context.get("collection")
        if collection is not None:
            fields["parent"].queryset = Comment.objects.filter(collection=collection)
            fields["paper"].queryset = Paper.objects.filter(collection_links__collection=collection)
        return fields
