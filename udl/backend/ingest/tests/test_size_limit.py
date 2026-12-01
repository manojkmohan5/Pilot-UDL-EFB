"""The 64 MB per-file limit at every entry point: /api/ingest/check/ (T1), /api/ingest/upload/ (T2)
and /api/ingest/publish/ (T3).

A file of exactly the limit is taken and one byte more is refused before it is read. Of an
oversized multipart file, Django's own upload handlers are given at most the limit: the rest is
dropped as it arrives, so it is never kept in memory or in a temporary file. The tests lower the
limit (views.MAX_FILE_BYTES) so that they need no 64 MB file.
"""
import pytest
from conftest import TEST_PASSWORD
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.uploadhandler import FileUploadHandler
from rest_framework.test import APIClient

from core.models import ApiToken, Revision
from ingest import intake, views
from ingest.tests.pdfs import rendition_of
from ingest.tests.test_publish import URL as PUBLISH, bearer, push_multipart, push_xml
from ingest.tests.test_upload import snapshot, stored_files, upload

WOM8 = "WOM_Rev8_team-test.xml"
WOM8_PDF = "WOM_Rev8_team-test.pdf"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    return settings.MEDIA_ROOT


@pytest.fixture
def wom8(data_dir):
    return (data_dir / "team-test" / WOM8).read_bytes()


@pytest.fixture
def oxygen(db):
    return bearer(ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)[1])


@pytest.fixture
def checked(monkeypatch):
    """The names of the XML files that reached the checks."""
    names = []
    real = intake.check_xml_parsed
    monkeypatch.setattr(intake, "check_xml_parsed", lambda data, name: names.append(name) or real(data, name))
    return names


def padded(data: bytes, size: int) -> bytes:
    """The file with whitespace after its end (after the XML's root element, or the PDF's %%EOF),
    which changes nothing in it, up to exactly `size` bytes."""
    assert len(data) <= size
    return data.ljust(size, b"\n")


class PassedOn(FileUploadHandler):
    """Placed after FileSizeLimit: records how many bytes of each file reach Django's handlers."""

    received: dict[str, int] = {}

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.received[self.file_name] = 0

    def receive_data_chunk(self, raw_data, start):
        self.received[self.file_name] += len(raw_data)
        return raw_data

    def file_complete(self, file_size):
        return None


@pytest.fixture
def passed_on(settings):
    PassedOn.received = {}
    settings.FILE_UPLOAD_HANDLERS = ["ingest.tests.test_size_limit.PassedOn", *settings.FILE_UPLOAD_HANDLERS]
    return PassedOn.received


# Exactly at the limit, and one byte over


@pytest.mark.parametrize("over", [None, "xml"], ids=["at-the-limit", "one-byte-over"])
def test_a_manual_in_the_request_body_may_be_exactly_the_limit(sample_set, oxygen, media, monkeypatch, checked, wom8, over):
    monkeypatch.setattr(views, "MAX_FILE_BYTES", len(wom8))
    data = padded(wom8, len(wom8) + (over == "xml"))
    response = push_xml(oxygen, data, WOM8)
    if over is None:
        assert response.status_code == 201, response.json()
        assert checked == [WOM8]
    else:
        assert response.status_code == 400
        assert response.json()["errors"] == [views.size_refusal(WOM8, len(wom8) + 1)]
        assert checked == [] and stored_files(media) == []


@pytest.mark.parametrize("over", [None, "xml", "pdf"], ids=["both-at-the-limit", "xml-one-byte-over", "pdf-one-byte-over"])
def test_each_file_of_a_multipart_push_may_be_exactly_the_limit(sample_set, oxygen, media, monkeypatch, checked, wom8, over):
    limit = len(wom8)
    monkeypatch.setattr(views, "MAX_FILE_BYTES", limit)
    xml = padded(wom8, limit + (over == "xml"))
    pdf = padded(rendition_of(wom8), limit + (over == "pdf"))
    before = snapshot()
    response = push_multipart(oxygen, xml=(WOM8, xml), pdf=(WOM8_PDF, pdf))
    if over is None:
        assert response.status_code == 201, response.json()
        assert response.json()["revision"]["has_pdf"] is True
    else:
        name = WOM8 if over == "xml" else WOM8_PDF
        assert response.status_code == 400
        assert response.json()["errors"] == [views.size_refusal(name, limit + 1)]
        assert checked == [] and snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("over", [None, "xml", "pdf"], ids=["both-at-the-limit", "xml-one-byte-over", "pdf-one-byte-over"])
def test_each_file_of_a_browser_upload_may_be_exactly_the_limit(sample_set, client_as, monkeypatch, checked, wom8, over):
    limit = len(wom8)
    monkeypatch.setattr(views, "MAX_FILE_BYTES", limit)
    xml = padded(wom8, limit + (over == "xml"))
    pdf = padded(rendition_of(wom8), limit + (over == "pdf"))
    xml_result, pdf_result = upload(client_as("dana.brooks"), (WOM8, xml), (WOM8_PDF, pdf)).json()
    if over != "xml":
        assert xml_result["ok"] is True, xml_result
    if over is None:
        assert pdf_result["ok"] is True, pdf_result
        assert Revision.objects.get(document__doc_id="WOM", number=8).pdf_file
    else:
        refused = xml_result if over == "xml" else pdf_result
        assert refused["ok"] is False and refused["errors"] == [views.size_refusal(refused["file"], limit + 1)]
    assert checked == ([] if over == "xml" else [WOM8])


