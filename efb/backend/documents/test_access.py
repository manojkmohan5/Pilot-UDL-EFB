"""Server-side read access: fleet, history, overlap and sign-in.

Four signed-in accounts, as generate_demo_accounts.py creates them:
a fleet 1 pilot, a fleet 2 pilot, management and an administrator.
Sign-in is required here (the deployed default). The clock is fixed so
FM-S100 Rev 1 is superseded, Rev 2 current and Rev 3 upcoming.
"""

import uuid
from datetime import date
from unittest import mock

from django.test import override_settings
from rest_framework.test import APITestCase

from documents.auth_tokens import create_token
from documents.ingestion import ingest_xml
from documents.models import Annotation
from documents.test_api import ApiAssertionsMixin
from documents.test_support import WRITE_SETTINGS
from documents.xml_validation import PROJECT_ROOT

ACCOUNTS = {
    "P-100": {"id": "P-100", "role": "pilot", "fleet": "fleet_1"},
    "P-200": {"id": "P-200", "role": "pilot", "fleet": "fleet_2"},
    "P-NONE": {"id": "P-NONE", "role": "pilot", "fleet": None},
    "M-001": {"id": "M-001", "role": "management", "fleet": None},
    "A-001": {"id": "A-001", "role": "admin", "fleet": None},
}
FILES = [
    "FM-S100_Rev1.xml",
    "FM-S100_Rev2.xml",
    "FM-S100_Rev3.xml",
    "FM-S200_Rev4.xml",
    "WOM_Rev7.xml",
]
TODAY = date(2026, 11, 29)
TOPIC = "fm100-t1193"  # In FM-S100 Rev 2 and Rev 3 (deep_link_samples.json).


