"""Shared data model. Owned by the TL; workstreams add their own models in their own apps.

Vocabulary
- Document: a manual (FM-S100, FOM, ...) identified by the client's docId.
- Revision: one issue of a document. Its XML and PDF files never change once stored.
- Node: a chapter, section or topic. `node_id` is the client's permanent id; `number` is
  positional and can change between revisions.
- Block: a para, note, caution, warning, list, table, checklist or MEL item inside a topic.
- AuditEvent: append-only record of who did what, when.

Revision state is derived from dates, never stored:
  released + effective date after today        -> scheduled
  released + latest effective on or before today -> in_force
  released otherwise                            -> superseded
"""
from __future__ import annotations

from datetime import date

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from django.utils import timezone

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def revision_name(day: date) -> str:
    """A revision's name from its effective date, in settings.REVISION_LABEL_FORMAT (default
    "%d %b %Y", so 15 JUL 2026). The month is English whatever the server's locale."""
    fmt = settings.REVISION_LABEL_FORMAT.replace("%b", MONTHS[day.month - 1]).replace("%B", MONTHS[day.month - 1])
    return day.strftime(fmt).upper()


class User(AbstractUser):
    class Role(models.TextChoices):
        OWNER = "owner", "Document owner"
        REVIEWER = "reviewer", "Reviewer"
        APPROVER = "approver", "Approver"
        ADMIN = "admin", "Administrator"
        SUPERADMIN = "superadmin", "Super admin"  # an administrator who also manages accounts and demo access

    ADMIN_ROLES = (Role.ADMIN, Role.SUPERADMIN)

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.OWNER)
    department = models.CharField(max_length=120, blank=True)
    # May open manuals marked as sensitive security information (core.ssi). The super admin sets it.
    ssi_cleared = models.BooleanField(default=False)

    @property
    def display_name(self) -> str:
        return self.get_full_name() or self.username

    @property
    def is_admin_role(self) -> bool:
        """An administrator or the super admin, who can do everything an administrator can."""
        return self.role in self.ADMIN_ROLES

    def __str__(self) -> str:
        return self.display_name


REVIEW_CYCLES = ("6 months", "12 months", "24 months", "As required")


