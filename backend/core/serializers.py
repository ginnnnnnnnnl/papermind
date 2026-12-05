from django.conf import settings
from rest_framework import serializers

from .models import Note, Paper, QueryLog, Summary, Tag

PDF_MAGIC = b"%PDF-"


class SummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Summary
        fields = ["abstract_summary", "section_summaries"]


class PaperSerializer(serializers.ModelSerializer):
    """
    Serializes a paper for the *owning* user only. The viewset (not this
    serializer) enforces ownership -- see PaperViewSet.get_queryset().

    Note: there is deliberately NO raw `file` URL here any more. The old
    `/media/...` URL was served by Django's static() helper with no auth
    check, so anyone with the link could download any user's PDF. Files are
    now only reachable through GET /api/papers/<id>/file/, which checks
    ownership like every other endpoint.
    """
    summary = SummarySerializer(read_only=True)
    tags = serializers.SerializerMethodField()
    filename = serializers.SerializerMethodField()

    class Meta:
        model = Paper
        fields = [
            "id", "title", "filename", "status", "error_message",
            "uploaded_at", "summary", "tags",
        ]
        read_only_fields = ["status", "error_message", "uploaded_at"]

    def get_tags(self, paper):
        # (previously `source="tag_set"`, which doesn't exist on Paper, so DRF
        # silently dropped the field)
        return [pt.tag.name for pt in paper.papertag_set.select_related("tag")]

    def get_filename(self, paper):
        return paper.file.name.rsplit("/", 1)[-1] if paper.file else ""


class PaperUploadSerializer(serializers.ModelSerializer):
    """Used only for the upload (create) action."""
    class Meta:
        model = Paper
        fields = ["id", "title", "file"]

    def validate_file(self, f):
        max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
        if f.size > max_bytes:
            raise serializers.ValidationError(f"File too large (max {settings.MAX_UPLOAD_MB} MB).")
        if not f.name.lower().endswith(".pdf"):
            raise serializers.ValidationError("Only .pdf files are accepted.")
        head = f.read(len(PDF_MAGIC))
        f.seek(0)
        if head != PDF_MAGIC:
            # Content-Type and extension are client-controlled; the magic
            # bytes are at least a cheap check of what the file really is.
            raise serializers.ValidationError("File is not a valid PDF.")
        return f


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ["id", "paper", "content", "position", "created_at"]
        read_only_fields = ["created_at"]

    def validate_paper(self, paper):
        # Ownership re-validated on write (Section 5.1.5). Same message as a
        # missing id, so it doesn't reveal that the paper exists.
        request = self.context["request"]
        if paper.user_id != request.user.id:
            raise serializers.ValidationError("Paper not found.")
        return paper


class QueryLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = QueryLog
        fields = ["id", "question", "paper_scope", "collection", "answer", "sources", "created_at"]
        read_only_fields = ["collection", "answer", "sources", "created_at"]


def normalise_email(value, user=None):
    """Lower-case and check that no OTHER account uses this email, because
    owners find people by email when inviting them (PS3, participant U1/P2)."""
    from django.contrib.auth.models import User
    value = (value or "").strip().lower()
    if not value:
        return ""
    clash = User.objects.filter(email__iexact=value)
    if user is not None:
        clash = clash.exclude(pk=user.pk)
    if clash.exists():
        raise serializers.ValidationError("Another account already uses this email.")
    return value


class MeSerializer(serializers.Serializer):
    """GET/PATCH /api/me/ -- your own account and public profile."""
    username = serializers.CharField(read_only=True)
    email = serializers.EmailField(required=False, allow_blank=True, max_length=254)
    display_name = serializers.CharField(required=False, allow_blank=True, max_length=80)
    affiliation = serializers.CharField(required=False, allow_blank=True, max_length=120)
    bio = serializers.CharField(required=False, allow_blank=True, max_length=300)

    def validate_email(self, value):
        return normalise_email(value, self.instance)

    def to_representation(self, user):
        p = getattr(user, "profile", None)
        return {
            "id": user.id, "username": user.username, "email": user.email,
            "display_name": p.display_name if p else "",
            "affiliation": p.affiliation if p else "",
            "bio": p.bio if p else "",
        }

    def update(self, user, data):
        from .models import Profile
        if "email" in data:
            user.email = data["email"]
            user.save(update_fields=["email"])
        profile, _ = Profile.objects.get_or_create(user=user)
        for f in ("display_name", "affiliation", "bio"):
            if f in data:
                setattr(profile, f, data[f].strip())
        profile.save()
        user.refresh_from_db()
        return user
