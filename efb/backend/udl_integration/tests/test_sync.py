import os
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APITestCase

from documents.models import DocumentVersion
from documents.test_support import make_user
from udl_integration import sync
from udl_integration.client import UdlAuthError, UdlNetworkError, UdlNotFound
from udl_integration.models import PublishEvent, ReleasedPackage, SyncCursor
from udl_integration.tests.factory import DOC, TempStoreMixin, build_zip, xml_files, xml_package


def event(revision_id, kind, at="2026-11-24T20:14:03.270835Z", number=1, download="automatic"):
    return {"id": f"{revision_id}:{kind}", "at": at, "type": kind, "docId": DOC, "revision": number,
            "revisionId": revision_id, "label": "15 JUL 2026", "effectiveDate": "2026-07-15",
            "manifest": f"/api/public/documents/{DOC}/manifest/", "package": f"/api/public/revisions/{revision_id}/package.zip",
            "download": download}


def listing(revision_id, number, download="automatic", delivered=None, effective="2026-07-15"):
    return {"revisionId": revision_id, "docId": DOC, "title": "Synthetic Test Manual", "revision": number,
            "label": "15 JUL 2026", "effectiveDate": effective, "releasedAt": "2026-11-24T20:15:10.512331Z",
            "deliveredAt": delivered, "package": f"/api/public/revisions/{revision_id}/package.zip", "download": download}


class FakePortal:
    """Stands in for UdlClient; behaves like the portal in spec section 7."""

    def __init__(self):
        self.event_pages = []  # list of (events, next) or exceptions
        self.package_list = []
        self.document_list = []
        self.zips = {}
        self.delivered = {}
        self.calls = []
        self.ack_failures = []
        self.download_failures = []

    def events(self, since=None):
        self.calls.append(("events", since))
        page = self.event_pages.pop(0) if self.event_pages else ([], since or "2026-11-24T00:00:00Z")
        if isinstance(page, Exception):
            raise page
        return page

    def documents(self):
        return self.document_list

    def packages(self):
        self.calls.append(("packages",))
        for item in self.package_list:
            item["deliveredAt"] = self.delivered.get(item["revisionId"], item.get("deliveredAt"))
        return {"consumer": "Pilot app (test)", "packages": self.package_list}

    def download_package(self, route):
        self.calls.append(("download", route))
        if self.download_failures:
            raise self.download_failures.pop(0)
        return self.zips[route]

    def acknowledge(self, revision_id):
        self.calls.append(("ack", revision_id))
        if self.ack_failures:
            raise self.ack_failures.pop(0)
        if revision_id not in {p["revisionId"] for p in self.package_list}:
            raise UdlNotFound("not released to Pilot app (test)")
        first = revision_id not in self.delivered
        self.delivered.setdefault(revision_id, "2026-11-24T20:16:02.004118Z")
        return {"status": 201 if first else 200, "revision": revision_id, "deliveredAt": self.delivered[revision_id]}

    def offer(self, revision_id, number, data, **kwargs):
        self.package_list.append(listing(revision_id, number, **kwargs))
        self.zips[f"/api/public/revisions/{revision_id}/package.zip"] = data

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)


