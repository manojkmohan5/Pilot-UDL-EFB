"""Filterable compliance: tags written in the XML (UDL's extension of the sample schema), the
reader's and search's filter, and the release package. The revision is Team 1's test file
WOM Rev 9: the text of WOM Rev 8 with IOSA on chapter 03, ETOPS on section 01.20, FAA-121 on
topics 01.10.3 and 01.10.5, and EASA on three blocks (one also FAA-121)."""
import pytest

from core.models import Block, Node, Revision
from ingest.intake import receive_xml
from release.format import nodes_for, revision_object

pytestmark = pytest.mark.django_db

TAGS = ["EASA", "ETOPS", "FAA-121", "IOSA"]
SEARCH = "/api/library/search/"


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture
def wom9(sample_set, users, data_dir, media):
    data = (data_dir / "team-test" / "WOM_Rev9_compliance-test.xml").read_bytes()
    dana = users["dana.brooks"]  # WOM's owner contact, cleared for SSI
    return receive_xml(data, "WOM_Rev9_compliance-test.xml", source=Revision.Source.UPLOAD, author=dana, actor=dana)


def topics_of(tree: dict) -> dict:
    return {t["node_id"]: t for c in tree["chapters"] for s in c["sections"] for t in s["topics"]}


def test_an_upload_stores_the_tags_on_each_element_and_the_revision(wom9):
    assert wom9.compliance == TAGS
    assert Node.objects.get(revision=wom9, node_id="wom-c03").compliance == ["IOSA"]
    assert Node.objects.get(revision=wom9, node_id="wom-t0003").compliance == ["FAA-121"]
    assert Block.objects.get(revision=wom9, block_id="wom-p00167").compliance == ["EASA", "FAA-121"]
    assert Block.objects.get(revision=wom9, block_id="wom-p00166").compliance == []
    assert Revision.objects.get(document__doc_id="WOM", number=7).compliance == []  # the client's file has none


def test_the_tree_says_which_tags_apply_to_each_topic(client_as, wom9):
    tree = client_as("dana.brooks").get(f"/api/library/revisions/{wom9.pk}/tree/").json()
    assert tree["revision"]["compliance"] == TAGS
    assert {c["node_id"]: c["compliance"] for c in tree["chapters"]} == {"wom-c01": [], "wom-c02": [], "wom-c03": ["IOSA"]}
    topics = topics_of(tree)
    assert (topics["wom-t0003"]["compliance"], topics["wom-t0003"]["compliance_in"]) == (["FAA-121"], ["FAA-121"])
    assert topics["wom-t0010"]["compliance_in"] == ["ETOPS"]  # section 01.20 is tagged
    assert (topics["wom-t0025"]["compliance"], topics["wom-t0025"]["compliance_in"]) == ([], ["EASA", "FAA-121"])  # its blocks
    assert topics["wom-t0001"]["compliance_in"] == []
    assert sum("IOSA" in t["compliance_in"] for t in topics.values()) == 80  # every topic of chapter 03


def test_the_topic_gives_the_tags_of_the_whole_topic_and_of_each_block(client_as, wom9):
    dana = client_as("dana.brooks")
    body = dana.get(f"/api/library/revisions/{wom9.pk}/topics/wom-t0025/").json()
    assert body["topic"]["compliance"] == []
    blocks = {b["block_id"]: b["compliance"] for b in body["blocks"]}
    assert (blocks["wom-p00165"], blocks["wom-p00167"], blocks["wom-p00166"]) == (["EASA"], ["EASA", "FAA-121"], [])
    region2 = Node.objects.filter(revision=wom9, kind="topic", parent__parent__node_id="wom-c03").order_by("position").first()
    assert dana.get(f"/api/library/revisions/{wom9.pk}/topics/{region2.node_id}/").json()["topic"]["compliance"] == ["IOSA"]
    assert dana.get(f"/api/library/revisions/{wom9.pk}/topics/wom-t0010/").json()["topic"]["compliance"] == ["ETOPS"]


def test_search_lists_everything_a_tag_applies_to_and_filters_words_by_it(client_as, wom9):
    dana = client_as("dana.brooks")
    listed = dana.get(SEARCH, {"compliance": "EASA", "scope": "all", "doc": "WOM"}).json()
    assert (listed["q"], listed["compliance"], listed["total"]) == ("", "EASA", 3)
    assert [r["node_id"] for r in listed["results"]] == ["wom-p00165", "wom-p00167", "wom-p00188"]  # document order
    assert all(r["revision"]["id"] == wom9.pk and r["snippet"] for r in listed["results"])

    etops = dana.get(SEARCH, {"compliance": "ETOPS", "scope": "all", "doc": "WOM", "limit": 200}).json()
    assert etops["total"] == Block.objects.filter(revision=wom9, topic__parent__node_id="wom-s002").count()

    text = Block.objects.get(revision=wom9, block_id="wom-p00165").text
    word = next(w for w in text.split() if w.isalpha() and len(w) >= 6)
    both = dana.get(SEARCH, {"q": word, "compliance": "EASA", "scope": "all"}).json()
    assert both["results"] and {r["node_id"] for r in both["results"]} <= {"wom-p00165", "wom-p00167", "wom-p00188", "wom-t0025", "wom-t0028"}
    everywhere = dana.get(SEARCH, {"q": word, "scope": "all"}).json()
    assert everywhere["total"] > both["total"]  # without the tag the same word is found far more often

    # A node id: found only when the tag applies to it.
    assert [r["node_id"] for r in dana.get(SEARCH, {"q": "wom-p00165", "compliance": "EASA", "scope": "all"}).json()["results"]][:1] == ["wom-p00165"]
    assert dana.get(SEARCH, {"q": "wom-p00166", "compliance": "EASA", "scope": "all"}).json()["results"] == []


def test_search_explains_what_it_needs(client_as, sample_set):
    alex = client_as("alex.rivera")
    assert alex.get(SEARCH, {}).json() == {"q": ["Enter at least 2 characters in q to search, or choose a compliance tag."]}
    assert alex.get(SEARCH, {"q": "x", "compliance": "EASA"}).json() == {
        "q": ["Enter at least 2 characters in q, or leave q empty to list everything tagged EASA."]
    }
    bad = alex.get(SEARCH, {"compliance": "IO/SA"})
    assert bad.status_code == 400 and list(bad.json()) == ["compliance"]
    assert alex.get(SEARCH, {"compliance": "NOT-USED", "scope": "all"}).json()["total"] == 0


def test_the_release_package_carries_the_tags_for_the_pilot_app(wom9):
    nodes = nodes_for(wom9)
    chapters = {c["nodeId"]: c for c in nodes["chapters"]}
    assert chapters["wom-c03"]["compliance"] == ["IOSA"] and chapters["wom-c01"]["compliance"] == []
    sections = {s["nodeId"]: s for c in nodes["chapters"] for s in c["sections"]}
    assert sections["wom-s002"]["compliance"] == ["ETOPS"]
    topics = {t["nodeId"]: t for s in sections.values() for t in s["topics"]}
    assert topics["wom-t0005"]["compliance"] == ["FAA-121"]
    assert {b["nodeId"]: b["compliance"] for b in topics["wom-t0025"]["blocks"]}["wom-p00167"] == ["EASA", "FAA-121"]
    assert revision_object(wom9, None)["compliance"] == TAGS
