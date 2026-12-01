"""Sensitive security information (Next fixes, item 8). A manual marked SSI (Document.ssi):

- opens only for people cleared for SSI (User.ssi_cleared, set by the super admin); anyone else is
  refused, and the refusal is recorded
- each person's opening of it is recorded (at most once per half hour per revision, so reading does
  not flood the audit trail), and so is every PDF they open
- its PDF is served with a watermark: the reader's name, user ID and the time
- its XML and its release packages are not downloaded by people while settings.SSI_DOWNLOADS_OFF

Machines (pilot apps with an EFB token, the authoring tool) are not people: the release packages and
the public API are how pilot apps, who are cleared, receive SSI content, so they are not checked here.
A web page cannot stop screenshots; the watermark and the audit trail make a leaked picture traceable.
"""
from __future__ import annotations

from datetime import timedelta

import pymupdf
from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from .audit import Action, record
from .models import ApiToken, AuditEvent, Document, Revision, User

VIEW_WINDOW = timedelta(minutes=30)
REFUSAL_WINDOW = timedelta(minutes=1)  # repeated refusals of one person for one manual collapse into one row


def person(request) -> User | None:
    """The signed-in person, or None for a machine token or nobody."""
    user = request.user
    return user if isinstance(user, User) and user.is_authenticated else None


def refused(document: Document, topic: bool = False) -> str:
    what = f"This topic of {document.doc_id} contains" if topic else f"{document.doc_id} contains"
    return (
        f"{what} sensitive security information (SSI). Only people cleared for SSI can open it. "
        "Ask the super admin to clear your account."
    )


def _plain(text: str) -> str:
    """Request text in an audit row: one line, at most 120 characters."""
    return " ".join(text.split())[:120]


def _record_once(action: str, user: User, document: Document, revision: Revision | None, detail: str) -> None:
    """Record, unless the same person was refused the same manual in the last minute (no flooding)."""
    recent = AuditEvent.objects.filter(action=action, actor=user, doc_id=document.doc_id, at__gte=timezone.now() - REFUSAL_WINDOW)
    if not recent.exists():
        record(action, actor=user, document=document, revision=revision, detail=_plain(detail))


def require_cleared(user, what: str) -> None:
    """Only a person cleared for SSI may change SSI markings, clear others, or hand SSI manuals to a pilot app."""
    if not (isinstance(user, User) and user.ssi_cleared):
        raise PermissionDenied(f"Only people cleared for SSI can {what}. Ask the super admin to clear your account.")


def downloads_allowed(document: Document) -> bool:
    return not (document.ssi and settings.SSI_DOWNLOADS_OFF)


DOWNLOADS_OFF = "Downloads are off for SSI manuals. Read it in the library; its PDF opens with a watermark."


def require_open(request, document: Document, revision: Revision | None = None, what: str = "open it", topic: bool = False) -> None:
    """Refuse a person who is not cleared for SSI, and record the refusal; record a cleared person's
    opening. `topic`: the content is a topic marked SSI in a manual that is not. Pilot apps (EFB
    tokens) receive SSI manuals; any other machine is refused."""
    if not (document.ssi or topic):
        return
    token = request.user if isinstance(request.user, ApiToken) else None
    if token is not None:
        if token.kind == ApiToken.Kind.EFB:
            return
        raise PermissionDenied(refused(document, topic))
    user = person(request)
    if user is None:
        raise PermissionDenied(refused(document, topic))
    if not user.ssi_cleared:
        _record_once(Action.SSI_ACCESS_REFUSED, user, document, revision, f"Not cleared for SSI: tried to {what}.")
        raise PermissionDenied(refused(document, topic))
    if revision is not None and document.ssi:
        record_view(request, revision)


def require_download(request, document: Document, revision: Revision | None = None, what: str = "download it") -> None:
    """Refuse a person a download of an SSI manual while downloads are off, and record it."""
    require_open(request, document, revision, what)
    user = person(request)
    if user is not None and not downloads_allowed(document):
        _record_once(Action.SSI_DOWNLOAD_REFUSED, user, document, revision, f"Tried to {what}.")
        raise PermissionDenied(DOWNLOADS_OFF)


def record_view(request, revision: Revision) -> None:
    """A person opened an SSI manual's revision: recorded once per half hour per person and revision."""
    user = person(request)
    if user is None or not revision.document.ssi:
        return
    recent = AuditEvent.objects.filter(
        action=Action.SSI_VIEWED, actor=user, doc_id=revision.document.doc_id, revision_number=revision.number,
        at__gte=timezone.now() - VIEW_WINDOW,
    )
    if not recent.exists():
        record(Action.SSI_VIEWED, actor=user, revision=revision, detail="Opened.")


def watermark_text(user: User) -> str:
    stamp = timezone.localtime().strftime("%d %b %Y %H:%M").upper()
    return f"{user.display_name} · {user.username} · {stamp} · SSI"


def watermarked_pdf(data: bytes, text: str) -> bytes:
    """Every page carries `text` along its foot and, faintly, across its middle."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        for page in doc:
            rect = page.rect
            page.insert_text((24, rect.height - 14), text, fontsize=7, color=(0.15, 0.15, 0.55))
            centre = pymupdf.Point(rect.width / 2 - 170, rect.height / 2)
            page.insert_text(centre, text, fontsize=14, color=(0.1, 0.1, 0.8), fill_opacity=0.15,
                             morph=(pymupdf.Point(rect.width / 2, rect.height / 2), pymupdf.Matrix(-30)))
        return doc.tobytes(deflate=True)
    finally:
        doc.close()


def serve_pdf(request, revision: Revision, data: bytes) -> bytes:
    """The bytes a person gets for an SSI manual's PDF: watermarked, and the opening recorded."""
    user = person(request)
    if user is None or not revision.document.ssi:
        return data
    try:
        marked = watermarked_pdf(data, watermark_text(user))
    except (pymupdf.FileDataError, RuntimeError, ValueError):
        raise NotFound("This PDF cannot be opened to add its watermark. Ask an administrator to check the file.") from None
    record(Action.SSI_PDF_OPENED, actor=user, revision=revision, detail=f"Watermarked for {user.username}.")
    return marked
