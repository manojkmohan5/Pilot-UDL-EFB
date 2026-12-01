"""T2: POST /api/ingest/upload/ stores one or many XML and PDF files, each on its own.

Decisions taken for the Technical Lead's review (see the T2 Record): a file the uploader may
not add is refused in its own result (HTTP 200 for the list), like any other refused file; an
existing PDF rendition is never replaced; a PDF matches exactly `<docId>_Rev<n>.pdf` or the
stem of an XML file in the same upload, and never an older revision when that XML was refused.
"""
import logging

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core import fltpub, permissions
from core.models import AuditEvent, Block, Document, Node, Revision
from ingest import intake, views
from ingest.tests.pdfs import bookmarks_for, pdf_with_outline, rendition_of
from ingest.tests.test_check import MISMATCHED_OWNER, NOT_WOM_OWNER, wom_rev8_meta

URL = "/api/ingest/upload/"
WOM8 = "WOM_Rev8_team-test.xml"
NO_MATCH = (
    "No XML revision matches this PDF. Upload it with its XML file, name it after its revision "
    "(for example FM-S100_Rev4.pdf), or give the details of a PDF-only document."
)
INTERNAL = (
    "United Document Library could not store this file because of an internal error. Nothing from it was kept, "
    "and the details are in the server log. Upload it again; if it fails again, tell an administrator."
)


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    """Uploaded files go to a temporary folder, never into the repository."""
    settings.MEDIA_ROOT = tmp_path / "media"
    return settings.MEDIA_ROOT


def stored_files(media) -> list[str]:
    return sorted(p.relative_to(media).as_posix() for p in media.rglob("*") if p.is_file()) if media.exists() else []


def upload(client, *files: tuple[str, bytes]):
    parts = [SimpleUploadedFile(name, data) for name, data in files]
    return client.post(URL, {"files": parts}, format="multipart")


def snapshot():
    return tuple(m.objects.count() for m in (Document, Revision, Node, Block, AuditEvent))


@pytest.fixture
def wom8(data_dir):
    return (data_dir / "team-test" / WOM8).read_bytes()


@pytest.fixture
def fom13(data_dir):
    return (data_dir / "team-test" / "FOM_Rev13_team-test.xml").read_bytes()


# XML: a new draft revision, filled in from <meta>


def test_an_owner_uploads_a_new_revision_of_their_document(sample_set, client_as, users, media, wom8):
    response = upload(client_as("dana.brooks"), (WOM8, wom8))
    assert response.status_code == 200
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert response.json() == [{
        "file": WOM8, "kind": "xml", "ok": True, "message": "Accepted as WOM 15 DEC 2026 (draft).", "errors": [], "warnings": [],
        "revision": {"id": revision.pk, "doc_id": "WOM", "number": 8, "label": "15 DEC 2026", "state": "draft"},
    }]
    parsed = fltpub.parse(wom8)
    assert revision.status == "draft" and revision.source == "upload" and revision.author == users["dana.brooks"]
    assert str(revision.revision_date) == parsed.meta["revisionDate"]
    assert str(revision.effective_date) == parsed.meta["effectiveDate"]
    assert revision.change_summary == parsed.meta["changeSummary"]
    assert revision.classification == parsed.meta["classification"]
    assert revision.counts["topics"] == parsed.counts["topics"]
    assert revision.nodes.count() == len(parsed.nodes)
    assert [n.node_id for n in revision.nodes.order_by("position")] == [n.id for n in parsed.nodes]  # ids as written
    assert stored_files(media) == [revision.xml_file.name] and revision.xml_file.name.endswith(WOM8)
    events = AuditEvent.objects.filter(doc_id="WOM", revision_number=8)
    assert [(e.action, e.actor, e.detail) for e in events] == [("Uploaded", users["dana.brooks"], WOM8)]


def test_an_administrator_may_upload_a_revision_of_any_document(sample_set, client_as, wom8):
    assert upload(client_as("priya.nair"), (WOM8, wom8)).json()[0]["ok"] is True


