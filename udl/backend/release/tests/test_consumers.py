"""T3: EFB consumers, the packages released to them, acknowledgements, simulated pulls and the distribution matrix."""
from importlib import import_module

import pytest
from rest_framework.test import APIClient

from core.audit import Action
from core.models import ApiToken, AuditEvent, Document, Revision
from release.models import Allocation, Delivery

from . import bearer, release, rev

pytestmark = pytest.mark.django_db


def ack(client, revision):
    return client.post("/api/public/ack/", {"revision": revision.pk}, format="json")


def test_an_ack_records_one_delivery_and_names_the_consumer(efb):
    rev2 = rev("FM-S100", 2)
    release(efb.consumer, rev2)
    first = ack(efb, rev2)
    assert first.status_code == 201, first.json()
    assert first.json()["revision"] == rev2.pk and first.json()["deliveredAt"].endswith("Z")
    again = ack(efb, rev2)
    assert again.status_code == 200 and again.json() == first.json()
    assert Delivery.objects.filter(consumer=efb.consumer).count() == 1
    rows = AuditEvent.objects.filter(action=Action.DELIVERED, doc_id="FM-S100", revision_number=2)
    assert rows.count() == 1
    assert rows[0].actor is None  # a machine: record() names it in the detail
    assert rows[0].detail == "Delivered to Pilot EFB test (via Pilot EFB test, pilot app)"


def test_an_ack_of_a_scheduled_revision_says_it_arrived_early(efb):
    release(efb.consumer, rev("FM-S100", 3))
    ack(efb, rev("FM-S100", 3))
    detail = AuditEvent.objects.get(action=Action.DELIVERED, doc_id="FM-S100", revision_number=3).detail
    assert detail.startswith("Delivered to Pilot EFB test ahead of its effective date 2026-12-01")


def test_an_ack_takes_an_efb_token_and_nothing_else(sample_set, client_as):
    rev2 = rev("FM-S100", 2)
    _, oxygen = ApiToken.issue("Oxygen", ApiToken.Kind.OXYGEN)
    assert ack(bearer(oxygen), rev2).status_code == 403
    assert ack(bearer("not-a-token"), rev2).status_code == 401
    assert ack(APIClient(), rev2).status_code == 401
    person = ack(client_as("priya.nair"), rev2)  # a person is never a pilot app
    assert person.status_code == 403 and "efb" in person.json()["detail"]
    consumer, token = ApiToken.issue("Retired", ApiToken.Kind.EFB)
    consumer.is_active = False
    consumer.save(update_fields=["is_active"])
    gone = ack(bearer(token), rev2)
    assert gone.status_code == 401 and gone.json()["detail"] == "This token is not valid or has been deactivated."
    assert not Delivery.objects.exists()


def test_an_ack_needs_the_revision_released_to_the_consumer(efb):
    r = ack(efb, rev("FM-S100", 2))
    assert r.status_code == 404 and r.json()["detail"] == (
        "FM-S100 15 JUL 2026 has not been released to Pilot EFB test. "
        "An administrator releases packages to it on the Distribution page of United Document Library."
    )
    assert not Delivery.objects.exists()


def test_an_ack_needs_a_released_revision(efb):
    assert ack(efb, rev("FOM", 13)).status_code == 404  # in review: it does not exist for pilot apps
    for body in ({}, {"revision": "twelve"}, {"revision": 0}):
        r = efb.post("/api/public/ack/", body, format="json")
        assert r.status_code == 400 and "revision" in r.json()


def test_consumers_are_listed_for_approvers_and_administrators(client_as, efb):
    refused = client_as("alex.rivera").get("/api/release/consumers/")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only approvers and administrators can see EFB consumers and simulate a pull."
    body = client_as("sam.okafor").get("/api/release/consumers/").json()
    assert [c["name"] for c in body["consumers"]] == ["Pilot EFB test"]
    assert set(body["consumers"][0]) == {
        "id", "name", "is_active", "created_at", "created_by", "last_used_at", "fingerprint", "handoff", "deliveries", "packages",
    }
    assert body["manage"] == {"ok": False, "why": "Only administrators can add EFB consumers, release packages to them or deactivate them."}
    assert client_as("priya.nair").get("/api/release/consumers/").json()["manage"]["ok"] is True


