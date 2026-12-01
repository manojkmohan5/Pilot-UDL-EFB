"""T4: the read-only API for pilot apps, in the shared content format."""
import json
import re

import pytest
from rest_framework.test import APIClient

from core.models import ApiToken

from . import bearer, rev

pytestmark = pytest.mark.django_db

BLOCK_KINDS = {"para", "note", "caution", "warning", "list", "table", "checklist", "melItem"}
CAMEL = re.compile(r"[a-z][A-Za-z0-9]*")


def keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys(item)


def topics_of(tree: dict) -> list[dict]:
    return [t for chapter in tree["chapters"] for section in chapter["sections"] for t in section["topics"]]


def test_the_clients_deep_links_resolve_on_fm_s100_rev_2(efb, data_dir):
    links = json.loads((data_dir / "deep_link_samples.json").read_text(encoding="utf-8"))["links"]
    rev2 = rev("FM-S100", 2)
    assert len(links) == 7
    for link in links:
        r = efb.get(f"/api/public/revisions/{rev2.pk}/nodes/{link['nodeId']}/")
        assert r.status_code == 200, link
        node = r.json()
        assert node["number"] == link["expectedNumber"], link
        if node["kind"] == "topic":  # the paragraph's expected title describes it, it is not a title
            assert node["title"] == link["expectedTitle"], link
    paragraph = efb.get(f"/api/public/revisions/{rev2.pk}/nodes/fm100-p00673/").json()
    assert paragraph["topic"] == {"nodeId": "fm100-t0097", "number": "03.10.1", "title": "Briefing: Fuel Crossfeed"}
    assert paragraph["block"]["kind"] == "para" and paragraph["block"]["text"] and isinstance(paragraph["pdfPage"], int)
    missing = efb.get(f"/api/public/revisions/{rev2.pk}/nodes/fm100-t9999/")
    assert missing.status_code == 404 and missing.json()["detail"] == "Node fm100-t9999 is not in FM-S100 15 JUL 2026."


def test_the_four_annotation_cases(efb, data_dir):
    path = data_dir / "revision-keys" / "annotation_test_cases_Rev1_to_Rev2.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    assert [c["case"] for c in cases] == ["unchanged", "changed", "moved", "removed"]
    for case in cases:
        r = efb.get("/api/public/annotations/classify/", {"doc": "FM-S100", "from": 1, "to": 2, "node": case["anchorNodeId"]})
        assert r.json() == {"case": case["case"], "guidance": case["expected"]}, case
    unknown = efb.get("/api/public/annotations/classify/", {"doc": "FM-S100", "from": 1, "to": 2, "node": "fm100-p99999"})
    assert unknown.json() == {"case": "not found", "guidance": "This node is not in the earlier revision."}


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"doc": "FM-S100", "from": 2, "to": 1, "node": "fm100-p00260"}, "to"),
        ({"doc": "FM-S100", "from": "one", "to": 2, "node": "fm100-p00260"}, "from"),
        ({"doc": "FM-S100", "from": 1, "to": 2}, "node"),
        ({"from": 1, "to": 2, "node": "fm100-p00260"}, "doc"),
    ],
)
def test_classify_names_a_missing_or_bad_parameter(efb, params, field):
    r = efb.get("/api/public/annotations/classify/", params)
    assert r.status_code == 400 and field in r.json()


def test_classify_needs_two_released_revisions(efb):
    r = efb.get("/api/public/annotations/classify/", {"doc": "FM-S100", "from": 3, "to": 9, "node": "fm100-p00260"})
    assert r.status_code == 404 and r.json()["detail"] == "FM-S100 has no released revision 9."
    assert efb.get("/api/public/annotations/classify/", {"doc": "FOM", "from": 12, "to": 13, "node": "x"}).status_code == 404


def test_a_revision_in_review_does_not_exist_for_pilot_apps(efb):
    fom13 = rev("FOM", 13)
    for path in ("", "tree/", "nodes/fom-t0001/", "package.zip"):
        r = efb.get(f"/api/public/revisions/{fom13.pk}/{path}")
        assert r.status_code == 404 and r.json()["detail"] == f"Revision {fom13.pk} is not released or does not exist.", path
    fom = next(d for d in efb.get("/api/public/documents/").json() if d["docId"] == "FOM")
    assert fom["inForce"]["number"] == 12 and fom["upcoming"] == []
    assert [r["number"] for r in efb.get("/api/public/documents/FOM/manifest/").json()["revisions"]] == [12]


