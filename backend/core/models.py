"""
PaperMind core models.

These map directly onto the ER diagram in Section 5.2 of the project
proposal: User -> Paper -> {Chunk, Summary, Note}, Paper <-> Tag via
PaperTag, and User -> QueryLog.

Embeddings: see core/fields.py -- a real pgvector vector(384) column on
Postgres, a JSON list on SQLite (local smoke tests only).
"""
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from .fields import EmbeddingField


class Paper(models.Model):
    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("processing", "Processing"),
        ("ready", "Ready"),
        ("failed", "Failed"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="papers")
    title = models.CharField(max_length=512, blank=True)
    file = models.FileField(upload_to="papers/%Y/%m/%d/")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="queued")
    error_message = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    # Updated on every status transition. Lets the `sweep_stuck_papers`
    # command find papers stuck in queued/processing (lost task, dead worker).
    status_changed_at = models.DateTimeField(default=timezone.now)
    # How many times a worker has claimed this paper (queued -> processing).
    # The sweeper gives up and marks the paper failed after MAX_ATTEMPTS.
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return f"{self.title or self.file.name} ({self.user})"


class Chunk(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="chunks")
    text = models.TextField()
    embedding = EmbeddingField(dimensions=384)
    embedding_model = models.CharField(max_length=100, default="hash-bow-v1")
    page_no = models.IntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["paper"])]


class Summary(models.Model):
    paper = models.OneToOneField(Paper, on_delete=models.CASCADE, related_name="summary")
    abstract_summary = models.TextField(blank=True)
    section_summaries = models.JSONField(default=dict, blank=True)


class Note(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="notes")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notes")
    content = models.TextField()
    position = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Tag(models.Model):
    """
    Tags are PRIVATE to the user who created them (advisor feedback:
    "clarify tag ownership"). Previously `name` was globally unique with no
    owner, so two users tagging "grant-X" shared one row.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="uniq_tag_per_user"),
        ]

    def __str__(self):
        return self.name


class PaperTag(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)

    class Meta:
        unique_together = ("paper", "tag")


class Profile(models.Model):
    """
    Public profile shown to people you share a group with (PS3 user research:
    "show the name and profile before adding someone", "a brief description
    so group members can break the ice"). Only its owner can edit it, and it
    keeps the current version only, like a collection. Email is NOT part of
    the public profile; it stays on User and is only used to find people.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField(max_length=80, blank=True)
    affiliation = models.CharField(max_length=120, blank=True)
    bio = models.TextField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profile of {self.user}"


def public_profile(user):
    """What other group members may see about a user (never the email)."""
    if user is None:
        return None
    p = getattr(user, "profile", None)  # no row yet -> defaults below
    return {
        "user_id": user.id,
        "username": user.username,
        "display_name": (p.display_name if p else "") or user.username,
        "affiliation": p.affiliation if p else "",
        "bio": p.bio if p else "",
    }


class QueryLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="query_logs")
    # Which chat the question was asked in: NULL = the personal library,
    # else a group collection. Lets each chat reload its own history.
    collection = models.ForeignKey("collab.Collection", on_delete=models.CASCADE, null=True,
                                   blank=True, related_name="query_logs")
    question = models.TextField()
    paper_scope = models.JSONField(default=list, blank=True)  # optional list of paper ids
    answer = models.TextField(blank=True)
    # Which chunks grounded the answer: [{"chunk_id", "paper_id", "score"}].
    # Makes answers auditable and lets tests assert on retrieval directly.
    sources = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
