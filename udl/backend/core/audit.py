"""Append-only audit trail. Call `record()` from every action that changes state."""
from __future__ import annotations

from datetime import datetime

from .models import AuditEvent, Document, Revision, User


class Action:
    IMPORTED = "Imported"
    UPLOADED = "Uploaded"
    RECEIVED = "Received from Oxygen XML Editor"
    SUBMITTED = "Submitted for review"
    WITHDRAWN = "Withdrawn from review"
    APPROVED = "Approved"
    CHANGES_REQUESTED = "Changes requested"
    PUBLISHED = "Published"
    SCHEDULED = "Scheduled"
    RELEASED_TO_EFB = "Released to EFB"
    DELIVERED = "Delivered to EFB"
    EXPORTED = "Release package exported"
    COMMENTED = "Commented"
    DETAILS_UPDATED = "Details updated"
    TOPIC_UPDATED = "Topic updated"
    TOKEN_ISSUED = "API token issued"
    TOKEN_DEACTIVATED = "API token deactivated"
    KEY_SENT = "Key sent to Pilot EFB"
    KEY_COLLECTED = "Key collected by Pilot EFB"
    ACCOUNT_CREATED = "Account created"
    ACCOUNT_UPDATED = "Account updated"
    ACCOUNT_ENABLED = "Account enabled"
    ACCOUNT_DISABLED = "Account disabled"
    PASSWORD_SET = "Password set"
    DEMO_ACCESS_CHANGED = "Demo access changed"
    SSI_VIEWED = "SSI manual opened"
    SSI_PDF_OPENED = "SSI PDF opened"
    SSI_DOWNLOAD_REFUSED = "SSI download refused"
    SSI_ACCESS_REFUSED = "SSI access refused"
    FORM_CREATED = "Form created"
    FORM_UPDATED = "Form updated"
    FORM_SUBMITTED = "Form submitted"
    FORM_HANDLED = "Form handled"

    ALL = (
        IMPORTED, UPLOADED, RECEIVED, SUBMITTED, WITHDRAWN, APPROVED, CHANGES_REQUESTED,
        PUBLISHED, SCHEDULED, RELEASED_TO_EFB, DELIVERED, EXPORTED, COMMENTED, DETAILS_UPDATED, TOPIC_UPDATED,
        TOKEN_ISSUED, TOKEN_DEACTIVATED, KEY_SENT, KEY_COLLECTED, ACCOUNT_CREATED, ACCOUNT_UPDATED, ACCOUNT_ENABLED, ACCOUNT_DISABLED,
        PASSWORD_SET, DEMO_ACCESS_CHANGED, SSI_VIEWED, SSI_PDF_OPENED, SSI_DOWNLOAD_REFUSED, SSI_ACCESS_REFUSED,
        FORM_CREATED, FORM_UPDATED, FORM_SUBMITTED, FORM_HANDLED,
    )


def record(
    action: str,
    *,
    actor: User | None = None,
    document: Document | None = None,
    revision: Revision | None = None,
    node_id: str = "",
    detail: str = "",
    at: datetime | None = None,
) -> AuditEvent:
    """`actor` None means the system (for example an import); a machine token is recorded in
    `detail`, since only people are actors. `at` defaults to now."""
    if document is None and revision is not None:
        document = revision.document
    if actor is not None and not isinstance(actor, User):  # an ApiToken principal
        detail = f"{detail} (via {actor})".strip() if detail else f"via {actor}"
        actor = None
    fields = {
        "actor": actor if actor is not None and actor.is_authenticated else None,
        "action": action,
        "doc_id": document.doc_id if document else "",
        "revision_number": revision.number if revision else None,
        "node_id": node_id,
        "detail": detail,
    }
    if at is not None:
        fields["at"] = at
    return AuditEvent.objects.create(**fields)
