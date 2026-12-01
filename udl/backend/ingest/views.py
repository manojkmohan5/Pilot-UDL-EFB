"""WS1 endpoints: upload checks (T1), the browser upload (T2) and the Oxygen ingestion API (T3)."""
import io
import logging
import math
from collections import defaultdict
from pathlib import PurePath

from django.core.files.uploadedfile import UploadedFile
from django.core.files.uploadhandler import FileUploadHandler
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotFound, ParseError, PermissionDenied, UnsupportedMediaType
from rest_framework.parsers import BaseParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core import permissions, ssi
from core.auth import ApiTokenAuthentication, token_of_kind
from core.models import ApiToken, Document, Revision
from core.serializers import RevisionSerializer

from . import intake
from .checks import DOC_ID_MAX_LENGTH, DOC_ID_RE, MAX_FILE_BYTES, REVISION_MAX, check_xml, document_id_refusal, owner_refusal

logger = logging.getLogger(__name__)


def too_large(upload) -> str | None:
    """The refusal for a file over MAX_FILE_BYTES, judged by its size before it is read.
    Django has already received the request by now; FileSizeLimit kept at most MAX_FILE_BYTES of
    each file, and this keeps an oversized file from being read and parsed."""
    return size_refusal(upload.name, upload.size)


def size_refusal(name: str, size: int) -> str | None:
    if size <= MAX_FILE_BYTES:
        return None
    size_mb = math.ceil(size / 2**20)  # rounded up, so it never reads as the limit
    return f"{name} is {size_mb} MB; the limit is {MAX_FILE_BYTES // 2**20} MB."


class FileSizeLimit(FileUploadHandler):
    """First among a multipart request's upload handlers: it passes each file's bytes on to
    Django's own handlers (memory, or a temporary file) only up to MAX_FILE_BYTES. The rest of an
    oversized file is counted and dropped, so it is never kept in memory or on disk, and the file
    reaches the view as an empty upload of its real size, which too_large() refuses. Django still
    receives the whole request: a limit on the request itself belongs to the web server."""

    def receive_data_chunk(self, raw_data, start):
        return raw_data if start + len(raw_data) <= MAX_FILE_BYTES else None

    def file_complete(self, file_size):
        if file_size <= MAX_FILE_BYTES:
            return None  # the next handler completes the file as usual
        return UploadedFile(io.BytesIO(), self.file_name, self.content_type, file_size, self.charset, self.content_type_extra)


class LimitedUploads:
    """For a view that takes files: FileSizeLimit goes first, before anything reads the body
    (a session's CSRF check can read it while the request is authenticated)."""

    def initialize_request(self, request, *args, **kwargs):
        request.upload_handlers.insert(0, FileSizeLimit(request))
        return super().initialize_request(request, *args, **kwargs)


FILE_FIELD = {
    "multipart/form-data": {
        "type": "object",
        "properties": {"file": {"type": "string", "format": "binary", "description": "One manual XML file"}},
        "required": ["file"],
    }
}


