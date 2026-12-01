"""T3: compare API, topic detail with block-level diffs, and the EFB-facing changes record."""
import json
from datetime import date

import pytest
from rest_framework.test import APIClient

from core.models import ApiToken, Block, Revision
from review.compare import get_comparison
from review.keys import load_key

pytestmark = pytest.mark.django_db

SPEC_KEYS = {"format", "docId", "fromRevision", "toRevision", "topics", "blocks", "labelOnly"}


def rev(doc_id: str, number: int) -> Revision:
    return Revision.objects.select_related("document").get(document__doc_id=doc_id, number=number)


def ids(items):
    return {item["id"] if isinstance(item, dict) else item for item in items}


@pytest.fixture
def jordan(sample_set, client_as):
    return client_as("jordan.chen")


def token_client(kind: str) -> APIClient:
    _, token = ApiToken.issue(f"Test {kind}", kind)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


# The changes record (changes.json)


def test_changes_fm_s100_rev2_to_3_equals_the_client_key_in_the_spec_shape(jordan):
    r = jordan.get("/api/review/changes/", {"doc": "FM-S100", "from": 2, "to": 3})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == SPEC_KEYS
    assert body["format"] == "udl-release/1" and body["docId"] == "FM-S100"
    assert (body["fromRevision"], body["toRevision"]) == (2, 3)
    assert list(body["topics"]) == ["added", "removed", "moved", "modified", "renumbered"]
    assert list(body["blocks"]) == ["added", "removed", "modified"]
    assert set(body["topics"]["added"][0]) == {"id", "number", "title"}
    assert set(body["topics"]["moved"][0]) == {"id", "from", "to", "title"}
    assert set(body["topics"]["renumbered"][0]) == {"id", "from", "to", "title"}
    assert isinstance(body["labelOnly"], int)

    key = load_key("FM-S100", 2, 3)
    for group, kinds in (("topics", ("added", "removed", "moved", "modified")), ("blocks", ("added", "removed", "modified"))):
        for kind in kinds:
            assert ids(body[group][kind]) == ids(key[group][kind]), f"{group} {kind}"


def test_changes_efb_token_can_read_and_oxygen_token_cannot(sample_set):
    params = {"doc": "FM-S100", "from": 2, "to": 3}
    assert token_client(ApiToken.Kind.EFB).get("/api/review/changes/", params).status_code == 200
    assert token_client(ApiToken.Kind.OXYGEN).get("/api/review/changes/", params).status_code == 403
    assert APIClient().get("/api/review/changes/", params).status_code in (401, 403)


def test_changes_refuses_a_revision_that_is_not_released(jordan):
    r = jordan.get("/api/review/changes/", {"doc": "FOM", "from": 12, "to": 13})
    assert r.status_code == 404
    assert "13" in r.json()["detail"]


def test_changes_refuses_an_approved_revision_to_an_efb_token(sample_set, client_as):
    fom13 = rev("FOM", 13)
    client_as("jordan.chen").post(f"/api/review/revisions/{fom13.pk}/approve/")
    r = token_client(ApiToken.Kind.EFB).get("/api/review/changes/", {"doc": "FOM", "from": 12, "to": 13})
    assert r.status_code == 404


def test_changes_has_no_record_for_a_pdf_only_document(jordan):
    issue1 = rev("BUL-26-01", 1)
    Revision.objects.create(document=issue1.document, number=2, label="Issue 2", status="released", source="team",
                            effective_date=date(2026, 10, 1))
    r = jordan.get("/api/review/changes/", {"doc": "BUL-26-01", "from": 1, "to": 2})
    assert r.status_code == 404 and "PDF-only" in r.json()["detail"]


def test_changes_names_the_field_on_bad_input(jordan):
    r = jordan.get("/api/review/changes/", {"doc": "FM-S100", "from": "two", "to": 3})
    assert r.status_code == 400 and "from" in r.json()
    assert "doc" in jordan.get("/api/review/changes/", {"from": 2, "to": 3}).json()


