"""T6: publish events, the feed a pilot app's alert reads."""
from datetime import datetime
from datetime import timezone as dt_timezone

import pytest
from django.utils import timezone

from core.models import Revision
from release.format import iso_timestamp

from . import rev

pytestmark = pytest.mark.django_db


def events(client, **params) -> dict:
    r = client.get("/api/public/events/", params)
    assert r.status_code == 200, r.json()
    return r.json()


def test_a_scheduled_publish_is_one_event_with_the_package(efb, publish, fom13, clock):
    publish(fom13, "2026-11-15")
    fom13.refresh_from_db()
    clock.advance(seconds=6)
    body = events(efb, since="2026-10-14T17:00:00Z")
    assert body["events"] == [{
        "id": f"{fom13.pk}:scheduled",
        "at": iso_timestamp(fom13.published_at),
        "type": "scheduled",
        "docId": "FOM",
        "revision": 13,
        "revisionId": fom13.pk,
        "label": "15 NOV 2026",
        "effectiveDate": "2026-11-15",
        "manifest": "/api/public/documents/FOM/manifest/",
        "package": f"/api/public/revisions/{fom13.pk}/package.zip",
        "download": "automatic",
    }]
    assert body["next"] == body["events"][-1]["at"]
    assert events(efb, since=body["next"])["events"] == []  # polling with `next` returns nothing twice


def test_an_event_shows_once_its_publish_has_settled(efb, publish, fom13, clock):
    """A publish is stamped before it is saved. A poll in that moment must not hand out a `next`
    beyond it, so an event shows only a few seconds after the moment it records."""
    publish(fom13, "2026-11-15")
    clock.advance(seconds=1)
    early = events(efb, since="2026-10-15T16:00:00Z")
    assert early["events"] == [] and early["next"] < iso_timestamp(timezone.now())
    clock.advance(seconds=5)
    assert [e["revision"] for e in events(efb, since=early["next"])["events"]] == [13]


def test_two_publishes_in_the_same_second_are_both_seen_by_a_poller(efb, publish, fom13, clock):
    """A pilot app that polls between two publishes made within one second still gets the second."""
    fom14 = Revision.objects.create(document=fom13.document, number=14, status=Revision.Status.APPROVED)
    clock.now = clock.now.replace(microsecond=200_000)
    publish(fom13, "2026-11-15")
    clock.advance(seconds=6)
    first = events(efb, since="2026-10-15T16:00:00Z")
    assert [e["revision"] for e in first["events"]] == [13]
    clock.now = clock.now.replace(second=6, microsecond=700_000)
    publish(fom14, "2026-12-01")
    clock.advance(seconds=6)
    assert [e["revision"] for e in events(efb, since=first["next"])["events"]] == [14]


def test_publishing_in_force_at_once_is_a_published_event(efb, publish, fom13, fixed_today, clock):
    publish(fom13, fixed_today.isoformat())
    clock.advance(seconds=6)
    kinds = [e["type"] for e in events(efb, since="2026-10-14T00:00:00Z")["events"] if e["docId"] == "FOM"]
    assert kinds == ["published"]


def test_the_day_a_scheduled_revision_takes_effect_is_an_event(efb, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 2, 12, 0, tzinfo=dt_timezone.utc))
    rev3 = rev("FM-S100", 3)
    body = events(efb, since="2026-11-30T00:00:00Z")
    assert body["events"] == [{
        "id": f"{rev3.pk}:in_force",
        "at": "2026-12-01T06:00:00Z",  # midnight in America/Chicago
        "type": "in_force",
        "docId": "FM-S100",
        "revision": 3,
        "revisionId": rev3.pk,
        "label": "01 DEC 2026",
        "effectiveDate": "2026-12-01",
        "manifest": "/api/public/documents/FM-S100/manifest/",
        "package": f"/api/public/revisions/{rev3.pk}/package.zip",
        "download": "automatic",
    }]
    assert events(efb)["events"][-1]["id"] == f"{rev3.pk}:in_force"  # `since` defaults to 30 days back


def test_events_are_oldest_first_and_never_name_an_unreleased_revision(efb, fom13):
    body = events(efb, since="2026-01-01T00:00:00Z")
    stamps = [e["at"] for e in body["events"]]
    assert stamps == sorted(stamps) and body["next"] == stamps[-1]
    assert ("FOM", 13) not in {(e["docId"], e["revision"]) for e in body["events"]}  # approved, not released
    assert len({e["id"] for e in body["events"]}) == len(body["events"])


def test_an_unencoded_plus_in_the_offset_still_reads(efb):
    r = efb.get("/api/public/events/?since=2026-01-01T00:00:00+00:00")
    assert r.status_code == 200 and r.json()["events"]


def test_a_malformed_since_names_the_field(efb):
    r = efb.get("/api/public/events/", {"since": "last tuesday"})
    assert r.status_code == 400 and r.json() == {"since": ["Give an ISO 8601 timestamp, for example 2026-10-01T00:00:00Z."]}
