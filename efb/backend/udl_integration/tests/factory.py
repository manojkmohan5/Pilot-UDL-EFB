"""Synthetic udl-release/1 packages for tests. No real airline content."""

from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from django.conf import settings
from django.test import override_settings
from pypdf import PdfWriter

from documents.xml_validation import PROJECT_ROOT

DOC = "FM-T1"
KEY = "fmt1"


def manual_xml(revision: int, effective: str, *, doc_id: str = DOC, extra_topic: bool = False, para: str = "Original text.") -> bytes:
    # Compliance attributes are optional (documents/schema/udl-fltpub.xsd); test_installer covers them.
    extra = (
        f'      <topic id="{KEY}-t0003" number="01.10.3">\n'
        f"        <title>New topic</title>\n"
        f'        <para id="{KEY}-p0004">Added in a later revision.</para>\n'
        f"      </topic>\n"
        if extra_topic
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<manual xmlns="urn:sample:fltpub:1.0" id="{doc_id}" docType="FM">
  <meta>
    <docId>{doc_id}</docId>
    <title>Synthetic Test Manual</title>
    <docType>FM</docType>
    <applicability>SAMPLE-100</applicability>
    <revision>{revision}</revision>
    <revisionDate>{effective}</revisionDate>
    <effectiveDate>{effective}</effectiveDate>
    <owner>Synthetic Standards</owner>
    <changeSummary>Synthetic change.</changeSummary>
    <classification>SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE</classification>
  </meta>
  <chapter id="{KEY}-c01" number="01">
    <title>Introduction</title>
    <section id="{KEY}-s001" number="01.10">
      <title>Organisation</title>
      <topic id="{KEY}-t0001" number="01.10.1">
        <title>First topic</title>
        <para id="{KEY}-p0001">{para}</para>
        <caution id="{KEY}-p0002">Synthetic caution.</caution>
      </topic>
      <topic id="{KEY}-t0002" number="01.10.2">
        <title>Second topic</title>
        <para id="{KEY}-p0003">More synthetic text.</para>
      </topic>
{extra}    </section>
  </chapter>
</manual>
""".encode("utf-8")


def nodes_json(revision: int, *, doc_id: str = DOC, extra_topic: bool = False, ssi: bool = True) -> dict:
    topics = [
        {"nodeId": f"{KEY}-t0001", "number": "01.10.1", "title": "First topic", "pdfPage": None, "ssi": ssi, "compliance": ["IOSA"],
         "blocks": [{"nodeId": f"{KEY}-p0001", "kind": "para", "compliance": ["IOSA"]},
                    {"nodeId": f"{KEY}-p0002", "kind": "caution", "compliance": ["IOSA", "ETOPS"]}]},
        {"nodeId": f"{KEY}-t0002", "number": "01.10.2", "title": "Second topic", "pdfPage": None, "ssi": False, "compliance": ["IOSA"],
         "blocks": [{"nodeId": f"{KEY}-p0003", "kind": "para", "compliance": ["IOSA"]}]},
    ]
    if extra_topic:
        topics.append({"nodeId": f"{KEY}-t0003", "number": "01.10.3", "title": "New topic", "pdfPage": None, "ssi": False,
                       "compliance": ["IOSA"], "blocks": [{"nodeId": f"{KEY}-p0004", "kind": "para", "compliance": ["IOSA"]}]})
    return {"format": "udl-release/1", "docId": doc_id, "revision": revision,
            "chapters": [{"nodeId": f"{KEY}-c01", "number": "01", "title": "Introduction", "pdfPage": None, "compliance": ["IOSA"],
                          "sections": [{"nodeId": f"{KEY}-s001", "number": "01.10", "title": "Organisation", "pdfPage": None,
                                        "compliance": ["IOSA"], "topics": topics}]}]}


def blank_pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def label_for(effective: str) -> str:
    from datetime import date

    return date.fromisoformat(effective).strftime("%d %b %Y").upper()


def xml_files(revision: int = 1, effective: str = "2026-07-15", *, pdf: bool = False, previous: int | None = None,
              doc_id: str = DOC, extra_topic: bool = False, para: str = "Original text.", download: str = "automatic") -> tuple[dict, dict]:
    """Return (manifest without sha256, files) for an XML package."""
    files = {
        "content.xml": manual_xml(revision, effective, doc_id=doc_id, extra_topic=extra_topic, para=para),
        "nodes.json": json.dumps(nodes_json(revision, doc_id=doc_id, extra_topic=extra_topic)).encode(),
    }
    if previous is not None:
        files["changes.json"] = json.dumps({
            "format": "udl-release/1", "docId": doc_id, "fromRevision": previous, "toRevision": revision,
            "topics": {"added": [{"id": f"{KEY}-t0003", "number": "01.10.3", "title": "New topic"}] if extra_topic else [],
                       "removed": [], "moved": [], "modified": [], "renumbered": []},
            "blocks": {"added": [f"{KEY}-p0004"] if extra_topic else [], "removed": [], "modified": []},
            "labelOnly": 0,
        }).encode()
    if pdf:
        files["rendition.pdf"] = blank_pdf()
    manifest = {
        "format": "udl-release/1",
        "document": {"docId": doc_id, "title": "Synthetic Test Manual", "docType": "FM", "applicability": "SAMPLE-100",
                     "ownerDepartment": "Synthetic Standards", "contentFormat": "xml", "download": download},
        "revision": {"number": revision, "label": label_for(effective), "revisionDate": effective, "effectiveDate": effective,
                     "publishedAt": None, "state": "in_force", "contentVersion": 1, "changeSummary": "Synthetic change.",
                     "classification": "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE", "compliance": ["ETOPS", "IOSA"]},
        "previousRevision": {"number": previous, "effectiveDate": "2026-01-15"} if previous is not None else None,
        "counts": {"chapters": 1, "sections": 1, "topics": 3 if extra_topic else 2, "blocks": 4 if extra_topic else 3,
                   "xrefs": 0, "pdfPages": 1 if pdf else 0},
        "files": {"nodes": "nodes.json", "changes": "changes.json" if previous is not None else None,
                  "content": "content.xml", "rendition": "rendition.pdf" if pdf else None},
        "source": {"system": "United Document Library", "revisionUrl": "/api/public/revisions/1/"},
    }
    return manifest, files


def pdf_only_files(revision: int = 0, effective: str = "2026-09-01", *, doc_id: str = "BUL-26-01") -> tuple[dict, dict]:
    pdf = (PROJECT_ROOT / "sample-data" / "pdf-only" / "Bulletin_26-01.pdf").read_bytes()
    manifest = {
        "format": "udl-release/1",
        "document": {"docId": doc_id, "title": "Synthetic Bulletin", "docType": "BULLETIN", "applicability": "ALL",
                     "contentFormat": "pdf", "download": "automatic"},
        "revision": {"number": revision, "label": label_for(effective), "revisionDate": None, "effectiveDate": effective,
                     "publishedAt": None, "state": "in_force", "contentVersion": 1, "compliance": []},
        "previousRevision": None,
        "counts": {"pdfPages": 3},
        "outline": [{"title": "Section 1", "page": 1}],
        "files": {"rendition": "rendition.pdf"},
    }
    return manifest, {"rendition.pdf": pdf}


def build_zip(manifest: dict, files: dict, *, checksums: dict | None = None, extra_entries: list | None = None) -> bytes:
    manifest = copy.deepcopy(manifest)
    if checksums is None:
        checksums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest["sha256"] = checksums
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, data in files.items():
            archive.writestr(name, data)
        for name, data in extra_entries or []:
            archive.writestr(name, data)
    return buffer.getvalue()


def xml_package(*args, **kwargs) -> bytes:
    return build_zip(*xml_files(*args, **kwargs))


class TempStoreMixin:
    """Point UDL_STORE_DIR at a throwaway folder inside the project."""

    def setUp(self):
        super().setUp()
        parent = Path(settings.BASE_DIR) / "udl_store"
        parent.mkdir(exist_ok=True)
        self.store = Path(tempfile.mkdtemp(prefix="test-", dir=parent))
        self.addCleanup(shutil.rmtree, self.store, True)
        override = override_settings(UDL_STORE_DIR=str(self.store), UDL_INTEGRATION_ENABLED=True)
        override.enable()
        self.addCleanup(override.disable)

    def stored_files(self) -> list[str]:
        return sorted(p.relative_to(self.store).as_posix() for p in self.store.rglob("*") if p.is_file())
