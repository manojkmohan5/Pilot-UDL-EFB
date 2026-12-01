import re
from datetime import date

from django.db.models import Prefetch
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.gzip import gzip_page
from rest_framework.decorators import api_view, authentication_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from rest_framework.response import Response

from documents import access, pdf_rendition, revision_diff, revision_status, search
from documents.api_errors import (
    AUTHENTICATION_REQUIRED,
    DOCUMENT_NOT_FOUND,
    INVALID_REQUEST,
    NO_CURRENT_REVISION,
    NO_PREVIOUS_REVISION,
    PDF_NOT_AVAILABLE,
    NODE_NOT_A_TOPIC,
    NODE_NOT_FOUND,
    REVISION_NOT_FOUND,
    UNSUPPORTED_NODE_TYPE,
    ApiError,
    error_body,
)
from documents.ingestion import DocumentTreeIntegrityError, validate_version_tree
from documents.models import ContentAnchor, Document, DocumentNode, DocumentVersion
from documents.permissions import AUTHENTICATION

READ_METHODS = ["GET", "HEAD"]
_REVISION_PATTERN = re.compile(r"0|[1-9][0-9]*")
_MAX_REVISION_DIGITS = 10
_NODE_NOT_FOUND_MESSAGE = (
    "The node ID does not exist in the selected document revision."
)


@api_view(READ_METHODS)
def health(request):
    return Response({"status": "ok"})


def _require_well_formed(identifier: str, label: str) -> None:
    if "\x00" in identifier:
        raise ApiError(400, INVALID_REQUEST, f"The {label} is malformed.")


def _get_version(doc_id: str, revision: str) -> DocumentVersion:
    """Return the requested version or raise the matching contract error.

    Malformed identifiers are rejected before any query. A well-formed
    revision too long to be stored is simply a revision that does not exist.
    """
    _require_well_formed(doc_id, "document ID")
    if _REVISION_PATTERN.fullmatch(revision) is None:
        raise ApiError(
            400,
            INVALID_REQUEST,
            "The revision must be a whole number.",
        )

    if len(revision) <= _MAX_REVISION_DIGITS:
        version = (
            DocumentVersion.objects.select_related("document")
            .filter(document_id=doc_id, revision=int(revision))
            .first()
        )
        if version is not None:
            return version

    if not Document.objects.filter(pk=doc_id).exists():
        raise ApiError(404, DOCUMENT_NOT_FOUND, "The document does not exist.")
    raise ApiError(
        404,
        REVISION_NOT_FOUND,
        "The revision is not available for this document.",
    )


def _document_not_found() -> ApiError:
    return ApiError(404, DOCUMENT_NOT_FOUND, "The document does not exist.")


def _revision_not_found() -> ApiError:
    return ApiError(
        404,
        REVISION_NOT_FOUND,
        "The revision is not available for this document.",
    )


def _check_document(reader: access.Reader, doc_id: str) -> None:
    """Refuse a document the reader may not open at all, as if it did not exist."""
    _require_well_formed(doc_id, "document ID")
    if not access.can_read_document_id(reader, doc_id):
        raise _document_not_found()


def _get_readable_version(request, doc_id: str, revision: str) -> DocumentVersion:
    """The requested revision, if the caller may open it (see documents/access.py)."""
    reader = access.reader_for(request)
    _check_document(reader, doc_id)
    version = _get_version(doc_id, revision)
    if not access.can_read_version(reader, version):
        raise _revision_not_found()
    return version


def _get_readable_current_version(request, doc_id: str) -> DocumentVersion:
    reader = access.reader_for(request)
    _check_document(reader, doc_id)
    version = _get_current_version(doc_id)
    if not access.can_read_version(reader, version):
        raise _document_not_found()
    return version