class EventPollingTests(TempStoreMixin, TestCase):
    def test_cursor_is_stored_and_sent_back_unchanged(self):
        portal = FakePortal()
        portal.event_pages = [([event(15, "scheduled")], "2026-11-24T20:14:03.270835Z"), ([], "2026-11-24T20:20:00.000001Z")]
        sync.poll_events(portal)
        self.assertEqual(SyncCursor.objects.get(name=sync.EVENTS_CURSOR).value, "2026-11-24T20:14:03.270835Z")
        sync.poll_events(portal)
        self.assertEqual(portal.calls, [("events", None), ("events", "2026-11-24T20:14:03.270835Z")])
        self.assertEqual(sync.get_cursor(), "2026-11-24T20:20:00.000001Z")

    def test_duplicate_events_are_stored_once(self):
        portal = FakePortal()
        portal.event_pages = [([event(15, "scheduled"), event(15, "scheduled")], "a"), ([event(15, "scheduled"), event(15, "in_force")], "b")]
        first = sync.poll_events(portal)
        second = sync.poll_events(portal)
        self.assertEqual(first.new_events, ["15:scheduled"])
        self.assertEqual(second.new_events, ["15:in_force"])
        self.assertEqual(PublishEvent.objects.count(), 2)

    def test_all_three_event_types_are_kept(self):
        portal = FakePortal()
        portal.event_pages = [([event(1, "published"), event(2, "scheduled"), event(2, "in_force")], "n")]
        sync.poll_events(portal)
        self.assertEqual(sorted(PublishEvent.objects.values_list("type", flat=True)), ["in_force", "published", "scheduled"])

    def test_interrupted_poll_keeps_the_old_cursor(self):
        portal = FakePortal()
        portal.event_pages = [([event(15, "scheduled")], "first")]
        sync.poll_events(portal)
        portal.event_pages = [([event(16, "published")], "second")]
        with patch.object(PublishEvent.objects, "get_or_create", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                sync.poll_events(portal)
        self.assertEqual(sync.get_cursor(), "first")
        self.assertEqual(PublishEvent.objects.count(), 1)

    def test_malformed_event_is_skipped(self):
        portal = FakePortal()
        portal.event_pages = [([{"id": "x", "type": "published"}, event(15, "published")], "n")]
        report = sync.poll_events(portal)
        self.assertEqual(report.new_events, ["15:published"])
        self.assertTrue(report.errors)


class DeliveryTests(TempStoreMixin, TestCase):
    def test_automatic_package_is_installed_then_acknowledged(self):
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.acknowledged, report.errors), ([11], [11], []))
        record = ReleasedPackage.objects.get(revision_id=11)
        self.assertEqual(record.status, "installed")
        self.assertIsNotNone(record.acknowledged_at)
        self.assertLess(portal.calls.index(("download", "/api/public/revisions/11/package.zip")), portal.calls.index(("ack", 11)))
        # Next cycle: nothing downloaded or acknowledged again.
        sync.run_cycle(portal)
        self.assertEqual((portal.count("download"), portal.count("ack")), (1, 1))

    def test_user_package_waits_for_the_pilot(self):
        portal = FakePortal()
        portal.offer(12, 1, xml_package(1, "2026-07-15", download="user"), download="user")
        report = sync.run_cycle(portal)
        self.assertEqual(report.waiting_for_pilot, [12])
        self.assertEqual((portal.count("download"), portal.count("ack")), (0, 0))
        self.assertFalse(DocumentVersion.objects.exists())
        record, report = sync.request_download(12, portal)
        self.assertEqual((record.status, report.acknowledged), ("installed", [12]))
        self.assertIsNotNone(record.user_requested_at)

    def test_policy_can_change_between_revisions(self):
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"), download="automatic")
        portal.offer(12, 2, xml_package(2, "2026-08-01", previous=1, download="user"), download="user", effective="2026-08-01")
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.waiting_for_pilot), ([11], [12]))

    def test_failed_installation_is_not_acknowledged(self):
        portal = FakePortal()
        manifest, files = xml_files(1, "2026-07-15")
        good = build_zip(manifest, files)
        files["content.xml"] = files["content.xml"].replace(b"Original", b"Tampered")
        sums = __import__("hashlib").sha256
        bad = build_zip(manifest, files, checksums={n: sums(d).hexdigest() for n, d in xml_files(1, "2026-07-15")[1].items()})
        portal.offer(11, 1, bad)
        report = sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 0)
        record = ReleasedPackage.objects.get(revision_id=11)
        self.assertEqual((record.status, record.install_attempts), ("failed", 1))
        self.assertIn("does not match its checksum", record.last_error)
        self.assertTrue(report.errors)
        # A corrected download on the next cycle installs and acknowledges.
        portal.zips["/api/public/revisions/11/package.zip"] = good
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.acknowledged), ([11], [11]))

    def test_install_attempts_are_capped(self):
        portal = FakePortal()
        portal.offer(11, 1, b"garbage")
        with self.settings(UDL_MAX_INSTALL_ATTEMPTS=2):
            for _ in range(4):
                sync.run_cycle(portal)
        self.assertEqual(portal.count("download"), 2)

    def test_failed_acknowledgment_is_retried_without_reinstalling(self):
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        portal.ack_failures = [UdlNetworkError("connection reset")]
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.acknowledged), ([11], []))
        record = ReleasedPackage.objects.get(revision_id=11)
        self.assertEqual((record.status, record.acknowledged_at, record.ack_attempts), ("installed", None, 1))
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.acknowledged), ([], [11]))
        self.assertEqual(portal.count("download"), 1)
        self.assertEqual(DocumentVersion.objects.count(), 1)

    def test_network_interruption_during_download_then_recovery(self):
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        portal.download_failures = [UdlNetworkError("timed out")]
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, portal.count("ack")), ([], 0))
        report = sync.run_cycle(portal)
        self.assertEqual(report.acknowledged, [11])

    def test_events_outage_does_not_stop_package_delivery(self):
        portal = FakePortal()
        portal.event_pages = [UdlNetworkError("down")]
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        report = sync.run_cycle(portal)
        self.assertEqual(report.acknowledged, [11])
        self.assertIsNone(sync.get_cursor())

    def test_invalid_token_is_reported(self):
        class Denied(FakePortal):
            def events(self, since=None):
                raise UdlAuthError("GET /api/public/events/ returned 401: This token is not valid or has been deactivated.", status=401)

            def packages(self):
                raise UdlAuthError("GET /api/public/packages/ returned 401", status=401)

        report = sync.run_cycle(Denied())
        self.assertEqual(len(report.errors), 2)
        self.assertIn("401", report.errors[0])

    def test_package_identity_must_match_listing(self):
        portal = FakePortal()
        portal.offer(11, 2, xml_package(1, "2026-07-15"))
        report = sync.run_cycle(portal)
        self.assertIn("portal listed revision 2", report.errors[0])
        self.assertEqual(portal.count("ack"), 0)

    def test_file_import_is_acknowledged_once_the_portal_is_reachable(self):
        data = xml_package(1, "2026-07-15")
        outbox = self.store / "outbox"
        outbox.mkdir()
        (outbox / "FM-T1_2026-07-15.package.zip").write_bytes(data)
        call_command("udl_import", str(outbox), stdout=open(os.devnull, "w"))
        portal = FakePortal()
        portal.offer(11, 1, data)
        report = sync.run_cycle(portal)
        self.assertEqual((report.installed, report.already_installed, report.acknowledged), ([], [], [11]))
        self.assertEqual(portal.count("download"), 0)
        self.assertEqual(ReleasedPackage.objects.get().revision_id, 11)

    def test_portal_delivered_flag_is_respected(self):
        portal = FakePortal()
        data = xml_package(1, "2026-07-15")
        portal.offer(11, 1, data, delivered="2026-11-24T20:16:02Z")
        call_command("udl_import", "--revision-id", "11", self._write(data), stdout=open(os.devnull, "w"))
        sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 0)  # pickup already recorded the delivery
        self.assertIsNotNone(ReleasedPackage.objects.get().acknowledged_at)

    def _write(self, data):
        path = self.store / "one.package.zip"
        path.write_bytes(data)
        return str(path)


