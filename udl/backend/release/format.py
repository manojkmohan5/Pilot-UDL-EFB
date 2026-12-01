"""The shared content format agreed with Team 2 (docs/shared-content-format.md), built from the
database. The public API (public.py) and the release package (package.py) serve these same
objects, so a route and a file never disagree. Keys are camelCase: other systems read them."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from datetime import timezone as dt_timezone
from urllib.parse import quote

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.models import Block, Document, Revision
from core.resolve import Resolved
from core.tree import build_tree

FORMAT = "udl-release/1"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def iso_date(value: date | None) -> str | None:
    return value.isoformat() if value else None


def iso_timestamp(value: datetime | None) -> str | None:
    """ISO 8601 in UTC with a Z, as the spec writes timestamps."""
    return value.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def day_param(params, name: str = "on") -> date:
    """A YYYY-MM-DD query parameter, today when it is absent. Anything else is a 400 naming it."""
    value = (params.get(name) or "").strip()
    if not value:
        return timezone.localdate()
    if _DAY.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass  # 2026-02-30 has the right form but is not a date
    raise ValidationError({name: ["Give the date as YYYY-MM-DD, for example 2026-12-01."]})


def releases_of(doc: Document) -> list[Revision]:
    """The document's released revisions, oldest first. Nothing else is ever public."""
    return list(doc.released().order_by("number"))


def previous_of(rev: Revision, releases: list[Revision]) -> Revision | None:
    """The released revision just before `rev`, by number."""
    return max((r for r in releases if r.number < rev.number), key=lambda r: r.number, default=None)


def document_object(doc: Document) -> dict:
    return {
        "docId": doc.doc_id,
        "title": doc.title,
        "docType": doc.doc_type,
        "applicability": doc.applicability,
        "ownerDepartment": doc.owner_department,
        "contentFormat": doc.format,
        "download": doc.pilot_download,  # automatic, or user: the app waits for the pilot to choose
    }


def revision_object(rev: Revision, live: Revision | None) -> dict:
    """manifest.json's `revision`. `state` is today's; a receiver recomputes it from effectiveDate.
    `publishedAt` is null for a revision that was loaded already released (the client's samples)."""
    return {
        "number": rev.number,
        "label": rev.display_label,
        "revisionDate": iso_date(rev.revision_date),
        "effectiveDate": iso_date(rev.effective_date),
        "publishedAt": iso_timestamp(rev.published_at),
        "state": rev.state_given(live),
        "contentVersion": rev.content_version,
        "changeSummary": rev.change_summary,
        "classification": rev.classification,
        "compliance": rev.compliance,  # every compliance tag used in the revision, sorted
    }


def short_revision(rev: Revision) -> dict:
    """A revision as the documents list names it."""
    return {
        "id": rev.pk,
        "number": rev.number,
        "label": rev.display_label,
        "effectiveDate": iso_date(rev.effective_date),
        "contentVersion": rev.content_version,
    }


def _previous(previous: Revision | None) -> dict | None:
    return {"number": previous.number, "effectiveDate": iso_date(previous.effective_date)} if previous else None


def _counts(rev: Revision) -> dict:
    counts = {key: rev.counts[key] for key in ("chapters", "sections", "topics", "blocks", "xrefs") if key in rev.counts}
    return {**counts, "pdfPages": rev.pdf_pages}


def _is_xml(rev: Revision) -> bool:
    return rev.document.format == Document.Format.XML


def manifest_for(rev: Revision, releases: list[Revision] | None = None) -> dict:
    """manifest.json of a released revision. The package adds `sha256` (package.py). Pass the
    document's `releases` when you have them, to save a query."""
    releases = releases_of(rev.document) if releases is None else releases
    previous = previous_of(rev, releases)
    xml = _is_xml(rev)
    manifest = {
        "format": FORMAT,
        "document": document_object(rev.document),
        "revision": revision_object(rev, Document.in_force_from(releases)),
        "previousRevision": _previous(previous),
        "counts": _counts(rev),
        "files": {
            "nodes": "nodes.json" if xml else None,
            "changes": "changes.json" if xml and previous else None,
            "content": "content.xml" if xml else None,
            "rendition": "rendition.pdf" if rev.pdf_file else None,
        },
        "source": {"system": "United Document Library", "revisionUrl": f"/api/public/revisions/{rev.pk}/"},
    }
    if not xml:
        manifest["outline"] = rev.outline  # a PDF-only document is entered through its bookmarks
    return manifest


def manifest_entry(rev: Revision, releases: list[Revision], live: Revision | None) -> dict:
    """One revision of GET /api/public/documents/{docId}/manifest/: manifest.json's `revision`
    object plus its id, previous revision, counts and links."""
    previous = previous_of(rev, releases)
    xml = _is_xml(rev)
    here = f"/api/public/revisions/{rev.pk}/"
    changes = f"/api/review/changes/?doc={quote(rev.document.doc_id)}&from={previous.number}&to={rev.number}" if xml and previous else None
    return {
        "id": rev.pk,
        **revision_object(rev, live),
        "previousRevision": _previous(previous),
        "counts": _counts(rev),
        "links": {
            "manifest": here,
            "tree": f"{here}tree/" if xml else None,
            "changes": changes,
            "rendition": f"{here}rendition.pdf" if rev.pdf_file else None,
            "package": f"{here}package.zip",
        },
    }


def nodes_for(rev: Revision) -> dict:
    """nodes.json: chapters > sections > topics with permanent ids, numbers, titles, PDF pages, the
    SSI marking, the compliance tags written on each element and each topic's blocks in order. The
    blocks come from one query."""
    blocks: dict[str, list[dict]] = defaultdict(list)
    rows = Block.objects.filter(revision=rev).order_by("topic_id", "position").values_list(
        "topic__node_id", "block_id", "kind", "compliance"
    )
    for topic_id, block_id, kind, compliance in rows:
        blocks[topic_id].append({"nodeId": block_id, "kind": kind, "compliance": compliance})

    def node(item: dict) -> dict:
        return {
            "nodeId": item["node_id"], "number": item["number"], "title": item["title"], "pdfPage": item["pdf_page"],
            "compliance": item["compliance"],
        }

    chapters = [
        {
            **node(chapter),
            "sections": [
                {
                    **node(section),
                    "topics": [{**node(t), "ssi": t["ssi"], "blocks": blocks[t["node_id"]]} for t in section["topics"]],
                }
                for section in chapter["sections"]
            ],
        }
        for chapter in build_tree(rev)
    ]
    return {"format": FORMAT, "docId": rev.document.doc_id, "revision": rev.number, "chapters": chapters}


def node_object(found: Resolved) -> dict:
    """Any node, block or checklist item, as the node route and deep links give it."""
    topic, block = found.topic, found.block
    return {
        "kind": found.kind,
        "nodeId": found.node_id,
        "number": found.number,
        "title": found.title,
        "topic": {"nodeId": topic.node_id, "number": topic.number, "title": topic.title} if topic else None,
        "pdfPage": found.pdf_page,
        "block": {"kind": block.kind, "content": block.content, "text": block.text} if block else None,
    }
