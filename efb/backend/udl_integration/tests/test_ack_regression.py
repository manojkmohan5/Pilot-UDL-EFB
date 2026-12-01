"""Regression: a permanent ack refusal (404) is parked; retryable failures are retried."""

import os
from django.core.management import call_command
from django.test import TestCase

from udl_integration import sync
from udl_integration.client import UdlServerError
from udl_integration.models import ReleasedPackage
from udl_integration.tests.factory import TempStoreMixin, xml_package
from udl_integration.tests.test_sync import FakePortal


class AckRefusalTests(TempStoreMixin, TestCase):
    def import_file(self, revision_id):
        path = self.store / "pickup.package.zip"
        path.write_bytes(xml_package(1, "2026-07-15"))
        call_command("udl_import", "--revision-id", str(revision_id), str(path), stdout=open(os.devnull, "w"))

    def test_not_released_is_not_retried_until_listed(self):
        self.import_file(77)
        portal = FakePortal()  # 77 is not in the package list
        report = sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 1)
        self.assertIn("not released to this app", report.errors[-1])
        record = ReleasedPackage.objects.get()
        self.assertTrue(record.last_ack_error.startswith(sync.NOT_RELEASED))
        self.assertEqual((record.status, record.acknowledged_at), ("installed", None))
        sync.run_cycle(portal)
        sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 1)  # parked, not retried
        # Once the portal releases it to this app, it is acknowledged without reinstalling.
        portal.offer(77, 1, xml_package(1, "2026-07-15"))
        report = sync.run_cycle(portal)
        self.assertEqual((report.acknowledged, portal.count("download")), ([77], 0))
        self.assertEqual(ReleasedPackage.objects.get().last_ack_error, "")

    def test_server_errors_are_retried_and_ack_stays_idempotent(self):
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        portal.ack_failures = [UdlServerError("503"), UdlServerError("503")]
        sync.run_cycle(portal)
        sync.run_cycle(portal)
        report = sync.run_cycle(portal)
        self.assertEqual(report.acknowledged, [11])
        self.assertEqual((portal.count("download"), portal.count("ack")), (1, 3))
        sync.run_cycle(portal)
        self.assertEqual(portal.count("ack"), 3)
        self.assertEqual(ReleasedPackage.objects.get().ack_attempts, 3)
