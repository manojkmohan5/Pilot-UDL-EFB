"""WS2 API: what people read and keep tidy. Reading is open to every signed-in user; the two
Organize endpoints go through core.permissions and core.audit. Nothing here changes a
revision's status."""
import re
from datetime import date
from pathlib import Path

from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.negotiation import BaseContentNegotiation
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit, permissions, ssi
from core.compliance import applies_to_block, applies_to_node, applies_to_topic, merged
from core.fltpub import COMPLIANCE_TAG_RE, DATE_RE, ID_RE, TEXT_KINDS, norm
from core.models import REVIEW_CYCLES, Block, Document, Node, Revision, User
from core.resolve import resolve_node
from core.serializers import DocumentSerializer, RevisionSerializer
from core.tree import build_tree

SNIPPET_LENGTH = 240
SEARCH_LIMIT_DEFAULT = 50
SEARCH_LIMIT_MAX = 200
SEARCH_QUERY_MAX = 200
DETAIL_FIELDS = ("tags", "review_cycle", "next_review", "owner_contact", "ssi", "pilot_download")
MAX_TAGS = 20
MAX_TAG_LENGTH = 60


def _node_brief(node: Node | None) -> dict | None:
    return {"node_id": node.node_id, "number": node.number, "title": node.title} if node else None


def _private(response, sensitive: bool):
    """SSI content is never kept by a browser or proxy cache."""
    if sensitive:
        response["Cache-Control"] = "no-store"
    return response


class RevisionTreeView(APIView):
    """The chapter > section > topic tree of one revision, with the PDF page of every node.
    A PDF-only revision has no tree: `chapters` is empty and `outline` carries its bookmarks."""

    @extend_schema(
        summary="The contents of a revision",
        responses={200: OpenApiTypes.OBJECT},
        description=(
            "Returns `revision` (as in `/api/revisions/{id}/`), `document` (`doc_id`, `title`, `format`) and "
            "`chapters`: `[{node_id, number, title, pdf_page, sections: [{..., topics: [{..., ssi, blocks}]}]}]`. "
            "For a PDF-only revision `chapters` is `[]` and `outline` is `[{title, page}]`."
        ),
    )
    def get(self, request, pk: int):
        revision = get_object_or_404(
            Revision.objects.select_related("document", "author", "approved_by", "published_by"), pk=pk
        )
        document = revision.document
        ssi.require_open(request, document, revision, "open the manual")
        data = {
            "revision": RevisionSerializer(revision).data,
            "document": {"doc_id": document.doc_id, "title": document.title, "format": document.format},
            "chapters": build_tree(revision),
        }
        if document.format == Document.Format.PDF:
            data["outline"] = revision.outline
        return _private(Response(data), document.ssi)


