"""Storing uploaded files. The browser upload (T2) and the Oxygen ingestion API (T3) both
call these; they differ only in authentication, `source` and the audit action.

Each call stores one file inside one transaction. A file written to storage is not part of
the database transaction, so if anything fails after it is written, it is deleted again. What
was checked before the transaction is checked again inside it, against the rows it writes to,
in case another upload changed them in between.
"""
from __future__ import annotations

import re
from datetime import date

import pymupdf
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction

from core import pdfmap, permissions
from core.audit import Action, record
from core.models import Document, Revision, User
from core.samples import SSI_DOC_TYPES, attach_pdf, pdf_classification, store_content

from .checks import case_clash_refusal, check_xml_parsed, owner_refusal, owner_refusal_for, pdf_only_refusal

NO_MATCH = (
    "No XML revision matches this PDF. Upload it with its XML file, name it after its revision "
    "(for example FM-S100_Rev4.pdf), or give the details of a PDF-only document."
)
RELEASED = "A released revision never changes. Publish a new revision instead."


def unreadable(name: str) -> str:
    return f"{name} could not be read as a PDF. Export it again, with no password, and upload the new file."

PDF_STEM_RE = re.compile(r"(?P<doc_id>[A-Z0-9-]+)_Rev(?P<number>[0-9]+)")  # exactly <docId>_Rev<n>
AUDIT_ACTION = {Revision.Source.UPLOAD: Action.UPLOADED, Revision.Source.OXYGEN: Action.RECEIVED}


class Refused(Exception):
    """An expected refusal: the file is not stored, and `errors` say why and how to fix it.
    `warnings` are the checks' warnings; `duplicate` is true when the revision is already stored."""

    def __init__(self, *errors: str, warnings: list[str] | None = None, duplicate: bool = False, replace: Revision | None = None):
        super().__init__(*errors)
        self.errors = list(errors)
        self.warnings = list(warnings or [])
        self.duplicate = duplicate
        self.replace = replace  # the revision whose rendition this PDF may replace (T5), when it may


class NoMatch(Refused):
    """A lone PDF that matches no revision: the page can ask for a PDF-only document's details (T6)."""

    def __init__(self):
        super().__init__(NO_MATCH)


def _discard(field_file, before: str) -> None:
    """Delete the file this attempt wrote, never the one that was there before."""
    if field_file.name and field_file.name != before:
        field_file.storage.delete(field_file.name)


def _department_contact(department: str) -> int | None:
    """The owner contact of an existing document in the same department, if there is one."""
    return (
        Document.objects.filter(owner_department=department, owner_contact__isnull=False)
        .order_by("doc_id").values_list("owner_contact", flat=True).first()
    )


def receive_xml(
    data: bytes, name: str | None, *, source: str, author: User | None, actor, warnings: list[str] | None = None
) -> Revision:
    """Store a manual XML file as a new draft revision. `name` None names the file
    <docId>_Rev<n>.xml from its <meta>. `author` is the person uploading (None for a machine,
    which is not subject to the owner-contact rule); `actor` is who the audit trail names (the
    person, or the machine's token). The checks' warnings are added to `warnings`, if given."""
    action = AUDIT_ACTION[source]  # the browser upload or the Oxygen API; nothing else stores here
    result, parsed = check_xml_parsed(data, name or "")
    if not result["ok"]:
        # "duplicate" only when that is the whole problem; otherwise every error is reported as one
        duplicate = bool(result["revision"] and result["revision"]["exists"]) and len(result["errors"]) == 1
        raise Refused(*result["errors"], warnings=result["warnings"], duplicate=duplicate)
    if warnings is not None:
        warnings.extend(result["warnings"])
    meta = parsed.meta
    doc_id, number = result["document"]["doc_id"], result["revision"]["number"]  # as the checks read them
    name = name or f"{doc_id}_Rev{number}.xml"
    if author is not None:
        refusal = owner_refusal(author, doc_id)
        if refusal:
            raise Refused(refusal)
    revision = Revision(
        number=number, status=Revision.Status.DRAFT, source=source, author=author,
        revision_date=date.fromisoformat(meta["revisionDate"]), effective_date=date.fromisoformat(meta["effectiveDate"]),
        change_summary=meta["changeSummary"], classification=meta["classification"],
    )
    try:
        with transaction.atomic():
            document, new = Document.objects.get_or_create(
                doc_id=doc_id,
                defaults={
                    "title": meta["title"], "doc_type": meta["docType"], "applicability": meta["applicability"],
                    "owner_department": meta["owner"], "format": Document.Format.XML,
                    "ssi": meta["docType"] in SSI_DOC_TYPES,
                    "owner_contact_id": lambda: _department_contact(meta["owner"]) or (author.pk if author else None),
                },
            )
            # Another upload may have changed the library since the checks: check again here.
            if new:
                twin = Document.objects.filter(doc_id__iexact=doc_id).exclude(pk=document.pk).first()
                if twin:
                    raise Refused(case_clash_refusal(doc_id, twin.doc_id))
            else:
                if document.format == Document.Format.PDF:
                    raise Refused(pdf_only_refusal(doc_id))
                refusal = owner_refusal_for(author, document) if author is not None else None
                if refusal:
                    raise Refused(refusal)
            revision.document = document
            revision.xml_file.save(name, ContentFile(data), save=False)
            revision.save()
            store_content(revision, parsed)
            record(action, actor=actor, revision=revision, detail=name)
    except IntegrityError as error:
        _discard(revision.xml_file, "")
        if "unique_revision_number" in str(error):  # another upload stored it after the checks
            stored = Revision.objects.select_related("document").filter(document__doc_id=doc_id, number=number).first()
            name = stored.display_label if stored else f"revision {number}"
            state = f" ({stored.state_label})" if stored else ""
            raise Refused(
                f"{doc_id} {name} is already in United Document Library{state}. Upload a newer revision, with a higher <revision> number.",
                duplicate=True,
            ) from None
        raise
    except BaseException:
        _discard(revision.xml_file, "")
        raise
    return revision