class Document(models.Model):
    class DocType(models.TextChoices):
        FM = "FM", "Flight manual"
        FOM = "FOM", "Flight operations manual"
        WOM = "WOM", "Worldwide operations manual"
        MEL = "MEL", "Minimum equipment list"
        BUL = "BUL", "Crew bulletin"

    class Format(models.TextChoices):
        XML = "xml", "XML with PDF rendition"
        PDF = "pdf", "PDF only"

    class PilotDownload(models.TextChoices):
        """How pilot apps take a new revision of this document (the publish priority): at once, or
        when the pilot chooses. Set by administrators; carried to pilot apps as `download`."""

        AUTOMATIC = "automatic", "Automatic"
        USER = "user", "User download"

    doc_id = models.CharField(max_length=40, unique=True)
    title = models.CharField(max_length=300)
    doc_type = models.CharField(max_length=3, choices=DocType.choices)
    applicability = models.CharField(max_length=120, blank=True)
    owner_department = models.CharField(max_length=120, blank=True, help_text="From <meta><owner>")
    format = models.CharField(max_length=3, choices=Format.choices, default=Format.XML)
    # Library-side details (the client's files do not carry these)
    owner_contact = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_documents"
    )
    tags = ArrayField(models.CharField(max_length=60), default=list, blank=True)
    review_cycle = models.CharField(max_length=20, blank=True)
    next_review = models.DateField(null=True, blank=True)
    ssi = models.BooleanField(default=False, help_text="Sensitive security information marking")
    pilot_download = models.CharField(
        max_length=10, choices=PilotDownload.choices, default=PilotDownload.AUTOMATIC,
        help_text="Automatic: pilot apps download each new revision as soon as it is released to them. "
        "User download: they list it, and the pilot chooses when to download it.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["doc_id"]

    def __str__(self) -> str:
        return self.doc_id

    def released(self):
        return self.revisions.filter(status=Revision.Status.RELEASED, effective_date__isnull=False)

    def in_force(self, on: date | None = None) -> Revision | None:
        """The released revision that applies on `on` (default today)."""
        on = on or timezone.localdate()
        return self.released().filter(effective_date__lte=on).order_by("-effective_date", "-number").first()

    def upcoming(self, on: date | None = None):
        on = on or timezone.localdate()
        return self.released().filter(effective_date__gt=on).order_by("effective_date", "number")

    @staticmethod
    def in_force_from(revisions, on: date | None = None) -> Revision | None:
        """Same rule as in_force(), computed from an already-loaded list of revisions."""
        on = on or timezone.localdate()
        live = [r for r in revisions if r.status == Revision.Status.RELEASED and r.effective_date and r.effective_date <= on]
        return max(live, key=lambda r: (r.effective_date, r.number), default=None)


class Revision(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        REVIEW = "review", "In review"
        APPROVED = "approved", "Approved"
        RELEASED = "released", "Released"

    class Source(models.TextChoices):
        CLIENT = "client", "Client sample set"
        TEAM = "team", "Team test file"
        UPLOAD = "upload", "Uploaded in the browser"
        OXYGEN = "oxygen", "Received from Oxygen XML Editor"

    STATES = ("draft", "review", "approved", "scheduled", "in_force", "superseded")
    STATE_LABELS = {
        "draft": "Draft", "review": "In review", "approved": "Approved",
        "scheduled": "Scheduled", "in_force": "In force", "superseded": "Superseded",
    }

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    label = models.CharField(max_length=40, blank=True, help_text='Display label, e.g. "Issue 1" for bulletins')
    compliance = ArrayField(models.CharField(max_length=60), default=list, blank=True, help_text="Every compliance tag used in this revision, sorted")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.UPLOAD)
    revision_date = models.DateField(null=True, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    change_summary = models.TextField(blank=True)
    classification = models.CharField(max_length=200, blank=True)
    xml_file = models.FileField(upload_to="xml/", blank=True)
    pdf_file = models.FileField(upload_to="pdf/", blank=True)
    pdf_pages = models.PositiveIntegerField(default=0)
    outline = models.JSONField(default=list, blank=True, help_text="PDF bookmarks: [{title, page}]")
    counts = models.JSONField(default=dict, blank=True, help_text="chapters, sections, topics, blocks, xrefs")
    content_version = models.PositiveIntegerField(
        default=1, help_text="Bump whenever nodes or blocks of this revision change (e.g. an SSI marking)"
    )
    author = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["document__doc_id", "number"]
        constraints = [models.UniqueConstraint(fields=["document", "number"], name="unique_revision_number")]

    def __str__(self) -> str:
        return f"{self.document.doc_id} {self.display_label}"

    @property
    def display_label(self) -> str:
        """The revision's name. The airline names a revision by its effective date (for example
        15 JUL 2026); `number` stays as the internal order. A revision without a date keeps its
        label ("Issue 1") or its number."""
        if self.effective_date:
            return revision_name(self.effective_date)
        return self.label or f"Rev {self.number}"

    @property
    def revision_date_differs(self) -> bool:
        """The airline's rule: the revision date is the effective date unless the file says otherwise,
        so the revision date is shown only when it differs."""
        return bool(self.revision_date and self.effective_date and self.revision_date != self.effective_date)

    @property
    def is_released(self) -> bool:
        return self.status == self.Status.RELEASED

    def state_given(self, live: Revision | None, today: date | None = None) -> str:
        """State when `live` is the document's revision in force (avoids a query per revision)."""
        if not self.is_released:
            return self.status
        today = today or timezone.localdate()
        if self.effective_date and self.effective_date > today:
            return "scheduled"
        return "in_force" if live is not None and live.pk == self.pk else "superseded"

    @property
    def state(self) -> str:
        return self.state_given(self.document.in_force() if self.is_released else None)

    @property
    def state_label(self) -> str:
        return self.STATE_LABELS[self.state]

    def baseline(self) -> Revision | None:
        """What this revision is compared against: the revision in force when this one is newer,
        otherwise the previous release."""
        live = self.document.in_force()
        if self.state in ("draft", "review", "approved", "scheduled") and live and live.number < self.number:
            return live
        return self.document.released().filter(number__lt=self.number).order_by("-number").first()


class Node(models.Model):
    class Kind(models.TextChoices):
        CHAPTER = "chapter", "Chapter"
        SECTION = "section", "Section"
        TOPIC = "topic", "Topic"

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="nodes")
    node_id = models.CharField(max_length=60, help_text="The client's permanent id, e.g. fm100-t0001")
    kind = models.CharField(max_length=7, choices=Kind.choices)
    number = models.CharField(max_length=20)
    title = models.CharField(max_length=300)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    position = models.PositiveIntegerField(help_text="Order in the document, 0-based")
    pdf_page = models.PositiveIntegerField(null=True, blank=True)
    ssi = models.BooleanField(default=False)
    compliance = ArrayField(models.CharField(max_length=60), default=list, blank=True, help_text="Compliance tags written on this element in the XML; they apply to everything inside it")

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["revision", "node_id"], name="unique_node_per_revision")]
        indexes = [models.Index(fields=["revision", "kind", "position"], name="node_rev_kind_pos")]

    def __str__(self) -> str:
        return f"{self.number} {self.title}"