def _get_readable_version_on(request, doc_id: str, on: str) -> DocumentVersion:
    """The revision in force on a date (YYYY-MM-DD), as Team A's deep links name it.

    Same rule as today's current revision, applied to ``on``. Access is then
    checked as for any revision: a pilot asking for a date whose revision is
    superseded gets "not found", like asking for that revision by number.
    """
    try:
        day = date.fromisoformat(on)
    except ValueError as error:
        raise ApiError(400, INVALID_REQUEST, "The on date must be YYYY-MM-DD.") from error
    reader = access.reader_for(request)
    _check_document(reader, doc_id)
    versions = list(
        DocumentVersion.objects.select_related("document").filter(document_id=doc_id)
    )
    version = revision_status.current_revision(versions, day)
    if version is None:
        raise ApiError(
            404,
            NO_CURRENT_REVISION,
            f"No released revision of {doc_id} is in force on {day.isoformat()}.",
        )
    if not access.can_read_version(reader, version):
        raise _revision_not_found()
    return version


def _get_current_version(doc_id: str) -> DocumentVersion:
    """Return the document's current revision, as the library reports it."""
    _require_well_formed(doc_id, "document ID")
    versions = list(
        DocumentVersion.objects.filter(document_id=doc_id).only(
            "document_id",
            "revision",
            "effective_date",
        )
    )
    current = revision_status.current_revision(
        versions,
        revision_status.current_date(),
    )
    if current is not None:
        return current

    if not versions and not Document.objects.filter(pk=doc_id).exists():
        raise ApiError(404, DOCUMENT_NOT_FOUND, "The document does not exist.")
    raise ApiError(
        404,
        NO_CURRENT_REVISION,
        "The document has no current revision.",
    )


# The XML <meta> order (documents/xml_metadata.py). PostgreSQL's jsonb does not
# keep key order, so metadata is served in this order on every database.
_METADATA_ORDER = (
    "docId",
    "title",
    "docType",
    "applicability",
    "revision",
    "revisionDate",
    "effectiveDate",
    "owner",
    "changeSummary",
    "classification",
)


def _metadata(version: DocumentVersion) -> dict:
    metadata = version.metadata if isinstance(version.metadata, dict) else {}
    ordered = {key: metadata[key] for key in _METADATA_ORDER if key in metadata}
    ordered.update((key, value) for key, value in metadata.items() if key not in ordered)
    return ordered


def _document_identity(document: Document) -> dict[str, str]:
    return {
        "id": document.id,
        "namespace": document.namespace,
        "docType": document.doc_type,
    }


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def document_library(request):
    reader = access.reader_for(request)
    # Document ID order is only a stable placeholder: the source/manifest order
    # the contract asks for is not stored anywhere yet. The IDs are sorted here
    # by code point, because a database orders text by its own collation and
    # SQLite and PostgreSQL would disagree on IDs such as "FM-S100" and "FMA".
    documents = sorted(
        Document.objects.prefetch_related(
            Prefetch(
                "versions",
                queryset=DocumentVersion.objects.order_by("revision"),
            )
        ),
        key=lambda document: document.id,
    )
    today = revision_status.current_date()
    summaries = []
    for document in documents:
        all_versions = list(document.versions.all())
        statuses = revision_status.derive_statuses(all_versions, today)
        versions = access.visible_versions(reader, all_versions, today)
        # A document with no revisions yet is listed only to full-access readers.
        if not versions and (all_versions or not reader.full_access):
            continue
        summaries.append(
            {
                **_document_identity(document),
                "availableRevisions": [
                    {
                        "revision": version.revision,
                        "revisionDate": version.revision_date.isoformat(),
                        "effectiveDate": version.effective_date.isoformat(),
                        "status": statuses[version.revision],
                        "metadata": _metadata(version),
                    }
                    for version in versions
                ],
            }
        )
    return Response({"documents": summaries})


def _ssi_topics(version: DocumentVersion) -> set[str]:
    """Topic IDs the admin portal marked SSI (stored on install; spec 5.2)."""
    metadata = version.metadata if isinstance(version.metadata, dict) else {}
    udl = metadata.get("udl")
    topics = udl.get("ssiTopics") if isinstance(udl, dict) else None
    return {topic for topic in topics if isinstance(topic, str)} if isinstance(topics, list) else set()


