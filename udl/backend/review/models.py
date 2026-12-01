"""WS3 models: cached comparisons, review decisions and comments."""
from django.db import models

from core.models import Revision, User


class Comparison(models.Model):
    """The compare engine's result for one pair of revisions. Valid while both revisions'
    `content_version` still equal the versions it was computed from and the engine's rules have
    not changed since (`engine_version`, see review.compare.ENGINE_VERSION)."""

    from_revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="+")
    to_revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="+")
    from_version = models.PositiveIntegerField()
    to_version = models.PositiveIntegerField()
    engine_version = models.PositiveIntegerField(default=1)
    result = models.JSONField()
    computed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_revision", "to_revision"], name="unique_comparison_pair")
        ]

    def __str__(self) -> str:
        return f"{self.from_revision_id} -> {self.to_revision_id}"


class ReviewDecision(models.Model):
    """A reviewer's decision on a revision in review. The history is kept; newest first."""

    class Kind(models.TextChoices):
        APPROVED = "approved", "Approved"
        CHANGES = "changes", "Changes requested"

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="review_decisions")
    by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    decision = models.CharField(max_length=10, choices=Kind.choices)
    note = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"{self.revision} {self.decision}"


class Comment(models.Model):
    """A reviewer's comment, anchored to a permanent node id of the revision."""

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="review_comments")
    node_id = models.CharField(max_length=60)
    author = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["revision", "node_id"], name="comment_rev_node")]

    def __str__(self) -> str:
        return f"{self.revision} {self.node_id}"


class ReviewMark(models.Model):
    """One person's "reviewed" tick on one changed topic of one comparison (from -> to). It is the
    reviewer's own progress, not a change to a document or a revision, so it is not audited."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    from_revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="+")
    to_revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="+")
    node_id = models.CharField(max_length=60)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "from_revision", "to_revision", "node_id"], name="unique_review_mark")
        ]

    def __str__(self) -> str:
        return f"{self.user_id}: {self.from_revision_id} -> {self.to_revision_id} {self.node_id}"