def test_a_new_document_gets_its_departments_owner_contact(sample_set, client_as, users, data_dir):
    """WOM-NEW is owned by Sample Technical Publications, whose documents' owner contact is Dana."""
    body = upload(client_as("priya.nair"), ("WOM-NEW_Rev8.xml", wom_rev8_meta(data_dir, docId="WOM-NEW"))).json()
    assert body[0]["ok"] is True, body
    document = Document.objects.get(doc_id="WOM-NEW")
    assert document.owner_contact == users["dana.brooks"]
    assert (document.format, document.doc_type, document.ssi) == ("xml", "WOM", True)
    assert (document.title, document.owner_department) == ("Sample Worldwide Operations Manual", "Sample Technical Publications")


def test_a_new_document_in_a_department_with_no_documents_is_owned_by_its_uploader(sample_set, client_as, users, data_dir):
    data = wom_rev8_meta(data_dir, docId="ALEX-NEW", owner="Sample New Department")
    assert upload(client_as("alex.rivera"), ("ALEX-NEW_Rev8.xml", data)).json()[0]["ok"] is True
    assert Document.objects.get(doc_id="ALEX-NEW").owner_contact == users["alex.rivera"]


# XML: refusals store nothing


def test_a_duplicate_revision_is_refused_and_nothing_is_stored(sample_set, client_as, media, data_dir):
    before = snapshot()
    body = upload(client_as("alex.rivera"), ("FM-S100_Rev2.xml", (data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes())).json()
    assert body[0]["ok"] is False and body[0]["message"] == "Refused." and body[0]["revision"] is None
    assert len(body[0]["errors"]) == 1 and "FM-S100 15 JUL 2026 is already in United Document Library" in body[0]["errors"][0]
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize(
    "name, make, user, expected",
    [
        ("broken_missing-node-id.xml", lambda d: (d / "team-test" / "broken_missing-node-id.xml").read_bytes(), "dana.brooks", "has no id"),
        ("broken_wrong-namespace.xml", lambda d: (d / "team-test" / "broken_wrong-namespace.xml").read_bytes(), "dana.brooks", "xmlns"),
        ("bad-id.xml", lambda d: wom_rev8_meta(d, docId="WOM/8"), "dana.brooks", "has characters that are not allowed"),
        ("BUL-26-01_Rev2.xml", lambda d: wom_rev8_meta(d, docId="BUL-26-01", revision="2"), "priya.nair", "is a PDF-only document"),
        ("long-title.xml", lambda d: wom_rev8_meta(d, docId="WOM-NEW", title="T" * 301), "dana.brooks", "<title> is 301 characters long"),
    ],
    ids=["missing-node-id", "wrong-namespace", "invalid-document-id", "pdf-only-document", "title-too-long"],
)
def test_a_file_that_fails_the_checks_is_refused_and_nothing_is_stored(sample_set, client_as, media, data_dir, name, make, user, expected):
    before = snapshot()
    body = upload(client_as(user), (name, make(data_dir))).json()
    assert body[0]["ok"] is False and body[0]["revision"] is None
    assert any(expected in e for e in body[0]["errors"]), body[0]["errors"]
    assert snapshot() == before and stored_files(media) == []


# Ownership: refused for that file only (HTTP 200 for the list)


def test_an_owner_may_not_add_a_revision_of_another_departments_document(sample_set, client_as, media, wom8):
    before = snapshot()
    response = upload(client_as("alex.rivera"), (WOM8, wom8))
    assert response.status_code == 200
    assert response.json() == [{"file": WOM8, "kind": "xml", "ok": False, "message": "Refused.", "errors": [NOT_WOM_OWNER], "warnings": [], "revision": None}]
    assert snapshot() == before and stored_files(media) == []


def test_a_refused_file_does_not_stop_an_allowed_one(sample_set, client_as, data_dir, wom8):
    body = upload(
        client_as("alex.rivera"), (WOM8, wom8), ("ALEX-NEW_Rev8.xml", wom_rev8_meta(data_dir, docId="ALEX-NEW", owner="Sample Flight Standards"))
    ).json()
    assert [(r["file"], r["ok"]) for r in body] == [(WOM8, False), ("ALEX-NEW_Rev8.xml", True)]
    assert Revision.objects.filter(document__doc_id="ALEX-NEW", number=8).exists()
    assert not Revision.objects.filter(document__doc_id="WOM", number=8).exists()


def test_a_reviewer_may_not_upload_at_all(sample_set, client_as, users, wom8):
    before = snapshot()
    response = upload(client_as("jordan.chen"), (WOM8, wom8))
    assert response.status_code == 403
    assert response.json()["detail"] == permissions.can_upload(users["jordan.chen"]).why
    assert snapshot() == before


# Several files: one result each, in the order sent


def test_three_files_give_three_results_in_order(sample_set, client_as, data_dir, wom8):
    files = [(WOM8, wom8)] + [(n, (data_dir / "team-test" / n).read_bytes()) for n in ("broken_missing-node-id.xml", "broken_wrong-namespace.xml")]
    body = upload(client_as("dana.brooks"), *files).json()
    assert [(r["file"], r["ok"]) for r in body] == [(WOM8, True), ("broken_missing-node-id.xml", False), ("broken_wrong-namespace.xml", False)]
    assert Revision.objects.filter(document__doc_id="WOM", number=8).count() == 1


def test_a_request_without_files_asks_for_them(client_as):
    response = client_as("dana.brooks").post(URL, {}, format="multipart")
    assert response.status_code == 400
    assert response.json() == {"files": ["Choose one or more XML or PDF files to upload."]}


def test_a_file_that_is_neither_xml_nor_pdf_is_refused_on_its_own(sample_set, client_as, wom8):
    body = upload(client_as("dana.brooks"), ("notes.txt", b"hello"), (WOM8, wom8)).json()
    assert body[0] == {
        "file": "notes.txt", "kind": "other", "ok": False, "message": "Refused.",
        "errors": ["notes.txt is not an XML or PDF file. Upload manuals as .xml and their renditions as .pdf."], "warnings": [],
        "revision": None,
    }
    assert body[1]["ok"] is True


# Size: every file is measured before it is read


def test_an_oversized_file_is_refused_before_it_is_read(sample_set, client_as, monkeypatch, wom8):
    limit_mb = -(-len(wom8) // 2**20)  # the smallest whole number of MB that WOM Rev 8 fits in
    monkeypatch.setattr(views, "MAX_FILE_BYTES", limit_mb * 2**20)  # so the test needs no 64 MB file
    checked = []
    real = intake.check_xml_parsed
    monkeypatch.setattr(intake, "check_xml_parsed", lambda data, name: checked.append(name) or real(data, name))
    big = b"x" * (limit_mb * 2**20 + 1)
    body = upload(client_as("dana.brooks"), ("big.xml", big), (WOM8, wom8), ("big.pdf", big)).json()
    for result in (body[0], body[2]):
        assert result["ok"] is False and result["errors"] == [f"{result['file']} is {limit_mb + 1} MB; the limit is {limit_mb} MB."]
    assert body[1]["ok"] is True
    assert checked == [WOM8]  # the oversized XML was never read into the checks


# Storage safety: one file's failure leaves nothing of that file and does not touch the others


def test_a_failure_while_storing_rolls_back_that_file_only(sample_set, client_as, data_dir, media, monkeypatch, caplog, wom8):
    real = intake.store_content

    def store_or_fail(revision, parsed):
        if revision.document.doc_id == "WOM-NEW":
            raise RuntimeError("simulated storage failure")
        return real(revision, parsed)

    monkeypatch.setattr(intake, "store_content", store_or_fail)
    before = snapshot()
    with caplog.at_level(logging.ERROR, logger="ingest.views"):
        body = upload(client_as("dana.brooks"), (WOM8, wom8), ("WOM-NEW_Rev8.xml", wom_rev8_meta(data_dir, docId="WOM-NEW"))).json()
    assert body[0]["ok"] is True
    assert body[1] == {
        "file": "WOM-NEW_Rev8.xml", "kind": "xml", "ok": False, "message": "Refused.", "errors": [INTERNAL], "warnings": [], "revision": None,
    }
    assert not Document.objects.filter(doc_id="WOM-NEW").exists()
    assert not AuditEvent.objects.filter(doc_id="WOM-NEW").exists()
    wom = Revision.objects.get(document__doc_id="WOM", number=8)
    added_nodes = wom.nodes.count()
    assert snapshot() == (before[0], before[1] + 1, before[2] + added_nodes, before[3] + wom.blocks.count(), before[4] + 1)
    assert stored_files(media) == [wom.xml_file.name]  # the failed file's XML was removed again
    assert any("WOM-NEW_Rev8.xml" in r.getMessage() and r.exc_info for r in caplog.records)  # diagnosable


def test_a_duplicate_created_at_the_same_moment_is_refused_cleanly(sample_set, client_as, media, monkeypatch, wom8):
    """Another upload stores WOM Rev 8 between this upload's checks and its write."""
    real = intake.check_xml_parsed

    def check_then_race(data, name):
        result = real(data, name)
        Revision.objects.create(document=Document.objects.get(doc_id="WOM"), number=8)
        return result

    monkeypatch.setattr(intake, "check_xml_parsed", check_then_race)
    body = upload(client_as("dana.brooks"), (WOM8, wom8)).json()
    assert body[0]["ok"] is False
    assert body[0]["errors"] == ["WOM Rev 8 is already in United Document Library (Draft). Upload a newer revision, with a higher <revision> number."]
    assert Revision.objects.filter(document__doc_id="WOM", number=8).count() == 1  # only the other upload's
    assert not AuditEvent.objects.filter(doc_id="WOM", revision_number=8).exists()
    assert stored_files(media) == []


@pytest.mark.parametrize(
    "user, made, expected",
    [
        ("alex.rivera", {"owner_department": "Sample Technical Publications", "owner_contact_id": "dana.brooks"},
         "Only the owner contact for Sample Technical Publications or an administrator can add a revision of RACE-DOC."),
        ("priya.nair", {"format": "pdf"},
         "RACE-DOC is a PDF-only document. Upload its PDF, or use a different document ID for an XML manual."),
        ("priya.nair", {"doc_id": "race-doc"},
         "The document ID is RACE-DOC, but race-doc is already in the library. Use the exact spelling."),
    ],
    ids=["someone-elses-document", "a-pdf-only-document", "a-case-only-twin"],
)
def test_a_document_created_by_someone_else_after_the_checks_is_checked_again(
    sample_set, client_as, users, data_dir, media, monkeypatch, user, made, expected
):
    """RACE-DOC is new when the checks and the owner check run; another upload creates it in the
    moment after them, before this one writes."""
    real = intake.owner_refusal

    def owner_check_then_race(user, doc_id):
        refusal = real(user, doc_id)
        fields = {"doc_id": "RACE-DOC", **{k: (users[v].pk if k == "owner_contact_id" else v) for k, v in made.items()}}
        Document.objects.create(title="Created by another upload", doc_type="WOM", **fields)
        return refusal

    monkeypatch.setattr(intake, "owner_refusal", owner_check_then_race)
    body = upload(client_as(user), ("RACE-DOC_Rev8.xml", wom_rev8_meta(data_dir, docId="RACE-DOC"))).json()
    assert body[0]["ok"] is False and body[0]["errors"] == [expected]
    assert not Document.objects.filter(doc_id="RACE-DOC", revisions__isnull=False).exists()
    assert not AuditEvent.objects.filter(doc_id__iexact="RACE-DOC").exists() and stored_files(media) == []
    if made.get("doc_id") == "race-doc":
        assert not Document.objects.filter(doc_id="RACE-DOC").exists()  # no second, case-only twin


# PDF renditions


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"pdf_file": "pdf/attached-meanwhile.pdf"}, "FOM 15 NOV 2026 is in review and already has a PDF rendition. Withdraw it from review to replace the PDF."),
        ({"status": "approved"}, "FOM 15 NOV 2026 is approved; a PDF can only be added to a draft or a revision in review."),
    ],
    ids=["pdf-attached-meanwhile", "approved-meanwhile"],
)
def test_a_revision_that_changes_while_a_pdf_is_checked_is_checked_again(
    sample_set, client_as, media, monkeypatch, fom13, change, expected
):
    real = intake.pdf_target

    def target_then_change(stem, *, user):
        revision = real(stem, user=user)
        Revision.objects.filter(pk=revision.pk).update(**change)  # another request, after the lookup
        return revision

    monkeypatch.setattr(intake, "pdf_target", target_then_change)
    events = AuditEvent.objects.count()
    body = upload(client_as("alex.rivera"), ("FOM_Rev13.pdf", rendition_of(fom13))).json()
    assert body[0]["ok"] is False and body[0]["errors"] == [expected]
    stored = Revision.objects.get(document__doc_id="FOM", number=13)
    assert stored.pdf_file.name == change.get("pdf_file", "")  # not overwritten, not added
    assert AuditEvent.objects.count() == events and stored_files(media) == []


