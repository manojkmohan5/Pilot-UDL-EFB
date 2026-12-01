"""Who may do what. Every workstream calls these; nobody re-implements them.

Each check returns a Decision with a plain-language reason the UI can show next to a
disabled button. `require()` turns a refusal into a 403 with that reason.
"""
from __future__ import annotations

from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied

from .models import Document, Revision, User

R = User.Role
S = Revision.Status


@dataclass(frozen=True)
class Decision:
    ok: bool
    why: str = ""

    def __bool__(self) -> bool:
        return self.ok


YES = Decision(True)


def _no(why: str) -> Decision:
    return Decision(False, why)


def owns(user: User, document: Document | None) -> bool:
    """Owner contact of the document, or an administrator (the super admin is one too)."""
    return bool(document) and (document.owner_contact_id == user.id or user.is_admin_role)


def can_upload(user: User) -> Decision:
    if user.role == R.OWNER or user.is_admin_role:
        return YES
    return _no("Only document owners and administrators can upload revisions.")


def can_submit(user: User, rev: Revision) -> Decision:
    if rev.status != S.DRAFT:
        return _no("Only drafts can be submitted for review.")
    if owns(user, rev.document):
        return YES
    return _no(f"Only the owner contact for {rev.document.owner_department} can submit this revision.")


def can_withdraw(user: User, rev: Revision) -> Decision:
    if rev.status != S.REVIEW:
        return _no("Only revisions in review can be withdrawn.")
    if rev.author_id == user.id or owns(user, rev.document):  # owns() covers administrators
        return YES
    return _no("Only the author or the document's owner contact can withdraw this revision.")


def can_review(user: User, rev: Revision) -> Decision:
    """Approve or request changes."""
    if rev.document.ssi and not user.ssi_cleared:
        return _no("Only people cleared for SSI can review or approve an SSI manual. Ask the super admin to clear your account.")
    if rev.status != S.REVIEW:
        return _no("This revision is not waiting for review.")
    if rev.author_id == user.id:
        return _no("You uploaded this revision, so a different person has to review it.")
    if rev.submitted_by_id == user.id:  # a push from Oxygen has no author: whoever sent it answers for it
        return _no("You submitted this revision for review, so a different person has to review it.")
    if user.role in (R.REVIEWER, R.APPROVER) or user.is_admin_role:
        return YES
    return _no("Only reviewers and approvers can approve a revision or request changes.")


def can_publish(user: User, rev: Revision) -> Decision:
    if rev.document.ssi and not user.ssi_cleared:
        return _no("Only people cleared for SSI can publish an SSI manual. Ask the super admin to clear your account.")
    if rev.status != S.APPROVED:
        return _no("Only approved revisions can be published.")
    if not (user.role == R.APPROVER or user.is_admin_role):
        return _no("Only approvers can publish.")
    later = rev.document.released().filter(number__gt=rev.number).order_by("number").first()
    if later is not None:  # it would take the document back from the newer revision on its date
        return _no(f"The {later.display_label} revision is already released, so this revision can no longer be published.")
    return YES


def can_see_consumers(user: User) -> Decision:
    """List EFB consumers and simulate a pull for one."""
    if user.role == R.APPROVER or user.is_admin_role:
        return YES
    return _no("Only approvers and administrators can see EFB consumers and simulate a pull.")


def can_pick_up(user: User) -> Decision:
    """Pick up the packages released to a pilot app on its behalf, with its key (the EFB pickup page)."""
    if user.is_admin_role:
        return YES
    return _no("Only administrators can pick up packages for a pilot app.")


def can_manage_consumers(user: User) -> Decision:
    """Issue and deactivate EFB consumer tokens."""
    if user.is_admin_role:
        return YES
    return _no("Only administrators can add EFB consumers, release packages to them or deactivate them.")


def can_manage_accounts(user: User) -> Decision:
    """Create accounts, change their role, enable or disable them, set passwords, and decide how the
    sign-in page offers the demo accounts (the invitation code). The super admin only."""
    if user.role == R.SUPERADMIN:
        return YES
    return _no("Only the super admin can manage accounts and demo access.")


def can_comment(user: User, rev: Revision) -> Decision:
    if rev.document.ssi and not user.ssi_cleared:
        return _no("Only people cleared for SSI can comment on an SSI manual. Ask the super admin to clear your account.")
    if rev.status in (S.DRAFT, S.REVIEW):
        return YES
    return _no("Comments close once a revision is approved.")


def can_edit_details(user: User, document: Document) -> Decision:
    if owns(user, document):
        return YES
    return _no(f"Only the owner contact for {document.owner_department} or an administrator can change these details.")


def can_set_pilot_download(user: User) -> Decision:
    """Choose whether pilot apps download a document's new revisions automatically or when the pilot
    chooses (the publish priority). Administrators only, also among a document's details."""
    if user.is_admin_role:
        return YES
    return _no("Only administrators can choose how pilot apps download a document.")


def can_edit_topics(user: User, rev: Revision) -> Decision:
    if rev.status != S.DRAFT:
        return _no("Topic titles and SSI markings can only be changed while the revision is a draft.")
    if owns(user, rev.document):
        return YES
    return _no("Only the document's owner contact can change topics.")


# Fillable forms (forms app). These read a form's or a submission's attributes only, so core does not
# import the forms app.


def can_create_forms(user: User) -> Decision:
    if user.role == R.OWNER or user.is_admin_role:
        return YES
    return _no("Only document owners and administrators can create forms.")


def can_edit_form(user: User, form) -> Decision:
    """Change a form's fields, recipients or manual, and close or reopen it."""
    if form.created_by_id == user.id or user.is_admin_role:
        return YES
    return _no("Only the person who created this form or an administrator can change it.")


def can_fill_form(form) -> Decision:
    if form.is_open:
        return YES
    return _no("This form is closed, so it takes no more submissions.")


def can_read_submission(user: User, submission, recipient_ids: set[int]) -> Decision:
    """A submission is the sender's and its recipients' only."""
    if submission.submitted_by_id == user.id or user.id in recipient_ids:
        return YES
    return _no("Only the person who sent this form and the people it was sent to can read it.")


def can_handle_submission(user: User, submission, recipient_ids: set[int]) -> Decision:
    if user.id not in recipient_ids:
        return _no("Only the people this form was sent to can mark it handled.")
    if submission.handled_at is not None:
        return _no("This form is already marked handled.")
    return YES


def require(decision: Decision) -> None:
    """Raise a 403 carrying the reason when a decision is a refusal."""
    if not decision.ok:
        raise PermissionDenied(decision.why)
