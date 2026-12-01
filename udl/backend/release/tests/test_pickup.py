"""The EFB pickup: an administrator collects, with a consumer's key, the packages released to it into
its outbox folder; and the list a pilot app reads of the packages released to it."""
import io
import zipfile
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from core.audit import Action
from core.models import ApiToken, AuditEvent, Document, Revision
from release.models import Delivery
from release.package import outbox_folder

from . import bearer, release, rev

pytestmark = pytest.mark.django_db


@pytest.fixture
def outbox_root(settings, tmp_path):
    """Every outbox in a temporary folder, never the real media folder."""
    settings.OUTBOX_ROOT = tmp_path / "outbox"
    return settings.OUTBOX_ROOT


@pytest.fixture
def consumer(sample_set, db):
    """An EFB consumer and its key."""
    record, key = ApiToken.issue("Team 2", ApiToken.Kind.EFB)
    record.key = key
    return record


def pickup(client, key: str, pick_up: bool):
    return client.post("/api/release/pickup/", {"key": key, "pick_up": pick_up}, format="json")


def test_showing_the_packages_lists_what_is_released_and_writes_nothing(client_as, consumer, outbox_root):
    release(consumer, rev("FM-S100", 2), rev("BUL-26-01", 1))
    r = pickup(client_as("priya.nair"), f"  {consumer.key}  ", pick_up=False)  # spaces around a pasted key are trimmed
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["consumer"] == {"id": consumer.pk, "name": "Team 2"}
    assert body["folder"] == str(outbox_root / f"team-2-{consumer.pk}")
    assert [(p["doc_id"], p["label"], p["delivered_at"], p["file"], p["problem"]) for p in body["packages"]] == [
        ("BUL-26-01", "01 SEP 2026", None, None, ""),
        ("FM-S100", "15 JUL 2026", None, None, ""),
    ]
    assert "delivered" not in body
    assert not outbox_root.exists() and not Delivery.objects.exists()
    consumer.refresh_from_db()
    assert consumer.last_used_at is not None  # the key was used


def test_a_pickup_writes_each_package_to_the_outbox_and_records_the_delivery_in_the_persons_name(client_as, consumer, outbox_root):
    bulletin, rev2 = rev("BUL-26-01", 1), rev("FM-S100", 2)
    release(consumer, bulletin, rev2)
    r = pickup(client_as("priya.nair"), consumer.key, pick_up=True)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["delivered"] == 2
    folder = outbox_root / f"team-2-{consumer.pk}"
    files = {p["doc_id"]: p for p in body["packages"]}
    assert files["FM-S100"]["file"] == str(folder / "FM-S100_2026-07-15.package.zip")
    assert files["BUL-26-01"]["file"] == str(folder / "BUL-26-01_2026-09-01.package.zip")
    for package in body["packages"]:
        saved = Path(package["file"])
        assert saved.stat().st_size == package["size"] and package["delivered_at"]
        assert "manifest.json" in zipfile.ZipFile(io.BytesIO(saved.read_bytes())).namelist()
    assert sorted(p.name for p in folder.iterdir()) == ["BUL-26-01_2026-09-01.package.zip", "FM-S100_2026-07-15.package.zip"]  # no part files left
    assert set(Delivery.objects.filter(consumer=consumer).values_list("revision_id", flat=True)) == {bulletin.pk, rev2.pk}
    delivered = AuditEvent.objects.filter(action=Action.DELIVERED).select_related("actor")
    assert {(e.doc_id, e.actor.username, e.detail) for e in delivered} == {
        ("FM-S100", "priya.nair", "Delivered to Team 2 (picked up on the EFB pickup page)"),
        ("BUL-26-01", "priya.nair", "Delivered to Team 2 (picked up on the EFB pickup page)"),
    }
    written = AuditEvent.objects.filter(action=Action.EXPORTED).select_related("actor")
    assert {(e.detail, e.actor.username) for e in written} == {
        ("FM-S100_2026-07-15.package.zip written to the outbox of Team 2", "priya.nair"),
        ("BUL-26-01_2026-09-01.package.zip written to the outbox of Team 2", "priya.nair"),
    }

    again = pickup(client_as("priya.nair"), consumer.key, pick_up=True).json()
    same = lambda packages: [(p["file"], p["delivered_at"]) for p in packages]  # noqa: E731
    assert again["delivered"] == 0 and same(again["packages"]) == same(body["packages"])  # the same deliveries; the files written again
    assert AuditEvent.objects.filter(action=Action.DELIVERED).count() == 2
    assert AuditEvent.objects.filter(action=Action.EXPORTED).count() == 4  # every file written is on record