def _navigation_payload(version: DocumentVersion) -> dict:
    validate_version_tree(version)

    rows = version.nodes.order_by("position").values(
        "id",
        "node_id",
        "node_type",
        "number",
        "title",
        "parent_id",
    )
    chapters: list[dict] = []
    children_by_pk: dict[int, list[dict]] = {}
    ssi = _ssi_topics(version)
    try:
        for row in rows:
            item = {
                "id": row["node_id"],
                "number": row["number"],
                "title": row["title"],
            }
            if row["node_type"] == DocumentNode.NodeType.CHAPTER:
                item["sections"] = children_by_pk[row["id"]] = []
                chapters.append(item)
                continue
            if row["node_type"] == DocumentNode.NodeType.SECTION:
                item["topics"] = children_by_pk[row["id"]] = []
            elif row["node_id"] in ssi:
                item["ssi"] = True
            children_by_pk[row["parent_id"]].append(item)
    except KeyError as error:
        raise DocumentTreeIntegrityError(
            f"Version {version.pk} changed while its navigation was loading."
        ) from error

    return {
        "document": _document_identity(version.document),
        "version": {
            "revision": version.revision,
            "metadata": _metadata(version),
        },
        "chapters": chapters,
    }


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def navigation(request, doc_id: str, revision: str):
    return Response(_navigation_payload(_get_readable_version(request, doc_id, revision)))


def _topic_parents(
    topic: DocumentNode,
    version: DocumentVersion,
) -> tuple[DocumentNode, DocumentNode]:
    """Return the topic's section and chapter, checking only its own chain."""
    section = topic.parent
    chapter = section.parent if section is not None else None
    if (
        section is None
        or section.node_type != DocumentNode.NodeType.SECTION
        or section.version_id != version.pk
        or chapter is None
        or chapter.node_type != DocumentNode.NodeType.CHAPTER
        or chapter.version_id != version.pk
        or chapter.parent_id is not None
    ):
        raise DocumentTreeIntegrityError(
            f"Topic node {topic.pk} has an invalid parent chain "
            f"in version {version.pk}."
        )
    return section, chapter


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def topic_content(request, doc_id: str, revision: str, topic_id: str):
    _require_well_formed(topic_id, "node ID")
    version = _get_readable_version(request, doc_id, revision)
    node = (
        DocumentNode.objects.select_related("parent__parent")
        .filter(version=version, node_id=topic_id)
        .first()
    )
    if node is None:
        raise ApiError(404, NODE_NOT_FOUND, _NODE_NOT_FOUND_MESSAGE)
    if node.node_type != DocumentNode.NodeType.TOPIC:
        raise ApiError(
            404,
            NODE_NOT_A_TOPIC,
            "The node exists in the selected document revision but is not a topic.",
        )

    return Response(_topic_payload(version, node))


def _topic_payload(version: DocumentVersion, node: DocumentNode) -> dict:
    section, chapter = _topic_parents(node, version)
    if not isinstance(node.content_blocks, list):
        raise DocumentTreeIntegrityError(
            f"Topic node {node.pk} has no stored content blocks."
        )

    return {
        "document": _document_identity(version.document),
        "version": {
            "revision": version.revision,
            "revisionDate": version.revision_date.isoformat(),
            "effectiveDate": version.effective_date.isoformat(),
        },
        "topic": {
            "id": node.node_id,
            "number": node.number,
            "title": node.title,
            "chapterId": chapter.node_id,
            "sectionId": section.node_id,
            "blocks": node.content_blocks,
            # Only on topics the admin portal marked SSI, so contract-shaped
            # payloads (contracts/) are unchanged for every other topic.
            **({"ssi": True} if node.node_id in _ssi_topics(version) else {}),
        },
    }