def test_bookmarks_are_checked_again_when_the_pdf_is_attached(sample_set, client_as, media, monkeypatch, fom13):
    """The first bookmark check passes, then a topic changes before the PDF is attached (a draft's
    topics can still be edited): the PDF is refused and nothing is kept."""
    titles = bookmarks_for(fom13)
    first_topic = next(n for n in fltpub.parse(fom13).nodes if n.kind == "topic")
    titles.remove(f"{first_topic.number} {first_topic.title}")
    real, calls = intake._missing_bookmarks, []

    def passes_first_time(revision, outline):
        calls.append(1)
        return None if len(calls) == 1 else real(revision, outline)

    monkeypatch.setattr(intake, "_missing_bookmarks", passes_first_time)
    events = AuditEvent.objects.count()
    body = upload(client_as("alex.rivera"), ("FOM_Rev13.pdf", pdf_with_outline(titles))).json()
    assert body[0]["ok"] is False and body[0]["errors"][0].startswith("The PDF bookmarks do not match the XML: 1 topic")
    assert not Revision.objects.get(document__doc_id="FOM", number=13).pdf_file
    assert AuditEvent.objects.count() == events and stored_files(media) == []


def test_two_xml_files_with_the_same_name_leave_their_pdf_unmatched(sample_set, client_as, data_dir, wom8):
    """Folders are not sent, so two different manuals can arrive as manual.xml."""
    body = upload(
        client_as("dana.brooks"), ("manual.xml", wom8), ("manual.xml", wom_rev8_meta(data_dir, docId="WOM-NEW")),
        ("manual.pdf", rendition_of(wom8)),
    ).json()
    assert [r["ok"] for r in body] == [True, True, False]
    assert body[2]["errors"] == ["Two XML files in this upload are named manual.xml, so this PDF cannot be matched. Rename them and upload again."]
    assert not Revision.objects.filter(pdf_file__gt="", document__doc_id__in=["WOM", "WOM-NEW"], number=8).exists()


