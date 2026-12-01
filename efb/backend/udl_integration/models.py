"""Pilot-app-side state of the admin portal integration (spec sections 5, 11).

Installed content itself lives in the existing ``documents`` models
(Document, DocumentVersion, DocumentNode, ContentAnchor); these models only
record what the admin portal offered, what was installed from it and whether
the delivery acknowledgment reached the portal. Delivery acknowledgment is a
machine-to-machine record and is unrelated to any pilot reading a revision.
"""

from django.db import models
from django.utils import timezone


class SyncCursor(models.Model):
    """One named, opaque value kept between polls (the events ``next``)."""

    name = models.CharField(max_length=64, primary_key=True)
    value = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"{self.name}={self.value}"


class ConsumerKey(models.Model):
    """The consumer key collected from the admin portal (``handoff.py``): one row, the newest.

    A server-side secret like ``UDL_EFB_TOKEN``: never returned by an endpoint,
    never logged, never in ``str()``.
    """

    key = models.CharField(max_length=200)
    consumer = models.CharField(max_length=120, blank=True)
    fingerprint = models.CharField(max_length=16)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.CharField(max_length=150, blank=True)
    collected_at = models.DateTimeField(default=timezone.now)
    # When the portal last refused the key (401 or 403); cleared once it accepts it again.
    refused_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.consumer or 'Consumer'} key {self.fingerprint}"


class PublishEvent(models.Model):
    """One publish event read from ``GET /api/public/events/``, kept once."""

    class Type(models.TextChoices):
        PUBLISHED = "published", "Published"
        SCHEDULED = "scheduled", "Scheduled"
        IN_FORCE = "in_force", "In force"

    event_id = models.CharField(max_length=128, unique=True)
    type = models.CharField(max_length=32)
    at = models.DateTimeField()
    doc_id = models.CharField(max_length=128)
    revision_number = models.IntegerField()
    revision_id = models.IntegerField()
    label = models.CharField(max_length=64, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    download = models.CharField(max_length=16, blank=True)
    package_route = models.CharField(max_length=255, blank=True)
    manifest_route = models.CharField(max_length=255, blank=True)
    payload = models.JSONField(default=dict)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("at", "id")

    def __str__(self) -> str:
        return self.event_id


class ReleasedPackage(models.Model):
    """A revision's package offered to this app, and what happened to it."""

    class Status(models.TextChoices):
        OFFERED = "offered", "Offered"
        INSTALLED = "installed", "Installed"
        FAILED = "failed", "Failed"

    class Source(models.TextChoices):
        API = "api", "API"
        FILE = "file", "File"

    # The admin portal's revision id; null for a file import whose id is unknown.
    revision_id = models.IntegerField(unique=True, null=True, blank=True)
    doc_id = models.CharField(max_length=128)
    revision_number = models.IntegerField()
    title = models.CharField(max_length=500, blank=True)
    # The document's applicability from GET /api/public/documents/, for fleet access.
    applicability = models.CharField(max_length=128, blank=True)
    label = models.CharField(max_length=64, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    download = models.CharField(max_length=16, blank=True)
    package_route = models.CharField(max_length=255, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    portal_delivered_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OFFERED)
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.API)
    user_requested_at = models.DateTimeField(null=True, blank=True)
    install_attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)
    package_sha256 = models.CharField(max_length=64, blank=True)
    installed_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    ack_attempts = models.PositiveIntegerField(default=0)
    last_ack_error = models.TextField(blank=True)
    version = models.ForeignKey(
        "documents.DocumentVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="udl_packages",
    )
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("doc_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("doc_id", "revision_number"),
                name="udl_unique_package_doc_revision",
            )
        ]

    def __str__(self) -> str:
        return f"{self.doc_id} {self.label or self.revision_number} ({self.status})"
