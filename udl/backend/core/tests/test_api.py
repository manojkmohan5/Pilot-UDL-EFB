"""Sign-in and the shared document API."""
import pytest
from rest_framework.test import APIClient

from conftest import TEST_PASSWORD

pytestmark = pytest.mark.django_db


def test_sign_in_sets_a_session_and_me_reports_the_user(users):
    client = APIClient()
    assert client.get("/api/auth/me/").json() == {"user": None}
    bad = client.post("/api/auth/login/", {"username": "alex.rivera", "password": "wrong"}, format="json")
    assert bad.status_code == 400 and "Check the username and password" in bad.json()["detail"]
    ok = client.post("/api/auth/login/", {"username": "alex.rivera", "password": TEST_PASSWORD}, format="json")
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "owner"
    me = client.get("/api/auth/me/")
    assert me.json()["user"]["name"] == "Alex Rivera" and "csrftoken" in me.cookies
    assert client.post("/api/auth/logout/").status_code == 204
    assert client.get("/api/auth/me/").json() == {"user": None}


def test_api_requires_sign_in(db):
    assert APIClient().get("/api/documents/").status_code in (401, 403)


def test_documents_carry_revisions_with_derived_state(sample_set, client_as):
    docs = {d["doc_id"]: d for d in client_as("jordan.chen").get("/api/documents/").json()}
    fm = docs["FM-S100"]
    assert fm["in_force"]["number"] == 2 and fm["in_force"]["state"] == "in_force"
    assert [r["number"] for r in fm["upcoming"]] == [3] and fm["upcoming"][0]["state_label"] == "Scheduled"
    assert [r["number"] for r in fm["revisions"]] == [3, 2, 1, 0]
    assert fm["owner_contact"]["username"] == "alex.rivera" and fm["tags"][0] == "Limitations"
    fom13 = next(r for r in docs["FOM"]["revisions"] if r["number"] == 13)
    assert fom13["state"] == "review" and fom13["author"]["name"] == "Alex Rivera" and fom13["has_pdf"] is False
    assert docs["BUL-26-01"]["format"] == "pdf" and docs["BUL-26-01"]["in_force"]["label"] == "01 SEP 2026"
    assert docs["BUL-26-01"]["in_force"]["issue"] == "Issue 1"  # its own label, shown beside the date


def test_single_document_and_revision_detail(sample_set, client_as):
    client = client_as("sam.okafor")
    fm = client.get("/api/documents/FM-S100/").json()
    rev = client.get(f"/api/revisions/{fm['in_force']['id']}/").json()
    assert rev["doc_id"] == "FM-S100" and rev["state"] == "in_force" and rev["counts"]["topics"] > 1000
    assert client.get("/api/documents/NOPE/").status_code == 404
    assert len(client.get("/api/users/").json()) == 5


def test_every_api_operation_has_a_summary():
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    missing = [f"{method.upper()} {path}" for path, ops in schema["paths"].items() for method, op in ops.items() if not op.get("summary")]
    assert missing == []
    assert schema["paths"]["/api/review/changes/"]["get"]["tags"] == ["public"]  # the pilot apps read it
