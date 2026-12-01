"""Collecting the consumer key the admin portal sends live (udl_integration/handoff.py)."""

from io import StringIO
from unittest.mock import patch
from urllib import error as urlerror

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from udl_integration import handoff, sync
from udl_integration.client import UdlAuthError, UdlConfig, UdlConfigurationError, UdlNetworkError, UdlNotFound
from udl_integration.models import ConsumerKey, ReleasedPackage
from udl_integration.tests.factory import TempStoreMixin
from udl_integration.tests.test_client import FakeOpener, http_error
from udl_integration.tests.test_sync import FakePortal, manager

KEY = "key-sent-live-by-the-portal-0123456789abcdef"
PAIRED = {
    "UDL_INTEGRATION_ENABLED": True,
    "UDL_BASE_URL": "http://portal:8000",
    "UDL_EFB_HANDOFF_SECRET": "pairing-secret-for-tests",
    "UDL_EFB_TOKEN": "",
}


def sent(key=KEY, consumer="Pilot EFB"):
    """What POST /api/public/handoff/ answers while a key waits."""
    return {"key": key, "consumer": consumer, "fingerprint": handoff.fingerprint(key), "sentAt": "2026-12-02T16:42:00Z", "sentBy": "Priya Nair"}


@override_settings(**PAIRED)
class CollectTests(TestCase):
    def test_a_key_sent_by_the_portal_is_kept_and_used(self):
        opener = FakeOpener((200, sent()))
        row = handoff.collect(opener=opener)
        req = opener.requests[0]
        self.assertEqual((req.full_url, req.get_method()), ("http://portal:8000/api/public/handoff/", "POST"))
        self.assertEqual(req.get_header("X-handoff-secret"), "pairing-secret-for-tests")
        self.assertIsNone(req.get_header("Authorization"))  # no key yet: the pairing secret is the credential
        self.assertEqual((row.consumer, row.sent_by, row.fingerprint), ("Pilot EFB", "Priya Nair", handoff.fingerprint(KEY)))
        self.assertEqual(UdlConfig.from_settings().token, KEY)
        self.assertNotIn(KEY, str(row))

    def test_nothing_waiting_or_the_same_key_again_changes_nothing(self):
        self.assertIsNone(handoff.collect(opener=FakeOpener((204, b""))))
        self.assertIsNotNone(handoff.collect(opener=FakeOpener((200, sent()))))
        self.assertIsNone(handoff.collect(opener=FakeOpener((200, sent()))))
        self.assertEqual(ConsumerKey.objects.count(), 1)

    def test_a_collected_key_wins_over_the_environment(self):
        with self.settings(UDL_EFB_TOKEN="token-from-the-environment"):
            self.assertEqual(UdlConfig.from_settings().token, "token-from-the-environment")
            handoff.collect(opener=FakeOpener((200, sent())))
            self.assertEqual(UdlConfig.from_settings().token, KEY)

    def test_a_new_consumer_acknowledges_everything_again_and_a_new_key_of_the_same_one_does_not(self):
        delivered = timezone.now()
        ReleasedPackage.objects.create(
            doc_id="FM-T1", revision_number=1, revision_id=11, status=ReleasedPackage.Status.INSTALLED,
            acknowledged_at=delivered, portal_delivered_at=delivered,
        )
        handoff.collect(opener=FakeOpener((200, sent())))
        self.assertIsNone(ReleasedPackage.objects.get().acknowledged_at)
        ReleasedPackage.objects.update(acknowledged_at=delivered)
        handoff.collect(opener=FakeOpener((200, sent(key=KEY + "-reissued"))))
        self.assertEqual(ReleasedPackage.objects.get().acknowledged_at, delivered)
        self.assertEqual(ConsumerKey.objects.get().key, KEY + "-reissued")

    def test_refusals_and_outages_keep_nothing(self):
        with self.assertRaises(UdlAuthError):
            handoff.collect(opener=FakeOpener(http_error(403, {"detail": "The pairing secret does not match."})))
        with self.assertRaises(UdlNotFound):
            handoff.collect(opener=FakeOpener(http_error(404, {"detail": "Not found."})))
        with self.assertRaises(UdlNetworkError):
            handoff.collect(opener=FakeOpener(urlerror.URLError("connection refused")))
        self.assertFalse(ConsumerKey.objects.exists())

    @override_settings(UDL_EFB_HANDOFF_SECRET="")
    def test_an_unpaired_server_asks_nothing(self):
        opener = FakeOpener()
        self.assertIsNone(handoff.collect(opener=opener))
        self.assertEqual(opener.requests, [])

    def test_without_any_key_the_configuration_says_how_to_get_one(self):
        with self.assertRaisesMessage(UdlConfigurationError, "Send this key to Pilot EFB"):
            UdlConfig.from_settings()


@override_settings(**PAIRED)
class StatusTests(APITestCase):
    def test_the_status_shows_the_fingerprint_never_the_key(self):
        self.client.force_authenticate(manager("boss"))
        waiting = self.client.get("/api/integration/status/").json()
        self.assertEqual((waiting["configured"], waiting["connection"]["state"], waiting["connection"]["paired"]), (False, "waiting", True))
        handoff.collect(opener=FakeOpener((200, sent())))
        response = self.client.get("/api/integration/status/")
        connection = response.json()["connection"]
        self.assertEqual(
            (connection["state"], connection["source"], connection["consumer"], connection["fingerprint"], connection["sentBy"]),
            ("connected", "udl", "Pilot EFB", handoff.fingerprint(KEY), "Priya Nair"),
        )
        self.assertNotIn(KEY, response.content.decode())
        handoff.note(KEY, refused=True)
        self.assertEqual(self.client.get("/api/integration/status/").json()["connection"]["state"], "refused")
        handoff.note(KEY, refused=False)
        self.assertEqual(self.client.get("/api/integration/status/").json()["connection"]["state"], "connected")


@override_settings(**PAIRED)
class SyncCommandTests(TempStoreMixin, TestCase):
    def test_one_run_without_a_key_says_how_to_get_one(self):
        with patch("udl_integration.handoff.take_handoff", return_value=None):
            with self.assertRaisesMessage(CommandError, "No consumer key yet"):
                call_command("udl_sync", stdout=StringIO())

    def test_one_run_collects_a_waiting_key_and_runs_the_cycle_with_it(self):
        used = []

        def cycle(client):
            used.append(client.config.token)
            return sync.CycleReport(refused=True)

        out = StringIO()
        with patch("udl_integration.handoff.take_handoff", return_value=sent()), patch(
            "udl_integration.management.commands.udl_sync.run_cycle", cycle
        ):
            call_command("udl_sync", stdout=out)
        self.assertEqual(used, [KEY])
        self.assertIn('"collected"', out.getvalue())
        self.assertNotIn(KEY, out.getvalue())
        self.assertIsNotNone(ConsumerKey.objects.get().refused_at)  # noted for the status endpoint

    def test_a_cycle_says_when_the_portal_refuses_the_key(self):
        class Denied(FakePortal):
            def events(self, since=None):
                raise UdlAuthError("GET /api/public/events/ returned 401", status=401)

        self.assertTrue(sync.run_cycle(Denied()).refused)
        self.assertFalse(sync.run_cycle(FakePortal()).refused)
