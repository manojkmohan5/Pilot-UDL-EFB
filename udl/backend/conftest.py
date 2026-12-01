"""Shared pytest fixtures. The sample set loads once per session (about a minute) and is
shared read-only by every test that asks for `sample_set`."""
from datetime import date

import pytest
from django.conf import settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.samples import ensure_users, load_all

TEST_PASSWORD = "test-password-123"

# The day the tests are written for. On it, FM-S100 Rev 2 is in force and Rev 3 (effective
# 2026-12-01) is scheduled. Every test runs on this day whatever the real date is, so state
# assertions do not start failing when a sample revision's effective date passes.
TEST_TODAY = date(2026, 10, 15)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: TEST_TODAY)
    return TEST_TODAY


@pytest.fixture(scope="session")
def data_dir():
    return settings.SAMPLE_DATA_DIR


@pytest.fixture(scope="session")
def sample_set(django_db_setup, django_db_blocker):
    """The whole client sample set plus FOM Rev 13 in review, loaded once."""
    with django_db_blocker.unblock():
        load_all()


@pytest.fixture
def users(db):
    users = ensure_users(password=TEST_PASSWORD)
    for user in users.values():  # ensure_users only sets the password on creation
        user.set_password(TEST_PASSWORD)
        user.save(update_fields=["password"])
    return users


@pytest.fixture
def client_as(users):
    def make(username: str) -> APIClient:
        client = APIClient()
        client.force_authenticate(users[username])
        return client

    return make