def manager(username):
    """An all-fleet account: these tests are about delivery, not fleets (see FleetVisibilityTests)."""
    from django.contrib.auth.models import Group

    user = make_user(username)
    user.groups.add(Group.objects.get_or_create(name="management")[0])
    return user


def fleet_pilot(username, fleet):
    from django.contrib.auth.models import Group

    user = make_user(username)
    user.groups.add(Group.objects.get_or_create(name=fleet)[0])
    return user


class FleetVisibilityTests(TempStoreMixin, APITestCase):
    """The fixture manual is SAMPLE-100: fleet 1 sees its packages, fleet 2 does not."""

    def setUp(self):
        super().setUp()
        self.portal = FakePortal()
        self.portal.offer(21, 1, xml_package(1, "2026-07-15"))
        self.portal.offer(22, 2, xml_package(2, "2026-12-15"), download="user")
        self.portal.event_pages = [([event(21, "published")], "n")]
        with patch("udl_integration.sync.UdlClient", return_value=self.portal):
            sync.run_cycle(self.portal)
        sync.poll_events(self.portal)

    def listed(self, user):
        self.client.force_authenticate(user)
        packages = self.client.get("/api/integration/packages/").json()["packages"]
        events = self.client.get("/api/integration/events/").json()["events"]
        return [p["revisionId"] for p in packages], [e["revisionId"] for e in events]

    def test_a_pilot_sees_packages_and_events_only_for_the_own_fleet(self):
        self.assertEqual(self.listed(fleet_pilot("one", "fleet_1")), ([21, 22], [21]))
        self.assertEqual(self.listed(fleet_pilot("two", "fleet_2")), ([], []))
        self.assertEqual(self.listed(manager("boss")), ([21, 22], [21]))

    def test_an_uninstalled_manual_uses_the_portals_applicability(self):
        portal = FakePortal()
        portal.document_list = [{"docId": DOC, "applicability": "SAMPLE-200"}]
        ReleasedPackage.objects.all().delete()
        DocumentVersion.objects.all().delete()
        portal.offer(31, 1, xml_package(1, "2026-07-15"), download="user")
        sync.run_cycle(portal)
        self.assertEqual(ReleasedPackage.objects.get().applicability, "SAMPLE-200")
        self.assertEqual(self.listed(fleet_pilot("two", "fleet_2"))[0], [31])
        self.assertEqual(self.listed(fleet_pilot("one", "fleet_1"))[0], [])

    def test_without_the_documents_list_an_uninstalled_manual_stays_hidden(self):
        ReleasedPackage.objects.all().delete()
        DocumentVersion.objects.all().delete()
        portal = FakePortal()
        portal.offer(32, 1, xml_package(1, "2026-07-15"), download="user")
        sync.run_cycle(portal)
        self.assertEqual(self.listed(fleet_pilot("one", "fleet_1"))[0], [])

    def test_a_pilot_cannot_request_another_fleets_package(self):
        self.client.force_authenticate(fleet_pilot("two", "fleet_2"))
        self.assertEqual(self.client.post("/api/integration/packages/22/download/").status_code, 404)


