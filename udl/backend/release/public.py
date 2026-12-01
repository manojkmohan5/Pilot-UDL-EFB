"""WS4 public API for pilot apps, mounted at /api/public/: released content in the shared content
format (docs/shared-content-format.md), the release package, publish events, deep links, the
packages released to a consumer and delivery acknowledgements. An EFB token or a signed-in person
may read. Only released revisions exist here: a draft or a revision in review answers 404 exactly
like one that does not exist."""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone
from urllib.parse import quote

from django.http import FileResponse, HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import ssi
from core.audit import Action, record
from core.auth import ApiTokenAuthentication, IsConsumerOrUser, token_of_kind
from core.models import ApiToken, Document, Revision
from core.resolve import classify_anchor, resolve_node
from library.views import AnyAccept

from .format import (
    FORMAT,
    day_param,
    document_object,
    iso_date,
    iso_timestamp,
    manifest_entry,
    manifest_for,
    node_object,
    nodes_for,
    releases_of,
    revision_object,
    short_revision,
)
from . import handoff
from .models import Allocation, Delivery, deliver
from .package import build_package, package_name

SPEC = "Shapes as in docs/shared-content-format.md (format udl-release/1). EFB token (Authorization: Bearer) or a signed-in session."
GUIDANCE = {
    "unchanged": "Annotation carries forward silently.",
    "changed": "Annotation carries forward and is flagged for the pilot to review.",
    "moved": "Annotation follows its node to the new topic location (number changes, ID does not).",
    "removed": "Annotation moves to an orphaned list showing the original text; pilot chooses keep as note or discard.",
    "not found": "This node is not in the earlier revision.",
}
ON = OpenApiParameter("on", OpenApiTypes.DATE, description="YYYY-MM-DD; today when left out")


class PublicView(APIView):
    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [IsConsumerOrUser]


def _released():
    return Revision.objects.filter(status=Revision.Status.RELEASED, effective_date__isnull=False).select_related("document")


def released_revision(pk: int, request=None, what: str = "open it") -> Revision:
    """A released revision. Given the request, a person not cleared for SSI is refused an SSI manual
    (core.ssi); pilot apps and the authoring tool, which use tokens, are not people."""
    rev = _released().filter(pk=pk).first()
    if rev is None:
        raise NotFound(f"Revision {pk} is not released or does not exist.")
    if request is not None:
        ssi.require_open(request, rev.document, rev, what)
    return rev


def released_document(doc_id: str) -> tuple[Document, list[Revision]]:
    doc = Document.objects.filter(doc_id=doc_id).first()
    releases = releases_of(doc) if doc else []
    if not releases:
        raise NotFound(f"{doc_id} has no released revision.")
    return doc, releases


def _required(params, name: str, example: str) -> str:
    value = (params.get(name) or "").strip()
    if not value:
        raise ValidationError({name: [f"Give {name}, for example ?{name}={example}."]})
    return value


def _number(params, name: str) -> int:
    value = (params.get(name) or "").strip()
    if not (value.isascii() and value.isdigit() and len(value) <= 9):
        raise ValidationError({name: [f"Give the revision number as a whole number, for example ?{name}=1."]})
    return int(value)


