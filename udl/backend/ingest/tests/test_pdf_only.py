"""T6: a lone PDF with the details of a PDF-only document becomes a new document and a draft."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import AuditEvent, Document, Revision
from ingest.tests.pdfs import password_protected, png
from ingest.tests.test_upload import NO_MATCH, URL, WOM8

pytestmark = pytest.mark.django_db
BULLETIN = "Bulletin_26-02.pdf"
DETAILS = {"doc_id": "BUL-TEST-1", "title": "Test bulletin", "effective_date": "2026-11-01"}
REQUIRED = ["doc_id", "title", "effective_date"]


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def bulletin(data_dir) -> bytes:
    return (data_dir / "pdf-only" / BULLETIN).read_bytes()


def send(client, data: bytes, name: str = BULLETIN, **details):
    return client.post(URL, {"files": [SimpleUploadedFile(name, data)], **details}, format="multipart")


def test_a_bulletin_with_its_details_becomes_a_draft(sample_set, client_as, bulletin):
    body = send(client_as("alex.rivera"), bulletin, **DETAILS).json()
    assert len(body) == 1 and body[0]["ok"] is True, body
    assert body[0]["message"] == "Accepted as BUL-TEST-1 01 NOV 2026 (draft)."
    revision = Revision.objects.select_related("document", "author").get(pk=body[0]["revision"]["id"])
    assert (revision.pdf_pages, len(revision.outline)) == (9, 12)
    assert (revision.document.format, revision.document.doc_type, revision.document.title) == ("pdf", "BUL", "Test bulletin")
    assert (revision.number, revision.label, revision.status, revision.source) == (1, "Issue 1", "draft", "upload")
    assert revision.effective_date.isoformat() == "2026-11-01" and revision.author.username == "alex.rivera"
    assert revision.nodes.count() == 0
    assert revision.document.ssi is False  # a bulletin
    assert revision.classification == "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE"  # as printed on its first page
    assert AuditEvent.objects.filter(doc_id="BUL-TEST-1", revision_number=1, detail=f"PDF-only document: {BULLETIN}").exists()


def test_every_detail_is_stored(sample_set, client_as, bulletin):
    details = {
        **DETAILS, "doc_type": "FOM", "applicability": "ALL", "owner_department": "Sample Flight Standards",
        "label": "Issue 3", "revision_number": "3", "classification": "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE",
    }
    body = send(client_as("alex.rivera"), bulletin, **details).json()
    revision = Revision.objects.select_related("document__owner_contact").get(pk=body[0]["revision"]["id"])
    assert (revision.number, revision.label, revision.classification) == (3, "Issue 3", details["classification"])
    document = revision.document
    assert (document.doc_type, document.applicability, document.owner_department) == ("FOM", "ALL", "Sample Flight Standards")
    assert document.owner_contact.username == "alex.rivera"  # the department's owner contact
    assert document.ssi is True  # as for an XML manual: FM, FOM and WOM are sensitive security information


def test_a_blank_owner_department_is_the_uploaders(sample_set, client_as, bulletin):
    client = client_as("dana.brooks")
    assert send(client, bulletin, **DETAILS).json()[0]["ok"]
    document = Document.objects.select_related("owner_contact").get(doc_id="BUL-TEST-1")
    assert (document.owner_department, document.owner_contact.username) == ("Sample Technical Publications", "dana.brooks")
    uploads = client.get("/api/ingest/uploads/").json()["uploads"]
    assert ("BUL-TEST-1", 1) in [(r["doc_id"], r["number"]) for r in uploads]  # in the uploader's own list


def test_without_details_the_page_is_asked_for_them(sample_set, client_as, bulletin):
    before = Document.objects.count()
    body = send(client_as("alex.rivera"), bulletin).json()
    assert body[0]["ok"] is False and body[0]["errors"] == [NO_MATCH]
    assert body[0]["needs_details"] is True and body[0]["required"] == REQUIRED
    assert Document.objects.count() == before


def test_a_missing_effective_date_names_the_field_and_its_form(sample_set, client_as, bulletin):
    body = send(client_as("alex.rivera"), bulletin, doc_id="BUL-TEST-1", title="Test bulletin").json()
    assert body[0]["ok"] is False
    assert body[0]["errors"] == ["Effective date: give the date as YYYY-MM-DD, for example 2026-11-01."]
    assert body[0]["needs_details"] is True  # the page keeps the form open
    assert not Document.objects.filter(doc_id="BUL-TEST-1").exists()


def test_each_bad_detail_is_named(sample_set, client_as, bulletin):
    body = send(
        client_as("alex.rivera"), bulletin, doc_id="bul 1", title="", effective_date="1 Nov", doc_type="XYZ", revision_number="two",
    ).json()
    assert body[0]["errors"] == [
        "The document ID bul 1 has characters that are not allowed. Use capital letters, digits and hyphens, for example FM-S100.",
        "Title: give the document's title.",
        "Type: choose FM, FOM, WOM, MEL or BUL.",
        "Effective date: give the date as YYYY-MM-DD, for example 2026-11-01.",
        "Revision number: give a whole number, for example 1.",
    ]


def test_a_document_id_already_in_the_library_is_refused(sample_set, client_as, bulletin):
    body = send(client_as("alex.rivera"), bulletin, **{**DETAILS, "doc_id": "BUL-26-01"}).json()
    assert body[0]["errors"] == ["BUL-26-01 is already in United Document Library. A PDF-only document is created once: choose a new document ID."]
    assert Revision.objects.filter(document__doc_id="BUL-26-01").count() == 1


def test_the_details_go_with_their_pdf_alone(sample_set, client_as, bulletin, data_dir):
    client = client_as("alex.rivera")
    two = client.post(URL, {"files": [SimpleUploadedFile(BULLETIN, bulletin), SimpleUploadedFile("B.pdf", bulletin)], **DETAILS}, format="multipart")
    xml = client.post(URL, {"files": [SimpleUploadedFile(WOM8, (data_dir / "team-test" / WOM8).read_bytes())], **DETAILS}, format="multipart")
    for response in (two, xml):
        assert response.status_code == 400
        assert response.json() == {"files": ["Send a PDF-only document's details with its PDF alone, one document at a time."]}


def test_a_file_that_is_not_a_pdf_is_refused(sample_set, client_as):
    body = send(client_as("alex.rivera"), b"not a pdf", "Notes.pdf", **DETAILS).json()
    assert body[0]["errors"] == ["Notes.pdf could not be read as a PDF. Export it again, with no password, and upload the new file."]
    assert not Document.objects.filter(doc_id="BUL-TEST-1").exists()


def test_only_owners_and_administrators_upload(sample_set, client_as, bulletin):
    response = send(client_as("jordan.chen"), bulletin, **DETAILS)
    assert response.status_code == 403


@pytest.mark.parametrize("make", [lambda pdf: png(), password_protected], ids=["an-image", "password-protected"])
def test_a_file_that_opens_but_is_no_readable_pdf_is_refused(sample_set, client_as, bulletin, make):
    body = send(client_as("alex.rivera"), make(bulletin), **DETAILS).json()
    assert body[0]["errors"] == [f"{BULLETIN} could not be read as a PDF. Export it again, with no password, and upload the new file."]
    assert not Document.objects.filter(doc_id="BUL-TEST-1").exists()