def test_a_package_that_cannot_be_built_says_why_and_the_others_are_still_picked_up(client_as, consumer, outbox_root):
    rev0, rev2 = rev("FM-S100", 0), rev("FM-S100", 2)
    release(consumer, rev0, rev2)
    Revision.objects.filter(pk=rev0.pk).update(xml_file="xml/not-there.xml")
    body = pickup(client_as("priya.nair"), consumer.key, pick_up=True).json()
    assert body["delivered"] == 1
    by_label = {p["label"]: p for p in body["packages"]}
    assert by_label["15 JAN 2026"]["problem"] == (
        "A stored file of FM-S100 15 JAN 2026 is missing on the server. It was not picked up. "
        "Restore the file on the server, then pick up again."
    )
    assert by_label["15 JAN 2026"]["file"] is None and by_label["15 JAN 2026"]["delivered_at"] is None
    assert by_label["15 JUL 2026"]["problem"] == "" and by_label["15 JUL 2026"]["file"]
    assert list(Delivery.objects.filter(consumer=consumer).values_list("revision_id", flat=True)) == [rev2.pk]


def test_a_second_pickup_for_the_same_consumer_waits_its_turn(client_as, consumer, outbox_root, monkeypatch):
    release(consumer, rev("BUL-26-01", 1))
    monkeypatch.setattr("release.views._pickup_lock", lambda consumer: False)  # another pickup holds it
    r = pickup(client_as("priya.nair"), consumer.key, pick_up=True)
    assert r.status_code == 409 and r.json()["detail"] == "A pickup for Team 2 is already running. Wait a moment, then pick up again."
    assert not Delivery.objects.exists() and not outbox_root.exists()


def test_the_pickup_lock_is_taken_once_per_consumer(consumer):
    from release.views import _pickup_lock

    assert _pickup_lock(consumer) is True
    assert _pickup_lock(consumer) is True  # the same transaction holds it already; another would get False


def test_nothing_released_is_nothing_to_pick_up(client_as, consumer, outbox_root):
    body = pickup(client_as("priya.nair"), consumer.key, pick_up=True).json()
    assert body["delivered"] == 0 and body["packages"] == []
    assert not outbox_root.exists()


def test_a_key_the_library_does_not_accept_names_the_field(client_as, consumer, outbox_root):
    priya = client_as("priya.nair")
    _, oxygen = ApiToken.issue("Oxygen", ApiToken.Kind.OXYGEN)
    consumer.is_active = False
    consumer.save(update_fields=["is_active"])
    for key in ("not-a-key", oxygen, consumer.key):  # unknown, an authoring tool's, a deactivated consumer's
        r = pickup(priya, key, pick_up=True)
        assert r.status_code == 400 and r.json()["key"][0].startswith("United Document Library does not know this key"), key
    for body in ({}, {"key": "  "}, {"key": "x" * 201}):
        r = priya.post("/api/release/pickup/", body, format="json")
        assert r.status_code == 400 and r.json()["key"][0].endswith("(Copy token)."), body
    assert not Delivery.objects.exists()


def test_only_administrators_pick_up_or_even_look(client_as, consumer, outbox_root):
    release(consumer, rev("BUL-26-01", 1))
    for username in ("alex.rivera", "jordan.chen", "sam.okafor"):  # an owner, a reviewer, an approver
        for pick_up in (False, True):
            r = pickup(client_as(username), consumer.key, pick_up=pick_up)
            assert r.status_code == 403 and r.json()["detail"] == "Only administrators can pick up packages for a pilot app."
    assert APIClient().post("/api/release/pickup/", {"key": consumer.key}, format="json").status_code == 403  # signed out
    assert bearer(consumer.key).post("/api/release/pickup/", {"key": consumer.key}, format="json").status_code == 403  # a machine
    assert not Delivery.objects.exists()


def test_two_consumers_never_share_an_outbox(consumer, outbox_root):
    other, _ = ApiToken.issue("Team 2", ApiToken.Kind.EFB)
    assert outbox_folder(other) != outbox_folder(consumer)
    odd, _ = ApiToken.issue("../../etc", ApiToken.Kind.EFB)
    assert outbox_folder(odd).parent == outbox_root  # a name never leads out of the outbox root