def test_the_size_is_rounded_up_so_it_never_reads_as_the_limit():
    mb = 2**20
    assert views.size_refusal("f.xml", views.MAX_FILE_BYTES) is None
    assert views.size_refusal("f.xml", views.MAX_FILE_BYTES + 1) == "f.xml is 65 MB; the limit is 64 MB."
    assert views.size_refusal("f.xml", 100 * mb) == "f.xml is 100 MB; the limit is 64 MB."
    assert views.size_refusal("f.xml", 100 * mb + 1) == "f.xml is 101 MB; the limit is 64 MB."


# An oversized file is never kept past the limit


@pytest.mark.parametrize("endpoint", ["check", "upload", "publish"])
def test_of_an_oversized_file_django_keeps_at_most_the_limit(sample_set, client_as, oxygen, media, monkeypatch, checked, passed_on, endpoint):
    """9 MB, so Django would spool it to a temporary file (beyond FILE_UPLOAD_MAX_MEMORY_SIZE); the
    refusal still names its real size."""
    limit = 2**20
    monkeypatch.setattr(views, "MAX_FILE_BYTES", limit)
    big = SimpleUploadedFile("big.xml", b"x" * (9 * 2**20))
    if endpoint == "check":
        response = client_as("dana.brooks").post("/api/ingest/check/", {"file": big}, format="multipart")
        assert response.status_code == 400 and response.json() == {"file": ["big.xml is 9 MB; the limit is 1 MB."]}
    elif endpoint == "upload":
        response = client_as("dana.brooks").post("/api/ingest/upload/", {"files": [big]}, format="multipart")
        assert response.status_code == 200 and response.json()[0]["errors"] == ["big.xml is 9 MB; the limit is 1 MB."]
    else:
        response = oxygen.post(PUBLISH, {"xml": big}, format="multipart")
        assert response.status_code == 400 and response.json()["errors"] == ["big.xml is 9 MB; the limit is 1 MB."]
    assert 0 < passed_on["big.xml"] <= limit
    assert checked == [] and stored_files(media) == []


def test_files_within_the_limit_are_passed_on_whole(sample_set, client_as, monkeypatch, passed_on, wom8):
    """FileSizeLimit changes nothing for a file within the limit, in the same request as an
    oversized one: the limit is per file, and each file is measured on its own."""
    monkeypatch.setattr(views, "MAX_FILE_BYTES", len(wom8))
    pdf = rendition_of(wom8)
    big = b"x" * (len(wom8) + 1)
    results = upload(client_as("dana.brooks"), (WOM8, wom8), (WOM8_PDF, pdf), ("big.pdf", big)).json()
    assert [r["ok"] for r in results] == [True, True, False]
    assert results[2]["errors"] == [views.size_refusal("big.pdf", len(big))]
    assert passed_on == {WOM8: len(wom8), WOM8_PDF: len(pdf), "big.pdf": passed_on["big.pdf"]}
    assert passed_on["big.pdf"] <= len(wom8)


def test_the_limit_holds_when_the_sessions_csrf_check_reads_the_body_first(sample_set, users, monkeypatch, checked, passed_on):
    """In a browser, SessionAuthentication's CSRF check reads the form (request.POST) while the
    request is authenticated, before the view runs; FileSizeLimit is in place before that."""
    monkeypatch.setattr(views, "MAX_FILE_BYTES", 2**20)
    client = APIClient(enforce_csrf_checks=True)
    login = client.post("/api/auth/login/", {"username": "dana.brooks", "password": TEST_PASSWORD}, format="json")
    assert login.status_code == 200
    assert client.get("/api/auth/me/").status_code == 200  # sets the CSRF cookie, as for the SPA
    big = SimpleUploadedFile("big.xml", b"x" * (9 * 2**20))
    response = client.post(
        "/api/ingest/upload/", {"files": [big]}, format="multipart", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value
    )
    assert response.status_code == 200 and response.json()[0]["errors"] == ["big.xml is 9 MB; the limit is 1 MB."]
    assert 0 < passed_on["big.xml"] <= 2**20 and checked == []


@pytest.mark.parametrize("over", [False, True], ids=["at-the-limit", "one-byte-over"])
def test_a_pdf_for_an_existing_draft_may_be_exactly_the_limit(sample_set, client_as, monkeypatch, wom8, over):
    dana = client_as("dana.brooks")
    revision = upload(dana, (WOM8, wom8)).json()[0]["revision"]
    pdf = rendition_of(wom8)
    monkeypatch.setattr(views, "MAX_FILE_BYTES", len(pdf))
    data = padded(pdf, len(pdf) + over)
    response = dana.post(
        f"/api/ingest/revisions/{revision['id']}/pdf/", {"file": SimpleUploadedFile("WOM_Rev8.pdf", data)}, format="multipart"
    )
    if over:
        assert response.status_code == 400 and response.json() == {"file": [views.size_refusal("WOM_Rev8.pdf", len(data))]}
    else:
        assert response.status_code == 200 and response.json()["has_pdf"] is True


@pytest.mark.parametrize("over", [False, True], ids=["at-the-limit", "one-byte-over"])
def test_a_pdf_only_document_may_be_exactly_the_limit(sample_set, client_as, monkeypatch, data_dir, over):
    bulletin = (data_dir / "pdf-only" / "Bulletin_26-02.pdf").read_bytes()
    monkeypatch.setattr(views, "MAX_FILE_BYTES", len(bulletin))
    data = padded(bulletin, len(bulletin) + over)
    details = {"doc_id": "BUL-TEST-1", "title": "Test bulletin", "effective_date": "2026-11-01"}
    body = client_as("alex.rivera").post(
        "/api/ingest/upload/", {"files": [SimpleUploadedFile("Bulletin_26-02.pdf", data)], **details}, format="multipart"
    ).json()
    if over:
        assert body[0]["ok"] is False and body[0]["errors"] == [views.size_refusal("Bulletin_26-02.pdf", len(data))]
    else:
        assert body[0]["ok"] is True, body