def _attachable(revision: Revision, *, replace: bool = False) -> None:
    """A PDF can be added to a draft or a revision in review that has none yet. With `replace`
    (T5) a draft's rendition may be swapped: a correction before release, never after."""
    if revision.status == Revision.Status.RELEASED:
        raise Refused(RELEASED)
    if revision.status not in (Revision.Status.DRAFT, Revision.Status.REVIEW):
        raise Refused(f"{revision} is {revision.state_label.lower()}; a PDF can only be added to a draft or a revision in review.")
    if revision.pdf_file:
        if revision.status == Revision.Status.REVIEW:
            raise Refused(f"{revision} is in review and already has a PDF rendition. Withdraw it from review to replace the PDF.")
        if not replace:
            raise Refused(
                f"{revision} already has a PDF rendition, so this upload did not change it. Choose Replace PDF to swap it.",
                replace=revision,
            )


def pdf_target(stem: str, *, user: User) -> Revision:
    """The existing revision a lone PDF named <docId>_Rev<n>.pdf belongs to: a draft or a
    revision in review of a document the user owns."""
    match = PDF_STEM_RE.fullmatch(stem)
    revision = match and Revision.objects.select_related("document").filter(
        document__doc_id=match["doc_id"], number=int(match["number"])
    ).first()
    if not revision:
        raise NoMatch()
    if revision.status == Revision.Status.RELEASED:
        raise Refused(RELEASED)
    if not permissions.owns(user, revision.document):
        raise Refused(
            f"Only the owner contact for {revision.document.owner_department} or an administrator "
            f"can attach a PDF to {revision}."
        )
    return revision


def _missing_bookmarks(revision: Revision, outline: list[dict]) -> str | None:
    nodes = list(revision.nodes.order_by("position"))
    _, unmatched = pdfmap.page_map([(n.node_id, f"{n.number} {n.title}") for n in nodes], outline)
    if not unmatched:
        return None
    by_id = {n.node_id: n for n in nodes}
    first = by_id[unmatched[0]]
    one = len(unmatched) == 1
    if {by_id[i].kind for i in unmatched} == {"topic"}:
        what = "topic" if one else "topics"
    else:
        what = "chapter, section or topic" if one else "chapters, sections or topics"
    return (
        f"The PDF bookmarks do not match the XML: {len(unmatched)} {what} {'has' if one else 'have'} no bookmark "
        f"(first: {first.number} {first.title}). Export the PDF from the same XML revision."
    )


