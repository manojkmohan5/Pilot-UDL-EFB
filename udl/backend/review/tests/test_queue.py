"""T5: the review queue."""
import pytest

from core.models import Revision

pytestmark = pytest.mark.django_db


@pytest.fixture
def fom13(sample_set):
    return Revision.objects.get(document__doc_id="FOM", number=13)


def item(queue, panel, rev):
    return next((i for i in queue[panel] if i["id"] == rev.pk), None)


def test_reviewer_sees_fom13_in_review_and_may_review_it(fom13, client_as):
    queue = client_as("jordan.chen").get("/api/review/queue/").json()
    assert set(queue) == {"in_review", "my_drafts", "approved"}
    entry = item(queue, "in_review", fom13)
    assert entry["can"]["review"] == {"ok": True, "why": ""}
    assert entry["baseline"]["label"] == "15 MAY 2026" and entry["baseline"]["state"] == "in_force"
    assert entry["document_title"] and entry["comment_count"] == 0
    assert entry["can"]["comment"]["ok"] is True


def test_author_sees_why_they_cannot_review_and_may_withdraw(fom13, client_as):
    entry = item(client_as("alex.rivera").get("/api/review/queue/").json(), "in_review", fom13)
    assert entry["can"]["review"]["ok"] is False and "different person" in entry["can"]["review"]["why"]
    assert entry["can"]["withdraw"]["ok"] is True
    assert entry["can"]["submit"]["ok"] is False and entry["can"]["submit"]["why"]


def test_my_drafts_are_the_drafts_of_documents_i_own(fom13, client_as):
    client_as("alex.rivera").post(f"/api/review/revisions/{fom13.pk}/withdraw/")
    assert item(client_as("alex.rivera").get("/api/review/queue/").json(), "my_drafts", fom13)
    assert item(client_as("dana.brooks").get("/api/review/queue/").json(), "my_drafts", fom13) is None
    assert item(client_as("priya.nair").get("/api/review/queue/").json(), "my_drafts", fom13)  # administrator


def test_approved_panel_and_comment_count(fom13, client_as):
    jordan = client_as("jordan.chen")
    jordan.post(f"/api/review/revisions/{fom13.pk}/comments/", {"node_id": "fom-t0025", "body": "Check"}, format="json")
    jordan.post(f"/api/review/revisions/{fom13.pk}/approve/")
    queue = jordan.get("/api/review/queue/").json()
    assert item(queue, "in_review", fom13) is None
    entry = item(queue, "approved", fom13)
    assert entry["comment_count"] == 1 and entry["can"]["comment"]["ok"] is False


def test_single_revision_has_the_same_shape(fom13, client_as):
    body = client_as("jordan.chen").get(f"/api/review/revisions/{fom13.pk}/").json()
    assert body["label"] == "15 NOV 2026" and body["baseline"]["label"] == "15 MAY 2026" and body["can"]["review"]["ok"] is True