class CheckView(LimitedUploads, APIView):
    parser_classes = [MultiPartParser]

    @extend_schema(
        summary="Check an XML file without storing it",
        description=(
            "Runs the same checks as an upload: the XML reader (structure, <meta>, node IDs, "
            "cross-references), then the schema (sample-fltpub.xsd), then whether this revision "
            "is already in United Document Library. Nothing is stored. `ok` is false when there is any error; "
            "each error says how to fix it. A revision number lower than the document's highest "
            "is accepted with a warning. `document` and `revision` are null when the docId or a "
            "whole-number revision cannot be read. Files can be at most 64 MB. Document owners "
            "and administrators only (others get 403). A new revision of an existing document "
            "is accepted only from its owner contact or an administrator; for anyone else `ok` "
            "is false and `errors` says who may add it. Document IDs use capital letters, digits "
            "and hyphens and match exactly as written; an ID that differs from a library "
            "document only in case is refused, and so is an XML file for a PDF-only document. "
            "When the file's "
            "<docType> or <owner> differs from the library's document, the library record is kept "
            "and `warnings` says so. Text that would not fit its database column is refused."
        ),
        request=FILE_FIELD,
        responses={
            200: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="The check result. HTTP 200 whether or not the file would be accepted.",
                examples=[
                    OpenApiExample(
                        "Would be accepted",
                        value={
                            "file": "WOM_Rev8_team-test.xml", "ok": True, "errors": [], "warnings": [],
                            "meta": {"docId": "WOM", "title": "Sample Worldwide Operations Manual", "revision": "8"},
                            "counts": {"chapters": 3, "sections": 43, "topics": 185, "blocks": 1291, "xrefs": 29},
                            "document": {"doc_id": "WOM", "exists": True, "title": "Sample Worldwide Operations Manual"},
                            "revision": {"number": 8, "exists": False},
                        },
                    ),
                    OpenApiExample(
                        "Already in United Document Library",
                        value={
                            "file": "FM-S100_Rev2.xml", "ok": False, "warnings": [],
                            "errors": ["FM-S100 15 JUL 2026 is already in United Document Library (In force). Upload a newer revision, with a higher <revision> number."],
                            "meta": {"docId": "FM-S100", "title": "Sample Flight Manual - SAMPLE-100", "revision": "2"},
                            "counts": {"chapters": 19, "sections": 71, "topics": 1193, "blocks": 8567, "xrefs": 197},
                            "document": {"doc_id": "FM-S100", "exists": True, "title": "Sample Flight Manual - SAMPLE-100"},
                            "revision": {"number": 2, "exists": True},
                        },
                    ),
                ],
            ),
            400: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description='No file was sent, or it is larger than 64 MB. For example {"file": ["Choose an XML file to check."]}',
            ),
            403: OpenApiResponse(OpenApiTypes.OBJECT, description="Not signed in, or not allowed to upload; `detail` says why."),
        },
    )
    def post(self, request):
        permissions.require(permissions.can_upload(request.user))
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"file": ["Choose an XML file to check."]}, status=status.HTTP_400_BAD_REQUEST)
        # The TL's decision: refuse before the file is read or parsed. Django has already received
        # the upload by now (into a temporary file when it is large); this does not prevent that.
        message = too_large(upload)
        if message:
            return Response({"file": [message]}, status=status.HTTP_400_BAD_REQUEST)
        result = check_xml(upload.read(), upload.name)
        if result["document"]:  # a person may only add revisions of documents they own
            refusal = owner_refusal(request.user, result["document"]["doc_id"])
            if refusal:
                result["errors"].append(refusal)
                result["ok"] = False
        return Response(result)


FILES_FIELD = {
    "multipart/form-data": {
        "type": "object",
        "properties": {
            "files": {
                "type": "array", "items": {"type": "string", "format": "binary"},
                "description": "One or many manual XML files and their PDF renditions",
            }
        },
        "required": ["files"],
    }
}
INTERNAL_ERROR = (
    "United Document Library could not store this file because of an internal error. Nothing from it was kept, "
    "and the details are in the server log. Upload it again; if it fails again, tell an administrator."
)


def _kind(name: str) -> str:
    return {".xml": "xml", ".pdf": "pdf"}.get(PurePath(name).suffix.lower(), "other")


def _stem(name: str) -> str:
    return PurePath(name).stem


class _Stems:
    """How a PDF in this upload finds its revision: the draft stored from the XML file of the
    same name in this upload, else an existing revision named <docId>_Rev<n>, but never an
    older revision when this upload's XML of that name was refused, and never a guess when
    two stored XML files share the name."""

    def __init__(self):
        self.created: dict[str, Revision] = {}
        self.refused: set[str] = set()
        self.ambiguous: set[str] = set()

    def stored(self, stem: str, revision: Revision) -> None:
        if stem in self.created:  # a second stored XML file of the same name
            self.ambiguous.add(stem)
        self.created[stem] = revision

    def pdf_target(self, stem: str, user) -> Revision:
        if stem in self.ambiguous:
            raise intake.Refused(
                f"Two XML files in this upload are named {stem}.xml, so this PDF cannot be matched. Rename them and upload again."
            )
        if stem in self.created:
            return self.created[stem]
        if stem in self.refused:  # never fall back to an older revision
            raise intake.Refused(
                f"{stem}.xml in this upload was refused, so this PDF was not attached. Fix the XML and upload both again."
            )
        return intake.pdf_target(stem, user=user)


