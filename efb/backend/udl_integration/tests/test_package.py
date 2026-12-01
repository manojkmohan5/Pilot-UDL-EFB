import hashlib
import io
import json
import zipfile

from django.test import SimpleTestCase

from udl_integration.package import PackageError, compliance_and_ssi, open_package
from udl_integration.tests.factory import build_zip, nodes_json, pdf_only_files, xml_files

LIMITS = {"max_bytes": 32 * 1024 * 1024, "max_uncompressed": 64 * 1024 * 1024}


def raw_zip(entries) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


class OpenPackageTests(SimpleTestCase):
    def assertRefused(self, data: bytes, fragment: str, **limits):
        with self.assertRaises(PackageError) as caught:
            open_package(data, **{**LIMITS, **limits})
        self.assertIn(fragment, str(caught.exception))

    def test_valid_xml_package(self):
        package = open_package(build_zip(*xml_files(2, previous=1, pdf=True)), **LIMITS)
        self.assertEqual((package.doc_id, package.number, package.content_format), ("FM-T1", 2, "xml"))
        self.assertIsNotNone(package.nodes)
        self.assertEqual(package.changes["fromRevision"], 1)
        self.assertTrue(package.file("rendition").startswith(b"%PDF-"))

    def test_valid_pdf_only_package(self):
        package = open_package(build_zip(*pdf_only_files()), **LIMITS)
        self.assertEqual(package.content_format, "pdf")
        self.assertIsNone(package.file("content"))

    def test_corrupted_checksum(self):
        manifest, files = xml_files()
        sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        sums["content.xml"] = "0" * 64
        self.assertRefused(build_zip(manifest, files, checksums=sums), "content.xml does not match its checksum")

    def test_tampered_file_after_manifest(self):
        manifest, files = xml_files()
        sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        files["nodes.json"] = files["nodes.json"].replace(b"First", b"Fake!")
        self.assertRefused(build_zip(manifest, files, checksums=sums), "nodes.json does not match")

    def test_missing_file_listed_in_checksums(self):
        manifest, files = xml_files()
        sums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        del files["nodes.json"]
        self.assertRefused(build_zip(manifest, files, checksums=sums), "missing from the package")

    def test_xml_package_without_content(self):
        manifest, files = xml_files()
        del files["content.xml"]
        manifest["files"]["content"] = None
        self.assertRefused(build_zip(manifest, files), "must contain content.xml")

    def test_file_without_checksum(self):
        manifest, files = xml_files()
        self.assertRefused(build_zip(manifest, files, extra_entries=[("notes.txt", b"x")]), "has no checksum")

    def test_no_manifest(self):
        self.assertRefused(raw_zip([("content.xml", b"<x/>")]), "no manifest.json")

    def test_not_a_zip(self):
        self.assertRefused(b"not a zip", "Not a readable ZIP")

    def test_invalid_manifest_json(self):
        self.assertRefused(raw_zip([("manifest.json", b"{nope")]), "not valid JSON")

    def test_wrong_format(self):
        manifest, files = xml_files()
        manifest["format"] = "pilot-dms-release/1"
        self.assertRefused(build_zip(manifest, files), "manifest.format must be 'udl-release/1'")

    def test_bad_revision_number_and_date(self):
        manifest, files = xml_files()
        manifest["revision"]["number"] = "3"
        self.assertRefused(build_zip(manifest, files), "revision.number must be a whole number")
        manifest, files = xml_files()
        manifest["revision"]["effectiveDate"] = "01 DEC 2026"
        self.assertRefused(build_zip(manifest, files), "effectiveDate must be a YYYY-MM-DD")

    def test_unsafe_doc_id(self):
        manifest, files = xml_files()
        manifest["document"]["docId"] = "../etc"
        self.assertRefused(build_zip(manifest, files), "not a safe ID")

    def test_path_traversal_entries(self):
        for name in ("../evil.txt", "/abs/evil.txt", "sub/dir.txt", "..\\evil.txt", ".hidden"):
            with self.subTest(name=name):
                self.assertRefused(raw_zip([("manifest.json", b"{}"), (name, b"x")]), "Unsafe file")

    def test_traversal_in_manifest_files(self):
        manifest, files = xml_files()
        manifest["files"]["content"] = "../content.xml"
        self.assertRefused(build_zip(manifest, files), "Unsafe file")

    def test_duplicate_entries(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("manifest.json", b"{}")
            with self.assertWarns(UserWarning):
                archive.writestr("manifest.json", b"{}")
        self.assertRefused(buffer.getvalue(), "repeats file names")

    def test_case_duplicate_entries(self):
        self.assertRefused(raw_zip([("manifest.json", b"{}"), ("Manifest.json", b"{}")]), "differ only by case")

    def test_symlink_entry(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            info = zipfile.ZipInfo("link.txt")
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, "/etc/passwd")
        self.assertRefused(buffer.getvalue(), "symbolic link")

    def test_package_size_limits(self):
        data = build_zip(*xml_files())
        self.assertRefused(data, "the limit is 100", max_bytes=100)
        self.assertRefused(data, "the limit is 500", max_uncompressed=500)

    def test_identity_mismatch_in_nodes(self):
        manifest, files = xml_files(2)
        files["nodes.json"] = json.dumps(nodes_json(1)).encode()
        self.assertRefused(build_zip(manifest, files), "does not match revision 2")

    def test_changes_from_revision_must_match_previous(self):
        manifest, files = xml_files(2, previous=1)
        manifest["previousRevision"]["number"] = 0
        self.assertRefused(build_zip(manifest, files), "fromRevision does not match")

    def test_pdf_only_with_content_refused(self):
        manifest, files = pdf_only_files()
        files["content.xml"] = b"<x/>"
        self.assertRefused(build_zip(manifest, files), "cannot contain content.xml")

    def test_rendition_must_be_pdf(self):
        manifest, files = pdf_only_files()
        files["rendition.pdf"] = b"MZ not a pdf"
        self.assertRefused(build_zip(manifest, files), "not a PDF")

    def test_compliance_and_ssi(self):
        tags, ssi = compliance_and_ssi(nodes_json(1))
        self.assertEqual(tags, ["ETOPS", "IOSA"])
        self.assertEqual(ssi, ["fmt1-t0001"])
