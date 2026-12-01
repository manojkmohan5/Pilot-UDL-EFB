"""T4: the review workflow and comments. FOM 15 NOV 2026 is in review, uploaded by Alex, who is also
FOM's owner contact."""
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import AuditEvent, Revision
from review.models import Comment, ReviewDecision

pytestmark = pytest.mark.django_db


@pytest.fixture
def fom13(sample_set):
    return Revision.objects.get(document__doc_id="FOM", number=13)


def url(rev, action):
    return f"/api/review/revisions/{rev.pk}/{action}/"


def test_author_cannot_approve_their_own_revision(fom13, client_as):
    r = client_as("alex.rivera").post(url(fom13, "approve"), {}, format="json")
    assert r.status_code == 403
    assert "different person" in r.json()["detail"]
    fom13.refresh_from_db()
    assert fom13.status == "review"


def test_reviewer_approves_with_a_note(fom13, client_as, users):
    r = client_as("jordan.chen").post(url(fom13, "approve"), {"note": "Checked against Rev 12."}, format="json")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved" and body["approved_by"]["username"] == "jordan.chen" and body["approved_at"]
    decision = ReviewDecision.objects.get(revision=fom13)
    assert decision.decision == "approved" and decision.by == users["jordan.chen"] and decision.note == "Checked against Rev 12."
    event = AuditEvent.objects.filter(action="Approved", doc_id="FOM", revision_number=13).latest("at")
    assert event.detail == "Checked against Rev 12." and event.actor == users["jordan.chen"]


def test_request_changes_needs_a_note(fom13, client_as):
    r = client_as("jordan.chen").post(url(fom13, "request-changes"), {"note": "  "}, format="json")
    assert r.status_code == 400 and "note" in r.json()
    fom13.refresh_from_db()
    assert fom13.status == "review"


def test_a_refusal_comes_before_the_note_check(fom13, client_as):
    r = client_as("alex.rivera").post(url(fom13, "request-changes"), {}, format="json")
    assert r.status_code == 403 and "different person" in r.json()["detail"]
    client_as("jordan.chen").post(url(fom13, "approve"))
    r = client_as("sam.okafor").post(url(fom13, "request-changes"), {}, format="json")
    assert r.status_code == 403 and "not waiting for review" in r.json()["detail"]


def test_a_second_approval_and_approving_a_draft_are_refused(fom13, client_as):
    assert client_as("jordan.chen").post(url(fom13, "approve")).status_code == 200
    r = client_as("sam.okafor").post(url(fom13, "approve"))
    assert r.status_code == 403 and "not waiting for review" in r.json()["detail"]
    Revision.objects.filter(pk=fom13.pk).update(status="draft")
    r = client_as("sam.okafor").post(url(fom13, "approve"))
    assert r.status_code == 403 and "not waiting for review" in r.json()["detail"]


