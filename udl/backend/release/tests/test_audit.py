"""T8: the audit trail API."""
import pytest
from django.db import DatabaseError, transaction

from core.audit import Action, record
from core.models import AuditEvent

pytestmark = pytest.mark.django_db


def test_filters_find_the_seeded_submission(client_as, sample_set):
    body = client_as("alex.rivera").get("/api/release/audit/", {"doc": "FOM", "action": "Submitted for review"}).json()
    assert body["count"] == 1 and body["next"] is None
    row = body["results"][0]
    assert set(row) == {"id", "at", "actor", "action", "doc_id", "revision_number", "revision_label", "node_id", "detail"}
    assert (row["action"], row["doc_id"], row["revision_number"]) == ("Submitted for review", "FOM", 13)
    assert row["revision_label"] == "15 NOV 2026"  # the revision's current name, its effective date
    assert row["actor"]["name"] == "Alex Rivera" and row["actor"]["role"] == "owner"


def test_filter_by_person(client_as, users, sample_set):
    alex = users["alex.rivera"]
    body = client_as("sam.okafor").get("/api/release/audit/", {"actor": alex.pk}).json()
    assert body["count"] >= 2 and {r["actor"]["id"] for r in body["results"]} == {alex.pk}


def test_fifty_to_a_page_newest_first(client_as, sample_set):
    for n in range(60):
        record(Action.COMMENTED, detail=f"note {n}")
    client = client_as("alex.rivera")
    first = client.get("/api/release/audit/", {"action": Action.COMMENTED}).json()
    assert first["count"] == 60 and len(first["results"]) == 50 and first["next"]
    assert first["results"][0]["detail"] == "note 59"
    second = client.get("/api/release/audit/", {"action": Action.COMMENTED, "page": 2}).json()
    assert len(second["results"]) == 10 and second["next"] is None


def test_the_trail_cannot_be_changed_or_removed(sample_set):
    event = AuditEvent.objects.first()
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(detail="rewritten")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).delete()
    assert AuditEvent.objects.get(pk=event.pk).detail == event.detail


@pytest.mark.parametrize(
    ("params", "field"), [({"action": "Shredded"}, "action"), ({"actor": "alex"}, "actor"), ({"actor": "9" * 5000}, "actor")]
)
def test_a_bad_filter_is_named(client_as, sample_set, params, field):
    r = client_as("alex.rivera").get("/api/release/audit/", params)
    assert r.status_code == 400 and field in r.json()


def test_the_actions_are_listed(client_as, sample_set):
    assert client_as("alex.rivera").get("/api/release/audit/actions/").json() == list(Action.ALL)


def test_the_audit_trail_is_never_open_to_a_pilot_app(efb):
    assert efb.get("/api/release/audit/").status_code in (401, 403)