DETAIL_FIELDS = (
    "doc_id", "title", "doc_type", "applicability", "owner_department", "effective_date", "label", "revision_number", "classification",
)
REQUIRED_DETAILS = ["doc_id", "title", "effective_date"]
DETAIL_LABELS = {
    "doc_id": "Document ID", "title": "Title", "doc_type": "Type", "applicability": "Applicability",
    "owner_department": "Owner department", "effective_date": "Effective date", "label": "Label",
    "revision_number": "Revision number", "classification": "Classification",
}
TOO_LONG = "use at most {max_length} characters."
DATE_HELP = "give the date as YYYY-MM-DD, for example 2026-11-01."


class PdfOnlyDetails(serializers.Serializer):
    """The details of a PDF-only document (T6). Error messages follow the field's label."""

    doc_id = serializers.CharField(
        max_length=DOC_ID_MAX_LENGTH,
        error_messages={"required": "give the document's ID, for example BUL-26-03.", "blank": "give the document's ID, for example BUL-26-03.", "max_length": TOO_LONG},
    )
    title = serializers.CharField(
        max_length=Document._meta.get_field("title").max_length,
        error_messages={"required": "give the document's title.", "blank": "give the document's title.", "max_length": TOO_LONG},
    )
    doc_type = serializers.ChoiceField(
        choices=Document.DocType.choices, default=Document.DocType.BUL,
        error_messages={"invalid_choice": "choose FM, FOM, WOM, MEL or BUL."},
    )
    applicability = serializers.CharField(
        max_length=Document._meta.get_field("applicability").max_length, default="", error_messages={"max_length": TOO_LONG}
    )
    owner_department = serializers.CharField(
        max_length=Document._meta.get_field("owner_department").max_length, default="", error_messages={"max_length": TOO_LONG}
    )
    effective_date = serializers.DateField(error_messages={"required": DATE_HELP, "invalid": DATE_HELP, "null": DATE_HELP})
    label = serializers.CharField(max_length=Revision._meta.get_field("label").max_length, required=False, error_messages={"max_length": TOO_LONG})
    revision_number = serializers.IntegerField(
        min_value=0, max_value=REVISION_MAX, default=1,
        error_messages={key: "give a whole number, for example 1." for key in ("invalid", "min_value", "max_value", "max_string_length")},
    )
    classification = serializers.CharField(
        max_length=Revision._meta.get_field("classification").max_length, default="", error_messages={"max_length": TOO_LONG}
    )

    def validate_doc_id(self, value: str) -> str:
        if not DOC_ID_RE.fullmatch(value):
            raise serializers.ValidationError(document_id_refusal(value))
        return value

    def validate(self, attrs):
        attrs.setdefault("label", f"Issue {attrs['revision_number']}")  # a bulletin's first issue is "Issue 1"
        return attrs


def _detail_errors(errors: dict) -> list[str]:
    """"Effective date: give the date as …" for each refused detail, in the form's order. A
    message that is already a whole sentence (the document ID rules) is used as it is."""
    out = []
    for field in DETAIL_FIELDS:
        for message in errors.get(field, []):
            text = str(message)
            out.append(text if text.startswith("The document ID") else f"{DETAIL_LABELS[field]}: {text}")
    return out


for field in DETAIL_FIELDS:  # T6: the details of a PDF-only document, sent with its PDF alone
    FILES_FIELD["multipart/form-data"]["properties"][field] = {
        "type": "integer" if field == "revision_number" else "string",
        "description": f"PDF-only document: {DETAIL_LABELS[field]}" + (" (left empty: the uploader's department)" if field == "owner_department" else ""),
    }


def _revision_summary(revision: Revision) -> dict:
    data = RevisionSerializer(revision).data
    return {key: data[key] for key in ("id", "doc_id", "number", "label", "state")}