@override_settings(EFB_READING_REQUIRES_SIGN_IN=True)
@mock.patch("documents.auth_tokens.get_account", ACCOUNTS.get)
@mock.patch("documents.revision_status.current_date", return_value=TODAY)
class ReadAccessTests(ApiAssertionsMixin, APITestCase):
    @classmethod
    def setUpTestData(cls):
        for name in FILES:
            result = ingest_xml(PROJECT_ROOT / "sample-data" / "xml" / name)
            assert result.success, result

    def get(self, path, user=None, **params):
        headers = {}
        if user:
            headers["HTTP_AUTHORIZATION"] = f"Token {create_token(ACCOUNTS[user])}"
        return self.client.get(path, params, **headers)

    def library(self, user):
        body = self.assert_json(self.get("/api/documents/", user))
        return {d["id"]: [r["revision"] for r in d["availableRevisions"]] for d in body["documents"]}

    def assert_not_found(self, response, code):
        self.assertEqual(response.status_code, 404, response.content)
        self.assertEqual(response.json()["error"]["code"], code)

    # Sign-in

    def test_every_read_endpoint_refuses_an_unsigned_request(self, _today):
        for path in (
            "/api/documents/",
            "/api/search/?q=anti-ice",
            "/api/search/index/",
            "/api/documents/FOM/revisions/12/navigation/",
            f"/api/documents/FM-S100/revisions/2/topics/{TOPIC}/",
            "/api/documents/FM-S100/revisions/2/offline-package/",
            f"/api/documents/FM-S100/resolve-node/?nodeId={TOPIC}",
            "/api/documents/FM-S100/changes/",
            f"/api/documents/FM-S100/changes/nodes/{TOPIC}/",
            "/api/documents/FM-S100/revisions/2/pdf/outline/",
            "/api/documents/FM-S100/revisions/2/pdf/",
        ):
            with self.subTest(path=path):
                response = self.get(path)
                self.assertEqual(response.status_code, 401, response.content)
                self.assertEqual(response.json()["error"]["code"], "AUTHENTICATION_REQUIRED")
        self.assertEqual(self.get("/api/health/").status_code, 200)

    def test_a_forged_or_expired_token_is_refused(self, _today):
        response = self.client.get("/api/documents/", HTTP_AUTHORIZATION="Token stale:not-a-real-signature")
        self.assertEqual(response.status_code, 401)

    @override_settings(EFB_READING_REQUIRES_SIGN_IN=False)
    def test_open_mode_serves_anonymous_callers_for_the_browser_tests(self, _today):
        self.assertEqual(set(self.library(None)), {"FM-S100", "FM-S200", "WOM"})

    # Fleet

    def test_the_library_holds_each_accounts_fleet_and_all_fleet_documents(self, _today):
        self.assertEqual(self.library("P-100"), {"FM-S100": [2, 3], "WOM": [7]})
        self.assertEqual(self.library("P-200"), {"FM-S200": [4], "WOM": [7]})
        self.assertEqual(self.library("P-NONE"), {"WOM": [7]})
        self.assertEqual(self.library("M-001"), {"FM-S100": [2, 3], "FM-S200": [4], "WOM": [7]})
        self.assertEqual(self.library("A-001"), {"FM-S100": [1, 2, 3], "FM-S200": [4], "WOM": [7]})

    def test_another_fleets_manual_reads_as_not_found_on_every_route(self, _today):
        paths = [
            "/api/documents/FM-S200/revisions/4/navigation/",
            "/api/documents/FM-S200/revisions/4/offline-package/",
            "/api/documents/FM-S200/revisions/4/pdf/outline/",
            "/api/documents/FM-S200/resolve-node/?nodeId=anything",
            "/api/documents/FM-S200/revisions/4/topics/anything/",
        ]
        for path in paths:
            with self.subTest(path=path):
                self.assert_not_found(self.get(path, "P-100"), "DOCUMENT_NOT_FOUND")
        self.assertEqual(self.get(paths[0], "P-200").status_code, 200)
        self.assertEqual(self.get(paths[0], "M-001").status_code, 200)
        self.assert_not_found(
            self.get("/api/documents/FM-S100/revisions/2/navigation/", "P-200"), "DOCUMENT_NOT_FOUND"
        )
        # Unknown and forbidden look the same.
        self.assert_not_found(
            self.get("/api/documents/NOPE/revisions/1/navigation/", "P-100"), "DOCUMENT_NOT_FOUND"
        )

    def test_another_fleets_pdf_is_not_served(self, _today):
        self.assertEqual(self.get("/api/documents/FM-S200/revisions/4/pdf/", "P-100").status_code, 404)
        allowed = self.get("/api/documents/FM-S100/revisions/2/pdf/", "P-100")
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed["Content-Type"], "application/pdf")

    def test_search_and_the_offline_index_never_widen_past_the_fleet(self, _today):
        index = self.assert_json(self.get("/api/search/index/", "P-100"))
        self.assertEqual({d["docId"] for d in index["documents"]}, {"FM-S100", "WOM"})
        asked = self.assert_json(self.get("/api/search/index/", "P-100", docId="FM-S200"))
        self.assertEqual(asked["documents"], [])
        result = self.assert_json(self.get("/api/search/", "P-100", q="the", fleet="SAMPLE-200"))
        self.assertNotIn("FM-S200", {d["docId"] for d in result["documents"]})
        self.assertTrue(all(r["docId"] != "FM-S200" for r in result["results"]))
        everyone = self.assert_json(self.get("/api/search/index/", "M-001"))
        self.assertEqual({d["docId"] for d in everyone["documents"]}, {"FM-S100", "FM-S200", "WOM"})

    def test_a_django_account_takes_its_fleet_from_its_group(self, _today):
        from django.contrib.auth.models import Group, User

        user = User.objects.create(username="script")
        user.groups.add(Group.objects.create(name="fleet_2"))
        self.client.force_authenticate(user)
        body = self.assert_json(self.client.get("/api/documents/"))
        self.assertEqual({d["id"] for d in body["documents"]}, {"FM-S200", "WOM"})

    # History and overlap

    def test_only_administrators_open_superseded_revisions(self, _today):
        path = "/api/documents/FM-S100/revisions/1/navigation/"
        for user in ("P-100", "M-001"):
            with self.subTest(user=user):
                self.assert_not_found(self.get(path, user), "REVISION_NOT_FOUND")
                self.assert_not_found(
                    self.get("/api/documents/FM-S100/revisions/1/offline-package/", user),
                    "REVISION_NOT_FOUND",
                )
                self.assertEqual(self.get("/api/documents/FM-S100/revisions/1/pdf/", user).status_code, 404)
        self.assertEqual(self.get(path, "A-001").status_code, 200)

    @override_settings(EFB_HISTORY_ROLES=("admin", "management"))
    def test_history_roles_are_configurable(self, _today):
        self.assertEqual(self.library("M-001")["FM-S100"], [1, 2, 3])
        self.assertEqual(self.library("P-100")["FM-S100"], [2, 3])

    def test_upcoming_revisions_are_shown_by_default(self, _today):
        self.assertEqual(
            self.get("/api/documents/FM-S100/revisions/3/navigation/", "P-100").status_code, 200
        )

    @override_settings(EFB_OVERLAP_POLICY="current-only")
    def test_the_current_only_overlap_policy_hides_upcoming_revisions(self, _today):
        self.assertEqual(self.library("P-100")["FM-S100"], [2])
        self.assert_not_found(
            self.get("/api/documents/FM-S100/revisions/3/navigation/", "P-100"), "REVISION_NOT_FOUND"
        )
        self.assertEqual(self.library("A-001")["FM-S100"], [1, 2, 3])

    # Deep links

    def test_deep_links_resolve_only_within_readable_revisions(self, _today):
        resolved = self.assert_json(
            self.get("/api/documents/FM-S100/resolve-node/", "P-100", nodeId=TOPIC)
        )
        self.assertEqual(resolved["selectedRevision"], 2)
        self.assert_not_found(
            self.get("/api/documents/FM-S100/resolve-node/", "P-100", nodeId=TOPIC, revision="1"),
            "REVISION_NOT_FOUND",
        )
        self.assert_not_found(
            self.get("/api/documents/FM-S100/resolve-node/", "P-200", nodeId=TOPIC),
            "DOCUMENT_NOT_FOUND",
        )

    def test_deep_links_resolve_by_date_like_team_a(self, _today):
        # FM-S100 Rev 2 is in force on 2026-07-15 (deep_link_samples.json).
        on_july = self.assert_json(
            self.get("/api/documents/FM-S100/resolve-node/", "A-001", nodeId=TOPIC, on="2026-07-15")
        )
        self.assertEqual((on_july["selectedRevision"], on_july["topic"]["number"]), (2, "01.10.1"))
        on_december = self.assert_json(
            self.get("/api/documents/FM-S100/resolve-node/", "P-100", nodeId=TOPIC, on="2026-12-01")
        )
        self.assertEqual(on_december["selectedRevision"], 3)
        # A date whose revision the pilot may not open (Rev 1) is not found.
        self.assert_not_found(
            self.get("/api/documents/FM-S100/resolve-node/", "P-100", nodeId=TOPIC, on="2026-05-01"),
            "REVISION_NOT_FOUND",
        )
        early = self.get("/api/documents/FM-S100/resolve-node/", "A-001", nodeId=TOPIC, on="2026-01-01")
        self.assert_not_found(early, "NO_CURRENT_REVISION")
        self.assertEqual(early.json()["error"]["message"], "No released revision of FM-S100 is in force on 2026-01-01.")
        for params in ({"on": "15-07-2026"}, {"on": "2026-07-15", "revision": "2"}):
            with self.subTest(params=params):
                response = self.get("/api/documents/FM-S100/resolve-node/", "A-001", nodeId=TOPIC, **params)
                self.assertEqual(response.status_code, 400)
        self.assert_not_found(
            self.get("/api/documents/FM-S100/resolve-node/", "P-200", nodeId=TOPIC, on="2026-07-15"),
            "DOCUMENT_NOT_FOUND",
        )

    def test_a_missing_node_names_only_revisions_the_reader_may_open(self, _today):
        # fm100-t1193 is new in Rev 2, so Rev 1 lacks it; ask Rev 3's view of a Rev 1-only ID instead.
        rev1_only = self.rev1_only_topic()
        pilot = self.get("/api/documents/FM-S100/resolve-node/", "P-100", nodeId=rev1_only)
        self.assertEqual(pilot.status_code, 404)
        self.assertNotIn("details", pilot.json()["error"])
        admin = self.get("/api/documents/FM-S100/resolve-node/", "A-001", nodeId=rev1_only)
        self.assertEqual(admin.json()["error"]["details"]["availableRevisions"], [1])

    def rev1_only_topic(self):
        from documents.models import DocumentNode

        later = set(
            DocumentNode.objects.filter(version__document_id="FM-S100", version__revision__gte=2).values_list(
                "node_id", flat=True
            )
        )
        return (
            DocumentNode.objects.filter(version__document_id="FM-S100", version__revision=1, node_type="topic")
            .exclude(node_id__in=later)
            .values_list("node_id", flat=True)
            .first()
        )

    # Comparisons

    def test_a_pilot_compares_with_the_previous_revision_but_not_older_history(self, _today):
        self.assertEqual(self.get("/api/documents/FM-S100/changes/", "P-100").status_code, 200)
        self.assertEqual(
            self.get("/api/documents/FM-S100/changes/", "P-100", **{"from": "2", "to": "3"}).status_code, 200
        )
        self.assert_not_found(
            self.get("/api/documents/FM-S100/changes/", "P-100", **{"from": "1", "to": "3"}),
            "REVISION_NOT_FOUND",
        )
        self.assertEqual(
            self.get("/api/documents/FM-S100/changes/", "A-001", **{"from": "1", "to": "3"}).status_code, 200
        )
        self.assert_not_found(self.get("/api/documents/FM-S100/changes/", "P-200"), "DOCUMENT_NOT_FOUND")