class Block(models.Model):
    class Kind(models.TextChoices):
        PARA = "para", "Paragraph"
        NOTE = "note", "Note"
        CAUTION = "caution", "Caution"
        WARNING = "warning", "Warning"
        LIST = "list", "List"
        TABLE = "table", "Table"
        CHECKLIST = "checklist", "Checklist"
        MEL_ITEM = "melItem", "MEL item"

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="blocks")
    topic = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="blocks")
    block_id = models.CharField(max_length=60)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    position = models.PositiveIntegerField(help_text="Order within the topic, 0-based")
    content = models.JSONField(help_text="Structured content; see core.fltpub for the shape of each kind")
    text = models.TextField(help_text="Plain text exactly as written, for display and search")
    compliance = ArrayField(models.CharField(max_length=60), default=list, blank=True, help_text="Compliance tags written on this block in the XML")
    canon_hash = models.CharField(
        max_length=40, help_text="SHA-1 of the canonical content; cross-references count by target, not label"
    )
    search = SearchVectorField(null=True, editable=False)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["revision", "block_id"], name="unique_block_per_revision")]
        indexes = [
            models.Index(fields=["topic", "position"], name="block_topic_pos"),
            models.Index(fields=["revision", "kind"], name="block_rev_kind"),
            GinIndex(fields=["search"], name="block_search_gin"),
        ]

    def __str__(self) -> str:
        return self.block_id


class ApiToken(models.Model):
    """A credential for a machine, not a person: the authoring tool that publishes into the
    ingestion API (Oxygen XML Editor) or a pilot app that reads released content (EFB).
    Only the SHA-256 of the token is stored; the token itself is shown once when issued.
    DRF treats an authenticated ApiToken as the request's principal (see core.auth)."""

    class Kind(models.TextChoices):
        OXYGEN = "oxygen", "Authoring tool (publishes into the ingestion API)"
        EFB = "efb", "Pilot app (reads released content)"

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    last_used_at = models.DateTimeField(null=True, blank=True)

    is_authenticated = True  # a valid token is an authenticated principal, like a signed-in user
    is_anonymous = False

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self) -> str:  # as the audit trail names it: "Pilot EFB demo, pilot app"
        return f"{self.name}, {'authoring tool' if self.kind == self.Kind.OXYGEN else 'pilot app'}"

    @staticmethod
    def hash(token: str) -> str:
        import hashlib

        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @classmethod
    def issue(cls, name: str, kind: str, created_by: User | None = None) -> tuple["ApiToken", str]:
        """Create a token and return (record, plain token). The plain token is never stored."""
        import secrets

        token = secrets.token_urlsafe(32)
        record = cls.objects.create(name=name, kind=kind, token_hash=cls.hash(token), created_by=created_by)
        return record, token

    def touch(self) -> None:
        type(self).objects.filter(pk=self.pk).update(last_used_at=timezone.now())


class AuditEvent(models.Model):
    """Append-only. A database trigger (migration 0002) refuses UPDATE and DELETE.
    Identifiers are stored as text so deleting a document never has to touch history."""

    at = models.DateTimeField(default=timezone.now, editable=False)
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="audit_events")
    action = models.CharField(max_length=60)
    doc_id = models.CharField(max_length=40, blank=True)
    revision_number = models.IntegerField(null=True, blank=True)
    node_id = models.CharField(max_length=60, blank=True)
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [models.Index(fields=["doc_id", "-at"], name="audit_doc_at")]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Audit events are append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit events are append-only")

    def __str__(self) -> str:
        return f"{self.at:%Y-%m-%d %H:%M} {self.action} {self.doc_id}"


class DemoAccess(models.Model):
    """How the sign-in page offers the sample accounts: one row (pk 1), set by the super admin. Until
    they set it, UDL_DEMO_INVITE_CODE decides (core.demo). A device gives the code once; a new
    code asks every device again."""

    class Mode(models.TextChoices):
        CODE = "code", "Shown after the invitation code"
        HIDDEN = "hidden", "Hidden: nobody can unlock them"
        OPEN = "open", "Shown to everyone, no code"

    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.CODE)
    code = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name_plural = "demo access"

    def __str__(self) -> str:
        return self.get_mode_display()