class EndpointTests(TempStoreMixin, APITestCase):
    def test_sign_in_required_and_token_never_returned(self):
        self.assertEqual(self.client.get("/api/integration/packages/").status_code, 401)
        self.client.force_authenticate(manager("pilot1"))
        with self.settings(UDL_EFB_TOKEN="secret-token-xyz", UDL_BASE_URL="http://portal:8000"):
            body = self.client.get("/api/integration/status/").content.decode()
        self.assertNotIn("secret-token-xyz", body)
        self.assertNotIn("portal:8000", body)

    def test_disabled_integration(self):
        self.client.force_authenticate(manager("pilot1"))
        with self.settings(UDL_INTEGRATION_ENABLED=False):
            self.assertEqual(self.client.get("/api/integration/packages/").status_code, 403)

    def test_pilot_requests_a_user_package(self):
        portal = FakePortal()
        portal.offer(12, 1, xml_package(1, "2026-07-15", download="user"), download="user")
        sync.run_cycle(portal)
        self.client.force_authenticate(manager("pilot1"))
        listed = self.client.get("/api/integration/packages/").json()["packages"]
        self.assertEqual((listed[0]["status"], listed[0]["download"]), ("offered", "user"))
        with patch("udl_integration.sync.UdlClient", return_value=portal):
            response = self.client.post("/api/integration/packages/12/download/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["package"]["status"], "installed")
        self.assertTrue(response.json()["package"]["acknowledged"])
        self.assertEqual(self.client.post("/api/integration/packages/999/download/").status_code, 404)

    def test_events_feed_for_alerts(self):
        portal = FakePortal()
        portal.event_pages = [([event(15, "scheduled"), event(15, "in_force", at="2026-12-01T06:00:00Z")], "n")]
        sync.poll_events(portal)
        self.client.force_authenticate(manager("pilot1"))
        events = self.client.get("/api/integration/events/").json()["events"]
        self.assertEqual([e["type"] for e in events], ["in_force", "scheduled"])
        after = self.client.get(f"/api/integration/events/?after={events[1]['localId']}").json()["events"]
        self.assertEqual([e["type"] for e in after], ["in_force"])


class AcknowledgmentNotReleasedTests(TempStoreMixin, TestCase):
    def test_a_revision_not_released_to_this_app_is_not_retried_every_cycle(self):
        data = xml_package(1, "2026-07-15")
        path = self.store / "wrong-id.package.zip"
        path.write_bytes(data)
        call_command("udl_import", "--revision-id", "77", str(path), stdout=open(os.devnull, "w"))
        portal = FakePortal()  # 77 is not in its packages list
        sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 1)
        self.assertTrue(ReleasedPackage.objects.get().last_ack_error.startswith(sync.NOT_RELEASED))
        sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 1)
        # Once the portal lists it, delivery acknowledges it.
        portal.package_list.append(listing(77, 1))
        sync.run_cycle(portal)
        self.assertIsNotNone(ReleasedPackage.objects.get().acknowledged_at)