# The compare endpoint


def test_compare_returns_rows_filtered_by_kind_and_text(jordan):
    a, b = rev("FM-S100", 2), rev("FM-S100", 3)
    body = jordan.get("/api/review/compare/", {"from": a.pk, "to": b.pk}).json()
    assert body["changed"] == 17 and body["label_only"] == 9
    assert all(row["kinds"] != ["unchanged"] for row in body["rows"])

    moved = jordan.get("/api/review/compare/", {"from": a.pk, "to": b.pk, "kind": "moved"}).json()["rows"]
    assert {row["node_id"] for row in moved} == {"fm100-t0043", "fm100-t1123"}

    found = jordan.get("/api/review/compare/", {"from": a.pk, "to": b.pk, "q": "WINDOW HEAT"}).json()["rows"]
    assert "fm100-t1199" in [row["node_id"] for row in found]
    assert all("window heat" in (row["a"] or row["b"])["title"].lower() or "window heat" in row["b"]["title"].lower()
               for row in found)
    assert len(found) < len(body["rows"])


def test_compare_mismatched_documents_and_same_revision_are_400(jordan):
    r = jordan.get("/api/review/compare/", {"from": rev("FOM", 12).pk, "to": rev("FM-S100", 3).pk})
    assert r.status_code == 400 and "to" in r.json()
    r = jordan.get("/api/review/compare/", {"from": rev("FOM", 12).pk, "to": rev("FOM", 12).pk})
    assert r.status_code == 400
    r = jordan.get("/api/review/compare/", {"from": rev("FOM", 12).pk, "to": rev("FOM", 13).pk, "kind": "bogus"})
    assert r.status_code == 400 and "kind" in r.json()


def test_compare_needs_a_signed_in_person(sample_set):
    assert APIClient().get("/api/review/compare/", {"from": 1, "to": 2}).status_code in (401, 403)


# Topic detail


def test_topic_detail_modified_topic_has_a_word_diff(jordan):
    a, b = rev("FM-S100", 2), rev("FM-S100", 3)
    body = jordan.get(f"/api/review/compare/{a.pk}/{b.pk}/topics/fm100-t0001/").json()
    assert "modified" in body["topic"]["kinds"]
    modified = [blk for blk in body["blocks"] if blk["change"] == "modified"]
    assert modified
    ops = {piece["op"] for blk in modified for piece in blk["diff"]}
    assert ops & {"del", "ins"}
    unchanged = [blk for blk in body["blocks"] if blk["change"] == "unchanged"]
    assert all("diff" not in blk for blk in unchanged)


def test_topic_detail_shows_a_removed_block(jordan):
    a, b = rev("FM-S100", 2), rev("FM-S100", 3)
    removed = set(get_comparison(a, b)["blocks"]["removed"])
    block = Block.objects.select_related("topic").filter(revision=a, block_id__in=removed).first()
    body = jordan.get(f"/api/review/compare/{a.pk}/{b.pk}/topics/{block.topic.node_id}/").json()
    entry = next(blk for blk in body["blocks"] if blk["block_id"] == block.block_id)
    assert entry["change"] == "removed" and entry["b"] is None and entry["a"]["text"] == block.text


def test_topic_detail_unknown_topic_is_404(jordan):
    a, b = rev("FOM", 12), rev("FOM", 13)
    assert jordan.get(f"/api/review/compare/{a.pk}/{b.pk}/topics/fom-t9999/").status_code == 404


def test_topic_detail_removed_block_in_fom_rev13(jordan):
    a, b = rev("FOM", 12), rev("FOM", 13)
    topic = Block.objects.select_related("topic").get(revision=a, block_id="fom-p01510").topic.node_id
    body = jordan.get(f"/api/review/compare/{a.pk}/{b.pk}/topics/{topic}/").json()
    assert json.dumps(body)  # serializable
    assert [blk["change"] for blk in body["blocks"] if blk["block_id"] == "fom-p01510"] == ["removed"]