@override_settings(EFB_READING_REQUIRES_SIGN_IN=True, **WRITE_SETTINGS)
@mock.patch("documents.auth_tokens.get_account", ACCOUNTS.get)
@mock.patch("documents.revision_status.current_date", return_value=TODAY)
class AnnotationAccessTests(ApiAssertionsMixin, APITestCase):
    @classmethod
    def setUpTestData(cls):
        for name in ("FM-S100_Rev2.xml", "FM-S200_Rev4.xml"):
            ingest_xml(PROJECT_ROOT / "sample-data" / "xml" / name)

    def post(self, path, body, user=None):
        headers = {"HTTP_AUTHORIZATION": f"Token {create_token(ACCOUNTS[user])}"} if user else {}
        return self.client.post(path, body, format="json", **headers)

    def change(self, doc_id, revision):
        return {
            "id": str(uuid.uuid4()), "kind": "bookmark", "documentId": doc_id, "revision": revision,
            "topicId": "t", "createdAt": "2026-11-29T09:00:00Z", "updatedAt": "2026-11-29T09:00:00Z",
        }

    def test_a_pilot_cannot_annotate_another_fleets_manual(self, _today):
        body = self.assert_json(
            self.post("/api/annotations/sync/", {"changes": [self.change("FM-S200", 4)]}, "P-100")
        )
        self.assertEqual(body["rejected"][0]["reason"], "The document is not available to this account.")
        self.assertFalse(Annotation.objects.exists())
        ok = self.assert_json(
            self.post("/api/annotations/sync/", {"changes": [self.change("FM-S100", 2)]}, "P-100")
        )
        self.assertEqual(ok["rejected"], [])

    def test_notes_on_a_manual_no_longer_readable_are_kept_but_not_returned(self, _today):
        self.post("/api/annotations/sync/", {"changes": [self.change("FM-S200", 4)]}, "P-200")
        # The same account ID moves to fleet 1.
        moved = {**ACCOUNTS, "P-200": {"id": "P-200", "role": "pilot", "fleet": "fleet_1"}}
        with mock.patch("documents.auth_tokens.get_account", moved.get):
            body = self.assert_json(self.post("/api/annotations/sync/", {"changes": []}, "P-200"))
        self.assertEqual(body["annotations"], [])
        self.assertEqual(Annotation.objects.count(), 1)

    def test_annotation_status_needs_a_readable_revision(self, _today):
        path = "/api/documents/FM-S200/revisions/4/annotation-status/"
        self.assertEqual(self.post(path, {"annotations": []}).status_code, 401)
        self.assertEqual(self.post(path, {"annotations": []}, "P-100").status_code, 404)
        self.assertEqual(self.post(path, {"annotations": []}, "P-200").status_code, 200)