def test_an_approved_revision_is_not_public_until_it_is_published(efb, fom13):
    """Approved revisions carry an effective date from their XML; still they are not released."""
    for path in ("", "tree/", "rendition.pdf", "package.zip"):
        assert efb.get(f"/api/public/revisions/{fom13.pk}/{path}").status_code == 404, path
    fom = next(d for d in efb.get("/api/public/documents/").json() if d["docId"] == "FOM")
    assert fom["upcoming"] == []
    assert efb.get("/api/public/resolve/", {"doc": "FOM", "node": "fom-t0001", "on": "2026-11-20"}).json()["revision"]["number"] == 12


def test_the_pdf_rendition(efb, publish, fom13):
    rev3 = rev("FM-S100", 3)
    r = efb.get(f"/api/public/revisions/{rev3.pk}/rendition.pdf", HTTP_ACCEPT="application/pdf")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert b"".join(r.streaming_content).startswith(b"%PDF")
    publish(fom13, "2026-11-15")  # written as XML only
    missing = efb.get(f"/api/public/revisions/{fom13.pk}/rendition.pdf")
    assert missing.status_code == 404 and missing.json()["detail"] == "FOM 15 NOV 2026 has no PDF rendition."


def test_a_huge_number_is_a_400_not_a_500(efb):
    r = efb.get("/api/public/annotations/classify/", {"doc": "FM-S100", "from": "9" * 5000, "to": 2, "node": "x"})
    assert r.status_code == 400 and "from" in r.json()


def test_who_may_read(sample_set, client_as):
    assert APIClient().get("/api/public/documents/").status_code == 401
    assert bearer("not-a-token").get("/api/public/documents/").status_code == 401
    _, oxygen = ApiToken.issue("Oxygen", ApiToken.Kind.OXYGEN)
    assert bearer(oxygen).get("/api/public/documents/").status_code == 403
    assert client_as("alex.rivera").get("/api/public/documents/").status_code == 200  # staff can try it too


def test_the_documents_list(efb):
    docs = {d["docId"]: d for d in efb.get("/api/public/documents/").json()}
    fm = docs["FM-S100"]
    assert set(fm) == {"docId", "title", "docType", "applicability", "contentFormat", "download", "inForce", "upcoming"}
    assert (fm["docType"], fm["contentFormat"], fm["download"]) == ("FM", "xml", "automatic")
    assert fm["inForce"] == {"id": rev("FM-S100", 2).pk, "number": 2, "label": "15 JUL 2026", "effectiveDate": "2026-07-15", "contentVersion": 1}
    assert [r["number"] for r in fm["upcoming"]] == [3]
    assert docs["BUL-26-01"]["contentFormat"] == "pdf" and docs["BUL-26-01"]["inForce"]["label"] == "01 SEP 2026"


def test_the_revision_in_force_on_a_date(efb):
    today = efb.get("/api/public/documents/FM-S100/in-force/").json()
    assert (today["id"], today["number"], today["state"]) == (rev("FM-S100", 2).pk, 2, "in_force")
    assert set(today) == {
        "id", "number", "label", "revisionDate", "effectiveDate", "publishedAt", "state", "contentVersion", "changeSummary",
        "classification", "compliance",
    }
    assert efb.get("/api/public/documents/FM-S100/in-force/", {"on": "2026-12-01"}).json()["number"] == 3
    early = efb.get("/api/public/documents/FM-S100/in-force/", {"on": "2026-01-01"})
    assert early.status_code == 404 and early.json()["detail"] == "No released revision of FM-S100 is in force on 2026-01-01."
    assert efb.get("/api/public/documents/FM-S100/in-force/", {"on": "2026-13-01"}).json() == {"on": ["Give the date as YYYY-MM-DD, for example 2026-12-01."]}
    assert efb.get("/api/public/documents/NOPE/in-force/").status_code == 404


