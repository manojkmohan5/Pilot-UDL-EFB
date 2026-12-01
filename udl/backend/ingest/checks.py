"""Dry-run checks for a manual XML file. Nothing here stores anything: the upload (T2) and
the Oxygen ingestion API (T3) run the same checks before they write."""
from __future__ import annotations

import re
from datetime import date

from django.db import connection

from core import fltpub, permissions
from core.models import Block, Document, Node, Revision, User, revision_name

MAX_FILE_BYTES = 64 * 1024 * 1024  # per file, as in the WS1 specification
# What the database columns can hold, so a check never passes a file the upload cannot store.
DOC_ID_MAX_LENGTH = Document._meta.get_field("doc_id").max_length
DOC_ID_CHARACTERS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")  # the TL's decision for document IDs
DOC_ID_RE = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")  # and hyphens only between letters and digits
REVISION_MAX = connection.ops.integer_field_range(Revision._meta.get_field("number").get_internal_type())[1]
# Other <meta> text the upload stores (T2), with the length of the column it goes into. The
# document's details are stored only when the upload creates the document (get_or_create
# defaults); the classification is stored on every revision.
NEW_DOCUMENT_MAX_LENGTH = {
    tag: Document._meta.get_field(field).max_length
    for tag, field in (("title", "title"), ("applicability", "applicability"), ("owner", "owner_department"))
}
REVISION_MAX_LENGTH = {"classification": Revision._meta.get_field("classification").max_length}
# Chapter, section and topic ids, numbers and titles, and block ids: store_content() (T2)
# writes them into these columns. Kinds and content hashes always fit; text and JSON have no limit.
NODE_MAX_LENGTH = {field: Node._meta.get_field(field).max_length for field in ("node_id", "number", "title")}
BLOCK_ID_MAX_LENGTH = Block._meta.get_field("block_id").max_length


def _name_from_meta(meta: dict) -> str | None:
    """The name the revision will have: its <effectiveDate> as core.models.revision_name writes it."""
    try:
        return revision_name(date.fromisoformat(meta.get("effectiveDate", "")))
    except ValueError:
        return None


def _content_too_long(parsed: fltpub.Parsed) -> list[str]:
    errors = []
    for n in parsed.nodes:
        kind = n.kind.capitalize()
        if len(n.id) > NODE_MAX_LENGTH["node_id"]:
            errors.append(
                f"{kind} id {n.id} is {len(n.id)} characters long. Use an id of at most {NODE_MAX_LENGTH['node_id']} characters."
            )
        for what, value, limit in (("a number", n.number, NODE_MAX_LENGTH["number"]), ("a <title>", n.title, NODE_MAX_LENGTH["title"])):
            if len(value) > limit:
                errors.append(f"{kind} {n.id} has {what} of {len(value)} characters. Use at most {limit} characters.")
    for b in parsed.blocks.values():
        if len(b.id) > BLOCK_ID_MAX_LENGTH:
            errors.append(
                f"Block id {b.id} in topic {b.topic} is {len(b.id)} characters long. Use an id of at most {BLOCK_ID_MAX_LENGTH} characters."
            )
    return errors[: fltpub.MAX_ERRORS]  # as many as the parser reports at most


def _revision_fits(number: str) -> bool:
    """`number` is all ASCII digits. The length is compared first: Python refuses to convert
    very long digit strings to a number."""
    digits = number.lstrip("0") or "0"
    return len(digits) <= len(str(REVISION_MAX)) and int(digits) <= REVISION_MAX


def owner_refusal(user: User, doc_id: str) -> str | None:
    """Why `user` may not add a revision of the existing document `doc_id`, or None when they
    may (they are its owner contact or an administrator, or the document is new). People
    only: the Oxygen API (T3) is exempt, so this stays out of check_xml()."""
    return owner_refusal_for(user, Document.objects.filter(doc_id=doc_id).first())


def owner_refusal_for(user: User, document: Document | None) -> str | None:
    """owner_refusal() for a document already loaded (None: a new document)."""
    if document is None or permissions.owns(user, document):
        return None
    return f"Only the owner contact for {document.owner_department} or an administrator can add a revision of {document.doc_id}."


def document_id_refusal(doc_id: str) -> str:
    """Why `doc_id` is not a document ID (it fails DOC_ID_RE)."""
    if not set(doc_id) <= DOC_ID_CHARACTERS:
        return f"The document ID {doc_id} has characters that are not allowed. Use capital letters, digits and hyphens, for example FM-S100."
    return f"The document ID {doc_id} has a hyphen at the start, at the end or next to another. Put single hyphens between letters and digits, for example FM-S100."


def case_clash_refusal(doc_id: str, library_doc_id: str) -> str:
    return f"The document ID is {doc_id}, but {library_doc_id} is already in the library. Use the exact spelling."


def pdf_only_refusal(doc_id: str) -> str:
    return f"{doc_id} is a PDF-only document. Upload its PDF, or use a different document ID for an XML manual."


