"""T1: the tree endpoint."""
import time

import pytest
from rest_framework.test import APIClient

from core.models import Revision

pytestmark = pytest.mark.django_db


def _revision(doc_id: str, number: int) -> Revision:
    return Revision.objects.get(document__doc_id=doc_id, number=number)


def test_tree_of_a_full_size_manual(sample_set, client_as):
    rev = _revision("FM-S100", 2)
    started = time.perf_counter()
    response = client_as("alex.rivera").get(f"/api/library/revisions/{rev.pk}/tree/")
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    data = response.json()
    chapters = data["chapters"]
    sections = [s for c in chapters for s in c["sections"]]
    topics = [t for s in sections for t in s["topics"]]
    assert (len(chapters), len(sections), len(topics)) == (19, 71, 1193)
    assert (len(chapters), len(sections), len(topics)) == (rev.counts["chapters"], rev.counts["sections"], rev.counts["topics"])
    assert all(t["pdf_page"] for t in topics)
    assert data["revision"]["id"] == rev.pk and data["revision"]["state"] == "in_force"
    assert data["document"] == {"doc_id": "FM-S100", "title": rev.document.title, "format": "xml"}
    assert "outline" not in data
    assert elapsed < 1


def test_pdf_only_revision_returns_its_outline(sample_set, client_as):
    rev = _revision("BUL-26-02", 1)
    data = client_as("jordan.chen").get(f"/api/library/revisions/{rev.pk}/tree/").json()
    assert data["chapters"] == [] and data["document"]["format"] == "pdf"
    assert len(data["outline"]) == 12 and set(data["outline"][0]) >= {"title", "page"}


def test_every_role_may_read_and_strangers_may_not(sample_set, client_as):
    url = f"/api/library/revisions/{_revision('FOM', 13).pk}/tree/"  # a revision still in review
    for username in ("alex.rivera", "dana.brooks", "jordan.chen", "sam.okafor", "priya.nair"):
        assert client_as(username).get(url).status_code == 200
    assert APIClient().get(url).status_code in (401, 403)
    assert client_as("alex.rivera").get("/api/library/revisions/999999/tree/").status_code == 404
