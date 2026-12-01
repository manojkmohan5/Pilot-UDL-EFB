"""T2 and the Releases page's data: approved revisions, the releases list, the effective-date tool."""
import pytest

pytestmark = pytest.mark.django_db


def test_the_effective_date_tool_answers_for_a_date(client_as, sample_set):
    client = client_as("alex.rivera")

    def on(day: str) -> dict:
        r = client.get("/api/release/effective/", {"doc": "FM-S100", "on": day})
        assert r.status_code == 200, r.json()
        return r.json()

    assert on("2026-11-30")["in_force"]["number"] == 2
    december = on("2026-12-01")
    assert december["in_force"]["number"] == 3
    assert december["in_force"]["state"] == "scheduled"  # the state stays today's
    january = on("2026-01-01")
    assert january["in_force"] is None
    assert [r["number"] for r in january["upcoming"]] == [0, 1, 2, 3]
    assert january["on"] == "2026-01-01" and january["document"]["doc_id"] == "FM-S100"


def test_the_effective_date_tool_defaults_to_today_and_covers_every_document(client_as, sample_set):
    body = client_as("alex.rivera").get("/api/release/effective/").json()
    by_doc = {item["document"]["doc_id"]: item for item in body}
    assert by_doc["FM-S100"]["on"] == "2026-10-15"
    assert by_doc["FM-S100"]["in_force"]["number"] == 2
    assert by_doc["FOM"]["in_force"]["number"] == 12  # Rev 13 is in review, so it is not a release
    assert by_doc["BUL-26-01"]["in_force"]["label"] == "01 SEP 2026"


@pytest.mark.parametrize("day", ["2026-13-01", "01/12/2026", "tomorrow"])
def test_a_bad_date_names_the_field(client_as, sample_set, day):
    r = client_as("alex.rivera").get("/api/release/effective/", {"doc": "FM-S100", "on": day})
    assert r.status_code == 400 and r.json()["on"] == ["Give the date as YYYY-MM-DD, for example 2026-12-01."]


def test_an_unknown_document_is_404(client_as, sample_set):
    assert client_as("alex.rivera").get("/api/release/effective/", {"doc": "NOPE"}).status_code == 404


def test_releases_newest_publication_first_with_delivery_and_package(client_as, publish, fom13):
    publish(fom13, "2026-11-15")
    rows = client_as("alex.rivera").get("/api/release/releases/").json()
    first = rows[0]
    assert (first["doc_id"], first["number"], first["state"]) == ("FOM", 13, "scheduled")
    assert first["title"] == "Sample Flight Operations Manual"
    assert first["delivery"] == {"delivered": 0, "consumers": 0}
    assert first["package_url"] == f"/api/public/revisions/{fom13.pk}/package.zip"
    fm = {r["number"]: r["state"] for r in rows if r["doc_id"] == "FM-S100"}
    assert fm == {0: "superseded", 1: "superseded", 2: "in_force", 3: "scheduled"}
    assert all(r["status"] == "released" for r in rows)


def test_releases_of_one_document(client_as, sample_set):
    rows = client_as("alex.rivera").get("/api/release/releases/", {"doc": "FM-S100"}).json()
    assert sorted(r["number"] for r in rows) == [0, 1, 2, 3]
    assert {r["doc_id"] for r in rows} == {"FM-S100"}


def test_approved_revisions_say_who_may_publish_and_from_when(client_as, fom13):
    body = client_as("sam.okafor").get("/api/release/approved/").json()
    assert body["today"] == "2026-10-15"  # the server's day decides scheduled or in force, not the browser's
    item = body["revisions"][0]
    assert (item["doc_id"], item["number"], item["title"]) == ("FOM", 13, "Sample Flight Operations Manual")
    assert item["publish"] == {"ok": True, "why": ""}
    assert item["previous_effective_date"] == "2026-05-15"  # a revision is named by its date: the next one comes after it
    assert item["earliest_effective_date"] == "2026-05-16" and body["label_format"] == "%d %b %Y"
    assert [(r["label"], r["effective_date"]) for r in item["releases"]] == [("15 MAY 2026", "2026-05-15")]
    refused = client_as("alex.rivera").get("/api/release/approved/").json()["revisions"][0]
    assert refused["publish"] == {"ok": False, "why": "Only approvers can publish."}


def test_nothing_approved_is_an_empty_list(client_as, sample_set):
    assert client_as("sam.okafor").get("/api/release/approved/").json()["revisions"] == []
