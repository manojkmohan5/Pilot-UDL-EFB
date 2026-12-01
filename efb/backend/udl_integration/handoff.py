"""The consumer key, sent live by the admin portal (United Document Library).

The portal's administrator adds this app as a consumer on the Distribution page and ticks "Send this key
to Pilot EFB". The portal then holds the key in its memory until this server collects it:
``POST {UDL_BASE_URL}/api/public/handoff/`` with the pairing secret both servers are started with
(``UDL_EFB_HANDOFF_SECRET``). The key is kept here, server side only, and every later call to the portal
uses it; ``UDL_EFB_TOKEN`` is used only while no key has been collected. The portal counts the key as
collected the first time this app reads its packages with it, which the next processing cycle does.

The key never reaches the browser. The status endpoint shows its fingerprint (the first 8 hex digits
of its SHA-256), which the portal's Distribution page shows too, so people can see both apps hold the
same key.
"""

from __future__ import annotations

import hashlib
import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from udl_integration.client import take_handoff
from udl_integration.models import ConsumerKey, ReleasedPackage

logger = logging.getLogger(__name__)


def fingerprint(key: str) -> str:
    """"3F9A 12C0": enough to compare two keys, nothing to rebuild one from."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return f"{digest[:4]} {digest[4:8]}".upper()


def paired() -> bool:
    """This server may collect a key: the integration is on and the pairing secret is set."""
    return bool(settings.UDL_INTEGRATION_ENABLED and settings.UDL_BASE_URL and settings.UDL_EFB_HANDOFF_SECRET)


def stored() -> ConsumerKey | None:
    return ConsumerKey.objects.order_by("-collected_at", "-pk").first()


def current_key() -> str:
    """The key to call the portal with: the one collected from it, else UDL_EFB_TOKEN, else ""."""
    row = stored()
    return row.key if row else (getattr(settings, "UDL_EFB_TOKEN", "") or "")


def collect(*, opener=None) -> ConsumerKey | None:
    """Collect a key the portal holds for this app and keep it.

    Returns the new row, or None when nothing new waits or this server is not
    paired. Raises UdlError when the portal cannot be asked.
    """
    if not paired():
        return None
    body = take_handoff(
        settings.UDL_BASE_URL,
        settings.UDL_EFB_HANDOFF_SECRET,
        timeout=min(10.0, float(settings.UDL_REQUEST_TIMEOUT)),
        opener=opener,
    )
    if body is None:
        return None
    key = body["key"].strip()
    previous = stored()
    if previous is not None and previous.key == key:
        return None  # ours already; the portal marks it collected at the next packages read
    consumer = str(body.get("consumer") or "")[:120]
    with transaction.atomic():
        if previous is None or previous.consumer != consumer:
            # Deliveries are recorded per consumer on the portal: acknowledge what is installed again,
            # as this consumer. The portal answers 404 for anything not released to it.
            ReleasedPackage.objects.update(acknowledged_at=None, portal_delivered_at=None, ack_attempts=0, last_ack_error="")
        ConsumerKey.objects.all().delete()
        sent_at = body.get("sentAt")
        row = ConsumerKey.objects.create(
            key=key,
            consumer=consumer,
            fingerprint=fingerprint(key),
            sent_at=parse_datetime(sent_at) if isinstance(sent_at, str) else None,
            sent_by=str(body.get("sentBy") or "")[:150],
        )
    logger.info("Collected the consumer key of %s (%s) from the admin portal.", row.consumer or "this app", row.fingerprint)
    return row


def note(key: str, *, refused: bool) -> None:
    """Record whether the portal accepted ``key`` on the last cycle."""
    ConsumerKey.objects.filter(key=key).update(refused_at=timezone.now() if refused else None)


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def status() -> dict:
    """The connection as the status endpoint shows it: never the key itself."""
    row = stored()
    if row is not None:
        return {
            "state": "refused" if row.refused_at else "connected",
            "paired": paired(),
            "source": "udl",
            "consumer": row.consumer or None,
            "fingerprint": row.fingerprint,
            "sentBy": row.sent_by or None,
            "sentAt": _iso(row.sent_at),
            "collectedAt": _iso(row.collected_at),
        }
    token = getattr(settings, "UDL_EFB_TOKEN", "") or ""
    return {
        "state": "connected" if token else "waiting",
        "paired": paired(),
        "source": "server" if token else None,
        "consumer": None,
        "fingerprint": fingerprint(token) if token else None,
        "sentBy": None,
        "sentAt": None,
        "collectedAt": None,
    }