@gzip_page
@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def offline_package(request, doc_id: str, revision: str):
    """Everything the reader needs to open one revision without a network.

    One response instead of one request per topic: the navigation, every
    topic exactly as the topic endpoint returns it, and the PDF outline when
    the revision has a PDF. The PDF file itself is fetched separately from
    the pdf/ endpoint. A released revision never changes, so the device can
    keep this until the revision is withdrawn.
    """
    version = _get_readable_version(request, doc_id, revision)
    navigation_payload = _navigation_payload(version)
    topics = (
        DocumentNode.objects.select_related("parent__parent")
        .filter(version=version, node_type=DocumentNode.NodeType.TOPIC)
        .order_by("position")
    )
    try:
        outline = pdf_rendition.outline_map(version)
    except pdf_rendition.PdfNotAvailableError:
        outline = None
    return Response(
        {
            "documentId": version.document_id,
            "revision": version.revision,
            "revisionDate": version.revision_date.isoformat(),
            "effectiveDate": version.effective_date.isoformat(),
            "navigation": navigation_payload,
            "topics": [_topic_payload(version, node) for node in topics],
            "pdfOutline": outline,
        }
    )


def _without_blocks(queryset, topic_path: str = ""):
    """Leave topic content out of a lookup that only needs identity."""
    return queryset.defer(
        f"{topic_path}content_blocks",
        f"{topic_path}parent__content_blocks",
        f"{topic_path}parent__parent__content_blocks",
    )


def _first_topic(node: DocumentNode, version: DocumentVersion) -> DocumentNode | None:
    """Return the first topic in document order inside a chapter or section."""
    inside = (
        {"parent": node}
        if node.node_type == DocumentNode.NodeType.SECTION
        else {"parent__parent": node}
    )
    return (
        _without_blocks(DocumentNode.objects.select_related("parent__parent"))
        .filter(version=version, node_type=DocumentNode.NodeType.TOPIC, **inside)
        .order_by("position")
        .first()
    )


def _node_not_found(
    version: DocumentVersion,
    node_id: str,
    reader: access.Reader = access.OPEN_READER,
) -> ApiError:
    """Build the not-found error, naming other revisions that hold the ID.

    Other revisions are read only to describe the failure. The request is
    never answered from a revision that was not selected.
    """
    elsewhere = {"version__document_id": version.document_id}
    # The selected revision cannot appear: this runs only after it had no match.
    revisions = set(
        DocumentNode.objects.filter(node_id=node_id, **elsewhere).values_list(
            "version__revision",
            flat=True,
        )
    )
    revisions.update(
        ContentAnchor.objects.filter(anchor_id=node_id, **elsewhere).values_list(
            "version__revision",
            flat=True,
        )
    )
    if revisions and not reader.full_access:
        # Name only revisions this reader may open.
        revisions &= {
            other.revision
            for other in access.visible_versions(
                reader,
                DocumentVersion.objects.filter(document_id=version.document_id),
            )
        }
    details = {"availableRevisions": sorted(revisions)} if revisions else None
    return ApiError(404, NODE_NOT_FOUND, _NODE_NOT_FOUND_MESSAGE, details)


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def resolve_node(request, doc_id: str):
    for parameter in ("nodeId", "revision", "on"):
        if len(request.query_params.getlist(parameter)) > 1:
            raise ApiError(
                400,
                INVALID_REQUEST,
                f"The {parameter} query parameter must be given only once.",
            )
    node_id = request.query_params.get("nodeId")
    if not node_id:
        raise ApiError(
            400,
            INVALID_REQUEST,
            "The nodeId query parameter is required.",
        )
    _require_well_formed(node_id, "node ID")
    reader = access.reader_for(request)
    # Access is checked after the version is selected and before any node lookup.
    if "revision" in request.query_params and "on" in request.query_params:
        raise ApiError(400, INVALID_REQUEST, "Give either revision or on, not both.")
    if "revision" in request.query_params:
        version = _get_readable_version(request, doc_id, request.query_params["revision"])
    elif "on" in request.query_params:
        version = _get_readable_version_on(request, doc_id, request.query_params["on"])
    else:
        version = _get_readable_current_version(request, doc_id)

    node = (
        _without_blocks(DocumentNode.objects.select_related("parent__parent"))
        .filter(version=version, node_id=node_id)
        .first()
    )
    if node is None:
        anchor = (
            _without_blocks(
                ContentAnchor.objects.select_related("topic__parent__parent"),
                "topic__",
            )
            .filter(version=version, anchor_id=node_id)
            .first()
        )
        if anchor is None:
            raise _node_not_found(version, node_id, reader)
        topic, target_type = anchor.topic, anchor.anchor_type
        if (
            topic.node_type != DocumentNode.NodeType.TOPIC
            or topic.version_id != version.pk
        ):
            raise DocumentTreeIntegrityError(
                f"Anchor {anchor.pk} does not belong to a topic "
                f"in version {version.pk}."
            )
    elif node.node_type == DocumentNode.NodeType.TOPIC:
        topic, target_type = node, node.node_type
    else:
        topic, target_type = _first_topic(node, version), node.node_type
        if topic is None:
            raise ApiError(
                422,
                UNSUPPORTED_NODE_TYPE,
                "The node exists but contains no topic to open.",
            )

    section, chapter = _topic_parents(topic, version)
    return Response(
        {
            "documentId": version.document_id,
            "selectedRevision": version.revision,
            "chapterId": chapter.node_id,
            "sectionId": section.node_id,
            "topicId": topic.node_id,
            "targetNodeId": node_id,
            "targetType": target_type,
            "topic": {
                "id": topic.node_id,
                "number": topic.number,
                "title": topic.title,
            },
        }
    )


