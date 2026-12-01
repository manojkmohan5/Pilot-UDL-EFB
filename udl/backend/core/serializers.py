from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Document, Revision, User


class UserSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="display_name", read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "name", "role", "department"]
        read_only_fields = fields


class RevisionSerializer(serializers.ModelSerializer):
    """A revision with its derived state. Pass context["live"] = {document_id: revision in force}
    when serializing many revisions of one document, to avoid a query per revision."""

    doc_id = serializers.CharField(source="document.doc_id", read_only=True)
    label = serializers.CharField(source="display_label", read_only=True)
    # A bulletin's own label ("Issue 1"), shown beside the date that names it; empty for manuals.
    issue = serializers.CharField(source="label", read_only=True)
    revision_date_differs = serializers.BooleanField(read_only=True)
    state = serializers.SerializerMethodField()
    state_label = serializers.SerializerMethodField()
    has_xml = serializers.SerializerMethodField()
    has_pdf = serializers.SerializerMethodField()
    author = UserSerializer(read_only=True)
    approved_by = UserSerializer(read_only=True)
    published_by = UserSerializer(read_only=True)

    class Meta:
        model = Revision
        fields = [
            "id", "doc_id", "number", "label", "issue", "status", "state", "state_label", "source",
            "revision_date", "effective_date", "revision_date_differs", "change_summary", "classification",
            "counts", "compliance", "pdf_pages", "has_xml", "has_pdf", "content_version",
            "author", "created_at", "submitted_at", "approved_at", "approved_by", "published_at", "published_by",
        ]
        read_only_fields = fields

    def _state(self, obj: Revision) -> str:
        live = self.context.get("live")
        if live is not None and obj.document_id in live:
            return obj.state_given(live[obj.document_id])
        return obj.state

    def get_state(self, obj) -> str:
        return self._state(obj)

    def get_state_label(self, obj) -> str:
        return Revision.STATE_LABELS[self._state(obj)]

    def get_has_xml(self, obj) -> bool:
        return bool(obj.xml_file)

    def get_has_pdf(self, obj) -> bool:
        return bool(obj.pdf_file)


class DocumentSerializer(serializers.ModelSerializer):
    owner_contact = UserSerializer(read_only=True)
    # False for a manual marked SSI while downloads of SSI manuals are off (core.ssi).
    downloads_allowed = serializers.SerializerMethodField()
    in_force = serializers.SerializerMethodField()
    upcoming = serializers.SerializerMethodField()
    revisions = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id", "doc_id", "title", "doc_type", "applicability", "owner_department", "format",
            "owner_contact", "tags", "review_cycle", "next_review", "ssi", "downloads_allowed", "pilot_download",
            "in_force", "upcoming", "revisions",
        ]
        read_only_fields = fields

    def get_downloads_allowed(self, obj) -> bool:
        from .ssi import downloads_allowed  # ssi imports this module's models only; no cycle at call time

        return downloads_allowed(obj)

    def _revisions(self, obj) -> list[Revision]:
        return list(obj.revisions.all())  # uses the prefetch cache when the view prefetched

    def _live(self, obj) -> Revision | None:
        if not hasattr(obj, "_live"):
            obj._live = Document.in_force_from(self._revisions(obj))
        return obj._live

    def _serialize(self, obj, revisions):
        context = {**self.context, "live": {obj.pk: self._live(obj)}}
        return RevisionSerializer(revisions, many=True, context=context).data

    @extend_schema_field(RevisionSerializer(allow_null=True))
    def get_in_force(self, obj):
        live = self._live(obj)
        return self._serialize(obj, [live])[0] if live else None

    @extend_schema_field(RevisionSerializer(many=True))
    def get_upcoming(self, obj):
        today = timezone.localdate()
        upcoming = [r for r in self._revisions(obj) if r.is_released and r.effective_date and r.effective_date > today]
        return self._serialize(obj, sorted(upcoming, key=lambda r: (r.effective_date, r.number)))

    @extend_schema_field(RevisionSerializer(many=True))
    def get_revisions(self, obj):
        return self._serialize(obj, sorted(self._revisions(obj), key=lambda r: -r.number))


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False, style={"input_type": "password"})


INVITE_HELP = "Enter the invitation code from the demonstration host."


class InviteSerializer(serializers.Serializer):
    code = serializers.CharField(
        max_length=200,
        error_messages={"required": INVITE_HELP, "blank": INVITE_HELP, "null": INVITE_HELP, "max_length": "That is longer than any invitation code. " + INVITE_HELP},
    )