class PackageVisibilityMatrixTests(TempStoreMixin, APITestCase):
    """Uninstalled packages: who sees them, by the portal's applicability."""

    ACCOUNTS = {
        "P-100": {"id": "P-100", "role": "pilot", "fleet": "fleet_1"},
        "P-200": {"id": "P-200", "role": "pilot", "fleet": "fleet_2"},
        "M-001": {"id": "M-001", "role": "management", "fleet": None},
        "A-001": {"id": "A-001", "role": "admin", "fleet": None},
    }

    def offer(self, applicability):
        portal = FakePortal()
        if applicability is not None:
            portal.document_list = [{"docId": DOC, "applicability": applicability}]
        portal.offer(41, 1, xml_package(1, "2026-07-15"), download="user")
        portal.event_pages = [([event(41, "published")], "n")]
        sync.run_cycle(portal)
        self.assertEqual(DocumentVersion.objects.count(), 0)  # a user package waits

    def seen(self, user):
        from documents.auth_tokens import create_token

        with patch("documents.auth_tokens.get_account", self.ACCOUNTS.get):
            headers = {"HTTP_AUTHORIZATION": f"Token {create_token(self.ACCOUNTS[user])}"}
            packages = self.client.get("/api/integration/packages/", **headers).json()["packages"]
            events = self.client.get("/api/integration/events/", **headers).json()["events"]
        return bool(packages), bool(events)

    def test_fleet_applicability(self):
        self.offer("SAMPLE-100")
        self.assertEqual(self.seen("P-100"), (True, True))
        self.assertEqual(self.seen("P-200"), (False, False))
        self.assertEqual(self.seen("M-001"), (True, True))
        self.assertEqual(self.seen("A-001"), (True, True))

    def test_all_fleets(self):
        self.offer("ALL")
        for user in self.ACCOUNTS:
            with self.subTest(user=user):
                self.assertEqual(self.seen(user), (True, True))

    def test_missing_or_unknown_applicability_hides_it_from_pilots_only(self):
        for applicability in (None, "SAMPLE-999"):
            with self.subTest(applicability=applicability):
                ReleasedPackage.objects.all().delete()
                PublishEvent.objects.all().delete()
                self.offer(applicability)
                self.assertEqual(self.seen("P-100"), (False, False))
                self.assertEqual(self.seen("P-200"), (False, False))
                self.assertEqual(self.seen("A-001"), (True, True))

    def test_an_eligible_pilot_can_still_request_the_user_package(self):
        self.offer("SAMPLE-100")
        from documents.auth_tokens import create_token

        portal = FakePortal()
        portal.document_list = [{"docId": DOC, "applicability": "SAMPLE-100"}]
        portal.offer(41, 1, xml_package(1, "2026-07-15"), download="user")
        with patch("documents.auth_tokens.get_account", self.ACCOUNTS.get), patch(
            "udl_integration.sync.UdlClient", return_value=portal
        ):
            denied = self.client.post(
                "/api/integration/packages/41/download/",
                HTTP_AUTHORIZATION=f"Token {create_token(self.ACCOUNTS['P-200'])}",
            )
            allowed = self.client.post(
                "/api/integration/packages/41/download/",
                HTTP_AUTHORIZATION=f"Token {create_token(self.ACCOUNTS['P-100'])}",
            )
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(allowed.status_code, 200, allowed.content)
        self.assertEqual(allowed.json()["package"]["status"], "installed")


class SsiMarkerTests(TempStoreMixin, APITestCase):
    def test_topics_marked_ssi_in_the_portal_are_flagged_in_topic_and_navigation(self):
        from udl_integration.installer import Expected, install_bytes

        version = install_bytes(xml_package(1, "2026-07-15"), expected=Expected(DOC, 1, 11)).version
        base = f"/api/documents/{DOC}/revisions/{version.revision}"
        marked = self.client.get(f"{base}/topics/fmt1-t0001/").json()["topic"]
        plain = self.client.get(f"{base}/topics/fmt1-t0002/").json()["topic"]
        self.assertIs(marked.get("ssi"), True)
        self.assertNotIn("ssi", plain)
        topics = self.client.get(f"{base}/navigation/").json()["chapters"][0]["sections"][0]["topics"]
        self.assertEqual([t.get("ssi", False) for t in topics], [True, False])