def test_an_xml_file_and_its_pdf_in_one_upload(sample_set, client_as, users, wom8):
    pdf_name = "WOM_Rev8_team-test.pdf"
    body = upload(client_as("dana.brooks"), (pdf_name, rendition_of(wom8)), (WOM8, wom8)).json()  # PDF sent first
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert [(r["file"], r["kind"], r["ok"]) for r in body] == [(pdf_name, "pdf", True), (WOM8, "xml", True)]
    assert body[0]["message"] == "Attached as the PDF rendition of WOM 15 DEC 2026."
    assert body[0]["revision"] == body[1]["revision"]
    assert revision.pdf_file.name.endswith(pdf_name) and revision.pdf_pages == 1
    assert set(revision.nodes.values_list("pdf_page", flat=True)) == {1}
    events = AuditEvent.objects.filter(doc_id="WOM", revision_number=8).order_by("id")
    assert [(e.action, e.actor, e.detail) for e in events] == [
        ("Uploaded", users["dana.brooks"], WOM8), ("Uploaded", users["dana.brooks"], f"PDF rendition: {pdf_name}"),
    ]


@pytest.mark.parametrize("user", ["alex.rivera", "priya.nair"])  # FOM's owner contact; an administrator
def test_a_pdf_alone_attaches_to_an_existing_revision_in_review(sample_set, client_as, users, fom13, user):
    body = upload(client_as(user), ("FOM_Rev13.pdf", rendition_of(fom13))).json()
    assert body[0]["ok"] is True and body[0]["message"] == "Attached as the PDF rendition of FOM 15 NOV 2026."
    revision = Revision.objects.get(document__doc_id="FOM", number=13)
    assert revision.status == "review" and revision.pdf_file
    assert AuditEvent.objects.filter(doc_id="FOM", revision_number=13, detail="PDF rendition: FOM_Rev13.pdf", actor=users[user]).exists()