def _comparison_versions(request, doc_id: str) -> tuple[DocumentVersion, DocumentVersion]:
    """Return the (from, to) revisions named by the query, with defaults.

    ``to`` defaults to the current revision and ``from`` to the latest
    revision before ``to``. Only an older revision can be compared with a
    newer one.
    """
    for parameter in ("from", "to"):
        if len(request.query_params.getlist(parameter)) > 1:
            raise ApiError(
                400,
                INVALID_REQUEST,
                f"The {parameter} query parameter must be given only once.",
            )
    reader = access.reader_for(request)
    if "to" in request.query_params:
        new = _get_readable_version(request, doc_id, request.query_params["to"])
    else:
        new = _get_readable_current_version(request, doc_id)

    if "from" in request.query_params:
        old = _get_version(doc_id, request.query_params["from"])
        # Without history access, a comparison may start only at a revision
        # the reader can open or at the one just before the target: that is
        # the "what changed" view (change bars) every pilot needs.
        if not access.can_read_version(reader, old):
            previous = (
                DocumentVersion.objects.filter(
                    document_id=doc_id, revision__lt=new.revision
                )
                .order_by("-revision")
                .values_list("revision", flat=True)
                .first()
            )
            if old.revision != previous:
                raise _revision_not_found()
        if old.revision >= new.revision:
            raise ApiError(
                400,
                INVALID_REQUEST,
                "The from revision must be earlier than the to revision.",
            )
        return old, new

    old = (
        DocumentVersion.objects.select_related("document")
        .filter(document_id=doc_id, revision__lt=new.revision)
        .order_by("-revision")
        .first()
    )
    if old is None:
        raise ApiError(
            404,
            NO_PREVIOUS_REVISION,
            "There is no earlier revision to compare with.",
        )
    return old, new


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def revision_changes(request, doc_id: str):
    old, new = _comparison_versions(request, doc_id)
    return Response(revision_diff.compare_versions(old, new))


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def node_changes(request, doc_id: str, node_id: str):
    _require_well_formed(node_id, "node ID")
    old, new = _comparison_versions(request, doc_id)
    comparison = revision_diff.compare_node(old, new, node_id)
    if comparison is None:
        raise ApiError(
            404,
            NODE_NOT_FOUND,
            "The node ID does not exist in either compared revision.",
        )
    return Response(comparison)


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def pdf_outline(request, doc_id: str, revision: str):
    version = _get_readable_version(request, doc_id, revision)
    try:
        return Response(pdf_rendition.outline_map(version))
    except pdf_rendition.PdfNotAvailableError as error:
        raise ApiError(
            404,
            PDF_NOT_AVAILABLE,
            "This revision has no PDF rendition.",
        ) from error