class TopicView(APIView):
    """One topic to read (GET), and its SSI marking while the revision is a draft (PATCH)."""

    def initial(self, request, *args, **kwargs):
        """The SSI check runs before the write's transaction, so a refusal's audit row is kept."""
        super().initial(request, *args, **kwargs)
        if request.method == "PATCH":
            revision = get_object_or_404(Revision.objects.select_related("document"), pk=kwargs["pk"])
            ssi.require_open(request, revision.document, revision, f"change topic {kwargs['node_id']}")

    @extend_schema(
        summary="One topic to read",
        responses={200: OpenApiTypes.OBJECT},
        description=(
            "`node_id` may be any id in the revision. A topic returns itself; a block or checklist item returns "
            "the topic that holds it with `focus` set to that id; a chapter or section returns its first topic. "
            "Returns `topic`, `chapter`, `section`, `prev`, `next`, `focus` and `blocks` "
            "(`block_id`, `kind`, `position`, `text`, `content`, `compliance`). Every `xref` segment carries `resolved` "
            "(`node_id`, `number`, `title`, `kind`), or null when its target is not in this revision. `topic.compliance` "
            "is every compliance tag that applies to the whole topic (written on it, its section or its chapter); a "
            "block's `compliance` is the tags written on that block."
        ),
    )
    def get(self, request, pk: int, node_id: str):
        revision = get_object_or_404(Revision.objects.select_related("document"), pk=pk)
        ssi.require_open(request, revision.document, revision, f"open topic {node_id}")
        found = resolve_node(revision, node_id)
        if found is None or found.topic is None:
            raise NotFound(f"{node_id} is not in this revision. Check the id, or open another revision of the document.")
        topic = found.topic
        if topic.ssi:  # a topic marked SSI in a manual that is not
            ssi.require_open(request, revision.document, revision, f"open topic {node_id}", topic=True)
        section = topic.parent
        topics = Node.objects.filter(revision=revision, kind=Node.Kind.TOPIC)
        blocks = list(topic.blocks.order_by("position"))

        targets = {
            segment["xref"]
            for block in blocks if block.kind in TEXT_KINDS
            for segment in block.content.get("segments", []) if "xref" in segment
        }
        resolved = {}
        for target in targets:
            hit = resolve_node(revision, target)
            resolved[target] = hit and {"node_id": hit.node_id, "number": hit.number, "title": hit.title, "kind": hit.kind}

        def content_of(block: Block) -> dict:
            if block.kind not in TEXT_KINDS:
                return block.content
            segments = [
                {**segment, "resolved": resolved[segment["xref"]]} if "xref" in segment else segment
                for segment in block.content.get("segments", [])
            ]
            return {**block.content, "segments": segments}

        return Response({
            "topic": {
                **_node_brief(topic), "ssi": topic.ssi, "pdf_page": topic.pdf_page,
                "compliance": merged(section.parent.compliance, section.compliance, topic.compliance),
            },
            "chapter": _node_brief(section.parent),
            "section": _node_brief(section),
            "prev": _node_brief(topics.filter(position__lt=topic.position).order_by("-position").first()),
            "next": _node_brief(topics.filter(position__gt=topic.position).order_by("position").first()),
            "focus": found.node_id if found.block is not None else None,
            "blocks": [
                {
                    "block_id": b.block_id, "kind": b.kind, "position": b.position, "text": b.text,
                    "content": content_of(b), "compliance": b.compliance,
                }
                for b in blocks
            ],
        })

    @extend_schema(
        summary="Mark or unmark a topic as SSI",
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT},
        description=(
            "Body `{\"ssi\": true|false}`. Drafts only, by the document's owner contact or an administrator. "
            "Returns `{changed, topic, content_version}`; a change bumps the revision's `content_version` and is audited."
        ),
    )
    @transaction.atomic  # the revision row stays locked: a submit for review cannot slip in between check and write
    def patch(self, request, pk: int, node_id: str):
        revision = get_object_or_404(Revision.objects.select_for_update(of=("self",)).select_related("document"), pk=pk)
        permissions.require(permissions.can_edit_topics(request.user, revision))
        topic = Node.objects.filter(revision=revision, node_id=node_id, kind=Node.Kind.TOPIC).first()
        if topic is None:
            raise NotFound(f"{node_id} is not a topic in this revision.")
        marking = request.data.get("ssi") if isinstance(request.data, dict) else None
        if not isinstance(marking, bool):
            raise ValidationError({"ssi": ["Send true to mark the topic as SSI, or false to remove the marking."]})
        changed = topic.ssi != marking
        if changed:
            ssi.require_cleared(request.user, "change a topic's SSI marking")
            with transaction.atomic():
                topic.ssi = marking
                topic.save(update_fields=["ssi"])
                Revision.objects.filter(pk=revision.pk).update(content_version=F("content_version") + 1)
                revision.refresh_from_db(fields=["content_version"])
                audit.record(
                    audit.Action.TOPIC_UPDATED, actor=request.user, revision=revision, node_id=node_id,
                    detail=f"{node_id}: {'Marked SSI' if marking else 'SSI marking removed'}",
                )
        return Response({
            "changed": changed,
            "topic": {**_node_brief(topic), "ssi": topic.ssi, "pdf_page": topic.pdf_page},
            "content_version": revision.content_version,
        })