def test_a_pdf_for_another_departments_revision_is_refused(sample_set, client_as, media, fom13):
    before = snapshot()
    body = upload(client_as("dana.brooks"), ("FOM_Rev13.pdf", rendition_of(fom13))).json()
    assert body[0]["ok"] is False
    assert body[0]["errors"] == ["Only the owner contact for Sample Flight Standards or an administrator can attach a PDF to FOM 15 NOV 2026."]
    assert not Revision.objects.get(document__doc_id="FOM", number=13).pdf_file
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("name", ["Bulletin_26-02.pdf", "WOM_Rev99.pdf", "fom_Rev13.pdf", "FOM_Rev13 (1).pdf", "FOM_rev13.pdf"])
def test_a_pdf_with_no_matching_revision_is_refused(sample_set, client_as, data_dir, media, name):
    data = (data_dir / "pdf-only" / "Bulletin_26-02.pdf").read_bytes()
    before = snapshot()
    body = upload(client_as("alex.rivera"), (name, data)).json()
    assert body[0]["ok"] is False and body[0]["errors"] == [NO_MATCH]
    assert body[0]["needs_details"] is True and body[0]["required"] == ["doc_id", "title", "effective_date"]  # T6
    assert snapshot() == before and stored_files(media) == []


def test_a_pdf_for_a_released_revision_is_refused(sample_set, client_as, data_dir):
    body = upload(client_as("alex.rivera"), ("FM-S100_Rev2.pdf", pdf_with_outline(["x"]))).json()
    assert body[0]["errors"] == ["A released revision never changes. Publish a new revision instead."]