def pdf_file(request, doc_id: str, revision: str):
    """Serve the rendition itself. Not a DRF view: the body is a PDF, not JSON."""
    if request.method not in READ_METHODS:
        raise Http404
    # A plain Django view, so the token is checked here with the same classes.
    drf_request = Request(request, authenticators=[cls() for cls in AUTHENTICATION])
    try:
        drf_request.user  # noqa: B018 - runs authentication
        version = _get_readable_version(drf_request, doc_id, revision)
        path = pdf_rendition.version_pdf_path(version)
    except (AuthenticationFailed, ApiError) as error:
        if isinstance(error, AuthenticationFailed) or error.status_code == 401:
            return JsonResponse(
                error_body(AUTHENTICATION_REQUIRED, "Sign in with a valid token to use this endpoint."),
                status=401,
            )
        raise Http404 from error
    except pdf_rendition.PdfNotAvailableError as error:
        raise Http404 from error
    return FileResponse(path.open("rb"), content_type="application/pdf")


_MAX_QUERY_LENGTH = 200
_MAX_RESULTS = 200


def _query_values(request, name: str) -> set[str]:
    """Values of a filter given as repeated or comma-separated parameters."""
    return {
        value.strip()
        for raw in request.query_params.getlist(name)
        for value in raw.split(",")
        if value.strip()
    }


@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def search_documents(request):
    query = request.query_params.get("q", "")
    if len(query) > _MAX_QUERY_LENGTH:
        raise ApiError(400, INVALID_REQUEST, "The search query is too long.")
    if not search.words(query):
        raise ApiError(400, INVALID_REQUEST, "Enter at least one word to search for.")
    limit = request.query_params.get("limit", "50")
    if not limit.isdigit() or not 1 <= int(limit) <= _MAX_RESULTS:
        raise ApiError(
            400,
            INVALID_REQUEST,
            f"The limit must be a whole number from 1 to {_MAX_RESULTS}.",
        )
    content_types = _query_values(request, "contentType")
    unknown = content_types - set(search.CONTENT_TYPES)
    if unknown:
        raise ApiError(
            400,
            INVALID_REQUEST,
            f"Unknown content type. Use one of: {', '.join(sorted(search.CONTENT_TYPES))}.",
        )
    fleets = _query_values(request, "fleet")
    if len(fleets) > 1:
        raise ApiError(400, INVALID_REQUEST, "Only one fleet can be selected.")

    # A fleet filter can narrow what the reader may see, never widen it.
    reader = access.reader_for(request)
    documents = [
        document
        for document in search.published_documents()
        if access.can_read_applicability(reader, document.applicability)
    ]
    result = search.search(
        query,
        documents,
        doc_types=_query_values(request, "docType") or None,
        fleet=next(iter(fleets), None),
        categories=_query_values(request, "category") or None,
        content_types=content_types or None,
        limit=int(limit),
    )
    return Response(
        {**result, "documents": [document.summary() for document in documents]}
    )


@gzip_page
@api_view(READ_METHODS)
@authentication_classes(AUTHENTICATION)
def search_index(request):
    """The searchable text of published revisions, for searching offline."""
    reader = access.reader_for(request)
    wanted = _query_values(request, "docId")
    documents = [
        document
        for document in search.published_documents()
        if (not wanted or document.doc_id in wanted)
        and access.can_read_applicability(reader, document.applicability)
    ]
    return Response(
        {
            "documents": [
                {**document.summary(), "topics": document.topics()}
                for document in documents
            ]
        }
    )
