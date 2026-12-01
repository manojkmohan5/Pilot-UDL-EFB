"""T1: POST /api/ingest/check/ tells an owner whether a file would be accepted, without
storing anything."""
import re

import pytest
from django.core.files.uploadedfile import InMemoryUploadedFile, SimpleUploadedFile
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart

from core import permissions
from core.models import Block, Document, Node, Revision
from ingest import views
from ingest.checks import check_xml

URL = "/api/ingest/check/"
# WOM belongs to Sample Technical Publications; its owner contact is dana.brooks.
NOT_WOM_OWNER = "Only the owner contact for Sample Technical Publications or an administrator can add a revision of WOM."
MISMATCHED_OWNER = "The file says owner {file}; the library has {library}. The library record is kept."


def check(client, name: str, data: bytes):
    upload = SimpleUploadedFile(name, data, content_type="application/xml")
    return client.post(URL, {"file": upload}, format="multipart")


def check_file(client, path):
    return check(client, path.name, path.read_bytes())


def wom_rev8_with(data_dir, old: bytes, new: bytes, count: int = 1) -> bytes:
    """The valid WOM Rev 8 team test file with `old` replaced (count=-1: everywhere, so an id
    and every cross-reference to it change together)."""
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes()
    assert old in data
    return data.replace(old, new, count)


WOM_REV8_META = {
    "docId": "WOM",
    "docType": "WOM",
    "revision": "8",
    "title": "Sample Worldwide Operations Manual",
    "applicability": "ALL",
    "owner": "Sample Technical Publications",
    "classification": "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE",
}


def wom_rev8_meta(data_dir, **values) -> bytes:
    """The valid WOM Rev 8 team test file with some <meta> values replaced."""
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes()
    for tag, value in values.items():
        old = f"<{tag}>{WOM_REV8_META[tag]}</{tag}>".encode()
        assert old in data, tag
        data = data.replace(old, f"<{tag}>{value}</{tag}>".encode(), 1)
    return data


# The five checks in "Done when" (docs/workstreams/ws1-ingest.md, T1)


def test_a_new_revision_of_a_known_document_would_be_accepted(sample_set, client_as, data_dir):
    response = check_file(client_as("dana.brooks"), data_dir / "team-test" / "WOM_Rev8_team-test.xml")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True, body["errors"]
    assert body["document"]["exists"] is True
    assert body["revision"]["exists"] is False


def test_missing_node_id_is_refused_with_the_parser_message(sample_set, client_as, data_dir):
    body = check_file(client_as("alex.rivera"), data_dir / "team-test" / "broken_missing-node-id.xml").json()
    assert body["ok"] is False
    assert any("has no id" in e for e in body["errors"])


def test_wrong_namespace_is_refused_with_the_parser_message(sample_set, client_as, data_dir):
    body = check_file(client_as("alex.rivera"), data_dir / "team-test" / "broken_wrong-namespace.xml").json()
    assert body["ok"] is False
    assert any("xmlns" in e for e in body["errors"])


def test_a_revision_already_in_the_library_is_refused_by_name(sample_set, client_as, data_dir):
    body = check_file(client_as("alex.rivera"), data_dir / "xml" / "FM-S100_Rev2.xml").json()
    assert body["ok"] is False
    assert body["revision"]["exists"] is True
    # The state in brackets is worked out from today's date, so only the name is checked.
    assert any("FM-S100 15 JUL 2026" in e for e in body["errors"])


def test_a_reviewer_is_refused_with_the_reason_from_can_upload(sample_set, client_as, users, data_dir):
    response = check_file(client_as("jordan.chen"), data_dir / "team-test" / "WOM_Rev8_team-test.xml")
    assert response.status_code == 403
    assert response.json()["detail"] == permissions.can_upload(users["jordan.chen"]).why


# Agreed T1 defaults (where the specification is silent) and "without storing anything"


