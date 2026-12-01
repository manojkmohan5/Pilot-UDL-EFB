"""The offline package, and note sync for accounts signed in with a signed token."""

import uuid
from unittest import mock

from django.test import override_settings
from rest_framework.test import APITestCase

from documents.auth_tokens import create_token
from documents.ingestion import ingest_xml
from documents.test_api import ApiAssertionsMixin
from documents.xml_validation import PROJECT_ROOT


class OfflinePackageTests(ApiAssertionsMixin, APITestCase):
    @classmethod
    def setUpTestData(cls):
        result = ingest_xml(PROJECT_ROOT / "sample-data" / "xml" / "MEL-S100_Rev9.xml")
        if not result.success:
            raise AssertionError(result.message)

    def test_package_matches_the_reader_endpoints(self):
        base = "/api/documents/MEL-S100/revisions/9"
        package = self.assert_json(self.client.get(f"{base}/offline-package/"))
        self.assertEqual(package["documentId"], "MEL-S100")
        self.assertEqual(package["revision"], 9)
        # The device stores each part under the reader's own URL, so each part
        # must be exactly what that URL returns.
        self.assertEqual(package["navigation"], self.assert_json(self.client.get(f"{base}/navigation/")))
        outline_topics = [
            topic["id"]
            for chapter in package["navigation"]["chapters"]
            for section in chapter["sections"]
            for topic in section["topics"]
        ]
        self.assertEqual([t["topic"]["id"] for t in package["topics"]], outline_topics)
        first = package["topics"][0]
        self.assertEqual(
            first,
            self.assert_json(self.client.get(f"{base}/topics/{first['topic']['id']}/")),
        )
        self.assertEqual(package["pdfOutline"], self.assert_json(self.client.get(f"{base}/pdf/outline/")))

    def test_unknown_revision(self):
        self.assert_error(
            self.client.get("/api/documents/MEL-S100/revisions/99/offline-package/"),
            404,
            "REVISION_NOT_FOUND",
        )


ACCOUNTS = {
    "P-100": {"id": "P-100", "role": "pilot", "fleet": "fleet_1"},
    "P-200": {"id": "P-200", "role": "pilot", "fleet": "fleet_2"},
}


def note(**overrides) -> dict:
    item = {
        "id": str(uuid.uuid4()),
        "kind": "note",
        "documentId": "FM-S100",
        "revision": 2,
        "topicId": "fm100-t0001",
        "topicNumber": "01.10.2",
        "nodeId": "fm100-p00001",
        "start": 0,
        "end": 10,
        "quote": "The Captai",
        "anchorText": "The Captain …",
        "note": "Check this",
        "createdAt": "2026-11-20T09:00:00Z",
        "updatedAt": "2026-11-20T09:00:00Z",
    }
    item.update(overrides)
    return item


@override_settings(EFB_ANNOTATION_SYNC_ENABLED=True)
@mock.patch("documents.auth_tokens.get_account", ACCOUNTS.get)
class SignedInNoteSyncTests(ApiAssertionsMixin, APITestCase):
    def sync(self, user, changes, owner="someone else"):
        token = create_token(ACCOUNTS[user])
        return self.client.post(
            "/api/annotations/sync/",
            {"owner": owner, "changes": changes},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token}",
        )

    def test_a_note_follows_the_signed_in_pilot_to_another_ipad(self):
        mine = note()
        first = self.assert_json(self.sync("P-100", [mine]))
        self.assertEqual(first["rejected"], [])
        # Second iPad: nothing to send, the server returns the pilot's notes.
        other_ipad = self.assert_json(self.sync("P-100", []))
        self.assertEqual([a["id"] for a in other_ipad["annotations"]], [mine["id"]])
        # The owner named in the body is ignored: another pilot sees nothing.
        self.assertEqual(self.assert_json(self.sync("P-200", [], owner="P-100"))["annotations"], [])

    def test_bad_token_is_refused(self):
        response = self.client.post(
            "/api/annotations/sync/",
            {"changes": []},
            format="json",
            HTTP_AUTHORIZATION="Token not:a:valid:token",
        )
        self.assertEqual(response.status_code, 401)

    def test_no_token_is_refused(self):
        response = self.client.post("/api/annotations/sync/", {"changes": []}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_a_pilot_cannot_author(self):
        token = create_token(ACCOUNTS["P-100"])
        with override_settings(EFB_AUTHORING_ENABLED=True):
            response = self.client.post(
                "/api/documents/FM-S100/draft/", HTTP_AUTHORIZATION=f"Token {token}"
            )
        self.assertEqual(response.status_code, 403)
