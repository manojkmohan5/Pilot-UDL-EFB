"""T1: publishing an approved revision with an effective date."""
import pytest

from core.audit import Action
from core.models import AuditEvent, Revision

from . import rev

pytestmark = pytest.mark.django_db


def last_audit(doc_id: str, number: int) -> AuditEvent:
    return AuditEvent.objects.filter(doc_id=doc_id, revision_number=number).select_related("actor").first()


def test_a_future_date_schedules_it_and_the_revision_in_force_stays(publish, fom13):
    r = publish(fom13, "2026-11-15")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert (body["status"], body["state"], body["effective_date"]) == ("released", "scheduled", "2026-11-15")
    assert body["published_by"]["username"] == "sam.okafor" and body["published_at"]
    assert rev("FOM", 12).state == "in_force"
    event = last_audit("FOM", 13)
    assert (event.action, event.detail, event.actor.username) == (
        Action.SCHEDULED, "Takes effect 2026-11-15. The 15 MAY 2026 revision stays in force until then.", "sam.okafor"
    )


def test_today_puts_it_in_force_and_supersedes_the_one_before(publish, fom13, fixed_today):
    r = publish(fom13, fixed_today.isoformat(), as_="priya.nair")
    assert r.status_code == 200, r.json()
    assert r.json()["state"] == "in_force"
    assert rev("FOM", 12).state == "superseded"
    event = last_audit("FOM", 13)
    assert (event.action, event.detail) == (Action.PUBLISHED, "In force from 2026-10-15.")


def test_a_past_date_is_in_force_at_once(publish, fom13):
    r = publish(fom13, "2026-10-01")
    assert r.json()["state"] == "in_force"
    assert last_audit("FOM", 13).detail == "In force from 2026-10-01."


@pytest.mark.parametrize("username", ["jordan.chen", "alex.rivera"])
def test_only_approvers_and_administrators_publish(publish, fom13, username):
    r = publish(fom13, "2026-11-15", as_=username)
    assert r.status_code == 403 and r.json()["detail"] == "Only approvers can publish."
    assert rev("FOM", 13).status == "approved"


def test_only_approved_revisions_are_published(publish, sample_set):
    in_review = rev("FOM", 13)
    released = rev("FM-S100", 2)  # a release is never published a second time
    for revision in (in_review, released):
        r = publish(revision, "2026-11-15")
        assert r.status_code == 403 and r.json()["detail"] == "Only approved revisions can be published."
    assert rev("FM-S100", 2).effective_date.isoformat() == "2026-07-15"


@pytest.mark.parametrize("day", [None, "", "15/11/2026", "2026-02-30", "soon"])
def test_a_bad_date_is_refused_naming_the_field(publish, fom13, day):
    r = publish(fom13, day)
    assert r.status_code == 400
    assert r.json()["effective_date"] == ["Give the effective date as YYYY-MM-DD, for example 2026-11-15."]
    assert rev("FOM", 13).status == "approved"


def test_it_cannot_take_effect_before_an_earlier_release(publish, fom13):
    """Rev 12 takes effect on 2026-05-15: an earlier date for Rev 13 would hand the document back
    to Rev 12 on that day."""
    r = publish(fom13, "2026-05-01")
    assert r.status_code == 400
    assert r.json()["effective_date"] == [
        "This revision cannot take effect on or before 15 MAY 2026, the effective date of the revision before it. "
        "Choose 2026-05-16 or a later date."
    ]


def test_an_older_revision_is_not_published_after_a_newer_release(publish, fom13):
    """Rev 13 published after Rev 14 would take the document back from Rev 14 on its date."""
    fom14 = Revision.objects.create(document=fom13.document, number=14, status=Revision.Status.APPROVED)
    assert publish(fom14, "2026-11-01").status_code == 200
    r = publish(fom13, "2026-12-01")
    assert r.status_code == 403 and r.json()["detail"] == "The 01 NOV 2026 revision is already released, so this revision can no longer be published."
    assert rev("FOM", 13).status == "approved"


def test_an_unknown_revision_is_404(client_as, sample_set):
    r = client_as("sam.okafor").post("/api/release/revisions/999999/publish/", {"effective_date": "2026-11-15"}, format="json")
    assert r.status_code == 404