class DeployedDefaultsTests(APITestCase):
    """The values config/settings.py gives when no environment variable is set."""

    def test_reading_requires_sign_in_and_history_is_admin_only_by_default(self):
        import os

        import config.settings as deployed

        names = ("EFB_HISTORY_ROLES", "EFB_OVERLAP_POLICY")
        if any(name in os.environ for name in names):
            self.skipTest("An access setting is overridden in this environment.")
        self.assertTrue(deployed.EFB_READING_REQUIRES_SIGN_IN)
        self.assertEqual(deployed.EFB_HISTORY_ROLES, ("admin",))
        self.assertEqual(deployed.EFB_OVERLAP_POLICY, "show-upcoming")


class ConfigurationSafetyTests(APITestCase):
    def test_no_environment_variable_can_open_reading_in_the_normal_settings(self):
        import importlib
        import os
        from unittest import mock as _mock

        import config.settings as deployed

        with _mock.patch.dict(os.environ, {"EFB_READING_REQUIRES_SIGN_IN": "0"}):
            reloaded = importlib.reload(deployed)
        try:
            self.assertTrue(reloaded.EFB_READING_REQUIRES_SIGN_IN)
            self.assertFalse(hasattr(reloaded, "EFB_FIXED_TODAY"))
        finally:
            importlib.reload(deployed)

    def test_the_browser_test_settings_fix_the_day(self):
        from django.test import override_settings

        from documents import revision_status

        with override_settings(EFB_FIXED_TODAY="2026-11-29"):
            self.assertEqual(revision_status.current_date(), date(2026, 11, 29))
