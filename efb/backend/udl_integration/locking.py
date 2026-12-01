"""One processing cycle at a time, across processes (``udl_sync``, web requests).

A lease row in ``SyncCursor`` (name ``sync.lock``): taking it is one
conditional UPDATE, which is atomic on SQLite and PostgreSQL alike, so no
long transaction holds the database while packages download. The lease
expires after ``UDL_SYNC_LOCK_SECONDS`` so a process that crashed cannot
block synchronization forever, and a holder renews it between packages.
"""

from __future__ import annotations

from datetime import timedelta
import os
import socket
import time
import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from udl_integration.models import SyncCursor

LOCK_NAME = "sync.lock"


class SyncBusy(Exception):
    """Another process holds the synchronization lease."""


def _ttl() -> timedelta:
    return timedelta(seconds=max(60, int(getattr(settings, "UDL_SYNC_LOCK_SECONDS", 900))))


class SyncLease:
    def __init__(self, purpose: str = "sync"):
        self.token = f"{socket.gethostname()}:{os.getpid()}:{purpose}:{uuid.uuid4().hex[:8]}"[:255]
        self.held = False

    def _ensure_row(self) -> None:
        if SyncCursor.objects.filter(name=LOCK_NAME).exists():
            return
        try:
            with transaction.atomic():
                SyncCursor.objects.create(name=LOCK_NAME, value="", updated_at=timezone.now())
        except IntegrityError:
            pass  # created by another process at the same moment

    def try_acquire(self) -> bool:
        self._ensure_row()
        now = timezone.now()
        taken = (
            SyncCursor.objects.filter(name=LOCK_NAME)
            .filter(Q(value="") | Q(updated_at__lt=now - _ttl()) | Q(value=self.token))
            .update(value=self.token, updated_at=now)
        )
        self.held = taken == 1
        return self.held

    def acquire(self, wait_seconds: float = 0, poll: float = 0.5, sleep=time.sleep) -> "SyncLease":
        deadline = time.monotonic() + wait_seconds
        while not self.try_acquire():
            if time.monotonic() >= deadline:
                raise SyncBusy("Another synchronization is running; try again shortly.")
            sleep(poll)
        return self

    def renew(self) -> None:
        if not self.held:
            return
        renewed = SyncCursor.objects.filter(name=LOCK_NAME, value=self.token).update(updated_at=timezone.now())
        if renewed != 1:
            self.held = False
            raise SyncBusy("The synchronization lease expired and was taken by another process.")

    def release(self) -> None:
        if self.held:
            SyncCursor.objects.filter(name=LOCK_NAME, value=self.token).update(value="", updated_at=timezone.now())
            self.held = False

    def __enter__(self) -> "SyncLease":
        if not self.held:
            self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def holder() -> dict | None:
    row = SyncCursor.objects.filter(name=LOCK_NAME).exclude(value="").first()
    if row is None:
        return None
    return {"holder": row.value, "since": row.updated_at, "expired": row.updated_at < timezone.now() - _ttl()}