def test_a_pdf_whose_bookmarks_do_not_match_is_refused_and_not_stored(sample_set, client_as, media, fom13):
    titles = bookmarks_for(fom13)
    first_topic = next(n for n in fltpub.parse(fom13).nodes if n.kind == "topic")
    titles.remove(f"{first_topic.number} {first_topic.title}")
    before = snapshot()
    body = upload(client_as("alex.rivera"), ("FOM_Rev13.pdf", pdf_with_outline(titles))).json()
    assert body[0]["errors"] == [
        f"The PDF bookmarks do not match the XML: 1 topic has no bookmark (first: {first_topic.number} {first_topic.title}). "
        "Export the PDF from the same XML revision."
    ]
    assert not Revision.objects.get(document__doc_id="FOM", number=13).pdf_file
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("data", [b"this is not a PDF", b""], ids=["not-a-pdf", "empty"])
def test_a_file_that_is_not_really_a_pdf_is_refused(sample_set, client_as, media, data):
    body = upload(client_as("alex.rivera"), ("FOM_Rev13.pdf", data)).json()
    assert body[0]["ok"] is False
    assert body[0]["errors"] == ["FOM_Rev13.pdf could not be read as a PDF. Export it again, with no password, and upload the new file."]
    assert not Revision.objects.get(document__doc_id="FOM", number=13).pdf_file and stored_files(media) == []