@extend_schema(tags=["public"])
class DocumentsView(PublicView):
    @extend_schema(
        summary="Documents, with the revision in force today and the scheduled ones",
        description=f"Every document that has a released revision. {SPEC}",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        today = timezone.localdate()
        docs = Document.objects.filter(revisions__status=Revision.Status.RELEASED, revisions__effective_date__isnull=False).distinct()
        out = []
        for doc in docs:
            releases = releases_of(doc)
            live = Document.in_force_from(releases)
            upcoming = sorted((r for r in releases if r.effective_date > today), key=lambda r: (r.effective_date, r.number))
            out.append({
                "docId": doc.doc_id,
                "title": doc.title,
                "docType": doc.doc_type,
                "applicability": doc.applicability,
                "contentFormat": doc.format,
                "download": doc.pilot_download,
                "inForce": short_revision(live) if live else None,
                "upcoming": [short_revision(r) for r in upcoming],
            })
        return Response(out)


@extend_schema(tags=["public"])
class InForceView(PublicView):
    @extend_schema(
        summary="The revision in force on a date",
        description=f"manifest.json's `revision` object plus `id`, for the released revision that applies on `on`. {SPEC}",
        parameters=[ON],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, doc_id: str):
        on = day_param(request.query_params)
        doc = Document.objects.filter(doc_id=doc_id).first()
        releases = releases_of(doc) if doc else []
        rev = Document.in_force_from(releases, on)
        if rev is None:
            raise NotFound(f"No released revision of {doc_id} is in force on {on}.")
        ssi.require_open(request, doc, rev, "look up the revision in force")
        return Response({"id": rev.pk, **revision_object(rev, Document.in_force_from(releases))})


@extend_schema(tags=["public"])
class ManifestView(PublicView):
    @extend_schema(
        summary="Every released revision of a document",
        description=f"The `document` object and `revisions`: manifest.json's `revision` object plus id, previousRevision, counts and links, oldest first. {SPEC}",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, doc_id: str):
        doc, releases = released_document(doc_id)
        ssi.require_open(request, doc, None, "read its manifest")
        live = Document.in_force_from(releases)
        return Response({
            "format": FORMAT,
            "document": document_object(doc),
            "revisions": [manifest_entry(rev, releases, live) for rev in releases],
        })


@extend_schema(tags=["public"])
class RevisionView(PublicView):
    @extend_schema(
        summary="manifest.json of one released revision",
        description=f"The manifest exactly as in the release package, without its `sha256` map (the package adds it). {SPEC}",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, pk: int):
        return Response(manifest_for(released_revision(pk, request, "read its manifest")))


@extend_schema(tags=["public"])
class TreeView(PublicView):
    @extend_schema(
        summary="nodes.json: the tree with permanent node ids",
        description=f"Chapters, sections and topics with nodeId, number, title, pdfPage, ssi and each topic's blocks. A PDF-only document has none (404). {SPEC}",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, pk: int):
        rev = released_revision(pk, request, "read its content")
        ssi.require_download(request, rev.document, rev, "download the whole manual as nodes.json")
        if rev.document.format != Document.Format.XML:
            raise NotFound(f"{rev.document.doc_id} {rev.display_label} is PDF only, so it has no node tree. Its manifest lists the PDF outline.")
        return Response(nodes_for(rev))


@extend_schema(tags=["public"])
class NodeView(PublicView):
    @extend_schema(
        summary="One node by permanent id",
        description=f"A chapter, section, topic, block or checklist item: kind, number, title, its topic, PDF page, and a block's content and text. {SPEC}",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, pk: int, node_id: str):
        rev = released_revision(pk, request, "read its content")
        found = resolve_node(rev, node_id)
        if found is None:
            raise NotFound(f"Node {node_id} is not in {rev.document.doc_id} {rev.display_label}.")
        return Response(node_object(found))


@extend_schema(tags=["public"])
class PackageView(PublicView):
    content_negotiation_class = AnyAccept  # a ZIP whatever the Accept header asks for; errors are JSON

    @extend_schema(
        summary="The release package (ZIP)",
        description=(
            "manifest.json, nodes.json, changes.json, content.xml and rendition.pdf of one released revision, "
            f"named {{docId}}_{{effectiveDate}}.package.zip. manifest.json carries the SHA-256 of every other file. {SPEC}"
        ),
        responses={(200, "application/zip"): OpenApiTypes.BINARY},
    )
    def get(self, request, pk: int):
        rev = released_revision(pk)
        ssi.require_download(request, rev.document, rev, "download its release package")
        data = build_package(rev)
        name = package_name(rev)
        record(Action.EXPORTED, actor=request.user, revision=rev, detail=name)
        response = HttpResponse(data, content_type="application/zip")
        response["Content-Disposition"] = content_disposition_header(True, name)
        return response


@extend_schema(tags=["public"])
class RenditionView(PublicView):
    content_negotiation_class = AnyAccept  # a PDF whatever the Accept header asks for; errors are JSON

    @extend_schema(
        summary="The PDF rendition of a released revision",
        description=f"The same file as rendition.pdf in the package; `pdfPage` in nodes.json is a 1-based page of it. 404 when the revision has no PDF. {SPEC}",
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    def get(self, request, pk: int):
        rev = released_revision(pk, request, "open the PDF")
        if not rev.pdf_file:
            raise NotFound(f"{rev.document.doc_id} {rev.display_label} has no PDF rendition.")
        try:
            pdf = rev.pdf_file.open("rb")
        except FileNotFoundError:
            raise NotFound(f"The PDF of {rev.document.doc_id} {rev.display_label} is missing on the server.") from None
        name = package_name(rev).replace(".package.zip", ".pdf")
        if rev.document.ssi and ssi.person(request):  # SSI: watermarked for the reader, and recorded
            with pdf:
                response = HttpResponse(ssi.serve_pdf(request, rev, pdf.read()), content_type="application/pdf")
            response["Content-Disposition"] = f'inline; filename="{name}"'
            response["Cache-Control"] = "no-store"
            return response
        return FileResponse(pdf, content_type="application/pdf", filename=name)


@extend_schema(tags=["public"])
class ClassifyView(PublicView):
    @extend_schema(
        summary="What to do with an annotation when a revision replaces another",
        description=f"`case` is unchanged, changed, moved, removed or not found, with the guidance sentence for the pilot app. {SPEC}",
        parameters=[
            OpenApiParameter("doc", OpenApiTypes.STR, required=True, description="Document id, e.g. FM-S100"),
            OpenApiParameter("from", OpenApiTypes.INT, required=True, description="The revision number the annotation was made on"),
            OpenApiParameter("to", OpenApiTypes.INT, required=True, description="The newer revision number"),
            OpenApiParameter("node", OpenApiTypes.STR, required=True, description="The annotated node id, e.g. fm100-p00260"),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        params = request.query_params
        doc_id = _required(params, "doc", "FM-S100")
        node_id = _required(params, "node", "fm100-p00260")
        older, newer = _number(params, "from"), _number(params, "to")
        if older >= newer:
            raise ValidationError({"to": ["to must be a later revision number than from."]})
        doc, releases = released_document(doc_id)
        ssi.require_open(request, doc, None, "classify an annotation")
        by_number = {rev.number: rev for rev in releases}
        missing = [n for n in (older, newer) if n not in by_number]
        if missing:
            raise NotFound(f"{doc_id} has no released revision {missing[0]}.")
        if doc.format != Document.Format.XML:
            raise NotFound(f"{doc_id} is a PDF-only document, so it has no node ids to classify.")
        case = classify_anchor(node_id, by_number[older], by_number[newer])
        return Response({"case": case, "guidance": GUIDANCE[case]})


_OFFSET_AS_SPACE = re.compile(r" (\d{2}:?\d{2})$")


def since_param(params, default: datetime) -> datetime:
    raw = (params.get("since") or "").strip()
    if not raw:
        return default
    raw = _OFFSET_AS_SPACE.sub(r"+\1", raw)  # a '+' left unencoded in a query string arrives as a space
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"since": ["Give an ISO 8601 timestamp, for example 2026-10-01T00:00:00Z."]}) from None
    return value if timezone.is_aware(value) else value.replace(tzinfo=dt_timezone.utc)  # no offset: UTC


# A publish is stamped before it is saved; an event shows only once this long has passed, so a poll
# made while it was being saved cannot hand out a `next` beyond it.
SETTLE = timedelta(seconds=5)


@extend_schema(tags=["public"])
class EventsView(PublicView):
    @extend_schema(
        summary="Publish events since a moment (the pilot app's alert)",
        description=(
            "Oldest first: `published` (in force at once) or `scheduled` (in force later) when a revision is published, "
            "and `in_force` when a scheduled revision's effective date arrives (local midnight). Derived from the released "
            "revisions, so ids are stable and re-reading a window is harmless. An event shows a few seconds after the moment "
            f"it records. Each event carries the document's `download`: `automatic` (fetch the package now) or `user` "
            f"(offer it to the pilot). Pass the returned `next` as `since` next time. {SPEC}"
        ),
        parameters=[OpenApiParameter("since", OpenApiTypes.DATETIME, description="ISO 8601; 30 days ago when left out")],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        now = timezone.now()
        since = since_param(request.query_params, now - timedelta(days=30))
        until = now - SETTLE
        found: list[tuple[datetime, dict]] = []
        for rev in _released().order_by("pk"):
            doc_id = rev.document.doc_id
            common = {
                "docId": doc_id,
                "revision": rev.number,
                "revisionId": rev.pk,  # what routes and POST /api/public/ack/ take
                "label": rev.display_label,
                "effectiveDate": iso_date(rev.effective_date),
                "manifest": f"/api/public/documents/{quote(doc_id)}/manifest/",
                "package": f"/api/public/revisions/{rev.pk}/package.zip",
                "download": rev.document.pilot_download,  # automatic: fetch it now; user: offer it to the pilot
            }
            # Scheduled: published (or loaded) before its effective date, so its day arrives later.
            scheduled = rev.published_at is None or rev.effective_date > timezone.localtime(rev.published_at).date()
            if rev.published_at and since < rev.published_at <= until:
                kind = "scheduled" if scheduled else "published"
                found.append((rev.published_at, {"id": f"{rev.pk}:{kind}", "at": iso_timestamp(rev.published_at), "type": kind, **common}))
            if scheduled:
                start = timezone.make_aware(datetime.combine(rev.effective_date, time.min))  # local midnight
                if since < start <= until:
                    found.append((start, {"id": f"{rev.pk}:in_force", "at": iso_timestamp(start), "type": "in_force", **common}))
        found.sort(key=lambda item: (item[0], item[1]["id"]))
        events = [event for _, event in found]
        return Response({"events": events, "next": events[-1]["at"] if events else iso_timestamp(max(since, until))})


@extend_schema(tags=["public"])
class ResolveView(PublicView):
    @extend_schema(
        summary="Resolve a deep link (document id + node id)",
        description=(
            "Finds the revision of `doc` in force on `on` and the node in it: the revision (id, number, label, state, "
            f"effectiveDate), the node as the node route gives it, and `url`, the United Document Library reader address. {SPEC}"
        ),
        parameters=[
            OpenApiParameter("doc", OpenApiTypes.STR, required=True, description="Document id, e.g. FM-S100"),
            OpenApiParameter("node", OpenApiTypes.STR, required=True, description="Permanent node id, e.g. fm100-p00673"),
            ON,
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        params = request.query_params
        doc_id = _required(params, "doc", "FM-S100")
        node_id = _required(params, "node", "fm100-p00673")
        on = day_param(params)
        doc = Document.objects.filter(doc_id=doc_id).first()
        releases = releases_of(doc) if doc else []
        rev = Document.in_force_from(releases, on)
        if rev is None:
            raise NotFound(f"No released revision of {doc_id} is in force on {on}.")
        ssi.require_open(request, doc, rev, "resolve a deep link")
        found = resolve_node(rev, node_id)
        if found is None:
            raise NotFound(f"Node {node_id} is not in {doc_id} {rev.display_label}. It may be new in a later revision or removed.")
        return Response({
            "revision": {
                "id": rev.pk,
                "number": rev.number,
                "label": rev.display_label,
                "state": rev.state_given(Document.in_force_from(releases)),
                "effectiveDate": iso_date(rev.effective_date),
            },
            "node": node_object(found),
            "url": f"/library/{quote(doc.doc_id)}/rev/{rev.pk}?node={quote(node_id)}",
        })


class AckSerializer(serializers.Serializer):
    revision = serializers.IntegerField(
        min_value=1,
        error_messages={
            # DRF formats these with str.format, so literal braces are doubled
            "required": 'Send {{"revision": <id>}}: the revision id from the documents list, the manifest or an event.',
            "invalid": "revision must be the revision's id, a whole number.",
        },
    )


@extend_schema(tags=["public"])
class AckView(PublicView):
    permission_classes = [token_of_kind(ApiToken.Kind.EFB)]  # the pilot app itself, never a person

    @extend_schema(
        summary="Acknowledge that the pilot app has a revision",
        description=(
            "Records the delivery, which then shows as Delivered on the Distribution page. Only a revision an administrator "
            "has released to this consumer can be acknowledged (404 otherwise). Safe to repeat: the first call answers 201, "
            "later calls 200 with the first delivery. EFB token only. See docs/shared-content-format.md."
        ),
        request=AckSerializer,
        responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        body = AckSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        rev = released_revision(body.validated_data["revision"])
        delivery, created = deliver(rev, request.user, actor=request.user)  # 404 unless released to this app
        return Response(
            {"revision": rev.pk, "deliveredAt": iso_timestamp(delivery.delivered_at)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )



@extend_schema(tags=["public"])
class PackagesView(PublicView):
    permission_classes = [token_of_kind(ApiToken.Kind.EFB)]  # the pilot app itself, never a person

    @extend_schema(
        summary="The packages released to this pilot app",
        description=(
            "`consumer` (this app's name) and `packages`: every released revision an administrator has released to it, "
            "by document and number, with `releasedAt`, `deliveredAt` (null until it is acknowledged or picked up), "
            "`package`, the route of its release package, and `download`: `automatic` (download it now) or `user` (list it; "
            "download when the pilot chooses). Only these can be acknowledged. EFB token only."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        consumer = request.user
        handoff.collected(consumer)  # reading with a key sent to Pilot EFB shows Pilot EFB has it
        got = {d.revision_id: d.delivered_at for d in Delivery.objects.filter(consumer=consumer)}
        allocations = (
            Allocation.objects.filter(consumer=consumer, revision__in=_released())
            .select_related("revision__document")
            .order_by("revision__document__doc_id", "revision__number")
        )
        packages = []
        for a in allocations:
            rev = a.revision
            delivered = got.get(rev.pk)
            packages.append({
                "revisionId": rev.pk,
                "docId": rev.document.doc_id,
                "title": rev.document.title,
                "revision": rev.number,
                "label": rev.display_label,
                "effectiveDate": iso_date(rev.effective_date),
                "releasedAt": iso_timestamp(a.released_at),
                "deliveredAt": iso_timestamp(delivered) if delivered else None,
                "package": f"/api/public/revisions/{rev.pk}/package.zip",
                "download": rev.document.pilot_download,
            })
        return Response({"consumer": consumer.name, "packages": packages})


@extend_schema(tags=["public"])
class HandoffView(APIView):
    """The key an administrator sent to the Pilot EFB paired with this server (release/handoff.py)."""

    authentication_classes = []  # that app has no key yet: the pairing secret is its credential
    permission_classes = []

    @extend_schema(
        summary="Collect the key sent to Pilot EFB",
        description=(
            "For the Pilot EFB paired with this server. Send the pairing secret both servers were started with "
            "(UDL_EFB_HANDOFF_SECRET) as `X-Handoff-Secret`. 200 with `key`, `consumer`, `fingerprint`, `sentAt` and "
            "`sentBy` while a key waits, 204 when none does. The key keeps waiting until the app reads "
            "GET /api/public/packages/ with it, so a lost answer can be asked for again. 404 when this server is not "
            "paired; 403 for a wrong secret."
        ),
        request=None,
        responses={200: OpenApiTypes.OBJECT, 204: None},
    )
    def post(self, request):
        if not handoff.available():
            raise NotFound()  # not paired: as if there were no such address
        if not handoff.secret_matches(request.headers.get("X-Handoff-Secret", "")):
            raise PermissionDenied("The pairing secret does not match the one this server was started with.")
        waiting = handoff.waiting()
        consumer = waiting and ApiToken.objects.filter(pk=waiting["consumer"], kind=ApiToken.Kind.EFB, is_active=True).first()
        if not consumer:
            return Response(status=status.HTTP_204_NO_CONTENT)
        response = Response({
            "key": waiting["key"],
            "consumer": consumer.name,
            "fingerprint": handoff.fingerprint(consumer.token_hash),
            "sentAt": iso_timestamp(waiting["at"]),
            "sentBy": waiting["by"],
        })
        response["Cache-Control"] = "no-store"  # a key is kept by no cache
        return response