class AnyAccept(BaseContentNegotiation):
    """A file download answers with the file whatever the Accept header asks for; an error is JSON."""

    def select_parser(self, request, parsers):
        return parsers[0]

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


def _open(field, missing: str):
    try:
        return field.open("rb")
    except FileNotFoundError:
        raise NotFound(missing) from None


class RevisionPdfView(APIView):
    """The PDF of a revision, shown in the browser. Add `#page=212` to open a page."""

    content_negotiation_class = AnyAccept

    @extend_schema(
        summary="The PDF of a revision",
        description="Shown in the browser (`inline`); add `#page=N` to the address to open a page. 404 when there is no PDF.",
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    def get(self, request, pk: int):
        revision = get_object_or_404(Revision.objects.select_related("document"), pk=pk)
        ssi.require_open(request, revision.document, revision, "open the PDF")
        if not revision.pdf_file:
            raise NotFound("This revision has no PDF.")
        name = Path(revision.pdf_file.name).name
        handle = _open(revision.pdf_file, "The PDF of this revision is missing from storage. Ask an administrator to restore it.")
        if revision.document.ssi and ssi.person(request):  # SSI: watermarked for the reader, and recorded
            with handle:
                data = ssi.serve_pdf(request, revision, handle.read())
            response = HttpResponse(data, content_type="application/pdf")
            response["Content-Disposition"] = f'inline; filename="{name}"'
            return _private(response, True)
        return FileResponse(handle, content_type="application/pdf", filename=name)


class RevisionXmlView(APIView):
    """The XML source of a revision, as a download named after the stored file."""

    content_negotiation_class = AnyAccept

    @extend_schema(
        summary="The XML source of a revision",
        description="A download named after the stored file. 404 for a PDF-only document.",
        responses={(200, "application/xml"): OpenApiTypes.BINARY},
    )
    def get(self, request, pk: int):
        revision = get_object_or_404(Revision.objects.select_related("document"), pk=pk)
        ssi.require_download(request, revision.document, revision, "download the XML")
        if not revision.xml_file:
            raise NotFound("This revision has no XML source. It is a PDF-only document.")
        name = Path(revision.xml_file.name).name
        handle = _open(revision.xml_file, "The XML of this revision is missing from storage. Ask an administrator to restore it.")
        return FileResponse(handle, content_type="application/xml", as_attachment=True, filename=name)


def _locate(text: str, query: str) -> int:
    """Where the search matched: the query's words as one phrase, else the first of them, always as
    whole words ("ice" is not found inside "service"). Search syntax is ignored: quotes, a word
    after a minus (left out of the search) and OR."""
    words = [w for w in re.findall(r"(?<![-\w])\w[\w'-]*", query) if w.lower() != "or"]
    for needle in ([" ".join(words)] if len(words) > 1 else []) + words:
        found = re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", text, re.IGNORECASE)
        if found:
            return found.start()
    return 0


def snippet(text: str, query: str, length: int = SNIPPET_LENGTH) -> str:
    """About `length` characters of `text` around the query, cut at word boundaries. The text is
    returned exactly as written: nothing is reworded, and nothing is added to mark the cuts."""
    if len(text) <= length:
        return text
    at = _locate(text, query)
    start = max(0, min(at - length // 3, len(text) - length))
    end = start + length
    if start > 0:
        space = text.find(" ", start)
        start = space + 1 if 0 <= space < at else start
    if end < len(text):
        space = text.rfind(" ", start, end)
        end = space if space > at else end
    return text[start:end]


class SearchView(APIView):
    """Exact-text search over node ids, topic titles and block text."""

    @extend_schema(
        summary="Search node ids, topic titles and text",
        parameters=[
            OpenApiParameter("q", str, description="2 to 200 characters. A node id finds that node. May be left out when `compliance` is given."),
            OpenApiParameter("compliance", str, description="A compliance tag: only content it applies to. Without `q`, lists that content in document order."),
            OpenApiParameter("doc", str, description="Limit to one document, by doc_id."),
            OpenApiParameter("scope", str, enum=["in_force", "all"], description="Default `in_force`: only the revision in force today of each document."),
            OpenApiParameter("limit", int, description=f"Default {SEARCH_LIMIT_DEFAULT}, at most {SEARCH_LIMIT_MAX}."),
        ],
        responses={200: OpenApiTypes.OBJECT},
        description=(
            "Returns `{q, scope, compliance, total, results}`. Each result has `revision` (`id`, `doc_id`, `label`, `state`, "
            "`state_label`), `node_id`, `kind`, `number`, `title`, `snippet`, `pdf_page` and `match` "
            "(`id`, `title` or `text`). Snippets are the source text word for word."
        ),
    )
    def get(self, request):
        q = norm(request.query_params.get("q"))
        tag = norm(request.query_params.get("compliance")) or None
        if tag and not COMPLIANCE_TAG_RE.match(tag):
            raise ValidationError({"compliance": ["Choose a compliance tag from the list: letters, digits, \".\", \"-\", \"_\" and \":\"."]})
        if len(q) < 2 and not (tag and not q):  # a tag alone lists everything it applies to
            raise ValidationError({"q": [
                "Enter at least 2 characters in q to search, or choose a compliance tag." if not tag
                else f"Enter at least 2 characters in q, or leave q empty to list everything tagged {tag}."
            ]})
        if len(q) > SEARCH_QUERY_MAX:
            raise ValidationError({"q": [f"Search for at most {SEARCH_QUERY_MAX} characters in q."]})
        scope = request.query_params.get("scope") or "in_force"
        if scope not in ("in_force", "all"):
            raise ValidationError({"scope": ["Use scope=in_force or scope=all."]})
        try:
            limit = int(request.query_params.get("limit") or SEARCH_LIMIT_DEFAULT)
        except ValueError:
            raise ValidationError({"limit": [f"Use a whole number from 1 to {SEARCH_LIMIT_MAX} for limit."]})
        limit = max(1, min(limit, SEARCH_LIMIT_MAX))

        documents = Document.objects.prefetch_related("revisions")
        if not request.user.ssi_cleared:  # an SSI manual's text is not shown to people not cleared for it
            documents = documents.exclude(ssi=True)
        if doc_id := request.query_params.get("doc"):
            documents = documents.filter(doc_id=doc_id)
        in_scope: dict[int, dict] = {}
        for document in documents:
            revisions = list(document.revisions.all())
            live = Document.in_force_from(revisions)
            for revision in ([live] if live else []) if scope == "in_force" else revisions:
                state = revision.state_given(live)
                in_scope[revision.pk] = {
                    "id": revision.pk, "doc_id": document.doc_id, "label": revision.display_label,
                    "state": state, "state_label": Revision.STATE_LABELS[state],
                }

        def result(revision_id, node_id, kind, number, title, pdf_page, match, text=""):
            return {
                "revision": in_scope[revision_id], "node_id": node_id, "kind": kind, "number": number,
                "title": title, "snippet": snippet(text, q) if text else "", "pdf_page": pdf_page, "match": match,
            }

        results: list[dict] = []
        if q:
            titles = Node.objects.filter(revision__in=in_scope, kind=Node.Kind.TOPIC, title__icontains=q)
            blocks = Block.objects.filter(revision__in=in_scope, search=SearchQuery(q, search_type="websearch", config="simple"))
        else:  # a compliance tag alone: every block it applies to
            titles = Node.objects.none()
            blocks = Block.objects.filter(revision__in=in_scope)
        if tag:
            titles, blocks = titles.filter(applies_to_topic(tag)), blocks.filter(applies_to_block(tag))
        if not request.user.ssi_cleared:  # topics marked SSI in other manuals too
            titles, blocks = titles.exclude(ssi=True), blocks.exclude(topic__ssi=True)
        if ID_RE.match(q):
            for revision in Revision.objects.filter(pk__in=in_scope).order_by("document__doc_id", "-number"):
                if len(results) >= limit:
                    break
                found = resolve_node(revision, q)
                if found is not None and found.topic is not None and found.topic.ssi and not request.user.ssi_cleared:
                    found = None  # a topic marked SSI is not shown to people not cleared for it
                if found is not None and tag and not _tag_applies(found, tag):
                    found = None
                if found is not None:
                    text = found.block.text if found.block is not None else ""
                    results.append(result(revision.pk, q, found.kind, found.number, found.title, found.pdf_page, "id", text))
            titles, blocks = titles.exclude(node_id=q), blocks.exclude(block_id=q)
        total = len(results) + titles.count() + blocks.count()

        for node in titles.order_by("revision__document__doc_id", "-revision__number", "position")[: max(0, limit - len(results))]:
            results.append(result(node.revision_id, node.node_id, node.kind, node.number, node.title, node.pdf_page, "title"))
        if len(results) < limit:
            if q:
                ordered = blocks.annotate(rank=SearchRank(F("search"), SearchQuery(q, search_type="websearch", config="simple")))
                ordered = ordered.order_by("-rank", "revision_id", "topic__position", "position")
            else:  # everything a tag applies to, in document order
                ordered = blocks.order_by("revision__document__doc_id", "-revision__number", "topic__position", "position")
            for block in ordered.select_related("topic").defer("search", "content")[: limit - len(results)]:
                topic = block.topic
                results.append(result(block.revision_id, block.block_id, block.kind, topic.number, topic.title, topic.pdf_page, "text", block.text))
        return Response({"q": q, "scope": scope, "compliance": tag, "total": total, "results": results})


def _tag_applies(found, tag: str) -> bool:
    """Whether a compliance tag applies to a node, block or checklist item found by its id."""
    if found.block is not None:
        return Block.objects.filter(pk=found.block.pk).filter(applies_to_block(tag)).exists()
    node = found.node
    if node.kind == Node.Kind.TOPIC:
        return Node.objects.filter(pk=node.pk).filter(applies_to_topic(tag)).exists()
    return Node.objects.filter(pk=node.pk).filter(applies_to_node(tag)).exists()


def _clean_tags(value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(tag, str) for tag in value):
        raise ValidationError({"tags": ["Send tags as a list of text values."]})
    tags: list[str] = []
    seen: set[str] = set()
    for raw in value:
        tag = norm(raw)
        if not 1 <= len(tag) <= MAX_TAG_LENGTH:
            raise ValidationError({"tags": [f"Each tag needs 1 to {MAX_TAG_LENGTH} characters. Shorten or remove \"{tag[:30]}\"."]})
        if tag.lower() in seen:
            continue
        seen.add(tag.lower())
        tags.append(tag)
        if len(tags) > MAX_TAGS:  # stop at once: a huge list must not cost a long request
            raise ValidationError({"tags": [f"A document can have at most {MAX_TAGS} tags. Remove some and save again."]})
    return tags


class DocumentDetailsView(APIView):
    """The library-side details of a document: tags, review cycle, next review, owner contact, SSI and
    how pilot apps download it (the publish priority)."""

    @extend_schema(
        summary="Change a document's details",
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT},
        description=(
            "Send any of `tags` (list), `review_cycle` (one of the review cycles, or empty), `next_review` "
            "(`YYYY-MM-DD` or null), `owner_contact` (user id or null), `ssi` (bool), `pilot_download` (`automatic`: "
            "pilot apps download each new revision as soon as it is released to them; `user`: the pilot chooses when). "
            "Only the document's owner contact or an administrator; `pilot_download` administrators only. Returns "
            "`{changed, changes, document}`; `changes` is the list written to the audit trail."
        ),
    )
    @transaction.atomic  # the document row stays locked until the change list is saved and audited
    def patch(self, request, doc_id: str):
        document = get_object_or_404(
            Document.objects.select_for_update(of=("self",)).select_related("owner_contact"), doc_id=doc_id
        )
        permissions.require(permissions.can_edit_details(request.user, document))
        data = request.data if isinstance(request.data, dict) else {}
        if "ssi" in data and data["ssi"] != document.ssi:  # unmarking would open the manual to everyone
            ssi.require_cleared(request.user, "change a manual's SSI marking")
        if "pilot_download" in data and data["pilot_download"] != document.pilot_download:  # the publish priority
            permissions.require(permissions.can_set_pilot_download(request.user))
        unknown = sorted(set(data) - set(DETAIL_FIELDS))
        if unknown:
            raise ValidationError({unknown[0]: [f"{unknown[0]} is not a detail that can be changed. Send any of {', '.join(DETAIL_FIELDS)}."]})
        changes: list[str] = []

        if "review_cycle" in data:
            cycle = data["review_cycle"] or ""
            if cycle not in ("", *REVIEW_CYCLES):
                raise ValidationError({"review_cycle": [f"Choose one of: {', '.join(REVIEW_CYCLES)}. Leave review_cycle empty to clear it."]})
            if cycle != document.review_cycle:
                changes.append(f"Review cycle: {document.review_cycle or 'not set'} → {cycle or 'not set'}")
                document.review_cycle = cycle
        if "next_review" in data:
            try:
                value = data["next_review"]
                if value and not (isinstance(value, str) and DATE_RE.match(value)):
                    raise ValueError(value)
                next_review = date.fromisoformat(value) if value else None
            except (TypeError, ValueError):
                raise ValidationError({"next_review": ["Use a date as YYYY-MM-DD for next_review, or null to clear it."]})
            if next_review != document.next_review:
                changes.append(f"Next review: {document.next_review or 'not set'} → {next_review or 'not set'}")
                document.next_review = next_review
        if "owner_contact" in data:
            contact = None
            value = data["owner_contact"]
            if value is not None:
                # bool is an int in Python: true must not read as user 1
                is_id = isinstance(value, int) and not isinstance(value, bool)
                contact = User.objects.filter(pk=value, is_active=True).first() if is_id else None
                if contact is None:
                    raise ValidationError({"owner_contact": ["Choose an active user for owner_contact, or null to clear it."]})
            if (contact and contact.pk) != document.owner_contact_id:
                before = document.owner_contact.display_name if document.owner_contact else "not set"
                changes.append(f"Owner contact: {before} → {contact.display_name if contact else 'not set'}")
                document.owner_contact = contact
        if "ssi" in data:
            if not isinstance(data["ssi"], bool):
                raise ValidationError({"ssi": ["Send true or false for ssi."]})
            if data["ssi"] != document.ssi:
                changes.append("Marked SSI" if data["ssi"] else "SSI marking removed")
                document.ssi = data["ssi"]
        if "pilot_download" in data:
            value = data["pilot_download"]
            if not isinstance(value, str) or value not in Document.PilotDownload.values:
                raise ValidationError({"pilot_download": ["Choose automatic or user for pilot_download."]})
            if value != document.pilot_download:
                before = Document.PilotDownload(document.pilot_download).label
                changes.append(f"Pilot app download: {before} → {Document.PilotDownload(value).label}")
                document.pilot_download = value
        if "tags" in data:
            tags = _clean_tags(data["tags"])
            if tags != list(document.tags):
                added = [tag for tag in tags if tag not in document.tags]
                removed = [tag for tag in document.tags if tag not in tags]
                if added:
                    changes.append(f"Tags added: {', '.join(added)}")
                if removed:
                    changes.append(f"Tags removed: {', '.join(removed)}")
                document.tags = tags

        if changes:
            with transaction.atomic():
                document.save(update_fields=["review_cycle", "next_review", "owner_contact", "ssi", "pilot_download", "tags"])
                audit.record(audit.Action.DETAILS_UPDATED, actor=request.user, document=document, detail="; ".join(changes))
        fresh = Document.objects.select_related("owner_contact").prefetch_related("revisions__author", "revisions__approved_by", "revisions__published_by").get(pk=document.pk)
        return Response({"changed": bool(changes), "changes": changes, "document": DocumentSerializer(fresh).data})
