"""The pilot app's processing cycle against the admin portal (spec 5.1).

1. Events: ``GET /api/public/events/?since=<next>``; store new ones once,
   then store ``next`` exactly as received.
2. Packages: ``GET /api/public/packages/``; record every offered package.
3. Install packages whose policy is ``automatic``, or that a pilot asked for
   (policy ``user``).
4. Acknowledge with ``POST /api/public/ack/`` only after a successful
   installation; an acknowledgment that failed is retried on the next cycle
   without installing again.

Each step is safe to interrupt and repeat: events are keyed by their
permanent ``id``, the cursor is saved in the same transaction as the events
it covers, installation is idempotent and acknowledgment is idempotent on
the portal.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from udl_integration.client import UdlAuthError, UdlClient, UdlError, UdlNotFound
from udl_integration.installer import Expected, InstallError, install_bytes
from udl_integration.locking import SyncLease
from udl_integration.markings import refresh_markings
from udl_integration.models import PublishEvent, ReleasedPackage, SyncCursor

logger = logging.getLogger(__name__)

EVENTS_CURSOR = "events.next"
REQUEST_LOCK_WAIT = 15  # seconds a pilot's download request waits for a running cycle
ALERT_TYPES = {"published", "scheduled", "in_force"}


@dataclass
class CycleReport:
    new_events: list[str] = field(default_factory=list)
    offered: list[int] = field(default_factory=list)
    installed: list[int] = field(default_factory=list)
    already_installed: list[int] = field(default_factory=list)
    acknowledged: list[int] = field(default_factory=list)
    waiting_for_pilot: list[int] = field(default_factory=list)
    markings_refreshed: list[int] = field(default_factory=list)
    skipped: str | None = None
    errors: list[str] = field(default_factory=list)
    # The portal refused the consumer key (401 or 403) on this cycle.
    refused: bool = False

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _date(value) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _datetime(value):
    return parse_datetime(value) if isinstance(value, str) else None


def get_cursor() -> str | None:
    row = SyncCursor.objects.filter(name=EVENTS_CURSOR).first()
    return row.value or None if row else None


def poll_events(client: UdlClient, report: CycleReport | None = None) -> CycleReport:
    report = report or CycleReport()
    events, next_value = client.events(get_cursor())
    with transaction.atomic():
        for event in events:
            event_id = event.get("id")
            if not isinstance(event_id, str) or not event_id:
                report.errors.append("Skipped an event without an id.")
                continue
            at = _datetime(event.get("at"))
            if at is None or not isinstance(event.get("revisionId"), int):
                report.errors.append(f"Skipped malformed event {event_id!r}.")
                continue
            _, created = PublishEvent.objects.get_or_create(
                event_id=event_id,
                defaults={
                    "type": str(event.get("type", "")),
                    "at": at,
                    "doc_id": str(event.get("docId", "")),
                    "revision_number": int(event.get("revision") or 0),
                    "revision_id": event["revisionId"],
                    "label": str(event.get("label") or ""),
                    "effective_date": _date(event.get("effectiveDate")),
                    "download": str(event.get("download") or ""),
                    "package_route": str(event.get("package") or ""),
                    "manifest_route": str(event.get("manifest") or ""),
                    "payload": event,
                },
            )
            if created:
                report.new_events.append(event_id)
                if event.get("type") in ALERT_TYPES:
                    logger.info("UDL alert: %s %s %s", event.get("type"), event.get("docId"), event.get("label"))
        SyncCursor.objects.update_or_create(
            name=EVENTS_CURSOR, defaults={"value": next_value, "updated_at": timezone.now()}
        )
    return report


def fetch_documents(client: UdlClient, report: CycleReport) -> list | None:
    """GET /api/public/documents/ once per cycle, or None if it cannot be read."""
    try:
        documents = client.documents()
    except UdlError as error:
        report.errors.append(f"Documents: {error}")
        return None
    return documents if isinstance(documents, list) else None


def _applicability_by_document(client: UdlClient, report: CycleReport, documents: list | None = None) -> dict[str, str]:
    """docId -> applicability from the documents list (spec section 7).

    The package list has no applicability; the pilot app's fleet access needs
    it for packages not installed yet. If the list cannot be read, packages
    keep what they had, and pilots do not see uninstalled ones.
    """
    if documents is None:
        documents = fetch_documents(client, report)
    if not isinstance(documents, list):
        return {}
    return {
        item["docId"]: item["applicability"]
        for item in documents
        if isinstance(item, dict) and isinstance(item.get("docId"), str) and isinstance(item.get("applicability"), str)
    }


def refresh_packages(
    client: UdlClient, report: CycleReport | None = None, documents: list | None = None
) -> tuple[CycleReport, list[ReleasedPackage]]:
    report = report or CycleReport()
    body = client.packages()
    applicability = _applicability_by_document(client, report, documents)
    records = []
    for item in body["packages"]:
        revision_id = item.get("revisionId")
        doc_id = item.get("docId")
        number = item.get("revision")
        if not isinstance(revision_id, int) or not isinstance(doc_id, str) or not isinstance(number, int):
            report.errors.append("Skipped a malformed package entry.")
            continue
        record = (
            ReleasedPackage.objects.filter(revision_id=revision_id).first()
            or ReleasedPackage.objects.filter(doc_id=doc_id, revision_number=number).first()
            or ReleasedPackage(doc_id=doc_id, revision_number=number)
        )
        if record.revision_id is None:
            record.revision_id = revision_id
        record.title = str(item.get("title") or record.title)
        record.applicability = applicability.get(doc_id, record.applicability)
        record.label = str(item.get("label") or record.label)
        record.effective_date = _date(item.get("effectiveDate")) or record.effective_date
        record.download = str(item.get("download") or record.download)
        record.package_route = str(item.get("package") or record.package_route)
        record.released_at = _datetime(item.get("releasedAt")) or record.released_at
        record.portal_delivered_at = _datetime(item.get("deliveredAt"))
        if record.portal_delivered_at and record.status == ReleasedPackage.Status.INSTALLED and not record.acknowledged_at:
            record.acknowledged_at = record.portal_delivered_at
        record.updated_at = timezone.now()
        record.save()
        records.append(record)
        report.offered.append(revision_id)
    return report, records


def should_install(record: ReleasedPackage) -> bool:
    if record.status == ReleasedPackage.Status.INSTALLED:
        return False
    if record.install_attempts >= settings.UDL_MAX_INSTALL_ATTEMPTS and record.user_requested_at is None:
        return False
    return record.download == "automatic" or record.user_requested_at is not None


def install_record(client: UdlClient, record: ReleasedPackage, report: CycleReport) -> bool:
    """Download, verify and install one package. Never acknowledges."""
    if not record.package_route:
        record.package_route = f"/api/public/revisions/{record.revision_id}/package.zip"
    record.install_attempts += 1
    ReleasedPackage.objects.filter(pk=record.pk).update(install_attempts=record.install_attempts)
    try:
        data = client.download_package(record.package_route)
        result = install_bytes(
            data,
            expected=Expected(record.doc_id, record.revision_number, record.revision_id),
            source=ReleasedPackage.Source.API,
        )
    except (UdlError, InstallError) as error:
        message = f"{record.doc_id} {record.label or record.revision_number}: {error}"
        ReleasedPackage.objects.filter(pk=record.pk).update(
            status=ReleasedPackage.Status.FAILED,
            last_error=str(error)[:2000],
            install_attempts=record.install_attempts,
            updated_at=timezone.now(),
        )
        record.refresh_from_db()
        report.errors.append(message)
        logger.warning("UDL install failed: %s", message)
        return False
    record.refresh_from_db()
    (report.already_installed if result.already_installed else report.installed).append(record.revision_id)
    return True


NOT_RELEASED = "Not released to this app: "


def acknowledge_record(client: UdlClient, record: ReleasedPackage, report: CycleReport) -> bool:
    if record.status != ReleasedPackage.Status.INSTALLED or record.revision_id is None:
        return False
    if record.acknowledged_at is not None:
        return True
    record.ack_attempts += 1
    try:
        body = client.acknowledge(record.revision_id)
    except UdlNotFound as error:
        # Not released to this app (for example a file import with the wrong
        # --revision-id). Retrying every cycle cannot help: wait until the
        # package appears in the packages list, which retries it via deliver().
        record.last_ack_error = f"{NOT_RELEASED}{error}"[:2000]
        record.save(update_fields=("ack_attempts", "last_ack_error"))
        report.errors.append(f"Acknowledgment of revision {record.revision_id} refused: not released to this app.")
        return False
    except UdlError as error:
        record.last_ack_error = str(error)[:2000]
        record.save(update_fields=("ack_attempts", "last_ack_error"))
        report.errors.append(f"Acknowledgment of revision {record.revision_id} failed: {error}")
        return False
    record.acknowledged_at = timezone.now()
    record.portal_delivered_at = _datetime(body.get("deliveredAt")) or record.portal_delivered_at
    record.last_ack_error = ""
    record.save(update_fields=("ack_attempts", "acknowledged_at", "portal_delivered_at", "last_ack_error"))
    report.acknowledged.append(record.revision_id)
    return True


def deliver(client: UdlClient, record: ReleasedPackage, report: CycleReport) -> None:
    if should_install(record):
        install_record(client, record, report)
    elif record.status != ReleasedPackage.Status.INSTALLED and record.download == "user":
        report.waiting_for_pilot.append(record.revision_id)
    if record.status == ReleasedPackage.Status.INSTALLED:
        acknowledge_record(client, record, report)


def run_cycle(client: UdlClient | None = None) -> CycleReport:
    """One full processing cycle. Network failures are reported, not raised.

    Only one cycle runs at a time across processes (``locking.SyncLease``);
    a cycle that finds the lease taken does nothing and says so.
    """
    report = CycleReport()
    lease = SyncLease("cycle")
    if not lease.try_acquire():
        report.skipped = "Another synchronization is running."
        return report
    try:
        _run_cycle(client or UdlClient(), report, lease)
    finally:
        lease.release()
    return report


def _run_cycle(client: UdlClient, report: CycleReport, lease: SyncLease) -> None:
    try:
        poll_events(client, report)
    except UdlError as error:
        report.errors.append(f"Events: {error}")
        report.refused |= isinstance(error, UdlAuthError)
    documents = fetch_documents(client, report)
    try:
        _, records = refresh_packages(client, report, documents)
    except UdlError as error:
        report.errors.append(f"Packages: {error}")
        report.refused |= isinstance(error, UdlAuthError)
        records = list(ReleasedPackage.objects.exclude(revision_id=None))
    for record in records:
        lease.renew()
        deliver(client, record, report)
    # File imports and earlier failures whose acknowledgment is still owed.
    pending = ReleasedPackage.objects.filter(
        status=ReleasedPackage.Status.INSTALLED, acknowledged_at=None
    ).exclude(revision_id=None).exclude(pk__in=[record.pk for record in records]).exclude(
        last_ack_error__startswith=NOT_RELEASED
    )
    for record in pending:
        lease.renew()
        acknowledge_record(client, record, report)
    lease.renew()
    refresh_markings(client, documents, report)


def request_download(revision_id: int, client: UdlClient | None = None) -> tuple[ReleasedPackage, CycleReport]:
    """A pilot chose a ``user`` package: install it now and acknowledge it."""
    record = ReleasedPackage.objects.filter(revision_id=revision_id).first()
    if record is None:
        raise ReleasedPackage.DoesNotExist(f"Revision {revision_id} has not been offered to this app.")
    if record.user_requested_at is None:
        record.user_requested_at = timezone.now()
        record.save(update_fields=("user_requested_at",))
    report = CycleReport()
    # Wait briefly for a running cycle rather than download the same package twice.
    with SyncLease("request").acquire(wait_seconds=REQUEST_LOCK_WAIT):
        record.refresh_from_db()
        deliver(client or UdlClient(), record, report)
    record.refresh_from_db()
    return record, report
