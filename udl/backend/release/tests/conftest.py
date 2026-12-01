from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.utils import timezone

from core.models import ApiToken, Revision

from . import bearer, rev


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch):
    """timezone.now() frozen at 17:00 UTC on the test day (conftest's TEST_TODAY); `clock.advance(seconds=6)`
    moves it. Without it a test that reads the real clock starts failing once a sample date passes."""
    frozen = Clock(datetime(2026, 10, 15, 17, 0, tzinfo=dt_timezone.utc))
    monkeypatch.setattr(timezone, "now", lambda: frozen.now)
    return frozen


@pytest.fixture
def efb(sample_set, db):
    """A pilot app: an EFB consumer's API client. `efb.consumer` is the consumer."""
    consumer, token = ApiToken.issue("Pilot EFB test", ApiToken.Kind.EFB)
    client = bearer(token)
    client.consumer = consumer
    return client


@pytest.fixture
def fom13(sample_set, db):
    """FOM Rev 13, the team's test revision, approved (in the product WS3's review approves it)."""
    revision = rev("FOM", 13)
    revision.status = Revision.Status.APPROVED
    revision.save(update_fields=["status"])
    return revision


@pytest.fixture
def publish(client_as):
    """publish(revision, "2026-11-15", as_="sam.okafor") -> the API response."""

    def run(revision: Revision, day, as_: str = "sam.okafor"):
        body = {} if day is None else {"effective_date": day}
        return client_as(as_).post(f"/api/release/revisions/{revision.pk}/publish/", body, format="json")

    return run
