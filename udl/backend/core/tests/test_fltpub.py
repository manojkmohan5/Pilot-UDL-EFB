"""The XML reader against the client's files and Team 1's upload samples. No database."""
import json

import pytest

from core import fltpub


@pytest.fixture(scope="module")
def catalog(data_dir):
    return json.loads((data_dir / "catalog.json").read_text(encoding="utf-8"))


def _counts(catalog, doc_id, rev):
    doc = next(d for d in catalog["documents"] if d["id"] == doc_id)
    return next(r for r in doc["revisions"] if r["rev"] == rev)["counts"]


def test_client_revision_parses_with_expected_counts(data_dir, catalog):
    data = (data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes()
    parsed = fltpub.parse(data)
    assert parsed.ok, parsed.errors
    assert parsed.meta["docId"] == "FM-S100" and parsed.meta["revision"] == "2"
    assert parsed.counts == _counts(catalog, "FM-S100", 2)
    assert fltpub.schema_errors(data) == []


def test_every_block_kind_is_read(data_dir):
    fm = fltpub.parse((data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes())
    mel = fltpub.parse((data_dir / "xml" / "MEL-S100_Rev9.xml").read_bytes())
    kinds = {b.kind for b in fm.blocks.values()} | {b.kind for b in mel.blocks.values()}
    assert kinds >= {"para", "note", "caution", "list", "table", "checklist", "melItem"}
    checklist = next(b for b in fm.blocks.values() if b.kind == "checklist")
    assert checklist.content["checks"][0]["id"] in fm.check_ids
    assert fm.check_ids[checklist.content["checks"][0]["id"]] == checklist.id


def test_xref_label_change_is_not_a_content_change(data_dir):
    """fm100-p01197 only shows a target's new number between Rev 0 and Rev 1."""
    a = fltpub.parse((data_dir / "xml" / "FM-S100_Rev0.xml").read_bytes()).blocks["fm100-p01197"]
    b = fltpub.parse((data_dir / "xml" / "FM-S100_Rev1.xml").read_bytes()).blocks["fm100-p01197"]
    assert a.text != b.text
    assert a.canon == b.canon and a.canon_hash == b.canon_hash


def test_team_upload_sample_is_valid(data_dir):
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes()
    assert fltpub.parse(data).ok
    assert fltpub.schema_errors(data) == []


def test_missing_node_id_is_refused_with_a_fix(data_dir):
    parsed = fltpub.parse((data_dir / "team-test" / "broken_missing-node-id.xml").read_bytes())
    assert not parsed.ok
    assert any("has no id" in e and "permanent id" in e for e in parsed.errors)
    assert fltpub.schema_errors((data_dir / "team-test" / "broken_missing-node-id.xml").read_bytes())


def test_wrong_namespace_is_refused_with_a_fix(data_dir):
    parsed = fltpub.parse((data_dir / "team-test" / "broken_wrong-namespace.xml").read_bytes())
    assert not parsed.ok
    assert fltpub.NS in parsed.errors[0] and "xmlns" in parsed.errors[0]


@pytest.mark.parametrize(
    "data, fragment",
    [
        (b"", "The file is empty"),
        (b"<manual", "not well-formed"),
        (b'<book xmlns="urn:sample:fltpub:1.0"/>', "root element is <book>"),
        (b'<manual xmlns="urn:sample:fltpub:1.0" id="X" docType="FM"/>', "no <meta>"),
    ],
)
def test_bad_files_get_plain_language_errors(data, fragment):
    parsed = fltpub.parse(data)
    assert not parsed.ok and fragment in parsed.errors[0]


def test_entities_are_not_expanded():
    evil = b"""<?xml version="1.0"?><!DOCTYPE m [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>
    <manual xmlns="urn:sample:fltpub:1.0" id="X" docType="FM"><meta><docId>&b;</docId></meta></manual>"""
    parsed = fltpub.parse(evil)
    assert "aaaa" not in json.dumps(parsed.meta)


def test_a_schema_error_names_the_line_plainly_and_says_how_to_fix_it(data_dir):
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes().replace(b'<row header="true">', b'<row header="yes">', 1)
    assert fltpub.parse(data).ok  # the reader accepts it; only the schema refuses it
    assert fltpub.schema_errors(data)[0] == (
        "Line 25: Element 'row', attribute 'header': 'yes' is not a valid value of the atomic type 'xs:boolean'. "
        "Correct it so the file matches the manual schema (sample-fltpub.xsd), then upload it again."
    )


# Filterable compliance: UDL's extension of the sample schema


def test_compliance_tags_are_read_on_every_level_and_are_not_content(data_dir):
    data = (data_dir / "team-test" / "WOM_Rev9_compliance-test.xml").read_bytes()
    tagged = fltpub.parse(data)
    plain = fltpub.parse((data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes())
    assert tagged.ok, tagged.errors
    assert fltpub.schema_errors(data) == []
    assert tagged.compliance == ["EASA", "ETOPS", "FAA-121", "IOSA"]
    assert {n.id: n.compliance for n in tagged.nodes if n.compliance} == {
        "wom-c03": ["IOSA"], "wom-s002": ["ETOPS"], "wom-t0003": ["FAA-121"], "wom-t0005": ["FAA-121"],
    }
    assert {b.id: b.compliance for b in tagged.blocks.values() if b.compliance} == {
        "wom-p00165": ["EASA"], "wom-p00167": ["EASA", "FAA-121"], "wom-p00188": ["EASA"],
    }
    # Tags are not content: every block hashes as it did without them, so no tag shows as a text change.
    assert {k: b.canon_hash for k, b in tagged.blocks.items()} == {k: b.canon_hash for k, b in plain.blocks.items()}


def test_the_clients_files_carry_no_compliance_tags(data_dir):
    assert fltpub.parse((data_dir / "xml" / "FM-S100_Rev2.xml").read_bytes()).compliance == []


def _tag_topic(data_dir, value: str) -> bytes:
    data = (data_dir / "team-test" / "WOM_Rev8_team-test.xml").read_bytes()
    old = b'<topic id="wom-t0001" number="01.10.1"'
    assert old in data
    return data.replace(old, old + f' compliance="{value}"'.encode(), 1)


def test_a_repeated_compliance_tag_counts_once(data_dir):
    parsed = fltpub.parse(_tag_topic(data_dir, " IOSA  ETOPS IOSA "))
    assert parsed.ok and next(n for n in parsed.nodes if n.id == "wom-t0001").compliance == ["IOSA", "ETOPS"]


@pytest.mark.parametrize("value, message", [
    ("IO/SA", 'Topic wom-t0001 has the compliance tag "IO/SA". Use letters, digits, ".", "-", "_" and ":" in a tag, and separate tags with spaces.'),
    ("X" * 61, "Topic wom-t0001 has a compliance tag of 61 characters. Use tags of at most 60 characters."),
    (" ".join(f"T{i}" for i in range(21)), "Topic wom-t0001 has 21 compliance tags. Use at most 20 on one element."),
])
def test_a_bad_compliance_tag_is_refused_with_how_to_fix_it(data_dir, value, message):
    parsed = fltpub.parse(_tag_topic(data_dir, value))
    assert not parsed.ok and message in parsed.errors
