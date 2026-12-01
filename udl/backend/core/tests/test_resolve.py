"""Deep links and annotation cases from the client's sample set."""
import json

import pytest

from core.models import Block, Revision
from core.resolve import classify_anchor, resolve_node

pytestmark = pytest.mark.django_db


def test_all_seven_sample_deep_links_resolve(sample_set, data_dir):
    links = json.loads((data_dir / "deep_link_samples.json").read_text(encoding="utf-8"))["links"]
    rev2 = Revision.objects.get(document__doc_id="FM-S100", number=2)
    for link in links:
        found = resolve_node(rev2, link["nodeId"])
        assert found is not None, link
        assert found.number == link["expectedNumber"], link
        if found.block is None:  # a block resolves to its topic's number and title
            assert found.title == link["expectedTitle"]
        assert found.pdf_page and found.pdf_page > 0


def test_all_four_annotation_cases_classify_as_the_client_expects(sample_set, data_dir):
    cases = json.loads((data_dir / "revision-keys" / "annotation_test_cases_Rev1_to_Rev2.json").read_text(encoding="utf-8"))
    rev1 = Revision.objects.get(document__doc_id="FM-S100", number=1)
    rev2 = Revision.objects.get(document__doc_id="FM-S100", number=2)
    for case in cases["cases"]:
        assert classify_anchor(case["anchorNodeId"], rev1, rev2) == case["case"], case


def test_topic_annotations_classify_as_the_answer_key_lists_the_topic(sample_set, data_dir):
    """The client's key lists every topic that changed from Rev 1 to Rev 2: an annotation on a
    removed topic is orphaned, on a modified one flagged (even if it also moved), on a moved one
    follows it, and on any other topic carries forward."""
    key = json.loads((data_dir / "revision-keys" / "FM-S100_Rev1_to_Rev2.json").read_text(encoding="utf-8"))["topics"]
    rev1 = Revision.objects.get(document__doc_id="FM-S100", number=1)
    rev2 = Revision.objects.get(document__doc_id="FM-S100", number=2)
    modified = {t["id"] for t in key["modified"]}
    expected = {t["id"]: "removed" for t in key["removed"]}
    expected |= {t["id"]: "changed" for t in key["modified"]}
    expected |= {t["id"]: "changed" if t["id"] in modified else "moved" for t in key["moved"]}
    listed = set(expected) | {t["id"] for t in key["added"]}
    for node_id in rev1.nodes.filter(kind="topic").exclude(node_id__in=listed).values_list("node_id", flat=True)[:5]:
        expected[node_id] = "unchanged"
    assert {node_id: classify_anchor(node_id, rev1, rev2) for node_id in expected} == expected


def test_checklist_item_annotations_classify_too(sample_set):
    rev1 = Revision.objects.get(document__doc_id="FM-S100", number=1)
    rev2 = Revision.objects.get(document__doc_id="FM-S100", number=2)
    assert classify_anchor("fm100-p00689", rev1, rev2) == "unchanged"  # Cabin Pressure Controller, Armed, in both
    assert classify_anchor("fm100-p03153", rev1, rev2) == "removed"  # its topic is gone in Rev 2
    checklist = Block.objects.get(revision=rev2, kind="checklist", content__checks__contains=[{"id": "fm100-p00689"}])
    checks = [dict(c, response="Off") if c["id"] == "fm100-p00689" else c for c in checklist.content["checks"]]
    Block.objects.filter(pk=checklist.pk).update(content={**checklist.content, "checks": checks})
    assert classify_anchor("fm100-p00689", rev1, rev2) == "changed"


def test_checklist_items_and_sections_resolve(sample_set):
    rev2 = Revision.objects.get(document__doc_id="FM-S100", number=2)
    checklist = rev2.blocks.filter(kind="checklist").first()
    check = resolve_node(rev2, checklist.content["checks"][0]["id"])
    assert check.kind == "check" and check.block.pk == checklist.pk and check.topic.pk == checklist.topic.pk
    section = resolve_node(rev2, "fm100-s001")
    assert section.kind == "section" and section.topic.kind == "topic" and section.topic.parent.node_id == "fm100-s001"
    assert resolve_node(rev2, "fm100-t9999") is None
    assert classify_anchor("fm100-p99999", rev2, rev2) == "not found"
