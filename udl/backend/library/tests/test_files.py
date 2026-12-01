"""T3: the PDF and XML file endpoints."""
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from core.models import Revision

pytestmark = pytest.mark.django_db


def _revision(doc_id: str, number: int) -> Revision:
    return Revision.objects.get(document__doc_id=doc_id, number=number)


def test_pdf_is_shown_inline_with_the_right_length(sample_set, client_as):
    rev = _revision("MEL-S100", 9)
    response = client_as("alex.rivera").get(f"/api/library/revisions/{rev.pk}/pdf/")
    assert response.status_code == 200 and response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"].startswith("inline")
    body = b"".join(response.streaming_content)
    assert len(body) == rev.pdf_file.size == int(response["Content-Length"]) and body.startswith(b"%PDF")


def test_xml_downloads_under_the_stored_file_name(sample_set, client_as):
    rev = _revision("MEL-S100", 9)
    response = client_as("jordan.chen").get(f"/api/library/revisions/{rev.pk}/xml/")
    name = Path(rev.xml_file.name).name
    assert response.status_code == 200 and response["Content-Disposition"] == f'attachment; filename="{name}"'
    assert b"".join(response.streaming_content).startswith(b"<?xml")


def test_a_file_missing_from_storage_is_404_and_any_accept_header_works(sample_set, client_as, settings):
    from core.models import Revision

    settings.SSI_DOWNLOADS_OFF = False  # FM-S100 is marked SSI; this test is about storage (SSI: core/tests/test_ssi.py)
    alex = client_as("alex.rivera")
    rev = Revision.objects.get(document__doc_id="FM-S100", number=2)
    assert alex.get(f"/api/library/revisions/{rev.pk}/pdf/", HTTP_ACCEPT="application/pdf").status_code == 200
    Revision.objects.filter(pk=rev.pk).update(pdf_file="pdf/not-in-storage.pdf", xml_file="xml/not-in-storage.xml")
    for kind in ("pdf", "xml"):
        r = alex.get(f"/api/library/revisions/{rev.pk}/{kind}/")
        assert r.status_code == 404 and "missing from storage" in r.json()["detail"]


def test_missing_files_are_404_and_sign_in_is_required(sample_set, client_as):
    client = client_as("alex.rivera")
    no_pdf = client.get(f"/api/library/revisions/{_revision('FOM', 13).pk}/pdf/")
    assert no_pdf.status_code == 404 and "no PDF" in no_pdf.json()["detail"]
    assert client.get(f"/api/library/revisions/{_revision('BUL-26-01', 1).pk}/xml/").status_code == 404
    for kind in ("pdf", "xml"):
        assert APIClient().get(f"/api/library/revisions/{_revision('MEL-S100', 9).pk}/{kind}/").status_code in (401, 403)
