"""T5: POST /api/ingest/revisions/{id}/pdf/ adds or replaces the PDF rendition of a draft."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from core.models import AuditEvent, Document, Revision, User
from ingest.tests.pdfs import bookmarks_for, password_protected, pdf_with_bookmarks, pdf_with_outline, png, rendition_of
from ingest.tests.test_upload import WOM8, upload

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    return settings.MEDIA_ROOT


def attach(client, revision_id: int, name: str, data: bytes):
    return client.post(f"/api/ingest/revisions/{revision_id}/pdf/", {"file": SimpleUploadedFile(name, data)}, format="multipart")


@pytest.fixture
def draft(sample_set, client_as, data_dir):
    """WOM 15 DEC 2026 uploaded by Dana, its owner contact: a draft without a PDF, and its XML."""
    xml = (data_dir / "team-test" / WOM8).read_bytes()
    body = upload(client_as("dana.brooks"), (WOM8, xml)).json()
    assert body[0]["ok"], body
    return Revision.objects.get(pk=body[0]["revision"]["id"]), xml


def test_a_pdf_whose_bookmarks_match_is_attached_to_every_node(client_as, draft):
    revision, xml = draft
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert response.status_code == 200, response.json()
    assert response.json()["has_pdf"] is True and response.json()["id"] == revision.pk
    assert set(revision.nodes.values_list("pdf_page", flat=True)) == {1}
    assert AuditEvent.objects.filter(doc_id="WOM", revision_number=8, detail="PDF rendition added: WOM_Rev8.pdf").exists()


def test_a_drafts_pdf_is_replaced_and_the_previous_file_kept(client_as, draft, media):
    revision, xml = draft
    dana = client_as("dana.brooks")
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200
    first = Revision.objects.get(pk=revision.pk).pdf_file.name
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200
    second = Revision.objects.get(pk=revision.pk).pdf_file.name
    assert second != first
    assert (media / first).exists() and (media / second).exists()  # the audit row is the record of the swap
    assert AuditEvent.objects.filter(doc_id="WOM", revision_number=8, detail="PDF rendition replaced: WOM_Rev8.pdf").exists()


def test_a_pdf_whose_bookmarks_do_not_match_is_refused_and_nothing_changes(client_as, draft, media):
    revision, _ = draft
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", pdf_with_outline([]))
    assert response.status_code == 400
    assert response.json()["file"][0].startswith("The PDF bookmarks do not match the XML:")
    assert not Revision.objects.get(pk=revision.pk).pdf_file
    assert not (media / "pdf").exists() or not any((media / "pdf").iterdir())


def test_a_released_revision_never_changes(client_as, sample_set):
    released = Revision.objects.get(document__doc_id="FM-S100", number=2)
    response = attach(client_as("alex.rivera"), released.pk, "FM-S100_Rev2.pdf", pdf_with_outline(["x"]))
    assert response.status_code == 403
    assert response.json()["detail"] == "A released revision never changes. Publish a new revision instead."


def test_only_the_owner_contact_or_an_administrator_attaches(client_as, draft):
    revision, xml = draft
    refused = attach(client_as("alex.rivera"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert refused.status_code == 403
    assert refused.json()["detail"] == (
        "Only the owner contact for Sample Technical Publications or an administrator can attach a PDF to WOM 15 DEC 2026."
    )
    assert attach(client_as("priya.nair"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200


def test_a_revision_in_review_keeps_its_pdf_until_it_is_withdrawn(client_as, draft):
    revision, xml = draft
    dana = client_as("dana.brooks")
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200
    Revision.objects.filter(pk=revision.pk).update(status=Revision.Status.REVIEW)
    response = attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert response.status_code == 403
    assert response.json()["detail"] == "WOM 15 DEC 2026 is in review and already has a PDF rendition. Withdraw it from review to replace the PDF."
    Revision.objects.filter(pk=revision.pk).update(status=Revision.Status.DRAFT)  # withdrawn
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200


def test_an_approved_revision_takes_no_pdf(client_as, draft):
    revision, xml = draft
    Revision.objects.filter(pk=revision.pk).update(status=Revision.Status.APPROVED)
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert response.status_code == 403 and "is approved" in response.json()["detail"]


def test_the_file_must_be_a_readable_pdf(client_as, draft):
    revision, _ = draft
    dana = client_as("dana.brooks")
    assert dana.post(f"/api/ingest/revisions/{revision.pk}/pdf/", {}, format="multipart").json() == {
        "file": ["Choose the PDF rendition to attach."]
    }
    assert attach(dana, revision.pk, "notes.txt", b"hello").json() == {
        "file": ["notes.txt is not a PDF file. Choose the revision's PDF rendition (.pdf)."]
    }
    garbage = attach(dana, revision.pk, "WOM_Rev8.pdf", b"not a pdf")
    assert garbage.status_code == 400
    assert garbage.json() == {"file": ["WOM_Rev8.pdf could not be read as a PDF. Export it again, with no password, and upload the new file."]}


def test_an_unknown_revision_is_404(client_as, sample_set):
    assert attach(client_as("priya.nair"), 999999, "x.pdf", pdf_with_outline(["x"])).status_code == 404


def test_a_revision_in_review_without_a_pdf_takes_one(client_as, draft):
    revision, xml = draft
    Revision.objects.filter(pk=revision.pk).update(status=Revision.Status.REVIEW)
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert response.status_code == 200 and response.json()["has_pdf"] is True


@pytest.mark.parametrize(
    "make", [lambda xml: png(), lambda xml: password_protected(rendition_of(xml))], ids=["an-image", "password-protected"]
)
def test_a_file_that_opens_but_is_no_readable_pdf_is_refused(client_as, draft, make):
    revision, xml = draft
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", make(xml))
    assert response.status_code == 400
    assert response.json() == {
        "file": ["WOM_Rev8.pdf could not be read as a PDF. Export it again, with no password, and upload the new file."]
    }
    assert not Revision.objects.get(pk=revision.pk).pdf_file


def test_a_bookmark_that_leads_nowhere_matches_no_node(client_as, draft):
    revision, xml = draft
    pdf = pdf_with_bookmarks([(title, -1 if i == 1 else 1) for i, title in enumerate(bookmarks_for(xml))])
    response = attach(client_as("dana.brooks"), revision.pk, "WOM_Rev8.pdf", pdf)
    assert response.status_code == 400
    assert response.json()["file"][0].startswith("The PDF bookmarks do not match the XML: 1 ")


def test_a_failed_replace_keeps_the_pdf_and_its_pages(client_as, draft):
    revision, xml = draft
    dana = client_as("dana.brooks")
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 200
    before = Revision.objects.get(pk=revision.pk)
    pages = list(before.nodes.order_by("position").values_list("pdf_page", flat=True))
    assert attach(dana, revision.pk, "WOM_Rev8.pdf", pdf_with_outline(["nothing"])).status_code == 400
    after = Revision.objects.get(pk=revision.pk)
    assert (after.pdf_file.name, after.pdf_pages, after.outline) == (before.pdf_file.name, before.pdf_pages, before.outline)
    assert list(after.nodes.order_by("position").values_list("pdf_page", flat=True)) == pages


def test_only_people_who_may_upload_attach(client_as, draft):
    """A reviewer who is somehow a document's owner contact still may not; nor may anyone signed out."""
    revision, xml = draft
    Document.objects.filter(doc_id="WOM").update(owner_contact=User.objects.get(username="jordan.chen"))
    response = attach(client_as("jordan.chen"), revision.pk, "WOM_Rev8.pdf", rendition_of(xml))
    assert response.status_code == 403
    assert response.json()["detail"] == "Only document owners and administrators can upload revisions."
    assert attach(APIClient(), revision.pk, "WOM_Rev8.pdf", rendition_of(xml)).status_code == 403
