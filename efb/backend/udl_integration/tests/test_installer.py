import os
from datetime import date, datetime, timezone as dt_timezone
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APITestCase

from documents import pdf_rendition, revision_status, search
from documents.models import ContentAnchor, Document, DocumentNode, DocumentVersion
from udl_integration import installer
from udl_integration.installer import Expected, InstallError, install_bytes, read_installed_json
from udl_integration.models import ReleasedPackage
from udl_integration.tests.factory import DOC, KEY, TempStoreMixin, build_zip, pdf_only_files, xml_files, xml_package


class InstallXmlTests(TempStoreMixin, TestCase):
    def test_xml_only_package_uses_the_existing_pipeline(self):
        result = install_bytes(xml_package(1, "2026-07-15"), expected=Expected(DOC, 1, 11))
        version = result.version
        self.assertFalse(result.already_installed)
        self.assertEqual((version.document_id, version.revision, version.effective_date), (DOC, 1, date(2026, 7, 15)))
        # Permanent IDs from content.xml, through ingest_xml.
        self.assertEqual(
            sorted(DocumentNode.objects.filter(version=version).values_list("node_id", flat=True)),
            ["fmt1-c01", "fmt1-s001", "fmt1-t0001", "fmt1-t0002"],
        )
        self.assertTrue(ContentAnchor.objects.filter(version=version, anchor_id="fmt1-p0002").exists())
        udl = version.metadata["udl"]
        self.assertEqual((udl["label"], udl["revisionId"], udl["contentVersion"]), ("15 JUL 2026", 11, 1))
        self.assertEqual(udl["compliance"], ["ETOPS", "IOSA"])
        self.assertEqual(udl["ssiTopics"], ["fmt1-t0001"])
        self.assertEqual(udl["classification"], "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE")
        self.assertEqual(version.metadata["label"], "15 JUL 2026")
        self.assertNotIn("pdf", version.metadata)
        self.assertEqual(read_installed_json(version, "nodes.json")["revision"], 1)
        record = ReleasedPackage.objects.get(revision_id=11)
        self.assertEqual((record.status, record.version_id), ("installed", version.pk))
        self.assertIsNone(record.acknowledged_at)  # installing never acknowledges

    def test_xml_with_pdf_rendition(self):
        version = install_bytes(xml_package(1, "2026-07-15", pdf=True)).version
        path = pdf_rendition.version_pdf_path(version)
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.store.resolve() / "pdf")
        self.assertTrue(path.read_bytes().startswith(b"%PDF-"))
        response = self.client.get(f"/api/documents/{DOC}/revisions/1/pdf/")
        self.assertEqual(response.status_code, 200)

    def test_pdf_only_package(self):
        version = install_bytes(build_zip(*pdf_only_files(0, "2026-09-01"))).version
        self.assertEqual(version.document_id, "BUL-26-01")
        self.assertEqual(version.metadata["source"], "pdf-only")
        self.assertEqual(version.metadata["udl"]["contentFormat"], "pdf")
        self.assertEqual(Document.objects.get(id="BUL-26-01").title, "Synthetic Bulletin")
        self.assertTrue(pdf_rendition.version_pdf_path(version).is_file())
        self.assertGreater(DocumentNode.objects.filter(version=version, node_type="topic").count(), 0)

    def test_repeated_import_is_idempotent(self):
        data = xml_package(1, "2026-07-15", pdf=True)
        first = install_bytes(data)
        files = self.stored_files()
        second = install_bytes(data)
        self.assertTrue(second.already_installed)
        self.assertEqual(first.version.pk, second.version.pk)
        self.assertEqual(DocumentVersion.objects.count(), 1)
        self.assertEqual(ReleasedPackage.objects.count(), 1)
        self.assertEqual(self.stored_files(), files)

    def test_same_revision_with_different_text_is_refused(self):
        install_bytes(xml_package(1, "2026-07-15"))
        with self.assertRaisesMessage(InstallError, "already installed with different content"):
            install_bytes(xml_package(1, "2026-07-15", para="Changed text."))
        self.assertEqual(DocumentVersion.objects.get().metadata["udl"]["contentSha256"] is not None, True)

    def test_marking_only_change_updates_metadata(self):
        install_bytes(xml_package(1, "2026-07-15"))
        manifest, files = xml_files(1, "2026-07-15")
        manifest["revision"]["contentVersion"] = 2
        result = install_bytes(build_zip(manifest, files))
        self.assertFalse(result.already_installed)
        self.assertEqual(result.version.metadata["udl"]["contentVersion"], 2)

    def test_adopts_a_revision_loaded_earlier_from_sample_files(self):
        install_bytes(xml_package(1, "2026-07-15"))
        version = DocumentVersion.objects.get()
        version.metadata = {key: value for key, value in version.metadata.items() if key != "udl"}
        version.save()
        result = install_bytes(xml_package(1, "2026-07-15"))
        self.assertEqual(result.version.pk, version.pk)
        self.assertIn("udl", DocumentVersion.objects.get().metadata)

    def test_identity_must_match_the_portal_listing(self):
        with self.assertRaisesMessage(InstallError, "portal listed revision 2"):
            install_bytes(xml_package(1, "2026-07-15"), expected=Expected(DOC, 2, 12))
        with self.assertRaisesMessage(InstallError, "portal listed OTHER"):
            install_bytes(xml_package(1, "2026-07-15"), expected=Expected("OTHER", 1, 12))
        self.assertFalse(DocumentVersion.objects.exists())

    def test_content_xml_identity_must_match_manifest(self):
        manifest, files = xml_files(2, "2026-07-15")
        files["content.xml"] = xml_files(3, "2026-07-15")[1]["content.xml"]
        with self.assertRaisesMessage(InstallError, "content.xml is FM-T1 revision 3"):
            install_bytes(build_zip(manifest, files))
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_schema_invalid_content_is_refused_and_nothing_kept(self):
        manifest, files = xml_files(1, "2026-07-15", pdf=True)
        files["content.xml"] = files["content.xml"].replace(b"<owner>", b"<unknown/><owner>")
        with self.assertRaisesMessage(InstallError, "content.xml was refused"):
            install_bytes(build_zip(manifest, files))
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_compliance_attributes_in_content_xml_are_accepted(self):
        # Spec 9 and Team A's authoritative XSD allow compliance="..." on chapters, sections, topics and blocks.
        manifest, files = xml_files(1, "2026-07-15")
        files["content.xml"] = (
            files["content.xml"]
            .replace(b'number="01">', b'number="01" compliance="IOSA">', 1)
            .replace(f'<para id="{KEY}-p0001">'.encode(), f'<para id="{KEY}-p0001" compliance="EASA FAA-121">'.encode(), 1)
        )
        install_bytes(build_zip(manifest, files))
        self.assertTrue(DocumentVersion.objects.filter(document_id=DOC, revision=1).exists())

    def test_publication_effective_date_wins_over_the_xml_date(self):
        # Team A publishes with its own effective date and keeps content.xml unchanged
        # (live run 30 Nov 2026: FOM rev 13, XML 2026-11-15, published 2026-12-01).
        manifest, files = xml_files(1, "2026-07-15")
        files["content.xml"] = files["content.xml"].replace(
            b"<effectiveDate>2026-07-15</effectiveDate>", b"<effectiveDate>2026-06-01</effectiveDate>", 1
        )
        self.assertIn(b"<effectiveDate>2026-06-01</effectiveDate>", files["content.xml"])
        install_bytes(build_zip(manifest, files))
        version = DocumentVersion.objects.get(document_id=DOC, revision=1)
        self.assertEqual(version.effective_date, date(2026, 7, 15))
        self.assertEqual(version.metadata["effectiveDate"], "2026-07-15")
        self.assertEqual(version.metadata["xmlEffectiveDate"], "2026-06-01")
        self.assertEqual(version.metadata["udl"]["effectiveDate"], "2026-07-15")

    def test_identity_mismatch_is_still_refused(self):
        manifest, files = xml_files(1, "2026-07-15")
        files["content.xml"] = files["content.xml"].replace(b"<revision>1</revision>", b"<revision>7</revision>", 1)
        self.assertIn(b"<revision>7</revision>", files["content.xml"])
        with self.assertRaisesMessage(InstallError, "but the manifest says"):
            install_bytes(build_zip(manifest, files))
        self.assertFalse(DocumentVersion.objects.exists())

    def test_ssi_attribute_in_content_xml_is_still_refused(self):
        # SSI is carried per topic in nodes.json, never as an XML attribute.
        manifest, files = xml_files(1, "2026-07-15")
        files["content.xml"] = files["content.xml"].replace(b'number="01">', b'number="01" ssi="true">', 1)
        with self.assertRaisesMessage(InstallError, "ssi"):
            install_bytes(build_zip(manifest, files))
        self.assertFalse(DocumentVersion.objects.exists())

    def test_malformed_compliance_value_is_refused(self):
        manifest, files = xml_files(1, "2026-07-15")
        files["content.xml"] = files["content.xml"].replace(b'number="01">', b'number="01" compliance="IOSA, EASA">', 1)
        with self.assertRaisesMessage(InstallError, "compliance"):
            install_bytes(build_zip(manifest, files))
        self.assertFalse(DocumentVersion.objects.exists())

    def test_failure_after_ingestion_rolls_everything_back(self):
        with patch("udl_integration.installer._record", side_effect=RuntimeError("disk full")):
            with self.assertRaisesMessage(InstallError, "rolled back"):
                install_bytes(xml_package(1, "2026-07-15", pdf=True))
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertFalse(DocumentNode.objects.exists())
        self.assertFalse(ReleasedPackage.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_failed_reinstall_keeps_the_installed_revision(self):
        install_bytes(xml_package(1, "2026-07-15"))
        before = self.stored_files()
        manifest, files = xml_files(1, "2026-07-15")
        manifest["revision"]["contentVersion"] = 2
        with patch("udl_integration.installer._record", side_effect=RuntimeError("boom")):
            with self.assertRaises(InstallError):
                install_bytes(build_zip(manifest, files))
        version = DocumentVersion.objects.get()
        self.assertEqual(version.metadata["udl"]["contentVersion"], 1)
        self.assertEqual(DocumentNode.objects.filter(version=version).count(), 4)
        self.assertEqual(self.stored_files(), before)

    def test_effective_dates_must_rise_with_numbers(self):
        install_bytes(xml_package(2, "2026-07-15"))
        with self.assertRaisesMessage(InstallError, "effective dates must rise"):
            install_bytes(xml_package(1, "2026-08-01"))


class RevisionStateTests(TempStoreMixin, APITestCase):
    def test_future_effective_date_is_upcoming_and_current_stays(self):
        install_bytes(xml_package(1, "2026-07-15"))
        install_bytes(xml_package(2, "2026-12-01", previous=1, extra_topic=True))
        with patch("documents.revision_status.current_date", return_value=date(2026, 11, 30)):
            body = self.client.get("/api/documents/").json()
            statuses = {r["revision"]: r["status"] for d in body["documents"] if d["id"] == DOC for r in d["availableRevisions"]}
            self.assertEqual(statuses, {1: "current", 2: "upcoming"})
            self.assertEqual([d.revision for d in search.published_documents()], [1])
        with patch("documents.revision_status.current_date", return_value=date(2026, 12, 1)):
            body = self.client.get("/api/documents/").json()
            statuses = {r["revision"]: r["status"] for d in body["documents"] if d["id"] == DOC for r in d["availableRevisions"]}
            self.assertEqual(statuses, {1: "superseded", 2: "current"})

    def test_chicago_midnight_boundary(self):
        # 05:59 UTC on 1 Dec is 23:59 on 30 Nov in Chicago (CST, UTC-6).
        with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 1, 5, 59, tzinfo=dt_timezone.utc)):
            self.assertEqual(revision_status.current_date(), date(2026, 11, 30))
        with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 1, 6, 0, tzinfo=dt_timezone.utc)):
            self.assertEqual(revision_status.current_date(), date(2026, 12, 1))

    def test_installed_revisions_reach_reader_comparison_and_offline(self):
        install_bytes(xml_package(1, "2026-07-15"))
        install_bytes(xml_package(2, "2026-08-01", previous=1, extra_topic=True))
        topic = self.client.get(f"/api/documents/{DOC}/revisions/2/topics/fmt1-t0003/")
        self.assertEqual(topic.status_code, 200)
        changes = self.client.get(f"/api/documents/{DOC}/changes/?from=1&to=2")
        self.assertEqual(changes.status_code, 200)
        self.assertIn("fmt1-t0003", str(changes.json()))
        offline = self.client.get(f"/api/documents/{DOC}/revisions/2/offline-package/")
        self.assertEqual(offline.status_code, 200)
        version = DocumentVersion.objects.get(revision=2)
        self.assertEqual(read_installed_json(version, "changes.json")["fromRevision"], 1)