def check_xml(data: bytes, name: str) -> dict:
    """Would this file be accepted? See check_xml_parsed() for the result."""
    return check_xml_parsed(data, name)[0]


def check_xml_parsed(data: bytes, name: str) -> tuple[dict, fltpub.Parsed]:
    """check_xml()'s result together with the parsed manual, so an upload that stores the
    manual (T2, T3) reads the file once.

    Would this file be accepted? `ok` is true when there are no errors; warnings do not
    block. `revision.exists` true means the revision is already stored (a duplicate).
    `document` and `revision` are None when the docId or a whole-number revision (ASCII
    digits, as the schema requires) cannot be read from <meta>, when the docId has characters
    other than A-Z, 0-9 and "-", or when either is too large to store."""
    parsed = fltpub.parse(data)
    errors = list(parsed.errors)
    if parsed.ok:  # the parser's messages are friendlier, so they come first
        errors += fltpub.schema_errors(data)
    warnings: list[str] = []
    document = revision = None
    doc_id, number = parsed.meta.get("docId", ""), parsed.meta.get("revision", "")
    # Checked as written, never changed to fit; a refused ID is not looked up.
    doc_id_fits = not doc_id or bool(DOC_ID_RE.fullmatch(doc_id))
    if not doc_id_fits:
        errors.append(document_id_refusal(doc_id))
    if len(doc_id) > DOC_ID_MAX_LENGTH:
        doc_id_fits = False
        errors.append(
            f"<docId> is {len(doc_id)} characters long. Use a document ID of at most {DOC_ID_MAX_LENGTH} characters."
        )
    # Document IDs match exactly as written (the TL's decision); an ID that differs from a
    # library document only in case is refused rather than filed as a second document.
    existing = clash = None
    if doc_id and doc_id_fits:
        existing = Document.objects.filter(doc_id=doc_id).first()
        if existing is None:
            clash = Document.objects.filter(doc_id__iexact=doc_id).first()
    if clash:
        errors.append(case_clash_refusal(doc_id, clash.doc_id))
    if existing and existing.format == Document.Format.PDF:  # a document's format is fixed when it is created
        errors.append(pdf_only_refusal(doc_id))
    errors += _content_too_long(parsed)
    limits = REVISION_MAX_LENGTH if existing or clash else {**NEW_DOCUMENT_MAX_LENGTH, **REVISION_MAX_LENGTH}
    for tag, limit in limits.items():
        length = len(parsed.meta.get(tag, ""))  # PostgreSQL counts characters, as len() does
        if length > limit:
            errors.append(f"<{tag}> is {length} characters long. Use at most {limit} characters.")
    # The schema's xs:nonNegativeInteger allows 0-9 only; the parser lets other digits through.
    whole = number.isascii() and number.isdigit()
    revision_fits = not whole or _revision_fits(number)
    if not revision_fits:
        errors.append(f"<revision> is too large. Use a whole number from 0 to {REVISION_MAX}.")
    if doc_id and doc_id_fits and not clash and whole and revision_fits:
        number = int(number.lstrip("0") or "0")  # as _revision_fits() measured it
        document = {"doc_id": doc_id, "exists": existing is not None, "title": existing.title if existing else parsed.meta["title"]}
        same = existing.revisions.filter(number=number).first() if existing else None
        revision = {"number": number, "exists": same is not None, "label": _name_from_meta(parsed.meta)}
        try:
            effective = date.fromisoformat(parsed.meta.get("effectiveDate", ""))
        except ValueError:
            effective = None
        twin = existing.revisions.filter(effective_date=effective).exclude(number=number).first() if existing and effective else None
        if twin is not None:
            warnings.append(
                f"{doc_id} already has a revision named {twin.display_label} (<revision> {twin.number}). A revision is named "
                "by its effective date, so give this file a later <effectiveDate>, or the approver can choose one when publishing."
            )
        if same:
            errors.append(
                f"{doc_id} {same.display_label} is already in United Document Library ({same.state_label}). "
                "Upload a newer revision, with a higher <revision> number."
            )
        elif existing:
            highest = existing.revisions.order_by("-number").first()
            if highest is not None and number < highest.number:
                warnings.append(
                    f"{doc_id} already has a newer revision, {highest.display_label}. This file's <revision> {number} is lower; "
                    "check that this is the file you meant."
                )
    if existing:  # the library record is authoritative (the TL's decision): a difference is a warning
        for what, in_file, in_library in (
            ("document type", parsed.meta.get("docType", ""), existing.doc_type),
            ("owner", parsed.meta.get("owner", ""), existing.owner_department),
        ):
            if in_file and in_file != in_library:
                warnings.append(f"The file says {what} {in_file}; the library has {in_library or 'none'}. The library record is kept.")
    result = {
        "file": name,
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "meta": parsed.meta,
        "counts": parsed.counts,
        "document": document,
        "revision": revision,
    }
    return result, parsed
