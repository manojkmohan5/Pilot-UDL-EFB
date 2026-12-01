"""Characters PostgreSQL cannot store are a 400, never a 500."""
import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_a_nul_in_the_query_string_is_refused(client_as):
    r = client_as("alex.rivera").get("/api/documents/?q=a%00b")
    assert r.status_code == 400 and "cannot be stored" in r.json()["detail"]


def test_a_nul_in_the_path_is_refused(client_as):
    r = client_as("alex.rivera").get("/api/documents/FM%00/")
    assert r.status_code == 400


def test_a_nul_or_lone_surrogate_in_json_is_refused():
    for body in ('{"username": "a\\u0000b", "password": "x"}', '{"username": "a\\ud800b", "password": "x"}'):
        r = APIClient().post("/api/auth/login/", data=body, content_type="application/json")
        assert r.status_code == 400 and "cannot be stored" in r.json()["detail"]


def test_ordinary_text_passes(client_as):
    assert client_as("alex.rivera").get("/api/documents/?q=Probe%20Heat").status_code == 200