def test_request_changes_with_a_note_returns_the_revision_to_draft(fom13, client_as):
    r = client_as("jordan.chen").post(url(fom13, "request-changes"), {"note": "Restore the caution in fom-t0217."}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "draft" and r.json()["submitted_at"] is None
    assert ReviewDecision.objects.get(revision=fom13).decision == "changes"
    assert AuditEvent.objects.filter(action="Changes requested", revision_number=13, detail="Restore the caution in fom-t0217.").exists()


def test_owner_submits_and_withdraws_and_another_owner_cannot(fom13, client_as):
    alex, dana = client_as("alex.rivera"), client_as("dana.brooks")
    assert alex.post(url(fom13, "withdraw")).json()["status"] == "draft"
    assert AuditEvent.objects.filter(action="Withdrawn from review", revision_number=13).exists()

    r = dana.post(url(fom13, "submit"))
    assert r.status_code == 403 and "owner contact" in r.json()["detail"]

    r = alex.post(url(fom13, "submit"))
    assert r.status_code == 200 and r.json()["status"] == "review" and r.json()["submitted_at"]
    assert AuditEvent.objects.filter(action="Submitted for review", revision_number=13).exists()


def test_whoever_submitted_a_revision_may_not_also_approve_it(fom13, client_as):
    """A push from Oxygen has no author: the person who sends it to review answers for it, so one
    person cannot submit and approve the same revision."""
    Revision.objects.filter(pk=fom13.pk).update(author=None, source="oxygen", status="draft", submitted_at=None)
    priya = client_as("priya.nair")
    assert priya.post(url(fom13, "submit")).status_code == 200
    for action in ("approve", "request-changes"):
        r = priya.post(url(fom13, action), {"note": "Looks fine."}, format="json")
        assert r.status_code == 403
        assert r.json()["detail"] == "You submitted this revision for review, so a different person has to review it."
    assert client_as("sam.okafor").post(url(fom13, "approve")).json()["status"] == "approved"


def test_a_revision_without_an_author_is_reviewable_by_any_reviewer(fom13, client_as):
    Revision.objects.filter(pk=fom13.pk).update(author=None, source="oxygen")
    assert client_as("alex.rivera").post(url(fom13, "approve")).status_code == 403  # an owner, not a reviewer
    assert client_as("sam.okafor").post(url(fom13, "approve")).json()["status"] == "approved"


def test_comment_on_a_topic_is_stored_and_audited(fom13, client_as):
    jordan = client_as("jordan.chen")
    r = jordan.post(url(fom13, "comments"), {"node_id": "fom-t0025", "body": "Is this for all fleets?"}, format="json")
    assert r.status_code == 201
    assert r.json()["author"]["username"] == "jordan.chen"
    assert AuditEvent.objects.filter(action="Commented", node_id="fom-t0025", detail="On fom-t0025").exists()
    listed = jordan.get(url(fom13, "comments"), {"node": "fom-t0025"}).json()
    assert [c["body"] for c in listed] == ["Is this for all fleets?"]
    assert jordan.get(url(fom13, "comments"), {"node": "fom-t0901"}).json() == []


def test_comment_on_an_unknown_node_is_400(fom13, client_as):
    r = client_as("jordan.chen").post(url(fom13, "comments"), {"node_id": "fom-t9999", "body": "Hello"}, format="json")
    assert r.status_code == 400 and "node_id" in r.json()


def test_comment_body_must_not_be_empty_or_too_long(fom13, client_as):
    jordan = client_as("jordan.chen")
    assert "body" in jordan.post(url(fom13, "comments"), {"node_id": "fom-t0025", "body": ""}, format="json").json()
    r = jordan.post(url(fom13, "comments"), {"node_id": "fom-t0025", "body": "x" * 4001}, format="json")
    assert r.status_code == 400 and "body" in r.json()


def test_comment_on_an_approved_revision_is_403(fom13, client_as):
    client_as("jordan.chen").post(url(fom13, "approve"))
    r = client_as("sam.okafor").post(url(fom13, "comments"), {"node_id": "fom-t0025", "body": "Late thought"}, format="json")
    assert r.status_code == 403 and "approved" in r.json()["detail"]


def test_decisions_are_listed_newest_first(fom13, client_as):
    jordan, alex = client_as("jordan.chen"), client_as("alex.rivera")
    jordan.post(url(fom13, "request-changes"), {"note": "First pass"}, format="json")
    alex.post(url(fom13, "submit"))
    jordan.post(url(fom13, "approve"), {"note": "Second pass"}, format="json")
    decisions = alex.get(url(fom13, "decisions")).json()
    assert [(d["decision"], d["note"]) for d in decisions] == [("approved", "Second pass"), ("changes", "First pass")]
    assert decisions[0]["decision_label"] == "Approved"


def test_seed_review_samples_adds_the_three_comments_once(fom13):
    call_command("seed_review_samples")
    call_command("seed_review_samples")
    assert sorted(Comment.objects.filter(revision=fom13).values_list("node_id", flat=True)) == ["fom-t0025", "fom-t0217", "fom-t0901"]


def test_seed_review_samples_explains_why_it_cannot_comment(fom13, client_as):
    client_as("jordan.chen").post(url(fom13, "approve"))
    with pytest.raises(CommandError, match="Comments close once a revision is approved"):
        call_command("seed_review_samples")
    assert not Comment.objects.filter(revision=fom13).exists()