def test_an_existing_pdf_rendition_is_never_replaced(sample_set, client_as, media, fom13):
    client = client_as("alex.rivera")
    assert upload(client, ("FOM_Rev13.pdf", rendition_of(fom13))).json()[0]["ok"] is True
    revision = Revision.objects.get(document__doc_id="FOM", number=13)
    kept, files, events = revision.pdf_file.name, stored_files(media), AuditEvent.objects.count()
    body = upload(client, ("FOM_Rev13.pdf", rendition_of(fom13))).json()
    assert body[0]["errors"] == ["FOM 15 NOV 2026 is in review and already has a PDF rendition. Withdraw it from review to replace the PDF."]
    assert "replace" not in body[0]  # in review: withdraw first
    revision.refresh_from_db()
    assert revision.pdf_file.name == kept and stored_files(media) == files and AuditEvent.objects.count() == events


def test_a_drafts_existing_pdf_is_kept_and_the_page_is_offered_a_replacement(sample_set, client_as, media, wom8):
    """T2 never replaces a rendition; for a draft it names the revision so the page can offer T5."""
    client = client_as("dana.brooks")
    first = upload(client, (WOM8, wom8), ("WOM_Rev8_team-test.pdf", rendition_of(wom8))).json()
    assert [r["ok"] for r in first] == [True, True]
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    kept = revision.pdf_file.name
    body = upload(client, ("WOM_Rev8.pdf", rendition_of(wom8))).json()
    assert body[0]["ok"] is False
    assert body[0]["errors"] == ["WOM 15 DEC 2026 already has a PDF rendition, so this upload did not change it. Choose Replace PDF to swap it."]
    assert body[0]["replace"] == {"revision": revision.pk, "name": "WOM 15 DEC 2026"}
    revision.refresh_from_db()
    assert revision.pdf_file.name == kept


def test_a_pdf_goes_to_the_draft_stored_from_its_name_even_if_a_second_copy_was_refused(sample_set, client_as, wom8):
    body = upload(client_as("dana.brooks"), (WOM8, wom8), (WOM8, wom8), ("WOM_Rev8_team-test.pdf", rendition_of(wom8))).json()
    assert [r["ok"] for r in body] == [True, False, True]  # the second copy is a duplicate
    assert Revision.objects.get(document__doc_id="WOM", number=8).pdf_file


def test_a_pdf_is_not_attached_to_an_older_revision_when_its_xml_was_refused(sample_set, client_as, data_dir, media, fom13):
    """FOM_Rev13.xml here is broken, so FOM_Rev13.pdf must not fall back to the stored FOM 15 NOV 2026."""
    broken = (data_dir / "team-test" / "broken_missing-node-id.xml").read_bytes()
    body = upload(client_as("alex.rivera"), ("FOM_Rev13.xml", broken), ("FOM_Rev13.pdf", rendition_of(fom13))).json()
    assert [r["ok"] for r in body] == [False, False]
    assert body[1]["errors"] == ["FOM_Rev13.xml in this upload was refused, so this PDF was not attached. Fix the XML and upload both again."]
    assert not Revision.objects.get(document__doc_id="FOM", number=13).pdf_file and stored_files(media) == []


def test_the_checks_warnings_come_back_with_the_result(sample_set, client_as, data_dir):
    """Uploading without Check first still tells the owner that the file's owner was not used."""
    mismatched = wom_rev8_meta(data_dir, owner="Sample Flight Standards")
    body = upload(client_as("dana.brooks"), ("WOM_Rev8.xml", mismatched)).json()
    assert body[0]["ok"] is True
    assert body[0]["warnings"] == [MISMATCHED_OWNER.format(file="Sample Flight Standards", library="Sample Technical Publications")]
    assert upload(client_as("dana.brooks"), ("other.txt", b"x")).json()[0]["warnings"] == []