def test_an_administrator_adds_a_consumer_and_sees_its_token_once(client_as, sample_set):
    priya = client_as("priya.nair")
    r = priya.post("/api/release/consumers/", {"name": "  Pilot EFB demo  "}, format="json")
    assert r.status_code == 201, r.json()
    created = r.json()
    assert created["name"] == "Pilot EFB demo" and created["is_active"] and created["token"]
    assert bearer(created["token"]).get("/api/public/documents/").status_code == 200
    listed = priya.get("/api/release/consumers/").json()["consumers"]
    assert all("token" not in c for c in listed)
    event = AuditEvent.objects.filter(action=Action.TOKEN_ISSUED).select_related("actor").first()
    assert (event.detail, event.actor.username) == ("EFB consumer Pilot EFB demo", "priya.nair")

    assert client_as("sam.okafor").post("/api/release/consumers/", {"name": "Other"}, format="json").status_code == 403
    same = priya.post("/api/release/consumers/", {"name": "pilot efb DEMO"}, format="json")
    assert same.status_code == 400 and "already called" in same.json()["name"][0]
    blank = priya.post("/api/release/consumers/", {"name": " "}, format="json")
    assert blank.status_code == 400 and "name" in blank.json()
    assert created["packages"] == [] and created["deliveries"] == 0  # nothing chosen: nothing released yet


def test_an_administrator_chooses_the_packages_when_adding_a_consumer(client_as, sample_set):
    wanted = [rev("FM-S100", 2), rev("BUL-26-01", 1)]
    r = client_as("priya.nair").post(
        "/api/release/consumers/", {"name": "Ops tablet", "revisions": [w.pk for w in wanted]}, format="json"
    )
    assert r.status_code == 201, r.json()
    packages = r.json()["packages"]
    assert [(p["doc_id"], p["label"], p["delivered_at"]) for p in packages] == [("BUL-26-01", "01 SEP 2026", None), ("FM-S100", "15 JUL 2026", None)]
    consumer = ApiToken.objects.get(name="Ops tablet")
    assert set(Allocation.objects.filter(consumer=consumer).values_list("revision_id", flat=True)) == {w.pk for w in wanted}
    released = AuditEvent.objects.filter(action=Action.RELEASED_TO_EFB).select_related("actor")
    assert {(e.doc_id, e.detail, e.actor.username) for e in released} == {
        ("FM-S100", "Released to Ops tablet", "priya.nair"),
        ("BUL-26-01", "Released to Ops tablet", "priya.nair"),
    }


def test_adding_a_consumer_refuses_what_is_not_a_package(client_as, fom13):
    priya = client_as("priya.nair")
    for chosen in ([fom13.pk], [999999]):  # FOM 15 NOV 2026 is in review: not a package
        r = priya.post("/api/release/consumers/", {"name": "Ops tablet", "revisions": chosen}, format="json")
        assert r.status_code == 400 and r.json()["revisions"][0].startswith("Revision "), chosen
    for chosen in ("12", [0], ["x"], [True], [1.5], None, [2**31]):  # one plain message, never one per item
        r = priya.post("/api/release/consumers/", {"name": "Ops tablet", "revisions": chosen}, format="json")
        assert r.status_code == 400 and r.json()["revisions"] == ["Choose the packages as a list of released revision ids, for example [12, 15]."], chosen
    in_review = priya.post("/api/release/consumers/", {"name": "Ops tablet", "revisions": [fom13.pk]}, format="json")
    assert in_review.json()["revisions"] == [
        f"Revision {fom13.pk} is not released, so it cannot be sent to a consumer. Choose a package from the list."
    ]
    assert not ApiToken.objects.filter(name="Ops tablet").exists()  # nothing half made