class FileImportCommandTests(TempStoreMixin, TestCase):
    def test_imports_a_folder_and_reports_failures(self):
        outbox = self.store / "outbox"
        outbox.mkdir()
        (outbox / "FM-T1_2026-07-15.package.zip").write_bytes(xml_package(1, "2026-07-15"))
        call_command("udl_import", str(outbox), stdout=open(os.devnull, "w"))
        record = ReleasedPackage.objects.get()
        self.assertEqual((record.source, record.status, record.revision_id), ("file", "installed", None))
        (outbox / "broken.package.zip").write_bytes(b"garbage")
        with self.assertRaisesMessage(CommandError, "1 package(s) were not installed"):
            call_command("udl_import", str(outbox), stdout=open(os.devnull, "w"), stderr=open(os.devnull, "w"))
        self.assertEqual(DocumentVersion.objects.count(), 1)

class WindowsRenameTests(SimpleTestCase):
    """A package folder is renamed into place; on Windows a scanner can hold a new file for a moment."""

    def test_a_briefly_locked_rename_is_tried_again(self):
        outcomes = [PermissionError("[WinError 5] Access is denied"), PermissionError("locked"), "moved"]

        def rename():
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with patch("udl_integration.installer.time.sleep") as slept:
            self.assertEqual(installer._move(rename), "moved")
        self.assertEqual(slept.call_count, 2)

    def test_a_lasting_lock_still_fails(self):
        def rename():
            raise PermissionError("locked")

        with patch("udl_integration.installer.time.sleep"), self.assertRaises(PermissionError):
            installer._move(rename, attempts=3)
