"""Sending a new key straight to the Pilot EFB paired with this server (release/handoff.py)."""
import pytest
from rest_framework.test import APIClient

from core.audit import Action
from core.models import ApiToken, AuditEvent
from release import handoff

from . import bearer, rev

pytestmark = pytest.mark.django_db

SECRET = "pairing-secret-for-the-tests"


@pytest.fixture(autouse=True)
def paired(settings):
    settings.EFB_HANDOFF_SECRET = SECRET
    handoff.reset()
    yield
    handoff.reset()


def collect(secret=SECRET):
    """What Pilot EFB's back end does: POST /api/public/handoff/ with the pairing secret, and no key."""
    return APIClient().post("/api/public/handoff/", HTTP_X_HANDOFF_SECRET=secret)


def add(client_as, name="Pilot EFB", **body):
    return client_as("priya.nair").post("/api/release/consumers/", {"name": name, **body}, format="json")


def test_a_key_sent_to_pilot_efb_waits_until_pilot_efb_uses_it(client_as, sample_set):
    created = add(client_as, send_to_efb=True, revisions=[rev("WOM", 7).pk])
    assert created.status_code == 201, created.json()
    key = created.json()["token"]
    assert created.json()["handoff"]["state"] == "waiting"

    first = collect()
    assert first.status_code == 200 and first["Cache-Control"] == "no-store"
    body = first.json()
    assert (body["key"], body["consumer"], body["sentBy"]) == (key, "Pilot EFB", "Priya Nair")
    assert body["fingerprint"] == created.json()["fingerprint"] == handoff.fingerprint(ApiToken.hash(key))
    assert collect().json()["key"] == key  # an answer lost on the way can be asked for again

    packages = bearer(key).get("/api/public/packages/")  # Pilot EFB reads its packages with the key
    assert packages.status_code == 200 and [p["docId"] for p in packages.json()["packages"]] == ["WOM"]
    assert collect().status_code == 204  # collected: no longer held
    listed = client_as("priya.nair").get("/api/release/consumers/").json()["consumers"]
    assert listed[0]["handoff"]["state"] == "collected" and "token" not in listed[0]

    rows = AuditEvent.objects.filter(action__in=[Action.KEY_SENT, Action.KEY_COLLECTED]).order_by("at", "pk")
    assert [(e.action, e.actor.username if e.actor else None) for e in rows] == [
        (Action.KEY_SENT, "priya.nair"),
        (Action.KEY_COLLECTED, None),  # a machine: no person did it
    ]
    # Never stored readable: only the hash is in the database, and no audit row carries the key.
    assert ApiToken.objects.get(name="Pilot EFB").token_hash == ApiToken.hash(key)
    assert not AuditEvent.objects.filter(detail__contains=key).exists()


def test_nothing_is_sent_unless_the_box_is_ticked(client_as, sample_set):
    assert add(client_as).status_code == 201
    assert collect().status_code == 204
    listed = client_as("priya.nair").get("/api/release/consumers/").json()
    assert listed["handoff_available"] is True and listed["consumers"][0]["handoff"] is None


def test_the_pairing_secret_guards_the_key(client_as, sample_set, settings):
    add(client_as, send_to_efb=True)
    assert collect(secret="a-wrong-secret").status_code == 403
    assert collect(secret="").status_code == 403
    settings.EFB_HANDOFF_SECRET = ""  # not paired
    assert collect().status_code == 404
    refused = add(client_as, name="Ops tablet", send_to_efb=True)
    assert refused.status_code == 400 and "send_to_efb" in refused.json()
    assert not ApiToken.objects.filter(name="Ops tablet").exists()
    assert client_as("priya.nair").get("/api/release/consumers/").json()["handoff_available"] is False


def test_a_newer_key_replaces_a_waiting_one_and_deactivation_drops_it(client_as, sample_set):
    add(client_as, send_to_efb=True)
    second = add(client_as, name="Pilot EFB 2", send_to_efb=True).json()
    assert collect().json()["key"] == second["token"]
    assert client_as("priya.nair").post(f"/api/release/consumers/{second['id']}/deactivate/").status_code == 200
    assert collect().status_code == 204


def test_a_session_or_another_pilot_app_does_not_mark_the_key_collected(client_as, sample_set, efb):
    add(client_as, send_to_efb=True)
    efb.get("/api/public/packages/")  # another consumer's key
    assert collect().status_code == 200