def test_an_administrator_releases_more_packages_later(client_as, efb):
    url = f"/api/release/consumers/{efb.consumer.pk}/release/"
    rev2, rev3 = rev("FM-S100", 2), rev("FM-S100", 3)
    assert client_as("sam.okafor").post(url, {"revisions": [rev2.pk]}, format="json").status_code == 403
    r = client_as("priya.nair").post(url, {"revisions": [rev2.pk]}, format="json")
    assert r.status_code == 200 and r.json()["released"] == 1
    again = client_as("priya.nair").post(url, {"revisions": [rev2.pk, rev3.pk]}, format="json")
    assert again.json()["released"] == 1  # Rev 2 it had already
    assert [p["label"] for p in again.json()["packages"]] == ["15 JUL 2026", "01 DEC 2026"]
    assert AuditEvent.objects.filter(action=Action.RELEASED_TO_EFB, detail="Released to Pilot EFB test").count() == 2
    for body in ({"revisions": []}, {}):
        empty = client_as("priya.nair").post(url, body, format="json")
        assert empty.status_code == 400 and empty.json()["revisions"] == ["Choose at least one package to release."]
    repeated = client_as("priya.nair").post(url, {"revisions": [rev2.pk, rev2.pk]}, format="json")
    assert repeated.json()["released"] == 0  # a repeat in one list is one package
    assert client_as("priya.nair").post("/api/release/consumers/999999/release/", {"revisions": [rev2.pk]}, format="json").status_code == 404


def test_nothing_more_is_released_to_a_deactivated_consumer(client_as, efb):
    efb.consumer.is_active = False
    efb.consumer.save(update_fields=["is_active"])
    r = client_as("priya.nair").post(f"/api/release/consumers/{efb.consumer.pk}/release/", {"revisions": [rev("FM-S100", 2).pk]}, format="json")
    assert r.status_code == 409 and r.json()["detail"] == (
        "Pilot EFB test is deactivated, so nothing more can be released to it. Add a new consumer instead."
    )
    assert not Allocation.objects.exists()


def test_deactivating_a_consumer_stops_its_token(client_as, efb):
    url = f"/api/release/consumers/{efb.consumer.pk}/deactivate/"
    assert client_as("sam.okafor").post(url).status_code == 403
    r = client_as("priya.nair").post(url)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert efb.get("/api/public/documents/").status_code == 401
    assert client_as("priya.nair").post(url).status_code == 200  # again: nothing more happens
    assert AuditEvent.objects.filter(action=Action.TOKEN_DEACTIVATED, detail="EFB consumer Pilot EFB test").count() == 1
    assert client_as("priya.nair").post("/api/release/consumers/999999/deactivate/").status_code == 404


def test_a_simulated_pull_delivers_every_package_released_to_the_consumer_once(client_as, efb):
    chosen = [rev("FM-S100", 2), rev("FM-S100", 3), rev("BUL-26-01", 1)]
    release(efb.consumer, *chosen)
    ack(efb, rev("FM-S100", 2))
    url = f"/api/release/consumers/{efb.consumer.pk}/simulate-pull/"
    r = client_as("sam.okafor").post(url)
    assert r.status_code == 200
    assert r.json() == {"consumer": "Pilot EFB test", "delivered": 2, "waiting": 0}
    assert set(Delivery.objects.filter(consumer=efb.consumer).values_list("revision_id", flat=True)) == {c.pk for c in chosen}
    assert Revision.objects.filter(status=Revision.Status.RELEASED).count() > 3  # the others were not released to it
    simulated = AuditEvent.objects.filter(action=Action.DELIVERED, detail__endswith="(simulated pull)").select_related("actor")
    assert simulated.count() == 2 and {e.actor.username for e in simulated} == {"sam.okafor"}
    assert client_as("sam.okafor").post(url).json()["delivered"] == 0
    assert client_as("alex.rivera").post(url).status_code == 403


def test_an_authoring_tool_token_is_not_a_consumer(client_as, sample_set):
    oxygen, _ = ApiToken.issue("Oxygen", ApiToken.Kind.OXYGEN)
    for action in ("deactivate", "simulate-pull"):
        assert client_as("priya.nair").post(f"/api/release/consumers/{oxygen.pk}/{action}/").status_code == 404
    oxygen.refresh_from_db()
    assert oxygen.is_active


def test_the_new_token_is_never_cached(client_as, sample_set):
    r = client_as("priya.nair").post("/api/release/consumers/", {"name": "Ops tablet"}, format="json")
    assert r.status_code == 201 and r["Cache-Control"] == "no-store"