class UploadView(LimitedUploads, APIView):
    parser_classes = [MultiPartParser]

    @extend_schema(
        summary="Upload one or many XML files and their PDF renditions",
        description=(
            "Each file is stored or refused on its own, in its own transaction, and the answer is "
            "HTTP 200 with one result per file in the order sent. An XML file that passes every "
            "check of /api/ingest/check/ becomes a draft revision filled in from its <meta>; a new "
            "revision of an existing document is accepted only from the document's owner contact "
            "or an administrator, and a document that is not in the library yet may be created by "
            "any document owner. XML files are stored before PDF files. A PDF is attached to the "
            "XML file of the same name in this upload, or else to the draft or revision in review "
            "named exactly <docId>_Rev<n>.pdf of a document the uploader owns; its bookmarks must "
            "match the XML, and a PDF rendition that is already there is never replaced here (`replace` "
            "then names the revision for POST /api/ingest/revisions/{id}/pdf/). A PDF whose XML file in "
            "this upload was refused is not attached anywhere. A lone PDF that matches no revision is "
            "refused with `needs_details: true` and `required`: send it again alone with the details of "
            "a PDF-only document (doc_id, title, effective_date; doc_type BUL, label Issue 1 and "
            "revision_number 1 by default) to create one. Files can be at most 64 MB each, and at most 100 "
            "in one request. Document "
            "owners and administrators only (others get 403)."
        ),
        request=FILES_FIELD,
        responses={
            200: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="One result per file: file, kind (xml, pdf or other), ok, message, errors, warnings, revision.",
                examples=[
                    OpenApiExample(
                        "One stored, one refused",
                        value=[
                            {
                                "file": "WOM_Rev8_team-test.xml", "kind": "xml", "ok": True,
                                "message": "Accepted as WOM 15 DEC 2026 (draft).", "errors": [], "warnings": [],
                                "revision": {"id": 12, "doc_id": "WOM", "number": 8, "label": "15 DEC 2026", "state": "draft"},
                            },
                            {
                                "file": "broken_wrong-namespace.xml", "kind": "xml", "ok": False, "message": "Refused.",
                                "errors": [
                                    'The elements are not in the urn:sample:fltpub:1.0 namespace. '
                                    'Add xmlns="urn:sample:fltpub:1.0" to the <manual> element.'
                                ],
                                "warnings": [], "revision": None,
                            },
                        ],
                    )
                ],
            ),
            400: OpenApiResponse(OpenApiTypes.OBJECT, description='No file was sent: {"files": ["Choose one or more XML or PDF files to upload."]}'),
            403: OpenApiResponse(OpenApiTypes.OBJECT, description="Not signed in, or not allowed to upload; `detail` says why."),
        },
    )
    def post(self, request):
        permissions.require(permissions.can_upload(request.user))
        uploads = request.FILES.getlist("files")
        if not uploads:
            return Response({"files": ["Choose one or more XML or PDF files to upload."]}, status=status.HTTP_400_BAD_REQUEST)
        if any(field in request.POST for field in DETAIL_FIELDS):  # T6: a PDF-only document
            if len(uploads) != 1 or _kind(uploads[0].name) != "pdf":
                return Response(
                    {"files": ["Send a PDF-only document's details with its PDF alone, one document at a time."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response([self._receive_pdf_only(request.user, uploads[0], request.POST)])
        results: list[dict | None] = [None] * len(uploads)
        stems = _Stems()
        for kind in ("xml", "pdf"):  # XML first, so a PDF can find the draft stored from its XML
            for index, upload in enumerate(uploads):
                if _kind(upload.name) == kind:
                    results[index] = self._receive(request.user, upload, kind, stems)
        for index, upload in enumerate(uploads):
            if results[index] is None:
                results[index] = self._result(
                    upload.name, "other",
                    errors=[f"{upload.name} is not an XML or PDF file. Upload manuals as .xml and their renditions as .pdf."],
                )
        return Response(results)

    def _receive(self, user, upload, kind, stems) -> dict:
        stem = _stem(upload.name)
        warnings: list[str] = []  # the checks' warnings: shown even when Check was skipped
        try:
            message = too_large(upload)
            if message:
                raise intake.Refused(message)
            if kind == "xml":
                revision = intake.receive_xml(
                    upload.read(), upload.name, source=Revision.Source.UPLOAD, author=user, actor=user, warnings=warnings
                )
                message = f"Accepted as {revision} ({revision.status})."
            else:
                revision = intake.receive_pdf(stems.pdf_target(stem, user), upload.read(), upload.name, actor=user)
                message = f"Attached as the PDF rendition of {revision}."
        except intake.NoMatch as refusal:  # T6: it may be a PDF-only document; the page asks for its details
            return self._result(upload.name, kind, errors=refusal.errors, needs_details=True, required=REQUIRED_DETAILS)
        except intake.Refused as refusal:
            if kind == "xml":
                stems.refused.add(stem)
            extra = {"replace": {"revision": refusal.replace.pk, "name": str(refusal.replace)}} if refusal.replace else {}
            return self._result(upload.name, kind, errors=refusal.errors, warnings=refusal.warnings or warnings, **extra)
        except Exception:  # unexpected: logged in full, and reported as such, never as a validation message
            logger.exception("Upload of %s failed unexpectedly; nothing from it was kept.", upload.name)
            if kind == "xml":
                stems.refused.add(stem)
            return self._result(upload.name, kind, errors=[INTERNAL_ERROR])
        if kind == "xml":  # stored: outside the handlers above, so it is never reported as lost
            stems.stored(stem, revision)
        return self._result(upload.name, kind, revision, message, warnings=warnings)

    def _receive_pdf_only(self, user, upload, posted) -> dict:
        given = {field: posted[field] for field in DETAIL_FIELDS if posted.get(field, "").strip()}  # blank: not given
        details = PdfOnlyDetails(data=given)
        try:
            message = too_large(upload)
            if message:
                raise intake.Refused(message)
            if not details.is_valid():
                return self._result(upload.name, "pdf", errors=_detail_errors(details.errors), needs_details=True, required=REQUIRED_DETAILS)
            revision = intake.receive_pdf_only(upload.read(), upload.name, details.validated_data, author=user, actor=user)
        except intake.Refused as refusal:
            return self._result(upload.name, "pdf", errors=refusal.errors)
        except Exception:  # unexpected: logged in full, and reported as such
            logger.exception("Upload of %s as a PDF-only document failed unexpectedly; nothing from it was kept.", upload.name)
            return self._result(upload.name, "pdf", errors=[INTERNAL_ERROR])
        return self._result(upload.name, "pdf", revision, f"Accepted as {revision} ({revision.status}).")

    @staticmethod
    def _result(name, kind, revision=None, message="Refused.", errors=(), warnings=(), **extra) -> dict:
        return {
            "file": name, "kind": kind, "ok": revision is not None, "message": message, "errors": list(errors),
            "warnings": list(warnings), "revision": _revision_summary(revision) if revision is not None else None, **extra,
        }


# T3: the ingestion API for Oxygen XML Editor

NO_MANUAL = (
    "Send the manual as the request body (Content-Type: application/xml, with its Content-Length), "
    "or as the field xml of a multipart/form-data request."
)


class XMLBodyParser(BaseParser):
    """A manual sent as the request body (application/xml, or text/xml below). The view refuses
    an oversized Content-Length before this runs; as a safeguard, at most MAX_FILE_BYTES + 1
    bytes are ever read."""

    media_type = "application/xml"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream.read(MAX_FILE_BYTES + 1)


class TextXMLBodyParser(XMLBodyParser):
    media_type = "text/xml"


def _header_file_name(value: str | None) -> str | None:
    """The X-File-Name header as a bare file name: never a path. HTTP headers reach Django as
    Latin-1 text, so a name sent in UTF-8 is read back as UTF-8."""
    value = value or ""
    try:
        value = value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass  # not UTF-8 bytes: keep the text as it arrived
    name = PurePath(value.replace("\\", "/")).name
    return name if name not in ("", ".", "..") else None


PUBLISH_DESCRIPTION = """\
The endpoint the Oxygen XML Editor publishing step calls. It behaves exactly like the browser
upload: the same checks as /api/ingest/check/, the same draft, the same review gate. A machine
never bypasses review: the draft waits for the document's owner contact (or an administrator)
to submit it.

**Authentication.** Only an authoring-tool token may call it: `Authorization: Bearer <token>`,
issued with `python manage.py create_token --name "Oxygen XML Editor" --kind oxygen`. Without
a token, or with one that is unknown or deactivated, the answer is 401; with a signed-in
session or another kind of token it is 403.

**Two request shapes.**

1. `Content-Type: application/xml` (or `text/xml`) with the manual as the request body, and an
   optional `X-File-Name` header ending in `.xml` (default `<docId>_Rev<n>.xml`, from the
   manual's `<meta>`). The request must give its Content-Length.
2. `multipart/form-data` with the file `xml` (the manual, its file name ending in `.xml`) and
   the optional file `pdf` (its rendition, its file name ending in `.pdf`), one of each at
   most. The PDF's bookmarks must match the manual. If the PDF is refused, the manual is not
   kept either.

Each file can be at most 64 MB: a larger one is refused before it is read, and United Document Library keeps
none of it past the limit. The web server in front of United Document Library should limit the size of the
whole request. The draft has source `oxygen` and no author, and the audit trail records
"Received from Oxygen XML Editor" with the file name and the token. Pushing the same docId and
revision again is refused with 409 and names the stored revision; nothing is overwritten.

Every refusal by this endpoint, including a body that cannot be read (400) and another format
(415), is `{"accepted": false, "errors": [...], "warnings": [...]}`; a 409 has no `warnings`.
401 and 403 give `detail`, as on every endpoint.
"""


class PublishView(LimitedUploads, APIView):
    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [token_of_kind(ApiToken.Kind.OXYGEN)]
    parser_classes = [XMLBodyParser, TextXMLBodyParser, MultiPartParser]

    @extend_schema(
        summary="Publish a manual from Oxygen XML Editor (authoring-tool token)",
        description=PUBLISH_DESCRIPTION,
        parameters=[
            OpenApiParameter(
                "X-File-Name", str, OpenApiParameter.HEADER, required=False,
                description="With an application/xml body: the file name to store (default <docId>_Rev<n>.xml).",
            )
        ],
        request={
            "application/xml": {"type": "string", "format": "binary", "description": "The manual XML file"},
            "text/xml": {"type": "string", "format": "binary", "description": "The manual XML file"},
            "multipart/form-data": {
                "type": "object",
                "properties": {
                    "xml": {"type": "string", "format": "binary", "description": "The manual XML file (name ending in .xml)"},
                    "pdf": {"type": "string", "format": "binary", "description": "Optional: its PDF rendition (name ending in .pdf)"},
                },
                "required": ["xml"],
            },
        },
        examples=[
            OpenApiExample(
                "The manual as the request body", request_only=True, media_type="application/xml",
                value='<manual xmlns="urn:sample:fltpub:1.0" id="WOM" docType="WOM"><meta>…</meta>…</manual>',
            ),
            OpenApiExample(
                "The manual and its PDF rendition", request_only=True, media_type="multipart/form-data",
                value={"xml": "WOM_Rev8_team-test.xml (the file)", "pdf": "WOM_Rev8_team-test.pdf (the file, optional)"},
            ),
        ],
        responses={
            201: OpenApiResponse(
                OpenApiTypes.OBJECT, description="Received as a draft.",
                examples=[OpenApiExample("Received", value={
                    "accepted": True, "revision": {"id": 12, "doc_id": "WOM", "number": 8, "label": "15 DEC 2026", "status": "draft",
                                                   "state": "draft", "source": "oxygen", "author": None, "has_pdf": False},
                    "review_url": "/review/12", "message": "WOM 15 DEC 2026 received as a draft. It is waiting for review.",
                    "warnings": [],
                })],
            ),
            400: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description="Refused by the checks, or the request could not be read; nothing is stored.",
                examples=[OpenApiExample("Refused", value={
                    "accepted": False, "warnings": [],
                    "errors": ['A topic ("Documentation Topic 2") in wom-s001 has no id. Every chapter, section, topic and block needs a permanent id.'],
                })],
            ),
            409: OpenApiResponse(
                OpenApiTypes.OBJECT, description="This revision is already in United Document Library; nothing is overwritten.",
                examples=[OpenApiExample("Already in United Document Library", value={
                    "accepted": False, "errors": ["FM-S100 15 JUL 2026 is already in United Document Library (In force). Upload a newer revision, with a higher <revision> number."],
                })],
            ),
            401: OpenApiResponse(OpenApiTypes.OBJECT, description="No token, or an unknown or deactivated one; `detail` says why."),
            403: OpenApiResponse(OpenApiTypes.OBJECT, description="Not an authoring-tool token (a signed-in session, or an EFB token)."),
            415: OpenApiResponse(
                OpenApiTypes.OBJECT, description="Not application/xml, text/xml or multipart/form-data; nothing is stored.",
                examples=[OpenApiExample("Another format", value={
                    "accepted": False, "warnings": [], "errors": ['Unsupported media type "application/json" in request.', NO_MANUAL],
                })],
            ),
        },
        # Only the token: SessionAuthentication is there so that a signed-in person gets 403, not 401.
        auth=[{"bearerAuth": []}],
    )
    def post(self, request):
        warnings: list[str] = []
        try:
            if request.content_type.startswith("multipart/form-data"):
                xml, xml_name, pdf, pdf_name = self._multipart(request)
            else:
                xml, xml_name, pdf, pdf_name = self._body(request)
            revision = intake.receive_push(xml, xml_name, pdf, pdf_name, actor=request.user, warnings=warnings)
        except (ParseError, UnsupportedMediaType) as error:  # DRF's, raised while the body is read
            return Response({"accepted": False, "errors": [str(error.detail), NO_MANUAL], "warnings": []}, status=error.status_code)
        except intake.Refused as refusal:
            if refusal.duplicate:
                return Response({"accepted": False, "errors": refusal.errors}, status=status.HTTP_409_CONFLICT)
            # a refusal after the XML checks passed (the PDF, or inside the transaction) carries
            # no warnings of its own; the checks' warnings are then in `warnings`
            return Response(
                {"accepted": False, "errors": refusal.errors, "warnings": refusal.warnings or warnings},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "accepted": True, "revision": RevisionSerializer(revision).data, "review_url": f"/review/{revision.pk}",
                "message": f"{revision} received as a draft. It is waiting for review.", "warnings": warnings,
            },
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def _body(request):
        name = _header_file_name(request.headers.get("X-File-Name"))
        if name and PurePath(name).suffix.lower() != ".xml":
            raise intake.Refused(f"X-File-Name is {name}. Send the manual's file name, ending in .xml, or leave the header out.")
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:  # as DRF reads it: no usable length, no body
            length = 0
        message = size_refusal(name or "The manual", length)
        if message:  # refused before the body is read
            raise intake.Refused(message)
        data = request.data  # Django reads a body only up to its Content-Length
        if not isinstance(data, bytes) or not data:
            raise intake.Refused(NO_MANUAL)
        return data, name, None, None

    @staticmethod
    def _multipart(request):
        xmls, pdfs = request.FILES.getlist("xml"), request.FILES.getlist("pdf")
        for field in ("xml", "pdf"):
            if field in request.POST:  # a part with no file name is a form field, not a file
                raise intake.Refused(f"The {field} part has no file name. Send it as a file, with filename= in its Content-Disposition.")
        if not xmls:
            raise intake.Refused(NO_MANUAL)
        if len(xmls) > 1 or len(pdfs) > 1:
            raise intake.Refused("Send one manual, and at most one PDF rendition, per push.")
        # As for X-File-Name: these are the names the files are stored under.
        if PurePath(xmls[0].name).suffix.lower() != ".xml":
            raise intake.Refused(f"The xml part is {xmls[0].name}. Send the manual's XML file, its name ending in .xml.")
        if pdfs and PurePath(pdfs[0].name).suffix.lower() != ".pdf":
            raise intake.Refused(f"The pdf part is {pdfs[0].name}. Send the manual's PDF rendition, its name ending in .pdf.")
        for upload in xmls + pdfs:
            message = too_large(upload)
            if message:  # refused before either file is read
                raise intake.Refused(message)
        pdf = pdfs[0] if pdfs else None
        return xmls[0].read(), xmls[0].name, (pdf.read() if pdf else None), (pdf.name if pdf else None)


# T5: a PDF rendition for an existing revision


class RevisionPdfView(LimitedUploads, APIView):
    parser_classes = [MultiPartParser]

    @extend_schema(
        summary="Add or replace the PDF rendition of a draft",
        description=(
            "For a draft or a revision in review of a document the user owns (its owner contact, or an "
            "administrator). A draft's rendition may be replaced: a correction before release. The "
            "previous file stays in storage and the audit row records the swap. A revision in review "
            "that has a PDF must be withdrawn first, and a released revision never changes (403). The "
            "PDF's bookmarks must match the revision's XML. Files can be at most 64 MB."
        ),
        request=FILE_FIELD,
        responses={
            200: RevisionSerializer,
            400: OpenApiResponse(OpenApiTypes.OBJECT, description='The file is missing, too large, not a PDF, or its bookmarks do not match: {"file": ["..."]}'),
            403: OpenApiResponse(OpenApiTypes.OBJECT, description="Not allowed for this revision; `detail` says why."),
            404: OpenApiResponse(OpenApiTypes.OBJECT, description="There is no such revision."),
        },
    )
    def post(self, request, pk: int):
        permissions.require(permissions.can_upload(request.user))  # as for an upload: owners and administrators
        revision = Revision.objects.select_related("document").filter(pk=pk).first()
        if revision is None:
            raise NotFound(f"There is no revision {pk}.")
        if revision.status == Revision.Status.RELEASED:
            raise PermissionDenied(intake.RELEASED)
        ssi.require_open(request, revision.document, revision, "attach a PDF")
        if not permissions.owns(request.user, revision.document):
            raise PermissionDenied(
                f"Only the owner contact for {revision.document.owner_department} or an administrator can attach a PDF to {revision}."
            )
        try:
            intake._attachable(revision, replace=True)  # approved, or in review with a PDF: not now
        except intake.Refused as refusal:
            raise PermissionDenied(refusal.errors[0]) from None
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"file": ["Choose the PDF rendition to attach."]}, status=status.HTTP_400_BAD_REQUEST)
        problem = too_large(upload) or (
            None if _kind(upload.name) == "pdf" else f"{upload.name} is not a PDF file. Choose the revision's PDF rendition (.pdf)."
        )
        if problem:
            return Response({"file": [problem]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            revision = intake.receive_pdf(revision, upload.read(), upload.name, actor=request.user, replace=True)
        except intake.Refused as refusal:
            return Response({"file": refusal.errors}, status=status.HTTP_400_BAD_REQUEST)
        stored = Revision.objects.select_related("document", "author", "approved_by", "published_by").get(pk=revision.pk)
        return Response(RevisionSerializer(stored).data)


# T7: upload history


class UploadsView(APIView):
    @extend_schema(
        summary="Recent uploads, from the browser and from Oxygen XML Editor",
        description=(
            "Revisions whose source is `upload` (the browser) or `oxygen` (the ingestion API), newest "
            "first. Administrators see every department's; anyone else, their own department's and "
            "their own uploads. "
            "`can_upload` says whether this person may upload, with the reason when not, so the "
            "Upload page can show it instead of the controls."
        ),
        parameters=[OpenApiParameter("limit", OpenApiTypes.INT, description="How many, from 1 to 200 (default 50)")],
        responses={200: OpenApiResponse(OpenApiTypes.OBJECT, description='{"can_upload": {"ok", "why"}, "uploads": [revision, ...]}')},
    )
    def get(self, request):
        raw = (request.query_params.get("limit") or "50").strip()
        limit = int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 3 else 0
        if not 1 <= limit <= 200:
            return Response({"limit": ["Give limit as a whole number from 1 to 200."]}, status=status.HTTP_400_BAD_REQUEST)
        revisions = (
            Revision.objects.filter(source__in=(Revision.Source.UPLOAD, Revision.Source.OXYGEN))
            .select_related("document", "author", "approved_by", "published_by")
            .order_by("-created_at", "-pk")
        )
        if not request.user.is_admin_role:
            revisions = revisions.filter(Q(document__owner_department=request.user.department) | Q(author=request.user))
        rows = list(revisions[:limit])
        by_document = defaultdict(list)  # a released row's state depends on the revision in force
        for released in Revision.objects.filter(
            status=Revision.Status.RELEASED, document_id__in={r.document_id for r in rows if r.is_released}
        ):
            by_document[released.document_id].append(released)
        live = {pk: Document.in_force_from(revs) for pk, revs in by_document.items()}
        decision = permissions.can_upload(request.user)
        return Response({
            "can_upload": {"ok": decision.ok, "why": decision.why},
            "uploads": RevisionSerializer(rows, many=True, context={"live": live}).data,
        })
