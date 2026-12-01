"""T5: the release package, its route and the export command."""
import hashlib
import io
import json
import time
import zipfile

import pymupdf
import pytest
from django.core.management import CommandError, call_command

from core.audit import Action
from core.models import AuditEvent, Document, Revision
from release.package import package_name
from review.compare import changes_record

from . import rev

pytestmark = pytest.mark.django_db

MANIFEST_KEYS = {"format", "document", "revision", "previousRevision", "counts", "files", "source", "sha256"}


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def download(client, revision):
    return client.get(f"/api/public/revisions/{revision.pk}/package.zip", HTTP_ACCEPT="application/zip")


def test_the_fm_s100_rev_3_package(efb):
    rev3 = rev("FM-S100", 3)
    started = time.perf_counter()
    r = download(efb, rev3)
    took = time.perf_counter() - started
    assert r.status_code == 200
    assert r["Content-Type"] == "application/zip"
    assert r["Content-Disposition"] == 'attachment; filename="FM-S100_2026-12-01.package.zip"'
    assert took < 10, f"building the package took {took:.1f} s"

    files = unzip(r.content)
    assert list(files) == ["manifest.json", "nodes.json", "changes.json", "content.xml", "rendition.pdf"]
    manifest = json.loads(files["manifest.json"])
    assert set(manifest) == MANIFEST_KEYS
    assert manifest["format"] == "udl-release/1"
    assert manifest["document"] == {
        "docId": "FM-S100", "title": "Sample Flight Manual - SAMPLE-100", "docType": "FM",
        "applicability": "SAMPLE-100", "ownerDepartment": "Sample Flight Standards", "contentFormat": "xml",
        "download": "automatic",
    }
    assert set(manifest["revision"]) == {
        "number", "label", "revisionDate", "effectiveDate", "publishedAt", "state", "contentVersion", "changeSummary", "classification",
        "compliance",
    }
    assert manifest["revision"]["compliance"] == []  # the client's files carry no compliance tags
    assert (manifest["revision"]["effectiveDate"], manifest["revision"]["state"]) == ("2026-12-01", "scheduled")
    assert manifest["previousRevision"] == {"number": 2, "effectiveDate": "2026-07-15"}
    assert manifest["counts"] == {**rev3.counts, "pdfPages": 1083}
    assert manifest["files"] == {"nodes": "nodes.json", "changes": "changes.json", "content": "content.xml", "rendition": "rendition.pdf"}
    assert manifest["sha256"] == {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name != "manifest.json"}

    nodes = json.loads(files["nodes.json"])
    assert sum(len(s["topics"]) for c in nodes["chapters"] for s in c["sections"]) == 1193
    with rev3.xml_file.open("rb") as stored:
        assert files["content.xml"] == stored.read()
    assert pymupdf.open(stream=files["rendition.pdf"], filetype="pdf").page_count == 1083
    assert json.loads(files["changes.json"]) == changes_record(rev("FM-S100", 2), rev3)

    event = AuditEvent.objects.filter(action=Action.EXPORTED).first()
    assert (event.doc_id, event.revision_number) == ("FM-S100", 3)
    assert event.detail.startswith("FM-S100_2026-12-01.package.zip (via Pilot EFB test")


def test_a_first_release_has_no_change_record(efb):
    files = unzip(download(efb, rev("FM-S100", 0)).content)
    assert list(files) == ["manifest.json", "nodes.json", "content.xml", "rendition.pdf"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["previousRevision"] is None and manifest["files"]["changes"] is None
    assert set(manifest["sha256"]) == {"nodes.json", "content.xml", "rendition.pdf"}


def test_a_pdf_only_bulletin_carries_its_outline(efb):
    bulletin = rev("BUL-26-01", 1)
    r = download(efb, bulletin)
    assert r["Content-Disposition"] == 'attachment; filename="BUL-26-01_2026-09-01.package.zip"'
    files = unzip(r.content)
    assert list(files) == ["manifest.json", "rendition.pdf"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["document"]["contentFormat"] == "pdf"
    assert manifest["files"] == {"nodes": None, "changes": None, "content": None, "rendition": "rendition.pdf"}
    assert manifest["outline"] == bulletin.outline and manifest["outline"][0] == {"title": "Section 1", "page": 1}


def test_a_revision_without_a_pdf_has_no_rendition(efb, publish, fom13):
    """FOM 15 NOV 2026, the team's test revision, was written as XML only."""
    publish(fom13, "2026-11-15")
    files = unzip(download(efb, rev("FOM", 13)).content)
    assert list(files) == ["manifest.json", "nodes.json", "changes.json", "content.xml"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["files"]["rendition"] is None and manifest["counts"]["pdfPages"] == 0
    assert manifest["revision"]["publishedAt"].endswith("Z") and manifest["previousRevision"]["number"] == 12
    topics = [t for c in json.loads(files["nodes.json"])["chapters"] for s in c["sections"] for t in s["topics"]]
    assert topics and all(t["pdfPage"] is None for t in topics)


def test_a_package_name_is_safe_in_a_header_and_on_a_disk():
    odd = Revision(document=Document(doc_id='A"/..\\B'), number=1)
    name = package_name(odd)
    assert name == "A__.._B_Rev1.package.zip"  # one file name: no quote, no slash, no backslash
    assert not {'"', "/", "\\"} & set(name)


def test_a_missing_stored_file_is_a_404_not_a_500(efb):
    rev0 = rev("FM-S100", 0)
    Revision.objects.filter(pk=rev0.pk).update(xml_file="xml/not-there.xml")
    r = download(efb, rev0)
    assert r.status_code == 404 and r.json()["detail"] == "A stored file of FM-S100 15 JAN 2026 is missing on the server."


def test_the_export_command_writes_the_package(sample_set, tmp_path):
    out = tmp_path / "handoff"
    call_command("export_release", "FM-S100", "2", "--out", str(out))
    files = unzip((out / "FM-S100_2026-07-15.package.zip").read_bytes())
    assert json.loads(files["manifest.json"])["revision"]["number"] == 2
    assert AuditEvent.objects.filter(action=Action.EXPORTED, detail="FM-S100_2026-07-15.package.zip written by export_release").exists()
    with pytest.raises(CommandError, match="FOM has no released revision 13"):
        call_command("export_release", "FOM", "13", "--out", str(out))
