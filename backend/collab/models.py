"""
Research-group collaboration (advisor feedback: "allow research groups to
share collections and collaborate on literature reviews ... comments and
replies ... admin needs to block bad comments").

    ResearchGroup 1--* Membership *--1 User           (role: owner | member)
    ResearchGroup 1--* Collection 1--* CollectionPaper *--1 Paper
    Collection    1--* Comment (self-FK `parent` for replies, optional `paper`)
    Comment       1--* CommentReport

Ownership rules:
- A Paper is always owned by exactly one user (its uploader). Sharing creates
  a CollectionPaper *link*; it never copies or transfers the paper.
- Only the paper's owner can share it, and only into groups they belong to.
- Leaving/removal from a group removes your papers from its collections.
"""
from django.contrib.auth.models import User
from django.db import models

from core.models import Paper


class ResearchGroup(models.Model):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    members = models.ManyToManyField(User, through="Membership", related_name="research_groups")

    def __str__(self):
        return self.name


class Membership(models.Model):
    OWNER, MEMBER = "owner", "member"
    ROLE_CHOICES = [(OWNER, "Owner"), (MEMBER, "Member")]

    group = models.ForeignKey(ResearchGroup, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="uniq_membership")]


class Collection(models.Model):
    group = models.ForeignKey(ResearchGroup, on_delete=models.CASCADE, related_name="collections")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    papers = models.ManyToManyField(Paper, through="CollectionPaper", related_name="collections")
    # Versioning strategy for collections: CURRENT VERSION + LAST EDITOR.
    # Renames/description changes are low-risk, so no full history is kept --
    # only who changed it last, and when (accountability without bulk).
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.group})"


class CollectionPaper(models.Model):
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="links")
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="collection_links")
    added_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["collection", "paper"], name="uniq_collection_paper")]


class Comment(models.Model):
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="comments")
    # Optional: the comment is about one specific paper in the collection.
    paper = models.ForeignKey(Paper, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="replies")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="comments")
    body = models.TextField(max_length=5000)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)

    # Q&A: a top-level comment can be asked as a QUESTION; its direct replies
    # are ANSWERS, and the asker (or the group owner) can accept one.
    is_question = models.BooleanField(default=False)
    accepted_answer = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="+")

    # Author deleted it. The ROW stays so replies keep their place in the
    # thread, but the TEXT is erased (see erase_if_deleted) -- except while
    # the comment has open reports, so abuse can't be deleted to escape review.
    is_deleted = models.BooleanField(default=False)

    # Moderation (soft hide, reversible, audited).
    is_hidden = models.BooleanField(default=False)
    hidden_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    hidden_at = models.DateTimeField(null=True, blank=True)
    hidden_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["collection", "created_at"])]

    def __str__(self):
        return f"#{self.pk} by {self.author}: {self.body[:40]}"

    def has_open_reports(self):
        return self.reports.filter(resolved=False).exists()

    def erase_if_deleted(self):
        """
        Erase the author's text if they deleted the comment and nothing is
        pending review. Hidden comments keep their text: a moderator decided
        it was abusive, and that record is the audit trail.
        """
        if self.is_deleted and not self.is_hidden and self.body and not self.has_open_reports():
            self.body = ""
            self.save(update_fields=["body"])
            self.versions.all().delete()  # older versions are the author's text too
            return True
        return False

    def save_new_body(self, new_body, editor):
        """
        Versioning strategy for comments: FULL HISTORY. Before the text changes,
        the current text is stored as a CommentVersion, so the author and the
        group owner can see exactly what was said before (e.g. abuse edited
        away after people replied).
        """
        from django.db import transaction
        from django.utils import timezone
        with transaction.atomic():
            # Lock this comment's row until the edit commits, so two edits at
            # the same moment run one after the other instead of both reading
            # the same version count (and the second losing the first's text).
            type(self).objects.select_for_update().filter(pk=self.pk).first()
            n = self.versions.count()
            CommentVersion.objects.create(
                comment=self, number=n + 1, body=self.body,
                edited_by=self.author if n == 0 else editor,
                created_at=self.edited_at or self.created_at,
            )
            self.body, self.edited_at = new_body, timezone.now()
            self.save(update_fields=["body", "edited_at"])


class CommentVersion(models.Model):
    """One PREVIOUS text of a comment. Version 1 = the original post."""
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    body = models.TextField()
    edited_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["comment", "number"], name="uniq_comment_version")]

    def __str__(self):
        return f"Version {self.number}"


class CommentReport(models.Model):
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["comment", "reporter"], name="uniq_report_per_user")]