def test_a_deactivated_consumer_cannot_pull(client_as, efb):
    efb.consumer.is_active = False
    efb.consumer.save(update_fields=["is_active"])
    r = client_as("sam.okafor").post(f"/api/release/consumers/{efb.consumer.pk}/simulate-pull/")
    assert r.status_code == 409 and r.json()["detail"] == "Pilot EFB test is deactivated, so it cannot pull."


def test_the_distribution_matrix_shows_delivered_pending_and_not_released(client_as, efb, clock):
    release(efb.consumer, rev("FM-S100", 2), rev("FM-S100", 3))
    ack(efb, rev("FM-S100", 3))
    body = client_as("alex.rivera").get("/api/release/distribution/").json()
    assert body["consumers"] == [{"id": efb.consumer.pk, "name": "Pilot EFB test", "is_active": True}]
    rows = {(r["doc_id"], r["number"]): r for r in body["releases"]}
    early = rows[("FM-S100", 3)]["deliveries"][0]
    assert early["consumer"] == efb.consumer.pk and early["released"] and early["delivered_at"] and early["ahead"] is True
    assert rows[("FM-S100", 2)]["deliveries"][0] == {"consumer": efb.consumer.pk, "released": True, "delivered_at": None, "ahead": False}
    assert rows[("FM-S100", 1)]["deliveries"][0] == {"consumer": efb.consumer.pk, "released": False, "delivered_at": None, "ahead": False}
    releases = {(r["doc_id"], r["number"]): r for r in client_as("alex.rivera").get("/api/release/releases/").json()}
    assert releases[("FM-S100", 3)]["delivery"] == {"delivered": 1, "consumers": 1}
    assert releases[("FM-S100", 2)]["delivery"] == {"delivered": 0, "consumers": 1}
    assert releases[("FM-S100", 1)]["delivery"] == {"delivered": 0, "consumers": 0}  # released to nobody


def test_the_migration_releases_what_was_delivered_before(efb):
    """Migration 0003, run as it runs on a database that has deliveries from before packages were
    released one by one: each becomes a release, audited once; nothing else is released."""
    from django.apps import apps

    backfill = import_module("release.migrations.0003_allocation_from_deliveries").release_what_was_delivered
    rev2 = rev("FM-S100", 2)
    Delivery.objects.create(revision=rev2, consumer=efb.consumer)
    backfill(apps, None)
    backfill(apps, None)  # again: nothing new
    assert list(Allocation.objects.values_list("revision_id", "consumer_id")) == [(rev2.pk, efb.consumer.pk)]
    rows = AuditEvent.objects.filter(action=Action.RELEASED_TO_EFB)
    assert [(e.doc_id, e.revision_number, e.detail) for e in rows] == [
        ("FM-S100", 2, "Released to Pilot EFB test: it had received this revision before packages were released one by one")
    ]


def test_a_simulated_pull_leaves_user_download_packages_for_the_pilot(client_as, efb):
    """The publish priority: a pilot app takes automatic packages by itself and waits for the pilot on the others."""
    Document.objects.filter(doc_id="BUL-26-01").update(pilot_download=Document.PilotDownload.USER)
    rev2, bulletin = rev("FM-S100", 2), rev("BUL-26-01", 1)
    release(efb.consumer, rev2, bulletin)
    url = f"/api/release/consumers/{efb.consumer.pk}/simulate-pull/"
    assert client_as("priya.nair").post(url).json() == {"consumer": "Pilot EFB test", "delivered": 1, "waiting": 1}
    assert set(Delivery.objects.filter(consumer=efb.consumer).values_list("revision_id", flat=True)) == {rev2.pk}
    listed = {p["doc_id"]: p for p in next(c for c in client_as("priya.nair").get("/api/release/consumers/").json()["consumers"] if c["id"] == efb.consumer.pk)["packages"]}
    assert (listed["BUL-26-01"]["download"], listed["BUL-26-01"]["delivered_at"]) == ("user", None)
    rows = {r["doc_id"]: r for r in client_as("alex.rivera").get("/api/release/distribution/").json()["releases"]}
    assert rows["BUL-26-01"]["download"] == "user" and rows["FM-S100"]["download"] == "automatic"
