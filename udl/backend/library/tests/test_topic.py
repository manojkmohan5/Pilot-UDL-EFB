"""T2: the topic endpoint."""
import pytest

from core.models import Revision

pytestmark = pytest.mark.django_db


def _url(doc_id: str, number: int, node_id: str) -> str:
    rev = Revision.objects.get(document__doc_id=doc_id, number=number)
    return f"/api/library/revisions/{rev.pk}/topics/{node_id}/"


def test_topic_with_blocks_in_order_and_neighbours(sample_set, client_as):
    data = client_as("alex.rivera").get(_url("FM-S100", 2, "fm100-t0098")).json()
    assert data["topic"]["number"] == "03.10.2" and data["topic"]["title"] == "Flow: Wing Anti-Ice"
    assert data["topic"]["pdf_page"] > 0 and data["focus"] is None
    assert data["chapter"]["number"] == "03" and data["section"]["number"] == "03.10"
    assert data["prev"]["number"] == "03.10.1" and data["next"]["number"] == "03.10.3"
    assert [b["position"] for b in data["blocks"]] == list(range(len(data["blocks"])))


def test_xrefs_carry_their_resolved_target(sample_set, client_as):
    # fm100-t0098 has no cross-reference in the sample set; fm100-t0554 (07.10.7) does
    data = client_as("alex.rivera").get(_url("FM-S100", 2, "fm100-t0554")).json()
    xrefs = [s for b in data["blocks"] for s in b["content"].get("segments", []) if "xref" in s]
    assert xrefs and all(s["label"] and "resolved" in s for s in xrefs)
    for s in xrefs:
        assert s["resolved"]["node_id"] == s["xref"] and s["resolved"]["kind"] == "topic"
        assert s["resolved"]["number"] and s["resolved"]["title"]
    plain = [s for b in data["blocks"] for s in b["content"].get("segments", []) if "text" in s]
    assert plain and all("resolved" not in s for s in plain)


def test_block_id_opens_its_topic_with_focus(sample_set, client_as):
    data = client_as("jordan.chen").get(_url("FM-S100", 2, "fm100-p00673")).json()
    assert data["topic"]["number"] == "03.10.1" and data["focus"] == "fm100-p00673"
    assert "fm100-p00673" in [b["block_id"] for b in data["blocks"]]


def test_chapter_and_section_open_their_first_topic(sample_set, client_as):
    client = client_as("jordan.chen")
    tree = client.get(_url("FM-S100", 2, "x").replace("topics/x/", "tree/")).json()["chapters"]
    chapter, section = tree[2], tree[2]["sections"][0]
    for node in (chapter, section):
        data = client.get(_url("FM-S100", 2, node["node_id"])).json()
        assert data["topic"]["node_id"] == section["topics"][0]["node_id"] and data["focus"] is None


def test_checklist_and_mel_item_content(sample_set, client_as):
    client = client_as("sam.okafor")
    checklist = next(b for b in client.get(_url("FM-S100", 2, "fm100-t0196")).json()["blocks"] if b["kind"] == "checklist")
    assert checklist["content"]["checks"] and set(checklist["content"]["checks"][0]) == {"id", "challenge", "response"}
    item = next(b for b in client.get(_url("MEL-S100", 9, "mel100-t0001")).json()["blocks"] if b["kind"] == "melItem")
    assert item["content"]["category"] == "D" and item["content"]["installed"] == "2" and item["content"]["required"] == "1"
    assert item["content"]["remarks"].startswith("During preflight, the relief pilot should verify")


def test_first_topic_has_no_prev_and_unknown_id_is_404(sample_set, client_as):
    client = client_as("alex.rivera")
    assert client.get(_url("FM-S100", 2, "fm100-t1193")).json()["prev"] is None
    missing = client.get(_url("FM-S100", 2, "fm100-t9999"))
    assert missing.status_code == 404 and "fm100-t9999 is not in this revision" in missing.json()["detail"]
