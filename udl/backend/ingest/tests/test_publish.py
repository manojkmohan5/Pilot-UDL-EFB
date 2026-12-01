"""T3: POST /api/ingest/publish/, the endpoint Oxygen XML Editor publishes into.

Same checks, same draft and same review gate as the browser upload; only an authoring-tool
token may call it, and a machine is not a person, so the owner-contact rule does not apply.
A push with a PDF is all or nothing: if the PDF is refused, the XML is not kept either.
"""
import pytest
from conftest import TEST_PASSWORD
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from drf_spectacular.generators import SchemaGenerator
from rest_framework.authentication import SessionAuthentication
from rest_framework.test import APIClient

from core import fltpub
from core.models import ApiToken, AuditEvent, Document, Revision
from ingest import intake, views
from ingest.tests.pdfs import bookmarks_for, pdf_with_outline, rendition_of
from ingest.tests.test_check import wom_rev8_meta
from ingest.tests.test_upload import snapshot, stored_files

URL = "/api/ingest/publish/"
WOM8 = "WOM_Rev8_team-test.xml"
RECEIVED = "Received from Oxygen XML Editor"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    return settings.MEDIA_ROOT


def bearer(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@pytest.fixture
def oxygen(db):
    record, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    return bearer(token)


@pytest.fixture
def wom8(data_dir):
    return (data_dir / "team-test" / WOM8).read_bytes()


def push_xml(client, data: bytes, name: str | None = WOM8):
    headers = {"HTTP_X_FILE_NAME": name} if name else {}
    return client.post(URL, data, content_type="application/xml", **headers)


def push_multipart(client, **parts: tuple[str, bytes]):
    return client.post(URL, {field: SimpleUploadedFile(n, d) for field, (n, d) in parts.items()}, format="multipart")


# The "Done when" checks


def test_a_raw_xml_push_becomes_a_draft_received_from_oxygen(sample_set, oxygen, media, wom8):
    response = push_xml(oxygen, wom8)
    assert response.status_code == 201, response.json()
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    body = response.json()
    assert body["accepted"] is True
    assert body["message"] == "WOM 15 DEC 2026 received as a draft. It is waiting for review."
    assert body["review_url"] == f"/review/{revision.pk}"
    assert body["revision"]["id"] == revision.pk and body["revision"]["source"] == "oxygen"
    assert body["revision"]["author"] is None and body["revision"]["has_pdf"] is False
    assert revision.source == "oxygen" and revision.author is None and revision.status == "draft"
    parsed = fltpub.parse(wom8)
    assert revision.counts == parsed.counts and revision.nodes.count() == len(parsed.nodes)
    assert stored_files(media) == [revision.xml_file.name] and revision.xml_file.name.endswith(WOM8)
    events = list(AuditEvent.objects.filter(doc_id="WOM", revision_number=8))
    assert [(e.action, e.actor) for e in events] == [(RECEIVED, None)]
    assert events[0].detail.startswith(WOM8) and "via Oxygen XML Editor" in events[0].detail  # file and token


def test_a_multipart_push_with_its_pdf_stores_both(sample_set, oxygen, wom8):
    response = push_multipart(oxygen, xml=(WOM8, wom8), pdf=("WOM_Rev8_team-test.pdf", rendition_of(wom8)))
    assert response.status_code == 201, response.json()
    assert response.json()["revision"]["has_pdf"] is True
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert set(revision.nodes.values_list("pdf_page", flat=True)) == {1}
    details = sorted(AuditEvent.objects.filter(doc_id="WOM", revision_number=8, action=RECEIVED).values_list("detail", flat=True))
    assert len(details) == 2 and details[0].startswith("PDF rendition: WOM_Rev8_team-test.pdf") and details[1].startswith(WOM8)


def test_a_broken_manual_is_refused_with_the_parsers_message(sample_set, oxygen, data_dir, media):
    before = snapshot()
    response = push_xml(oxygen, (data_dir / "team-test" / "broken_missing-node-id.xml").read_bytes(), "broken.xml")
    assert response.status_code == 400
    body = response.json()
    assert body["accepted"] is False and any("has no id" in e for e in body["errors"]) and "warnings" in body
    assert snapshot() == before and stored_files(media) == []


def test_a_revision_already_in_the_library_is_a_conflict(sample_set, oxygen, data_dir, media):
    before = snapshot()
    response = push_xml(oxygen, (data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes(), "FM-S100_Rev2.xml")
    assert response.status_code == 409
    assert response.json()["accepted"] is False
    assert any(e.startswith("FM-S100 15 JUL 2026 is already in United Document Library (") for e in response.json()["errors"])
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("who", ["efb-token", "alex-session"])
def test_only_an_authoring_tool_token_may_publish(sample_set, users, wom8, who):
    if who == "efb-token":
        client = bearer(ApiToken.issue("Test EFB", ApiToken.Kind.EFB)[1])
    else:  # a real sign-in, so the request goes through SessionAuthentication with its cookie
        client = APIClient()
        login = client.post("/api/auth/login/", {"username": "alex.rivera", "password": TEST_PASSWORD}, format="json")
        assert login.status_code == 200
    before = snapshot()
    response = push_xml(client, wom8)
    assert response.status_code == 403
    assert response.json()["detail"] == "This endpoint is for a machine credential of kind: oxygen."
    if who == "alex-session":  # signed in as Alex by the session, then refused: not anonymous (401)
        request = response.renderer_context["request"]
        assert isinstance(request.successful_authenticator, SessionAuthentication)
        assert request.user == users["alex.rivera"]
    assert snapshot() == before


@pytest.mark.parametrize(
    "header, detail",
    [
        (None, "Authentication credentials were not provided."),
        ("Bearer not-a-real-token", "This token is not valid or has been deactivated."),
        ("Bearer two words", "Send the token as: Authorization: Bearer <token>."),
    ],
    ids=["no-credentials", "unknown-token", "malformed-header"],
)
def test_a_push_without_a_valid_token_is_unauthorised(sample_set, db, wom8, header, detail):
    client = APIClient()
    if header:
        client.credentials(HTTP_AUTHORIZATION=header)
    before = snapshot()
    response = push_xml(client, wom8)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer" and response.json() == {"detail": detail}
    assert snapshot() == before


def test_a_deactivated_authoring_tool_token_is_unauthorised(sample_set, db, media, data_dir, wom8):
    record, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    assert push_xml(bearer(token), wom8, "WOM_Rev8_first.xml").status_code == 201  # it worked while active
    record.is_active = False
    record.save()
    before, files = snapshot(), stored_files(media)
    response = push_xml(bearer(token), wom_rev8_meta(data_dir, revision="9"), "WOM_Rev9.xml")
    assert response.status_code == 401
    assert response.json() == {"detail": "This token is not valid or has been deactivated."}
    assert snapshot() == before and stored_files(media) == files


def test_the_api_docs_show_the_endpoint_with_both_request_shapes_and_the_token(db):
    schema = SchemaGenerator().get_schema(request=None, public=True)
    operation = schema["paths"]["/api/ingest/publish/"]["post"]
    assert set(operation["requestBody"]["content"]) >= {"application/xml", "multipart/form-data"}
    assert set(operation["responses"]) >= {"201", "400", "409", "401", "403"}
    assert operation["security"] == [{"bearerAuth": []}]  # the scheme main documents for every token endpoint
    assert schema["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"


def test_the_api_docs_offer_only_the_authoring_tool_token(db):
    """The view also runs SessionAuthentication (so a signed-in person gets 403, not 401), but a
    session is always refused, so the page must not offer cookie sign-in for this endpoint."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema["paths"]["/api/ingest/publish/"]["post"]["security"] == [{"bearerAuth": []}]
    assert "cookieAuth" not in str(schema["paths"]["/api/ingest/publish/"]["post"]["security"])


# Idempotency and the machine path


def test_pushing_the_same_revision_twice_is_a_conflict_that_names_it(sample_set, oxygen, wom8):
    assert push_xml(oxygen, wom8).status_code == 201
    response = push_xml(oxygen, wom8)
    assert response.status_code == 409
    assert response.json()["errors"] == ["WOM 15 DEC 2026 is already in United Document Library (Draft). Upload a newer revision, with a higher <revision> number."]
    assert Revision.objects.filter(document__doc_id="WOM", number=8).count() == 1


def test_the_owner_contact_rule_does_not_apply_to_the_authoring_tool(sample_set, oxygen, users, data_dir):
    """WOM's owner contact is Dana, yet Oxygen may push WOM revisions (Dana still submits them)."""
    assert push_xml(oxygen, wom_rev8_meta(data_dir)).status_code == 201
    # A new document in a department with no documents has no owner contact: a machine is not one.
    data = wom_rev8_meta(data_dir, docId="OXY-NEW", owner="Sample New Department")
    assert push_xml(oxygen, data, "OXY-NEW_Rev8.xml").status_code == 201
    assert Document.objects.get(doc_id="OXY-NEW").owner_contact is None


def test_without_a_file_name_header_the_file_is_named_from_its_meta(sample_set, oxygen, media, wom8):
    assert push_xml(oxygen, wom8, name=None).status_code == 201
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert revision.xml_file.name.endswith("WOM_Rev8.xml")
    assert AuditEvent.objects.get(doc_id="WOM", revision_number=8).detail.startswith("WOM_Rev8.xml")


def test_a_file_name_header_cannot_reach_outside_the_storage_folder(sample_set, oxygen, media, wom8):
    assert push_xml(oxygen, wom8, name="../../../outside.xml").status_code == 201
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert revision.xml_file.name.endswith("outside.xml") and ".." not in revision.xml_file.name
    assert all((media / f).resolve().is_relative_to(media.resolve()) for f in stored_files(media))


def test_a_stored_revision_whose_file_also_has_other_problems_is_a_400_with_every_error(sample_set, oxygen, data_dir):
    data = (data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes().replace(b"<manual ", b'<manual unexpected="1" ', 1)
    response = push_xml(oxygen, data, "FM-S100_Rev2.xml")
    assert response.status_code == 400  # not 409: raising the revision number alone would not fix it
    errors = response.json()["errors"]
    assert any("'unexpected'" in e for e in errors) and any("FM-S100 15 JUL 2026 is already in United Document Library" in e for e in errors)


def test_a_revision_stored_at_the_same_moment_is_a_conflict_naming_its_state(sample_set, oxygen, monkeypatch, wom8):
    real = intake.check_xml_parsed

    def check_then_race(data, name):
        result = real(data, name)
        Revision.objects.create(document=Document.objects.get(doc_id="WOM"), number=8)
        return result

    monkeypatch.setattr(intake, "check_xml_parsed", check_then_race)
    response = push_xml(oxygen, wom8)
    assert response.status_code == 409
    assert response.json()["errors"] == ["WOM Rev 8 is already in United Document Library (Draft). Upload a newer revision, with a higher <revision> number."]


def test_a_received_draft_carries_the_checks_warnings(sample_set, oxygen, data_dir):
    response = push_xml(oxygen, wom_rev8_meta(data_dir, revision="5"), "WOM_Rev5.xml")
    assert response.status_code == 201
    assert response.json()["warnings"] == ["WOM already has a newer revision, 15 MAR 2026. This file's <revision> 5 is lower; check that this is the file you meant."]


def test_a_file_name_header_must_name_an_xml_file(sample_set, oxygen, media, wom8):
    before = snapshot()
    response = push_xml(oxygen, wom8, name="WOM.pdf")
    assert response.status_code == 400
    assert response.json()["errors"] == ["X-File-Name is WOM.pdf. Send the manual's file name, ending in .xml, or leave the header out."]
    assert snapshot() == before and stored_files(media) == []


def test_a_file_name_header_in_utf8_keeps_its_letters(sample_set, oxygen, wom8):
    """HTTP headers reach Django as Latin-1 text; a UTF-8 name is read back as UTF-8."""
    assert push_xml(oxygen, wom8, name="Überblick_Rev8.xml".encode("utf-8").decode("latin-1")).status_code == 201
    event = AuditEvent.objects.get(doc_id="WOM", revision_number=8)
    assert event.detail.startswith("Überblick_Rev8.xml")
    assert Revision.objects.get(document__doc_id="WOM", number=8).xml_file.name.endswith("Überblick_Rev8.xml")


def test_a_malformed_content_length_is_not_a_server_error(sample_set, oxygen, wom8):
    response = oxygen.post(URL, wom8, content_type="application/xml", CONTENT_LENGTH="not-a-number")
    assert response.status_code == 400 and response.json()["errors"] == [views.NO_MANUAL]


# Request shapes and limits


def test_an_empty_body_asks_for_the_manual(sample_set, oxygen):
    response = oxygen.post(URL, b"", content_type="application/xml")
    assert response.status_code == 400
    assert response.json() == {"accepted": False, "errors": [views.NO_MANUAL], "warnings": []}


@pytest.mark.parametrize("parts", [{}, {"pdf": ("x.pdf", b"%PDF")}], ids=["nothing", "only-a-pdf"])
def test_a_multipart_push_without_its_xml_asks_for_the_manual(sample_set, oxygen, parts):
    response = oxygen.post(URL, {**{k: v for k, v in parts.items()}}, format="multipart") if not parts else push_multipart(oxygen, **parts)
    assert response.status_code == 400 and response.json()["errors"] == [views.NO_MANUAL]


def test_a_body_in_another_format_is_unsupported(sample_set, oxygen):
    response = oxygen.post(URL, {"xml": "<manual/>"}, format="json")
    assert response.status_code == 415
    assert response.json() == {
        "accepted": False, "errors": ['Unsupported media type "application/json" in request.', views.NO_MANUAL], "warnings": [],
    }


@pytest.mark.parametrize("content_type", ["text/xml", "application/xml; charset=utf-8"])
def test_the_manual_may_also_be_sent_as_text_xml_or_with_a_charset(sample_set, oxygen, wom8, content_type):
    """text/xml is the older name for the same format; both are in the API docs."""
    response = oxygen.post(URL, wom8, content_type=content_type, HTTP_X_FILE_NAME=WOM8)
    assert response.status_code == 201, response.json()
    assert Revision.objects.get(document__doc_id="WOM", number=8).xml_file.name.endswith(WOM8)


@pytest.mark.parametrize(
    "content_type, body, error",
    [
        ("multipart/form-data", b"--x\r\nnot a part", "Multipart form parse error - Invalid boundary in multipart: None"),
        ("multipart/form-data; boundary=x", b"no parts here", views.NO_MANUAL),
    ],
    ids=["no-boundary", "no-parts"],
)
def test_a_malformed_multipart_body_is_refused_in_the_endpoints_own_shape(sample_set, oxygen, media, content_type, body, error):
    before = snapshot()
    response = oxygen.post(URL, body, content_type=content_type)
    assert response.status_code == 400
    assert response.json()["accepted"] is False and response.json()["errors"][0] == error
    assert response.json()["warnings"] == []
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("shape", ["raw", "multipart"])
def test_an_oversized_manual_is_refused_before_it_is_read(sample_set, oxygen, media, monkeypatch, wom8, shape):
    monkeypatch.setattr(views, "MAX_FILE_BYTES", 2**20)  # so the test needs only a 1 MB file
    checked = []
    real = intake.check_xml_parsed
    monkeypatch.setattr(intake, "check_xml_parsed", lambda data, name: checked.append(name) or real(data, name))
    big = b"x" * (2**20 + 1)
    before = snapshot()
    response = push_xml(oxygen, big, "big.xml") if shape == "raw" else push_multipart(oxygen, xml=("big.xml", big))
    assert response.status_code == 400
    assert response.json()["errors"] == ["big.xml is 2 MB; the limit is 1 MB."]
    assert checked == [] and snapshot() == before and stored_files(media) == []


def test_a_multipart_manual_must_be_an_xml_file(sample_set, oxygen, media, wom8):
    """As for X-File-Name: the name the manual is stored under must end in .xml."""
    before = snapshot()
    response = push_multipart(oxygen, xml=("manual.txt", wom8))
    assert response.status_code == 400
    assert response.json()["errors"] == ["The xml part is manual.txt. Send the manual's XML file, its name ending in .xml."]
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("name", ["WOM_Rev8.txt", "WOM_Rev8", "WOM_Rev8.pdf.xml"])
def test_a_multipart_rendition_must_be_a_pdf_file(sample_set, oxygen, media, wom8, name):
    """It is the name the rendition is stored under, so, as for the manual, it says what it is."""
    before = snapshot()
    response = push_multipart(oxygen, xml=(WOM8, wom8), pdf=(name, rendition_of(wom8)))
    assert response.status_code == 400
    assert response.json()["errors"] == [f"The pdf part is {name}. Send the manual's PDF rendition, its name ending in .pdf."]
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("names", [("Ωmega_Rev8.xml", "Ωmega_Rev8.pdf"), ("wom_rev8.XML", "WOM_REV8.PDF")], ids=["non-ascii", "upper-case"])
def test_multipart_file_names_keep_their_letters_and_extensions_are_read_in_any_case(sample_set, oxygen, wom8, names):
    xml_name, pdf_name = names
    response = push_multipart(oxygen, xml=(xml_name, wom8), pdf=(pdf_name, rendition_of(wom8)))
    assert response.status_code == 201, response.json()
    revision = Revision.objects.get(document__doc_id="WOM", number=8)  # matched by its <meta>, not its name
    assert revision.xml_file.name.endswith(xml_name) and revision.pdf_file.name.endswith(pdf_name)
    details = set(AuditEvent.objects.filter(doc_id="WOM", revision_number=8).values_list("detail", flat=True))
    assert {d.split(" (via ")[0] for d in details} == {xml_name, f"PDF rendition: {pdf_name}"}


@pytest.mark.parametrize("field", ["xml", "pdf"])
def test_a_part_sent_without_a_file_name_is_refused_not_ignored(sample_set, oxygen, media, wom8, field):
    """Without filename= a part is a plain form field, which would otherwise be dropped silently:
    a push whose PDF went that way would be stored without it."""
    parts = {"xml": SimpleUploadedFile(WOM8, wom8), "pdf": SimpleUploadedFile("WOM_Rev8_team-test.pdf", rendition_of(wom8))}
    parts[field] = "the file's content, as text"
    before = snapshot()
    response = oxygen.post(URL, parts, format="multipart")
    assert response.status_code == 400
    assert response.json()["errors"] == [
        f"The {field} part has no file name. Send it as a file, with filename= in its Content-Disposition."
    ]
    assert snapshot() == before and stored_files(media) == []


def test_an_oversized_rendition_is_refused_before_either_file_is_read(sample_set, oxygen, media, monkeypatch, wom8):
    limit_mb = -(-len(wom8) // 2**20)  # the smallest whole number of MB that WOM 15 DEC 2026 fits in
    monkeypatch.setattr(views, "MAX_FILE_BYTES", limit_mb * 2**20)
    checked = []
    real = intake.check_xml_parsed
    monkeypatch.setattr(intake, "check_xml_parsed", lambda data, name: checked.append(name) or real(data, name))
    big_pdf = rendition_of(wom8).ljust(limit_mb * 2**20 + 1, b"\n")
    before = snapshot()
    response = push_multipart(oxygen, xml=(WOM8, wom8), pdf=("WOM_Rev8_team-test.pdf", big_pdf))
    assert response.status_code == 400
    assert response.json()["errors"] == [f"WOM_Rev8_team-test.pdf is {limit_mb + 1} MB; the limit is {limit_mb} MB."]
    assert checked == [] and snapshot() == before and stored_files(media) == []


@pytest.mark.parametrize("twice", ["xml", "pdf"])
def test_a_push_with_two_manuals_or_two_renditions_is_refused(sample_set, oxygen, media, wom8, twice):
    pdf = rendition_of(wom8)
    parts = {"xml": [SimpleUploadedFile(WOM8, wom8)], "pdf": [SimpleUploadedFile("WOM_Rev8_team-test.pdf", pdf)]}
    parts[twice].append(SimpleUploadedFile(f"second.{twice}", wom8 if twice == "xml" else pdf))
    before = snapshot()
    response = oxygen.post(URL, parts, format="multipart")
    assert response.status_code == 400
    assert response.json() == {
        "accepted": False, "errors": ["Send one manual, and at most one PDF rendition, per push."], "warnings": [],
    }
    assert snapshot() == before and stored_files(media) == []


# All or nothing


def test_a_push_whose_pdf_is_refused_keeps_nothing(sample_set, oxygen, media, wom8):
    titles = bookmarks_for(wom8)[1:]  # the first chapter has no bookmark
    before = snapshot()
    response = push_multipart(oxygen, xml=(WOM8, wom8), pdf=("WOM_Rev8_team-test.pdf", pdf_with_outline(titles)))
    assert response.status_code == 400
    assert response.json()["errors"][0].startswith("The PDF bookmarks do not match the XML: 1 chapter, section or topic has no bookmark")
    assert not Revision.objects.filter(document__doc_id="WOM", number=8).exists()
    assert snapshot() == before and stored_files(media) == []  # the XML file was removed again


def test_a_failure_while_storing_keeps_nothing_and_is_not_disguised(sample_set, oxygen, media, monkeypatch, wom8):
    def fail(revision, parsed):
        raise RuntimeError("simulated storage failure")

    monkeypatch.setattr(intake, "store_content", fail)
    before = snapshot()
    with pytest.raises(RuntimeError, match="simulated storage failure"):  # a server error, not a 400
        push_xml(oxygen, wom8)
    assert snapshot() == before and stored_files(media) == []


def test_a_refused_pdf_keeps_the_warnings_of_its_manual(sample_set, oxygen, media, data_dir):
    """The manual passed its checks with a warning; the PDF is refused later. Both are reported."""
    data = wom_rev8_meta(data_dir, revision="5")
    before = snapshot()
    response = push_multipart(oxygen, xml=("WOM_Rev5.xml", data), pdf=("WOM_Rev5.pdf", pdf_with_outline(bookmarks_for(data)[1:])))
    assert response.status_code == 400
    body = response.json()
    assert len(body["errors"]) == 1 and body["errors"][0].startswith("The PDF bookmarks do not match the XML")
    assert body["warnings"] == ["WOM already has a newer revision, 15 MAR 2026. This file's <revision> 5 is lower; check that this is the file you meant."]
    assert snapshot() == before and stored_files(media) == []


@pytest.mark.django_db(transaction=True)
def test_a_push_whose_commit_fails_after_both_files_are_written_keeps_nothing(data_dir, media, monkeypatch):
    """The COMMIT itself fails, after the XML and the PDF are on disk. It is made to fail with a
    foreign key to no one: Django creates foreign keys on PostgreSQL as DEFERRABLE INITIALLY
    DEFERRED, so the database checks it only at COMMIT. The test needs a real transaction."""
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    data = wom_rev8_meta(data_dir, docId="OXY-COMMIT")
    real = intake.receive_pdf
    written = []

    def attach_then_break_the_commit(revision, *args, **kwargs):
        stored = real(revision, *args, **kwargs)
        written.extend(n for n in (stored.xml_file.name, stored.pdf_file.name) if n and stored.xml_file.storage.exists(n))
        AuditEvent.objects.create(actor_id=2**31 - 1, action="dangling")  # no such user: refused at COMMIT
        return stored

    monkeypatch.setattr(intake, "receive_pdf", attach_then_break_the_commit)
    with pytest.raises(IntegrityError):  # a server error, not a 400
        push_multipart(bearer(token), xml=("OXY-COMMIT_Rev8.xml", data), pdf=("OXY-COMMIT_Rev8.pdf", rendition_of(data)))
    assert len(written) == 2  # both files were in storage when the commit was tried
    assert not Document.objects.filter(doc_id="OXY-COMMIT").exists()
    assert not AuditEvent.objects.filter(doc_id="OXY-COMMIT").exists() and not AuditEvent.objects.filter(action="dangling").exists()
    assert stored_files(media) == []  # and both were deleted again
