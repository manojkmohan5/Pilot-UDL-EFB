"""The role rules every workstream relies on."""
import pytest

from core import permissions as p
from core.models import Document, Revision


@pytest.fixture
def docs(users):
    fs = Document.objects.create(doc_id="FS-1", title="Flight Standards doc", doc_type="FM", owner_department="Sample Flight Standards", owner_contact=users["alex.rivera"])
    tp = Document.objects.create(doc_id="TP-1", title="Tech Pubs doc", doc_type="WOM", owner_department="Sample Technical Publications", owner_contact=users["dana.brooks"])
    return {"fs": fs, "tp": tp}


def make(doc, status, author):
    return Revision.objects.create(document=doc, number=9, status=status, author=author)


def test_author_cannot_approve_their_own_revision(users, docs):
    rev = make(docs["fs"], Revision.Status.REVIEW, users["alex.rivera"])
    assert not p.can_review(users["alex.rivera"], rev)
    assert "different person" in p.can_review(users["alex.rivera"], rev).why


def test_reviewer_can_approve_but_not_publish(users, docs):
    in_review = make(docs["fs"], Revision.Status.REVIEW, users["alex.rivera"])
    assert p.can_review(users["jordan.chen"], in_review)
    in_review.status = Revision.Status.APPROVED
    assert not p.can_publish(users["jordan.chen"], in_review)


def test_approver_publishes_only_approved_revisions(users, docs):
    rev = make(docs["fs"], Revision.Status.REVIEW, users["alex.rivera"])
    assert not p.can_publish(users["sam.okafor"], rev)
    rev.status = Revision.Status.APPROVED
    assert p.can_publish(users["sam.okafor"], rev)


def test_owner_contact_is_scoped_to_their_own_documents(users, docs):
    assert p.can_edit_details(users["alex.rivera"], docs["fs"])
    assert not p.can_edit_details(users["dana.brooks"], docs["fs"])
    assert p.can_edit_details(users["dana.brooks"], docs["tp"])
    assert p.can_edit_details(users["priya.nair"], docs["fs"])  # administrators may edit any


def test_upload_submit_withdraw_rules(users, docs):
    assert p.can_upload(users["alex.rivera"]) and p.can_upload(users["priya.nair"])
    assert not p.can_upload(users["jordan.chen"])
    draft = make(docs["fs"], Revision.Status.DRAFT, users["alex.rivera"])
    assert p.can_submit(users["alex.rivera"], draft)
    assert not p.can_submit(users["dana.brooks"], draft)
    assert not p.can_withdraw(users["alex.rivera"], draft)  # not in review
    draft.status = Revision.Status.REVIEW
    assert p.can_withdraw(users["alex.rivera"], draft)
    assert not p.can_withdraw(users["jordan.chen"], draft)
    assert not p.can_withdraw(users["dana.brooks"], draft)  # owns a different department's documents


def test_owner_contact_can_withdraw_a_revision_received_from_oxygen(users, docs):
    """A machine push has no author, so the department's owner contact pulls it back."""
    rev = Revision.objects.create(document=docs["tp"], number=9, status=Revision.Status.REVIEW, author=None, source=Revision.Source.OXYGEN)
    assert p.can_withdraw(users["dana.brooks"], rev)
    assert p.can_withdraw(users["priya.nair"], rev)
    assert not p.can_withdraw(users["alex.rivera"], rev)


def test_comments_close_after_approval_and_topics_lock_after_draft(users, docs):
    rev = make(docs["fs"], Revision.Status.DRAFT, users["alex.rivera"])
    assert p.can_comment(users["jordan.chen"], rev) and p.can_edit_topics(users["alex.rivera"], rev)
    rev.status = Revision.Status.APPROVED
    assert not p.can_comment(users["jordan.chen"], rev)
    assert not p.can_edit_topics(users["alex.rivera"], rev)


def test_require_raises_a_403_with_the_reason(users, docs):
    from rest_framework.exceptions import PermissionDenied

    with pytest.raises(PermissionDenied, match="Only approvers can publish"):
        p.require(p.can_publish(users["jordan.chen"], make(docs["fs"], Revision.Status.APPROVED, users["alex.rivera"])))