def test_a_pilot_app_lists_the_packages_released_to_it(consumer, sample_set):
    app = bearer(consumer.key)
    assert app.get("/api/public/packages/").json() == {"consumer": "Team 2", "packages": []}
    rev2 = rev("FM-S100", 2)
    release(consumer, rev2)
    assert app.post("/api/public/ack/", {"revision": rev2.pk}, format="json").status_code == 201
    [package] = app.get("/api/public/packages/").json()["packages"]
    assert package["revisionId"] == rev2.pk and package["docId"] == "FM-S100" and package["label"] == "15 JUL 2026"
    assert package["effectiveDate"] == rev2.effective_date.isoformat() and package["deliveredAt"].endswith("Z")
    assert package["package"] == f"/api/public/revisions/{rev2.pk}/package.zip"
    assert "file" not in package  # never a path on the server


def test_only_a_pilot_app_lists_its_packages(client_as, sample_set):
    _, oxygen = ApiToken.issue("Oxygen", ApiToken.Kind.OXYGEN)
    assert bearer(oxygen).get("/api/public/packages/").status_code == 403
    assert client_as("priya.nair").get("/api/public/packages/").status_code == 403  # a person is never a pilot app
    assert APIClient().get("/api/public/packages/").status_code == 401


# The publish priority: documents set to user download wait for the pilot to choose them


def user_download(doc_id: str) -> None:
    Document.objects.filter(doc_id=doc_id).update(pilot_download=Document.PilotDownload.USER)


def choose(client, key: str, revisions: list):
    return client.post("/api/release/pickup/", {"key": key, "pick_up": True, "revisions": revisions}, format="json")


def test_a_pickup_takes_the_automatic_packages_and_the_pilot_chooses_the_others(client_as, consumer, outbox_root):
    bulletin, rev2 = rev("BUL-26-01", 1), rev("FM-S100", 2)
    user_download("BUL-26-01")
    release(consumer, bulletin, rev2)
    admin = client_as("priya.nair")
    listed = pickup(admin, consumer.key, pick_up=False).json()
    assert [(p["doc_id"], p["download"]) for p in listed["packages"]] == [("BUL-26-01", "user"), ("FM-S100", "automatic")]
    assert listed["waiting"] == 1

    body = pickup(admin, consumer.key, pick_up=True).json()  # what the app takes by itself
    assert (body["delivered"], body["waiting"]) == (1, 1)
    packages = {p["doc_id"]: p for p in body["packages"]}
    assert packages["FM-S100"]["file"] and packages["FM-S100"]["delivered_at"]
    assert packages["BUL-26-01"]["file"] is None and packages["BUL-26-01"]["delivered_at"] is None
    assert set(Delivery.objects.filter(consumer=consumer).values_list("revision_id", flat=True)) == {rev2.pk}

    chosen = choose(admin, consumer.key, [bulletin.pk]).json()  # the pilot chooses the bulletin
    assert (chosen["delivered"], chosen["waiting"]) == (1, 0)
    assert {p["doc_id"]: bool(p["file"]) for p in chosen["packages"]} == {"BUL-26-01": True, "FM-S100": True}
    assert AuditEvent.objects.filter(action=Action.DELIVERED, detail__endswith="(chosen on the EFB pickup page)").count() == 1
    assert choose(admin, consumer.key, [bulletin.pk]).json()["delivered"] == 0  # already delivered: nothing new


def test_a_chosen_package_must_be_released_to_the_pilot_app(client_as, consumer, outbox_root):
    release(consumer, rev("FM-S100", 2))
    other = rev("FM-S100", 3)  # released, but not to this consumer
    admin = client_as("priya.nair")
    r = choose(admin, consumer.key, [other.pk])
    assert r.status_code == 400
    assert r.json() == {"revisions": [f"Package {other.pk} is not released to Team 2. Choose from the packages listed for it."]}
    assert not Delivery.objects.exists() and not outbox_root.exists()
    empty = choose(admin, consumer.key, [])
    assert empty.status_code == 400 and list(empty.json()) == ["revisions"]


def test_a_pilot_app_reads_how_each_document_downloads(consumer, sample_set):
    user_download("BUL-26-01")
    rev2, bulletin = rev("FM-S100", 2), rev("BUL-26-01", 1)
    release(consumer, rev2, bulletin)
    app = bearer(consumer.key)
    assert {p["docId"]: p["download"] for p in app.get("/api/public/packages/").json()["packages"]} == {
        "FM-S100": "automatic", "BUL-26-01": "user",
    }
    documents = {d["docId"]: d["download"] for d in app.get("/api/public/documents/").json()}
    assert (documents["FM-S100"], documents["BUL-26-01"]) == ("automatic", "user")
    assert app.get(f"/api/public/revisions/{bulletin.pk}/").json()["document"]["download"] == "user"
    assert app.get("/api/public/documents/BUL-26-01/manifest/").json()["document"]["download"] == "user"
