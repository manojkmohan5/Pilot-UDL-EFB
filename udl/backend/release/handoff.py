"""Send a new pilot-app key straight to the Pilot EFB that runs with this server.

An administrator who adds an EFB consumer may tick "Send this key to Pilot EFB". The key is then held in
this server process's memory, never in the database or on disk: as for every key, only its hash is
stored. That Pilot EFB's back end collects it with POST /api/public/handoff/ and the pairing secret both
servers are started with (UDL_EFB_HANDOFF_SECRET). The key keeps waiting until Pilot EFB reads its
packages with it (GET /api/public/packages/), so an answer lost on the way can be asked for again; then
it is marked collected and dropped from memory. One key waits at a time: a newer one replaces it, and
deactivating its consumer drops it. A restart forgets a waiting key; add a new consumer then.
"""
from __future__ import annotations

import hmac
import threading
from datetime import datetime

from django.conf import settings
from django.utils import timezone

from core.audit import Action, record
from core.models import ApiToken, User

# ponytail: held in this process's memory, so one server process only (runserver); several workers
# would need a shared store that keeps the key encrypted.
_lock = threading.Lock()
_waiting: dict | None = None
_collected: dict[int, datetime] = {}  # consumer pk -> when Pilot EFB collected its key


def available() -> bool:
    """Whether this server was started paired with a Pilot EFB."""
    return bool(settings.EFB_HANDOFF_SECRET)


def secret_matches(sent: str) -> bool:
    expected = settings.EFB_HANDOFF_SECRET
    return bool(expected) and hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8"))


def fingerprint(token_hash: str) -> str:
    """The first 8 hex digits of a key's SHA-256, as "3F9A 12C0": enough for people to see two apps hold
    the same key, nothing to rebuild it from. Pilot EFB shows the same for the key it uses."""
    return f"{token_hash[:4]} {token_hash[4:8]}".upper()


def offer(consumer: ApiToken, key: str, actor: User) -> None:
    """Hold `key`, just issued to `consumer`, until Pilot EFB collects it. Call after the consumer is saved."""
    global _waiting
    with _lock:
        _waiting = {"consumer": consumer.pk, "name": consumer.name, "key": key, "at": timezone.now(), "by": actor.display_name}
        _collected.pop(consumer.pk, None)
    record(Action.KEY_SENT, actor=actor, detail=f"Key of {consumer.name}, held until Pilot EFB collects it")


def waiting() -> dict | None:
    """The key waiting for Pilot EFB, or None."""
    with _lock:
        return dict(_waiting) if _waiting else None


def collected(consumer: ApiToken) -> None:
    """`consumer` has read its packages with its key: if that key was waiting, Pilot EFB has it now."""
    global _waiting
    with _lock:
        if not _waiting or _waiting["consumer"] != consumer.pk:
            return
        _waiting = None
        _collected[consumer.pk] = timezone.now()
    record(Action.KEY_COLLECTED, detail=f"Key of {consumer.name}")


def forget(consumer: ApiToken) -> None:
    """Drop the waiting key if it is `consumer`'s (the consumer was deactivated)."""
    global _waiting
    with _lock:
        if _waiting and _waiting["consumer"] == consumer.pk:
            _waiting = None


def state(consumer_pk: int) -> dict | None:
    """{"state": "waiting" or "collected", "at": when}, or None when this consumer's key was not sent."""
    with _lock:
        if _waiting and _waiting["consumer"] == consumer_pk:
            return {"state": "waiting", "at": _waiting["at"]}
        if consumer_pk in _collected:
            return {"state": "collected", "at": _collected[consumer_pk]}
    return None


def reset() -> None:
    """Forget everything (tests)."""
    global _waiting
    with _lock:
        _waiting = None
        _collected.clear()
