"""Marking-only updates (contentVersion) and the synchronization lease."""

import copy
from datetime import timedelta
import json
import threading
import uuid
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from documents.models import Annotation, DocumentNode, DocumentVersion
from documents.xml_validation import PROJECT_ROOT
from udl_integration import locking, sync
from udl_integration.client import UdlNetworkError
from udl_integration.installer import install_bytes
from udl_integration.locking import SyncBusy, SyncLease
from udl_integration.markings import stale_markings
from udl_integration.models import ReleasedPackage, SyncCursor
from udl_integration.tests.factory import DOC, TempStoreMixin, build_zip, nodes_json, xml_files, xml_package
from udl_integration.tests.test_sync import FakePortal, manager


def marked_tree(ssi_topics=("fmt1-t0002",), revision=1, extra=False):
    tree = nodes_json(revision, extra_topic=extra, ssi=False)
    for topic in tree["chapters"][0]["sections"][0]["topics"]:
        topic["ssi"] = topic["nodeId"] in ssi_topics
        topic["compliance"] = ["IOSA", "EASA"]
    return tree


class MarkingPortal(FakePortal):
    """Adds the documents, revision and tree routes a marking refresh uses."""

    def __init__(self, content_version=2, tree=None):
        super().__init__()
        self.content_version = content_version
        self.tree_body = tree if tree is not None else marked_tree()
        self.tree_error = None

    def documents(self):
        self.calls.append(("documents",))
        return [{"docId": DOC, "title": "Synthetic Test Manual", "docType": "FM", "applicability": "SAMPLE-100",
                 "contentFormat": "xml", "download": "automatic",
                 "inForce": {"id": 11, "number": 1, "label": "15 JUL 2026", "effectiveDate": "2026-07-15",
                             "contentVersion": self.content_version},
                 "upcoming": []}]

    def revision(self, revision_id):
        self.calls.append(("revision", revision_id))
        manifest, _ = xml_files(1, "2026-07-15")
        manifest["revision"]["contentVersion"] = self.content_version
        manifest["revision"]["compliance"] = ["EASA", "IOSA"]
        return manifest

    def tree(self, revision_id):
        self.calls.append(("tree", revision_id))
        if self.tree_error:
            raise self.tree_error
        return copy.deepcopy(self.tree_body)