def receive_pdf(
    revision: Revision, data: bytes, name: str, *, actor, action: str = Action.UPLOADED, replace: bool = False
) -> Revision:
    """Attach a PDF rendition to a revision and return the revision as stored. Refused when
    the revision cannot take one (released, approved, or it already has one, unless `replace`
    and it is a draft), when the bytes are not a PDF, or when its bookmarks do not match the
    XML; nothing is stored then. Everything is checked before the PDF is written. A replaced
    rendition stays in storage: the audit row is the record of the swap."""
    _attachable(revision, replace=replace)
    try:
        info = pdfmap.inspect(data)
    except pymupdf.FileDataError:  # empty, not a PDF, damaged or password-protected
        raise Refused(unreadable(name)) from None
    mismatch = _missing_bookmarks(revision, info.outline)
    if mismatch:
        raise Refused(mismatch)
    locked, before = None, ""
    try:
        with transaction.atomic():
            locked = Revision.objects.select_for_update(of=("self",)).select_related("document").get(pk=revision.pk)
            before = locked.pdf_file.name
            _attachable(locked, replace=replace)  # again, now that no other request can change it
            if attach_pdf(locked, data, name):  # a topic changed since the check above: undo
                raise Refused(_missing_bookmarks(locked, info.outline))
            if replace:
                detail = f"PDF rendition {'replaced' if before else 'added'}: {name}"
            else:
                detail = f"PDF rendition: {name}"
            record(action, actor=actor, revision=locked, detail=detail)
    except BaseException:
        if locked is not None:
            _discard(locked.pdf_file, before)
        raise
    return locked


def receive_pdf_only(data: bytes, name: str, details: dict, *, author: User, actor) -> Revision:
    """A PDF-only document (a bulletin) from a lone PDF and its details (T6): a new document of
    format "pdf" and a draft revision with the PDF; no nodes, so the outline is its way in.
    A document ID already in the library, in any case, is refused."""
    doc_id = details["doc_id"]
    existing = Document.objects.filter(doc_id__iexact=doc_id).first()
    if existing is not None:
        if existing.doc_id != doc_id:
            raise Refused(case_clash_refusal(doc_id, existing.doc_id))
        raise Refused(f"{doc_id} is already in United Document Library. A PDF-only document is created once: choose a new document ID.")
    try:
        info = pdfmap.inspect(data)
    except pymupdf.FileDataError:  # empty, not a PDF, damaged or password-protected
        raise Refused(unreadable(name)) from None
    revision = Revision(
        number=details["revision_number"], label=details["label"], status=Revision.Status.DRAFT,
        source=Revision.Source.UPLOAD, author=author, effective_date=details["effective_date"],
        classification=details["classification"] or pdf_classification(info),  # not given: as its first page says
    )
    try:
        with transaction.atomic():
            department = details["owner_department"] or author.department  # left empty: the uploader's
            revision.document = Document.objects.create(
                doc_id=doc_id, title=details["title"], doc_type=details["doc_type"], applicability=details["applicability"],
                owner_department=department, format=Document.Format.PDF, ssi=details["doc_type"] in SSI_DOC_TYPES,
                owner_contact_id=(_department_contact(department) if department else None) or author.pk,
            )
            revision.save()
            attach_pdf(revision, data, name)  # no nodes to match: the outline is stored on the revision
            record(Action.UPLOADED, actor=actor, revision=revision, detail=f"PDF-only document: {name}")
    except IntegrityError:  # another upload created the document after the check above
        _discard(revision.pdf_file, "")
        raise Refused(f"{doc_id} is already in United Document Library. A PDF-only document is created once: choose a new document ID.") from None
    except BaseException:
        _discard(revision.pdf_file, "")
        raise
    return revision


def receive_push(
    xml: bytes, xml_name: str | None, pdf: bytes | None, pdf_name: str | None, *, actor, warnings: list[str] | None = None
) -> Revision:
    """A push from the authoring tool (T3): the manual and, when sent, its PDF rendition, all
    or nothing. Stored like the browser upload, with source "oxygen", no author and the
    "Received from Oxygen XML Editor" audit action. If the PDF is refused, the XML is not kept."""
    revision = None
    try:
        with transaction.atomic():
            revision = receive_xml(xml, xml_name, source=Revision.Source.OXYGEN, author=None, actor=actor, warnings=warnings)
            if pdf is not None:
                revision = receive_pdf(revision, pdf, pdf_name or f"{revision.document.doc_id}_Rev{revision.number}.pdf",
                                       actor=actor, action=Action.RECEIVED)
    except BaseException:
        if revision is not None:  # files were written, then the push failed: remove them again
            _discard(revision.xml_file, "")
            _discard(revision.pdf_file, "")
        raise
    return revision