def test_a_request_without_a_file_asks_for_one(client_as):
    response = client_as("alex.rivera").post(URL, {}, format="multipart")
    assert response.status_code == 400
    assert response.json() == {"file": ["Choose an XML file to check."]}


def test_unreadable_details_give_no_document_or_revision(sample_set, client_as, data_dir):
    body = check_file(client_as("alex.rivera"), data_dir / "team-test" / "broken_wrong-namespace.xml").json()
    assert body["meta"] == {}  # the real parser stops at the namespace, before <meta> is read
    assert body["document"] is None
    assert body["revision"] is None


def test_duplicates_are_still_found_when_the_schema_check_fails(sample_set, client_as, data_dir):
    data = (data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes().replace(b"<manual ", b'<manual unexpected="1" ', 1)
    body = check(client_as("alex.rivera"), "FM-S100_Rev2.xml", data).json()
    assert body["ok"] is False
    assert any("'unexpected'" in e for e in body["errors"])  # the schema violation
    assert body["revision"] == {"number": 2, "exists": True, "label": "15 JUL 2026"}
    assert any("FM-S100 15 JUL 2026" in e for e in body["errors"])


def test_a_lower_revision_number_is_accepted_with_a_warning(sample_set, client_as, data_dir):
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes().replace(
        b"<revision>8</revision>", b"<revision>5</revision>", 1
    )
    body = check(client_as("dana.brooks"), "WOM_Rev5.xml", data).json()
    assert body["ok"] is True, body["errors"]
    assert body["revision"] == {"number": 5, "exists": False, "label": "15 DEC 2026"}
    assert len(body["warnings"]) == 1 and "15 MAR 2026" in body["warnings"][0]


def test_a_check_stores_nothing(sample_set, client_as, data_dir):
    before = (Document.objects.count(), Revision.objects.count())
    body = check_file(client_as("dana.brooks"), data_dir / "team-test" / "WOM_Rev8_team-test.xml").json()
    assert body["ok"] is True, body["errors"]  # the path that would be accepted
    assert (Document.objects.count(), Revision.objects.count()) == before


# Ownership (the Technical Lead's decision): owners may only add revisions of their own documents


def test_an_owner_is_told_they_cannot_add_a_revision_of_another_departments_document(sample_set, client_as, data_dir):
    response = check_file(client_as("alex.rivera"), data_dir / "team-test" / "WOM_Rev8_team-test.xml")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["errors"] == [NOT_WOM_OWNER]
    assert body["document"]["exists"] is True
    assert body["revision"] == {"number": 8, "exists": False, "label": "15 DEC 2026"}


def test_an_administrator_may_add_a_revision_of_any_document(sample_set, client_as, data_dir):
    body = check_file(client_as("priya.nair"), data_dir / "team-test" / "WOM_Rev8_team-test.xml").json()
    assert body["ok"] is True, body["errors"]


def test_any_owner_may_create_a_document_that_is_not_in_the_library(sample_set, client_as, data_dir):
    data = wom_rev8_with(data_dir, b"<docId>WOM</docId>", b"<docId>WOM-NEW</docId>")
    body = check(client_as("alex.rivera"), "WOM-NEW_Rev8.xml", data).json()
    assert body["ok"] is True, body["errors"]
    assert body["document"]["exists"] is False


def test_the_shared_check_has_no_person_rule_so_the_oxygen_api_can_reuse_it(sample_set, db, data_dir):
    result = check_xml((data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes(), "WOM_Rev8_team-test.xml")
    assert result["ok"] is True, result["errors"]


# Review fixes: a check never says ok for a file the database could not store


def test_a_readable_document_id_with_a_non_numeric_revision_gives_no_document_or_revision(sample_set, client_as, data_dir):
    data = wom_rev8_with(data_dir, b"<revision>8</revision>", b"<revision>abc</revision>")
    body = check(client_as("alex.rivera"), "WOM_Revabc.xml", data).json()
    assert body["ok"] is False
    assert any('<revision> is "abc"' in e for e in body["errors"])  # the parser's message
    # The real parser reports the error but still returns <meta>, so the docId is readable and
    # the nulls below come from the whole-number guard in check_xml, not from an empty <meta>.
    assert body["meta"]["docId"] == "WOM" and body["meta"]["revision"] == "abc"
    assert body["document"] is None
    assert body["revision"] is None


@pytest.mark.parametrize("digit", ["٣", "²", "８"], ids=["arabic-indic-three", "superscript-two", "fullwidth-eight"])
def test_a_revision_in_non_ascii_digits_is_not_read_as_a_number(sample_set, client_as, data_dir, digit):
    """The schema allows only 0-9 in <revision>; the parser lets these through to the schema."""
    body = check(client_as("alex.rivera"), "WOM_Rev.xml", wom_rev8_meta(data_dir, revision=digit)).json()
    assert body["ok"] is False
    assert any("xs:nonNegativeInteger" in e for e in body["errors"])  # the schema's refusal
    assert body["document"] is None and body["revision"] is None
    # No lookup by a misread number: Alex does not own WOM, so a lookup would add this refusal.
    assert NOT_WOM_OWNER not in body["errors"]


@pytest.mark.parametrize("number", ["2147483648", "9" * 5000], ids=["just-over-the-limit", "too-long-to-convert"])
def test_a_revision_number_the_database_cannot_hold_is_refused(sample_set, client_as, data_dir, number):
    data = wom_rev8_with(data_dir, b"<revision>8</revision>", f"<revision>{number}</revision>".encode())
    response = check(client_as("alex.rivera"), "WOM_RevBig.xml", data)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert any("2147483647" in e for e in body["errors"])
    assert body["revision"] is None


def test_a_revision_number_padded_with_many_zeros_is_read_as_its_value(sample_set, client_as, data_dir):
    data = wom_rev8_with(data_dir, b"<revision>8</revision>", b"<revision>" + b"0" * 5000 + b"8</revision>")
    response = check(client_as("dana.brooks"), "WOM_Rev0008.xml", data)
    assert response.status_code == 200  # not a crash
    assert response.json()["revision"] == {"number": 8, "exists": False, "label": "15 DEC 2026"}


def bad_id_characters(doc_id: str) -> str:
    return (
        f"The document ID {doc_id} has characters that are not allowed. "
        "Use capital letters, digits and hyphens, for example FM-S100."
    )


@pytest.mark.parametrize("doc_id", ["FM/S100", "WOM#2", "A B", "wom", "Wom", "FM_S100"])
def test_a_document_id_with_characters_other_than_capitals_digits_and_hyphens_is_refused(
    sample_set, client_as, data_dir, doc_id
):
    """The Technical Lead's decision: XML document IDs match [A-Z0-9-]+. Nothing is changed to fit."""
    body = check(client_as("dana.brooks"), "x.xml", wom_rev8_meta(data_dir, docId=doc_id)).json()
    assert body["ok"] is False
    assert body["errors"] == [bad_id_characters(doc_id)]
    assert body["meta"]["docId"] == doc_id  # reported as written, not normalised
    assert body["document"] is None and body["revision"] is None  # no lookup by a refused ID


@pytest.mark.parametrize("doc_id", ["-", "-WOM", "WOM-", "WOM--NEW"])
def test_a_document_id_with_a_stray_hyphen_is_refused(sample_set, client_as, data_dir, doc_id):
    """The Technical Lead's answer to TJ's open question: hyphens only between letters and digits."""
    body = check(client_as("dana.brooks"), "x.xml", wom_rev8_meta(data_dir, docId=doc_id)).json()
    assert body["ok"] is False
    assert body["errors"] == [
        f"The document ID {doc_id} has a hyphen at the start, at the end or next to another. "
        "Put single hyphens between letters and digits, for example FM-S100."
    ]
    assert body["document"] is None


@pytest.mark.parametrize("doc_id", ["WOM-NEW", "123-456", "W" * 40], ids=["letters-and-hyphen", "digits", "40-characters"])
def test_a_document_id_of_capitals_digits_and_hyphens_up_to_40_characters_is_accepted(sample_set, client_as, data_dir, doc_id):
    body = check(client_as("dana.brooks"), "x.xml", wom_rev8_meta(data_dir, docId=doc_id)).json()
    assert body["errors"] == [] and body["ok"] is True
    assert body["document"] == {"doc_id": doc_id, "exists": False, "title": "Sample Worldwide Operations Manual"}


def test_a_document_id_longer_than_40_characters_is_refused(sample_set, client_as, data_dir):
    data = wom_rev8_with(data_dir, b"<docId>WOM</docId>", f"<docId>{'W' * 41}</docId>".encode())
    body = check(client_as("alex.rivera"), "Long_Rev8.xml", data).json()
    assert body["ok"] is False
    assert any("41 characters" in e and "40" in e for e in body["errors"])
    assert body["document"] is None
    assert body["revision"] is None


# <meta> text stored only when the upload creates the document (T2: get_or_create defaults),
# and the Document column it goes into
DOCUMENT_META = [("title", "title"), ("applicability", "applicability"), ("owner", "owner_department")]
# WOM is in the library (Dana is its owner contact); WOM-NEW is not, so the check would create it.
LENGTH_CASES = [("WOM-NEW", 0, False), ("WOM-NEW", 1, True), ("WOM", 1, False)]
LENGTH_IDS = ["new-document-at-the-limit", "new-document-one-over", "existing-document-one-over-not-stored"]


@pytest.mark.parametrize("tag, field", DOCUMENT_META, ids=[m[0] for m in DOCUMENT_META])
@pytest.mark.parametrize("doc_id, extra, refused", LENGTH_CASES, ids=LENGTH_IDS)
def test_document_details_must_fit_their_columns_when_a_new_document_stores_them(
    sample_set, client_as, data_dir, tag, field, doc_id, extra, refused
):
    limit = Document._meta.get_field(field).max_length
    data = wom_rev8_meta(data_dir, docId=doc_id, **{tag: "X" * (limit + extra)})
    body = check(client_as("dana.brooks"), f"{doc_id}_Rev8.xml", data).json()
    assert body["document"]["exists"] is (doc_id == "WOM")
    if refused:
        assert body["errors"] == [f"<{tag}> is {limit + 1} characters long. Use at most {limit} characters."]
        assert body["ok"] is False
    else:
        assert body["errors"] == [] and body["ok"] is True


@pytest.mark.parametrize(
    "doc_id, extra, refused",
    [("WOM", 0, False), ("WOM", 1, True), ("WOM-NEW", 1, True)],
    ids=["existing-document-at-the-limit", "existing-document-one-over", "new-document-one-over"],
)
def test_classification_must_fit_its_column_for_every_revision(sample_set, client_as, data_dir, doc_id, extra, refused):
    limit = Revision._meta.get_field("classification").max_length
    data = wom_rev8_meta(data_dir, docId=doc_id, classification="X" * (limit + extra))
    body = check(client_as("dana.brooks"), f"{doc_id}_Rev8.xml", data).json()
    assert body["document"]["exists"] is (doc_id == "WOM")
    if refused:
        assert body["errors"] == [f"<classification> is {limit + 1} characters long. Use at most {limit} characters."]
        assert body["ok"] is False
    else:
        assert body["errors"] == [] and body["ok"] is True


def test_no_sample_file_breaks_a_length_limit(sample_set, db, data_dir):
    files = sorted((data_dir / "xml").glob("*.xml")) + [
        data_dir / "team-test" / "WOM_Rev8_team-test.xml",
        data_dir / "team-test" / "FOM_Rev13_team-test.xml",
    ]
    for path in files:
        errors = check_xml(path.read_bytes(), path.name)["errors"]
        assert not [e for e in errors if "characters long" in e], path.name
        assert all("already in United Document Library" in e for e in errors), (path.name, errors)  # only "duplicate"


def test_the_lower_revision_warning_names_the_revision_by_its_label(sample_set, client_as, data_dir):
    """A synthetic XML document whose one revision is labelled "Issue 1" (type and owner as in
    the file, so the label warning is the only warning)."""
    document = Document.objects.create(
        doc_id="LABEL-TEST", title="A synthetic test document", doc_type="WOM", format="xml",
        owner_department="Sample Technical Publications",
    )
    Revision.objects.create(document=document, number=1, label="Issue 1")
    data = wom_rev8_meta(data_dir, docId="LABEL-TEST", revision="0")
    body = check(client_as("priya.nair"), "LABEL-TEST_Rev0.xml", data).json()  # an administrator
    assert body["errors"] == [] and body["ok"] is True
    assert body["warnings"] == ["LABEL-TEST already has a newer revision, Issue 1. This file's <revision> 0 is lower; check that this is the file you meant."]



def test_an_effective_date_that_already_names_another_revision_is_a_warning(sample_set, client_as, data_dir):
    """A revision is named by its effective date (Next fixes, item 4), so a second revision on WOM Rev 7's
    date would share its name. The approver can still choose another date when publishing."""
    data = wom_rev8_with(data_dir, b"<effectiveDate>2026-12-15</effectiveDate>", b"<effectiveDate>2026-03-15</effectiveDate>")
    body = check(client_as("dana.brooks"), "WOM_Rev8.xml", data).json()
    assert body["ok"] is True, body["errors"]
    assert body["revision"] == {"number": 8, "exists": False, "label": "15 MAR 2026"}
    assert body["warnings"] == [
        "WOM already has a revision named 15 MAR 2026 (<revision> 7). A revision is named by its effective date, "
        "so give this file a later <effectiveDate>, or the approver can choose one when publishing."
    ]

# Document format (the Technical Lead's decision): fixed when the document is created, so an
# XML manual is never a revision of a PDF-only document


def test_an_xml_file_for_a_pdf_only_document_is_refused(sample_set, client_as, data_dir):
    Document.objects.create(doc_id="PDF-TEST", title="A synthetic PDF-only document", doc_type="BUL", format="pdf")
    body = check(client_as("priya.nair"), "PDF-TEST_Rev8.xml", wom_rev8_meta(data_dir, docId="PDF-TEST")).json()
    assert body["ok"] is False
    assert body["errors"] == ["PDF-TEST is a PDF-only document. Upload its PDF, or use a different document ID for an XML manual."]
    assert body["document"]["exists"] is True  # found by its exact ID; refused for its format


def test_the_sample_pdf_only_bulletin_refuses_an_xml_file(sample_set, client_as, data_dir):
    body = check(client_as("alex.rivera"), "BUL-26-01_Rev2.xml", wom_rev8_meta(data_dir, docId="BUL-26-01", revision="2")).json()
    assert body["ok"] is False
    assert "BUL-26-01 is a PDF-only document. Upload its PDF, or use a different document ID for an XML manual." in body["errors"]


def test_a_file_over_the_size_limit_is_refused_before_it_is_read(client_as, monkeypatch):
    assert views.MAX_FILE_BYTES == 64 * 1024 * 1024  # the real limit: 64 MB
    monkeypatch.setattr(views, "MAX_FILE_BYTES", 1024 * 1024)  # so the test needs only a 1 MB file

    def must_not_run(*args, **kwargs):
        raise AssertionError("an oversized file must be neither read nor checked")

    # Build the request body first: the test client itself reads the file while encoding it.
    upload = SimpleUploadedFile("FM-S100_Rev4.xml", b"x" * (1024 * 1024 + 1), content_type="application/xml")
    body = encode_multipart(BOUNDARY, {"file": upload})
    monkeypatch.setattr(views, "check_xml", must_not_run)
    monkeypatch.setattr(InMemoryUploadedFile, "read", must_not_run)  # how the view would read it
    response = client_as("alex.rivera").post(URL, body, content_type=MULTIPART_CONTENT)
    assert response.status_code == 400
    assert response.json() == {"file": ["FM-S100_Rev4.xml is 2 MB; the limit is 1 MB."]}  # rounded up, never "1 MB"


def test_a_file_exactly_at_the_size_limit_is_checked(client_as, monkeypatch):
    monkeypatch.setattr(views, "MAX_FILE_BYTES", 1024 * 1024)
    response = check(client_as("alex.rivera"), "edge.xml", b"x" * (1024 * 1024))
    assert response.status_code == 200
    assert response.json()["errors"][0].startswith("The file is not well-formed XML")  # it was read and parsed


# Document IDs (the Technical Lead's decision): matched exactly as written, and an ID that
# differs from a library document only in case is refused, never treated as a new document


@pytest.mark.parametrize("user", ["alex.rivera", "dana.brooks"])  # not WOM's owner contact; its owner contact
def test_a_lower_case_twin_of_a_library_id_is_refused_and_is_not_a_new_document(sample_set, client_as, data_dir, user):
    """`wom` when WOM exists: since IDs must be capitals, digits and hyphens, the character rule
    refuses it before any lookup, so it can neither become a new document nor slip past the
    ownership rule for WOM."""
    body = check(client_as(user), "wom_Rev8.xml", wom_rev8_meta(data_dir, docId="wom")).json()
    assert body["ok"] is False
    assert body["errors"] == [bad_id_characters("wom")]
    assert body["document"] is None and body["revision"] is None


def test_a_case_only_clash_is_found_the_other_way_round_too(sample_set, db, data_dir):
    """Library ID in lower case, file in upper case; the shared check (used by T3 too) refuses it."""
    Document.objects.create(doc_id="lower-doc", title="A synthetic test document", doc_type="FM")
    result = check_xml(wom_rev8_meta(data_dir, docId="LOWER-DOC"), "LOWER-DOC_Rev8.xml")
    assert result["ok"] is False
    assert result["errors"] == ["The document ID is LOWER-DOC, but lower-doc is already in the library. Use the exact spelling."]


# Document details (the Technical Lead's decision): the library record is authoritative. A
# different <docType> or <owner> in the file is a warning, never an error by itself


def test_a_different_owner_in_the_file_is_a_warning_and_the_library_record_is_kept(sample_set, client_as, data_dir):
    body = check(client_as("dana.brooks"), "WOM_Rev8.xml", wom_rev8_meta(data_dir, owner="Sample Flight Standards")).json()
    assert body["ok"] is True and body["errors"] == []
    assert body["warnings"] == [MISMATCHED_OWNER.format(file="Sample Flight Standards", library="Sample Technical Publications")]
    assert Document.objects.get(doc_id="WOM").owner_department == "Sample Technical Publications"


def test_a_different_document_type_in_the_file_is_a_warning_and_the_library_record_is_kept(sample_set, client_as, data_dir):
    body = check(client_as("dana.brooks"), "WOM_Rev8.xml", wom_rev8_meta(data_dir, docType="FM")).json()
    assert body["ok"] is True and body["errors"] == []
    assert body["warnings"] == ["The file says document type FM; the library has WOM. The library record is kept."]
    assert Document.objects.get(doc_id="WOM").doc_type == "WOM"


def test_claiming_an_owner_in_the_file_does_not_give_the_right_to_upload(sample_set, client_as, data_dir):
    """Alex is the owner contact for Sample Flight Standards, not for WOM."""
    body = check(client_as("alex.rivera"), "WOM_Rev8.xml", wom_rev8_meta(data_dir, owner="Sample Flight Standards")).json()
    assert body["ok"] is False
    assert body["errors"] == [NOT_WOM_OWNER]
    assert MISMATCHED_OWNER.format(file="Sample Flight Standards", library="Sample Technical Publications") in body["warnings"]


# Chapter, section and topic content: store_content() (T2) writes each node's id, number and
# title, and each block's id, into Node and Block columns


def node_too_long(kind: str, node_id: str, what: str, length: int, limit: int) -> str:
    return f"{kind} {node_id} has {what} of {length} characters. Use at most {limit} characters."


@pytest.mark.parametrize("extra, refused", [(0, False), (1, True)], ids=["at-the-limit", "one-over"])
@pytest.mark.parametrize("where", ["topic-id", "topic-number", "topic-title", "chapter-title", "section-title", "block-id"])
def test_chapter_section_topic_and_block_text_must_fit_their_columns(sample_set, client_as, data_dir, where, extra, refused):
    if where.endswith("-id"):
        model, field = (Block, "block_id") if where == "block-id" else (Node, "node_id")
    else:
        model, field = Node, where.split("-")[1]
    length = model._meta.get_field(field).max_length + extra
    if where == "topic-id":
        # wom-t0120 is the target of two cross-references, so the id and both references must
        # change together; if they did not, the parser would refuse the file for a broken
        # cross-reference before the length check, and the at-the-limit case would fail.
        new = "wom-t" + "0" * (length - 5)
        data = wom_rev8_with(data_dir, b'"wom-t0120"', f'"{new}"'.encode(), count=-1)
        assert data.count(f'"{new}"'.encode()) == 3 and b'"wom-t0120"' not in data  # element and both references
        message = f"Topic id {new} is {length} characters long. Use an id of at most {length - 1} characters."
    elif where == "block-id":
        new = "wom-p" + "0" * (length - 5)
        data = wom_rev8_with(data_dir, b'"wom-p00001"', f'"{new}"'.encode(), count=-1)
        message = f"Block id {new} in topic wom-t0001 is {length} characters long. Use an id of at most {length - 1} characters."
    elif where == "topic-number":
        data = wom_rev8_with(data_dir, b'<topic id="wom-t0001" number="01.10.1">', f'<topic id="wom-t0001" number="{"1" * length}">'.encode())
        message = node_too_long("Topic", "wom-t0001", "a number", length, length - 1)
    else:
        kind, node_id, title = {
            "topic-title": ("Topic", "wom-t0001", "Documentation Topic 1"),
            "chapter-title": ("Chapter", "wom-c01", "International Operations General"),
            "section-title": ("Section", "wom-s001", "Documentation"),
        }[where]
        data = wom_rev8_with(data_dir, f"<title>{title}</title>".encode(), f"<title>{'T' * length}</title>".encode())
        message = node_too_long(kind, node_id, "a <title>", length, length - 1)
    body = check(client_as("dana.brooks"), "WOM_Rev8.xml", data).json()
    if refused:
        assert body["errors"] == [message]
        assert body["ok"] is False
    else:
        assert body["errors"] == [] and body["ok"] is True  # the real parser and schema accept it


def test_an_xml_entity_is_refused_with_how_to_fix_it(sample_set, client_as, data_dir):
    """The hardened parser leaves entities unexpanded, so their text would be lost (and the schema
    check would fail with an internal error): refused instead, before the schema check."""
    head, rest = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_text(encoding="utf-8").split("?>", 1)
    xml = head + '?>\n<!DOCTYPE manual [<!ENTITY co "Sample Air">]>' + re.sub(r"(<para[^>]*>)", r"\1&co; ", rest, count=1)
    response = check(client_as("dana.brooks"), "WOM_Rev8.xml", xml.encode())
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False and len(body["errors"]) == 1, body["errors"]
    assert re.fullmatch(r"The file uses the XML entity &co; \(line \d+\)\. Replace it with its text and upload it again\.", body["errors"][0])
