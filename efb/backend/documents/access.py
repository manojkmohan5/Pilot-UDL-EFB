"""Who may read which documents and revisions.

Every read endpoint asks this module, on the server, before it returns
content. Hiding a document in the browser is never the control.

Policy (each part is a setting in config/settings.py):

- Fleet. A pilot reads documents whose XML ``applicability`` is ``ALL`` or
  the applicability mapped to the pilot's fleet (``EFB_FLEET_APPLICABILITY``).
  Management and administrators read every fleet.
- History. Superseded revisions are readable only by the roles in
  ``EFB_HISTORY_ROLES`` (administrators by default).
- Overlap. While a new revision is released but not yet effective,
  ``EFB_OVERLAP_POLICY`` decides whether readers without history access see
  it: ``show-upcoming`` (the default, as Team A's v1.0 specification
  describes: a revision received early stays upcoming and is shown as such)
  or ``current-only``.
- Sign-in. With ``EFB_READING_REQUIRES_SIGN_IN`` on (the default), a request
  with no valid token is refused. Turning it off restores the open
  prototype, which serves every document to anonymous callers; it exists for
  the browser regression tests and must not be used with real accounts.

A document or revision the caller may not read is reported as not found,
so a pilot cannot learn which other fleets' manuals exist.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from django.conf import settings

from documents import revision_status
from documents.api_errors import AUTHENTICATION_REQUIRED, ApiError

ADMIN = "admin"
MANAGEMENT = "management"
PILOT = "pilot"
ALL_FLEETS = "ALL"
SHOW_UPCOMING = "show-upcoming"
CURRENT_ONLY = "current-only"


@dataclass(frozen=True)
class Reader:
    """The caller, reduced to what decides access."""

    name: str | None
    role: str
    fleet: str | None
    all_fleets: bool

    @property
    def anonymous(self) -> bool:
        return self.name is None

    @property
    def full_access(self) -> bool:
        """Every fleet and every revision: nothing to filter."""
        return self.all_fleets and self.sees_history

    @property
    def sees_history(self) -> bool:
        return self.role in getattr(settings, "EFB_HISTORY_ROLES", (ADMIN,))

    @property
    def applicability(self) -> str | None:
        """The XML applicability value this reader's fleet maps to."""
        if self.fleet is None:
            return None
        mapping = getattr(settings, "EFB_FLEET_APPLICABILITY", {})
        return mapping.get(self.fleet)


# Anonymous callers in the open prototype (sign-in not required).
OPEN_READER = Reader(name=None, role=ADMIN, fleet=None, all_fleets=True)


def _role_of(user) -> tuple[str, str | None]:
    """(role, fleet) of an authenticated account.

    Signed sign-in accounts carry both. Django accounts (DRF tokens for
    scripts) take them from Django: the publish permission makes an
    administrator, a group named ``management`` a manager, and a group named
    after a fleet in ``EFB_FLEET_APPLICABILITY`` (for example ``fleet_1``)
    a pilot of that fleet. Any other Django account reads only documents for
    all fleets.
    """
    role = getattr(user, "role", None)
    if role in (ADMIN, MANAGEMENT, PILOT):
        return role, getattr(user, "fleet", None)
    if user.has_perm("documents.add_documentversion"):
        return ADMIN, None
    groups = set(user.groups.values_list("name", flat=True)) if hasattr(user, "groups") else set()
    if MANAGEMENT in groups:
        return MANAGEMENT, None
    fleets = sorted(groups & set(getattr(settings, "EFB_FLEET_APPLICABILITY", {})))
    # An account in more than one fleet group is ambiguous: give it none.
    return PILOT, fleets[0] if len(fleets) == 1 else None


def reader_for(request) -> Reader:
    """The caller of a read endpoint. Raises 401 when sign-in is required."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        if getattr(settings, "EFB_READING_REQUIRES_SIGN_IN", True):
            raise ApiError(
                401,
                AUTHENTICATION_REQUIRED,
                "Sign in with a valid token to use this endpoint.",
            )
        return OPEN_READER
    role, fleet = _role_of(user)
    return Reader(
        name=user.get_username(),
        role=role,
        fleet=fleet,
        all_fleets=role in (ADMIN, MANAGEMENT),
    )


def applies_to_all(applicability: str | None) -> bool:
    return (applicability or "").strip().upper() == ALL_FLEETS


def can_read_applicability(reader: Reader, applicability: str | None) -> bool:
    if reader.all_fleets or applies_to_all(applicability):
        return True
    mapped = reader.applicability
    return mapped is not None and (applicability or "").strip() == mapped


def version_applicability(version) -> str | None:
    metadata = version.metadata if isinstance(version.metadata, dict) else {}
    value = metadata.get("applicability")
    return value if isinstance(value, str) else None


def can_read_status(reader: Reader, status: str) -> bool:
    if reader.sees_history:
        return True
    if status == revision_status.CURRENT:
        return True
    if status == revision_status.UPCOMING:
        return getattr(settings, "EFB_OVERLAP_POLICY", SHOW_UPCOMING) != CURRENT_ONLY
    return False


def visible_versions(reader: Reader, versions: Iterable, today=None) -> list:
    """The revisions of ONE document this reader may open, in the given order."""
    versions = list(versions)
    if not versions:
        return []
    today = today or revision_status.current_date()
    statuses = revision_status.derive_statuses(versions, today)
    return [
        version
        for version in versions
        if can_read_applicability(reader, version_applicability(version))
        and can_read_status(reader, statuses[version.revision])
    ]


def can_read_version(reader: Reader, version) -> bool:
    """Whether this reader may open this revision of its document."""
    if reader.full_access:
        return True
    if not can_read_applicability(reader, version_applicability(version)):
        return False
    if reader.sees_history:
        return True
    from documents.models import DocumentVersion

    siblings = DocumentVersion.objects.filter(document_id=version.document_id).only(
        "document_id", "revision", "effective_date"
    )
    statuses = revision_status.derive_statuses(siblings, revision_status.current_date())
    return can_read_status(reader, statuses.get(version.revision, revision_status.SUPERSEDED))


def can_read_document_id(reader: Reader, doc_id: str) -> bool:
    """Whether the reader may open at least one revision of the document.

    False for a document that does not exist.
    """
    if reader.full_access:
        return True
    from documents.models import DocumentVersion

    return bool(visible_versions(reader, DocumentVersion.objects.filter(document_id=doc_id)))


def may_annotate(reader: Reader, doc_id: str) -> bool:
    """Whether an annotation on ``doc_id`` may be stored or returned.

    A document that is not on this server holds no content to protect, so a
    note made against it (for example, offline before an install) is kept as
    before. A document that exists must be readable.
    """
    from documents.models import Document

    if can_read_document_id(reader, doc_id):
        return True
    return not Document.objects.filter(pk=doc_id).exists()