class MarkingRefreshTests(TempStoreMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.version = install_bytes(xml_package(1, "2026-07-15"), expected=None).version
        meta = self.version.metadata
        meta["udl"]["revisionId"] = 11
        self.version.metadata = meta
        self.version.save()
        self.node_pks = sorted(DocumentNode.objects.filter(version=self.version).values_list("pk", flat=True))
        now = timezone.now()
        self.note = Annotation.objects.create(
            id=uuid.uuid4(), owner="pilot-one", owner_name="Pilot One", kind="note", document_id=DOC, revision=1,
            topic_id="fmt1-t0002", node_id="fmt1-p0003", note="Check this.", created_at=now, updated_at=now,
        )

    def udl(self):
        return DocumentVersion.objects.get(pk=self.version.pk).metadata["udl"]

    def test_content_version_change_refreshes_ssi_and_compliance_only(self):
        self.assertEqual(self.udl()["ssiTopics"], ["fmt1-t0001"])
        portal = MarkingPortal()
        with self.captureOnCommitCallbacks(execute=True):
            report = sync.run_cycle(portal)
        self.assertEqual(report.markings_refreshed, [11])
        udl = self.udl()
        self.assertEqual((udl["contentVersion"], udl["ssiTopics"]), (2, ["fmt1-t0002"]))
        self.assertEqual(udl["compliance"], ["EASA", "IOSA"])
        self.assertEqual(udl["complianceTagsUsed"], ["EASA", "ETOPS", "IOSA"])
        # Content rows, permanent IDs and annotations are untouched.
        self.assertEqual(sorted(DocumentNode.objects.filter(version=self.version).values_list("pk", flat=True)), self.node_pks)
        self.assertTrue(Annotation.objects.filter(pk=self.note.pk, node_id="fmt1-p0003", deleted=False).exists())
        stored = json.loads((PROJECT_ROOT / udl["files"] / "nodes.json").read_text())
        self.assertTrue(stored["chapters"][0]["sections"][0]["topics"][1]["ssi"])
        # Nothing more to do on the next cycle.
        portal.calls.clear()
        sync.run_cycle(portal)
        self.assertNotIn(("tree", 11), portal.calls)

    def test_reader_marking_follows_the_refresh(self):
        def ssi_topics():
            nav = self.client.get(f"/api/documents/{DOC}/revisions/1/navigation/").json()
            topics = [t for c in nav["chapters"] for s in c["sections"] for t in s["topics"]]
            return [t["id"] for t in topics if t.get("ssi")]

        self.client.force_authenticate(manager("boss"))
        self.assertEqual(ssi_topics(), ["fmt1-t0001"])
        sync.run_cycle(MarkingPortal())
        # The marking moves: t0001 is no longer SSI, t0002 now is.
        self.assertEqual(ssi_topics(), ["fmt1-t0002"])

    def test_unchanged_content_version_makes_no_calls(self):
        portal = MarkingPortal(content_version=1)
        sync.run_cycle(portal)
        self.assertFalse([call for call in portal.calls if call[0] in {"revision", "tree"}])

    def test_tree_with_different_ids_is_refused_and_flagged_stale(self):
        portal = MarkingPortal(tree=marked_tree(extra=True))
        portal.tree_body["chapters"][0]["sections"][0]["topics"][0]["nodeId"] = "fmt1-t9999"
        report = sync.run_cycle(portal)
        self.assertIn("node IDs differ", report.errors[-1])
        udl = self.udl()
        self.assertEqual((udl["contentVersion"], udl["ssiTopics"]), (1, ["fmt1-t0001"]))
        self.assertEqual(stale_markings(DocumentVersion.objects.get(pk=self.version.pk))["portalContentVersion"], 2)
        self.assertEqual(sorted(DocumentNode.objects.filter(version=self.version).values_list("pk", flat=True)), self.node_pks)

    def test_failed_refresh_is_retried_and_clears_the_stale_flag(self):
        portal = MarkingPortal()
        portal.tree_error = UdlNetworkError("timed out")
        sync.run_cycle(portal)
        self.assertIsNotNone(stale_markings(DocumentVersion.objects.get(pk=self.version.pk)))
        self.client.force_authenticate(manager("boss"))
        self.assertEqual(self.client.get("/api/integration/status/").json()["staleMarkings"], 1)
        portal.tree_error = None
        report = sync.run_cycle(portal)
        self.assertEqual(report.markings_refreshed, [11])
        self.assertIsNone(stale_markings(DocumentVersion.objects.get(pk=self.version.pk)))
        self.assertEqual(self.client.get("/api/integration/status/").json()["staleMarkings"], 0)

    def test_tree_for_another_revision_is_refused(self):
        portal = MarkingPortal(tree=marked_tree(revision=2))
        report = sync.run_cycle(portal)
        self.assertIn("not FM-T1 revision 1", report.errors[-1])
        self.assertEqual(self.udl()["contentVersion"], 1)

    def test_revision_id_mismatch_is_reported_not_applied(self):
        meta = self.version.metadata
        meta["udl"]["revisionId"] = 99
        DocumentVersion.objects.filter(pk=self.version.pk).update(metadata=meta)
        portal = MarkingPortal()
        report = sync.run_cycle(portal)
        self.assertIn("does not match the installed id 99", report.errors[-1])
        self.assertNotIn(("tree", 11), portal.calls)

    def test_revisions_not_installed_from_the_portal_are_ignored(self):
        meta = dict(self.version.metadata)
        meta.pop("udl")
        DocumentVersion.objects.filter(pk=self.version.pk).update(metadata=meta)
        portal = MarkingPortal()
        sync.run_cycle(portal)
        self.assertNotIn(("tree", 11), portal.calls)


class MarkingOnlyPackageTests(TempStoreMixin, TestCase):
    def test_re_released_package_with_new_markings_keeps_content_rows(self):
        first = install_bytes(xml_package(1, "2026-07-15", pdf=True)).version
        pks = sorted(DocumentNode.objects.filter(version=first).values_list("pk", flat=True))
        old_folder = first.metadata["udl"]["files"]
        manifest, files = xml_files(1, "2026-07-15", pdf=True)
        manifest["revision"]["contentVersion"] = 2
        files["nodes.json"] = json.dumps(marked_tree()).encode()
        with self.captureOnCommitCallbacks(execute=True):
            result = install_bytes(build_zip(manifest, files))
        version = result.version
        self.assertEqual(sorted(DocumentNode.objects.filter(version=version).values_list("pk", flat=True)), pks)
        self.assertEqual((version.metadata["udl"]["contentVersion"], version.metadata["udl"]["ssiTopics"]), (2, ["fmt1-t0002"]))
        self.assertEqual(version.metadata["pdf"], first.metadata["pdf"])
        self.assertFalse((PROJECT_ROOT / old_folder).exists())
        self.assertTrue((PROJECT_ROOT / version.metadata["udl"]["files"] / "nodes.json").is_file())

    def test_changed_pdf_takes_the_full_path(self):
        install_bytes(xml_package(1, "2026-07-15", pdf=True))
        manifest, files = xml_files(1, "2026-07-15", pdf=True)
        from udl_integration.tests.factory import blank_pdf

        files["rendition.pdf"] = blank_pdf(pages=2)
        manifest["revision"]["contentVersion"] = 2
        with patch("udl_integration.installer._install_xml", wraps=__import__("udl_integration.installer", fromlist=["x"])._install_xml) as full:
            install_bytes(build_zip(manifest, files))
        self.assertEqual(full.call_count, 1)


class LeaseTests(TempStoreMixin, APITestCase):
    def test_a_held_lease_makes_a_cycle_do_nothing(self):
        holder = SyncLease("other").acquire()
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        report = sync.run_cycle(portal)
        self.assertEqual(report.skipped, "Another synchronization is running.")
        self.assertEqual(portal.calls, [])
        holder.release()
        self.assertEqual(sync.run_cycle(portal).acknowledged, [11])

    def test_lease_is_released_after_a_failure(self):
        portal = FakePortal()
        with patch("udl_integration.sync.poll_events", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                sync.run_cycle(portal)
        self.assertIsNone(locking.holder())
        self.assertTrue(SyncLease().try_acquire())

    def test_an_abandoned_lease_expires(self):
        SyncLease("crashed").acquire()
        SyncCursor.objects.filter(name=locking.LOCK_NAME).update(updated_at=timezone.now() - timedelta(hours=1))
        self.assertTrue(locking.holder()["expired"])
        self.assertTrue(SyncLease("next").try_acquire())

    def test_renew_detects_a_takeover(self):
        first = SyncLease("slow").acquire()
        SyncCursor.objects.filter(name=locking.LOCK_NAME).update(updated_at=timezone.now() - timedelta(hours=1))
        SyncLease("next").acquire()
        with self.assertRaises(SyncBusy):
            first.renew()

    def test_a_pilot_request_during_a_cycle_gets_409(self):
        portal = FakePortal()
        portal.offer(12, 1, xml_package(1, "2026-07-15", download="user"), download="user")
        sync.run_cycle(portal)
        holder = SyncLease("cycle").acquire()
        self.client.force_authenticate(manager("boss"))
        with patch("udl_integration.sync.REQUEST_LOCK_WAIT", 0), patch("udl_integration.sync.UdlClient", return_value=portal):
            response = self.client.post("/api/integration/packages/12/download/")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "sync_in_progress"))
        self.assertEqual(portal.count("download"), 0)
        holder.release()
        with patch("udl_integration.sync.UdlClient", return_value=portal):
            self.assertEqual(self.client.post("/api/integration/packages/12/download/").status_code, 200)

    def test_overlapping_cycles_install_and_acknowledge_once(self):
        """A second cycle started while the first is mid-delivery does nothing."""
        portal = FakePortal()
        portal.offer(11, 1, xml_package(1, "2026-07-15"))
        inner = {}
        original = sync.install_record

        def install_and_overlap(client, record, report):
            inner["report"] = sync.run_cycle(portal)  # the overlapping process
            return original(client, record, report)

        with patch("udl_integration.sync.install_record", side_effect=install_and_overlap):
            report = sync.run_cycle(portal)
        self.assertEqual(inner["report"].skipped, "Another synchronization is running.")
        self.assertEqual((report.installed, report.acknowledged), ([11], [11]))
        self.assertEqual((portal.count("download"), portal.count("ack")), (1, 1))
        self.assertEqual(ReleasedPackage.objects.count(), 1)


class LeaseRaceTests(TransactionTestCase):
    """Two threads (two database connections) race for the lease: exactly one wins."""

    def test_only_one_of_two_concurrent_acquirers_wins(self):
        if connection.vendor == "sqlite" and connection.settings_dict["NAME"] == ":memory:":
            self.skipTest("needs a shared test database")
        SyncLease("warm-up").try_acquire()
        SyncCursor.objects.filter(name=locking.LOCK_NAME).update(value="")
        barrier = threading.Barrier(2)
        results = []

        def contender():
            from django.db import connections

            try:
                barrier.wait()
                results.append(SyncLease("race").try_acquire())
            except Exception as error:  # a locked SQLite database counts as not acquired
                results.append(("error", type(error).__name__))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=contender) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(True), 1, results)
