"""The release package: one ZIP per released revision, the file-based handoff to pilot apps
(docs/shared-content-format.md). Served by GET /api/public/revisions/{id}/package.zip, written
to a consumer's outbox folder by a pickup (POST /api/release/pickup/) and to any folder by
`manage.py export_release`."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import zipfile
from pathlib import Path

from django.conf import settings
from django.utils.text import slugify
from rest_framework.exceptions import NotFound

from core.models import ApiToken, Document, Revision
from review.compare import changes_record

from .format import manifest_for, nodes_for, previous_of, releases_of


def package_name(rev: Revision) -> str:
    """FM-S100_2026-12-01.package.zip: the document and the effective date that names the revision,
    as an ISO date so names sort in date order whatever the display format is. A revision without a
    date keeps its label (BUL-26-01_Issue1). Anything but letters, digits, dot, dash and underscore
    becomes "_", so the name is safe in a header and on a disk."""
    name = rev.effective_date.isoformat() if rev.effective_date else rev.display_label.replace(" ", "")
    name = f"{rev.document.doc_id}_{name}"
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".package.zip"


def changes_for(rev: Revision) -> dict | None:
    """changes.json against the previous released revision, from WS3's compare engine (cached
    there); None for a document's first release and for a PDF-only document."""
    previous = previous_of(rev, releases_of(rev.document))
    if previous is None or rev.document.format != Document.Format.XML:
        return None
    return changes_record(previous, rev)


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def _read(rev: Revision, field) -> bytes:
    try:
        with field.open("rb") as f:
            return f.read()
    except (FileNotFoundError, ValueError):  # no file recorded, or the file is gone from the store
        raise NotFound(f"A stored file of {rev.document.doc_id} {rev.display_label} is missing on the server.") from None


def build_package(rev: Revision) -> bytes:
    """The ZIP: manifest.json, then nodes.json, changes.json, content.xml (the stored XML, byte for
    byte) and rendition.pdf, each only when the manifest's `files` names it. manifest.json carries
    the SHA-256 of every other file, keyed by file name."""
    manifest = manifest_for(rev)
    named = manifest["files"]
    files: dict[str, bytes] = {}
    if named["nodes"]:
        files["nodes.json"] = _json(nodes_for(rev))
    if named["changes"]:
        files["changes.json"] = _json(changes_for(rev))
    if named["content"]:
        files["content.xml"] = _read(rev, rev.xml_file)
    if named["rendition"]:
        files["rendition.pdf"] = _read(rev, rev.pdf_file)
    manifest["sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", _json(manifest))
        for name, data in files.items():
            # A PDF is compressed already: storing it saves the time of deflating it again.
            archive.writestr(name, data, zipfile.ZIP_STORED if name.endswith(".pdf") else zipfile.ZIP_DEFLATED)
    return buffer.getvalue()



def outbox_folder(consumer: ApiToken) -> Path:
    """The consumer's outbox, e.g. <OUTBOX_ROOT>/team-2-7: its name for people, its id so two
    consumers of the same name never share a folder."""
    return Path(settings.OUTBOX_ROOT) / f"{slugify(consumer.name) or 'consumer'}-{consumer.pk}"


def outbox_file(rev: Revision, consumer: ApiToken) -> Path:
    return outbox_folder(consumer) / package_name(rev)


def save_to_outbox(rev: Revision, consumer: ApiToken) -> Path:
    """Build the package and write it into the consumer's outbox, replacing an earlier copy. It is
    written beside the target and renamed over it, so a reader sees the old file or the new one,
    never half of one. NotFound when a stored file of the revision is missing."""
    target = outbox_file(rev, consumer)
    data = build_package(rev)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
    try:
        temp.write_bytes(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target