def test_the_manifest_lists_every_release_with_the_one_before(efb):
    body = efb.get("/api/public/documents/FM-S100/manifest/").json()
    assert body["format"] == "udl-release/1" and body["document"]["ownerDepartment"] == "Sample Flight Standards"
    revisions = body["revisions"]
    assert [r["number"] for r in revisions] == [0, 1, 2, 3]
    assert [r["previousRevision"] for r in revisions] == [
        None,
        {"number": 0, "effectiveDate": "2026-01-15"},
        {"number": 1, "effectiveDate": "2026-04-15"},
        {"number": 2, "effectiveDate": "2026-07-15"},
    ]
    assert [r["state"] for r in revisions] == ["superseded", "superseded", "in_force", "scheduled"]
    rev3 = revisions[3]
    assert set(rev3) == {
        "id", "number", "label", "revisionDate", "effectiveDate", "publishedAt", "state", "contentVersion",
        "changeSummary", "classification", "compliance", "previousRevision", "counts", "links",
    }
    assert rev3["links"] == {
        "manifest": f"/api/public/revisions/{rev3['id']}/",
        "tree": f"/api/public/revisions/{rev3['id']}/tree/",
        "changes": "/api/review/changes/?doc=FM-S100&from=2&to=3",
        "rendition": f"/api/public/revisions/{rev3['id']}/rendition.pdf",
        "package": f"/api/public/revisions/{rev3['id']}/package.zip",
    }
    assert revisions[0]["links"]["changes"] is None
    assert rev3["counts"]["topics"] == 1193 and rev3["counts"]["pdfPages"] == 1083
    assert efb.get("/api/public/documents/NOPE/manifest/").status_code == 404


def test_the_revision_route_is_its_manifest_json(efb):
    rev3 = rev("FM-S100", 3)
    manifest = efb.get(f"/api/public/revisions/{rev3.pk}/").json()
    assert set(manifest) == {"format", "document", "revision", "previousRevision", "counts", "files", "source"}
    assert manifest["revision"]["label"] == "01 DEC 2026" and manifest["revision"]["publishedAt"] is None  # loaded already released
    assert manifest["files"] == {"nodes": "nodes.json", "changes": "changes.json", "content": "content.xml", "rendition": "rendition.pdf"}
    assert manifest["source"] == {"system": "United Document Library", "revisionUrl": f"/api/public/revisions/{rev3.pk}/"}
    bulletin = efb.get(f"/api/public/revisions/{rev('BUL-26-01', 1).pk}/").json()
    assert bulletin["files"] == {"nodes": None, "changes": None, "content": None, "rendition": "rendition.pdf"}
    assert bulletin["outline"][0] == {"title": "Section 1", "page": 1} and bulletin["counts"] == {"pdfPages": 5}


def test_the_tree_is_nodes_json(efb):
    rev2 = rev("FM-S100", 2)
    tree = efb.get(f"/api/public/revisions/{rev2.pk}/tree/").json()
    assert set(tree) == {"format", "docId", "revision", "chapters"} and (tree["docId"], tree["revision"]) == ("FM-S100", 2)
    topics = topics_of(tree)
    assert len(topics) == 1193
    assert sum(len(t["blocks"]) for t in topics) == rev2.counts["blocks"]
    assert set(topics[0]) == {"nodeId", "number", "title", "pdfPage", "ssi", "compliance", "blocks"}
    assert all(b["kind"] in BLOCK_KINDS and b["nodeId"] and b["compliance"] == [] for t in topics for b in t["blocks"])
    assert set(tree["chapters"][0]) == {"nodeId", "number", "title", "pdfPage", "compliance", "sections"}
    bulletin = efb.get(f"/api/public/revisions/{rev('BUL-26-01', 1).pk}/tree/")
    assert bulletin.status_code == 404 and "PDF only" in bulletin.json()["detail"]


def test_every_public_key_is_camel_case(efb, publish, fom13):
    publish(fom13, "2026-11-15")
    rev2 = rev("FM-S100", 2)
    urls = [
        "/api/public/documents/",
        "/api/public/documents/FM-S100/in-force/",
        "/api/public/documents/FM-S100/manifest/",
        f"/api/public/revisions/{rev2.pk}/",
        f"/api/public/revisions/{rev2.pk}/tree/",
        f"/api/public/revisions/{rev2.pk}/nodes/fm100-p00673/",
        f"/api/public/revisions/{rev('MEL-S100', 9).pk}/nodes/{rev('MEL-S100', 9).blocks.filter(kind='melItem').first().block_id}/",
        "/api/public/resolve/?doc=FM-S100&node=fm100-p00673",
        "/api/public/annotations/classify/?doc=FM-S100&from=1&to=2&node=fm100-p00260",
        "/api/public/events/?since=2026-01-01T00:00:00Z",
    ]
    for url in urls:
        r = efb.get(url)
        assert r.status_code == 200, url
        assert {k for k in keys(r.json()) if not CAMEL.fullmatch(k)} == set(), url
