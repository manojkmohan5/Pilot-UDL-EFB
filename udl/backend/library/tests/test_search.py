"""T4: search."""
import time

import pytest

from library.views import snippet

pytestmark = pytest.mark.django_db

URL = "/api/library/search/"
PHRASE = "Ground Proximity Monitor"


def test_phrase_search_in_force_returns_exact_text(sample_set, client_as):
    client = client_as("alex.rivera")
    started = time.perf_counter()
    data = client.get(URL, {"q": PHRASE, "doc": "FM-S100"}).json()
    assert time.perf_counter() - started < 1
    assert data["scope"] == "in_force" and data["total"] >= len(data["results"]) > 0
    assert {(r["revision"]["doc_id"], r["revision"]["label"], r["revision"]["state"]) for r in data["results"]} == {("FM-S100", "15 JUL 2026", "in_force")}
    for r in data["results"]:
        assert PHRASE in (r["snippet"] if r["match"] == "text" else r["title"])
        assert r["pdf_page"] and r["number"] and r["title"]
    everywhere = client.get(URL, {"q": PHRASE}).json()
    assert everywhere["total"] > data["total"] and all(r["revision"]["state"] == "in_force" for r in everywhere["results"])


def test_node_id_comes_first(sample_set, client_as):
    first = client_as("jordan.chen").get(URL, {"q": "fm100-t0098"}).json()["results"][0]
    assert (first["number"], first["kind"], first["match"], first["node_id"]) == ("03.10.2", "topic", "id", "fm100-t0098")
    block = client_as("jordan.chen").get(URL, {"q": "fm100-p00673"}).json()["results"][0]
    assert block["number"] == "03.10.1" and block["kind"] == "para" and block["snippet"]


def test_doc_filter_scope_and_no_match(sample_set, client_as):
    client = client_as("sam.okafor")
    wom = client.get(URL, {"q": "Probe Heat", "doc": "WOM"}).json()
    assert wom["results"] and {r["revision"]["doc_id"] for r in wom["results"]} == {"WOM"}
    all_revisions = client.get(URL, {"q": "fm100-t0098", "scope": "all"}).json()
    assert {r["revision"]["label"] for r in all_revisions["results"]} == {"15 JAN 2026", "15 APR 2026", "15 JUL 2026", "01 DEC 2026"}
    assert {r["revision"]["state_label"] for r in all_revisions["results"]} == {"Superseded", "In force", "Scheduled"}
    nothing = client.get(URL, {"q": "zebra crossing umbrella"}).json()
    assert nothing["total"] == 0 and nothing["results"] == []


def test_bad_parameters_name_the_field(sample_set, client_as):
    client = client_as("alex.rivera")
    for q in ("", " ", "a"):
        short = client.get(URL, {"q": q})
        assert short.status_code == 400 and "q" in short.json()
    assert "scope" in client.get(URL, {"q": "fuel", "scope": "draft"}).json()
    assert len(client.get(URL, {"q": "pilot", "limit": 3}).json()["results"]) == 3


def test_snippet_finds_a_quoted_phrase_and_whole_words():
    text = " ".join(f"word{i}" for i in range(80)) + " ask the service desk. Check the Probe Heat and the ice light. " + " ".join(f"tail{i}" for i in range(80))
    assert "Probe Heat" in snippet(text, '"Probe Heat"')
    assert " ice light" in snippet(text, "ice")  # not the "ice" inside "service"
    assert "Probe Heat" in snippet(text, "probe -service or heat")


def test_node_id_matches_respect_the_limit(sample_set, client_as):
    body = client_as("alex.rivera").get("/api/library/search/", {"q": "fm100-t0098", "scope": "all", "limit": 1}).json()
    assert len(body["results"]) == 1


def test_a_long_query_and_strangers_are_refused(sample_set, client_as):
    from rest_framework.test import APIClient

    assert "q" in client_as("alex.rivera").get("/api/library/search/", {"q": "x" * 201}).json()
    assert APIClient().get("/api/library/search/", {"q": "fuel"}).status_code in (401, 403)


def test_snippet_is_the_source_text_cut_at_word_boundaries():
    text = " ".join(f"word{i}" for i in range(200)) + " the Ground Proximity Monitor indication " + " ".join(f"tail{i}" for i in range(200))
    cut = snippet(text, "ground proximity monitor")
    assert "Ground Proximity Monitor" in cut and cut in text and len(cut) <= 240
    assert cut.split()[0].startswith("word") and cut.split()[0] in text.split() and cut.split()[-1] in text.split()
    assert snippet("Short text.", "text") == "Short text."
