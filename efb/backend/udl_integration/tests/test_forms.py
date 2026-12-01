"""Forms (spec section 13, acceptance test 13) with a mocked admin portal."""

from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from documents.auth_backend import DemoAccount
from udl_integration import forms as rules
from udl_integration.client import UdlAuthError, UdlBadRequest, UdlNetworkError, UdlNotFound
from udl_integration.tests.factory import TempStoreMixin
from udl_integration.tests.test_sync import fleet_pilot, manager

FIELDS = [
    {"id": "f1", "label": "Flight number", "kind": "text", "required": True, "help": "", "choices": []},
    {"id": "f2", "label": "Date", "kind": "date", "required": True, "help": "", "choices": []},
    {"id": "f3", "label": "Crew informed", "kind": "yes_no", "required": False, "help": "", "choices": []},
    {"id": "f4", "label": "Fuel (kg)", "kind": "number", "required": False, "help": "", "choices": []},
    {"id": "f5", "label": "Severity", "kind": "choice", "required": True, "help": "", "choices": ["Low", "High"]},
    {"id": "f6", "label": "Details", "kind": "long_text", "required": False, "help": "Optional.", "choices": []},
]
FORM = {"id": 2, "title": "Station irregularity report", "description": "Synthetic.", "docId": None, "fields": FIELDS}
FLEET_FORM = {"id": 3, "title": "SAMPLE-200 report", "description": "", "docId": "FM-S200", "fields": FIELDS[:1]}
GOOD = {"f1": "XY123", "f2": "2026-12-02", "f3": True, "f4": 1200.5, "f5": "High", "f6": "Long text."}


class FakeFormsPortal:
    def __init__(self, forms=None):
        self.form_list = [FORM, FLEET_FORM] if forms is None else forms
        self.submissions = []
        self.submit_error = None
        self.list_error = None

    def forms(self):
        if self.list_error:
            raise self.list_error
        return self.form_list

    def submit_form(self, form_id, submitted_by, answers):
        self.submissions.append((form_id, submitted_by, answers))
        if self.submit_error:
            raise self.submit_error
        return {"id": 41, "submittedAt": "2026-12-01T15:00:00.123456Z"}


class ValidationTests(SimpleTestCase):
    def form(self):
        return rules.normalize_form(FORM)

    def test_every_field_kind_accepts_a_valid_value(self):
        cleaned, errors = rules.validate_answers(self.form(), GOOD)
        self.assertEqual(errors, {})
        self.assertEqual(cleaned, GOOD)

    def test_required_fields_and_all_errors_together(self):
        _, errors = rules.validate_answers(self.form(), {"f3": "yes", "f4": "12", "f6": 5})
        self.assertEqual(errors["f1"], [rules.REQUIRED])
        self.assertEqual(errors["f2"], [rules.REQUIRED])
        self.assertEqual(errors["f5"], [rules.REQUIRED])
        self.assertEqual(errors["f3"], [rules.CHOOSE_YES_NO])
        self.assertEqual(errors["f4"], ["Enter a number."])
        self.assertEqual(errors["f6"], ["Enter text."])

    def test_type_rules(self):
        cases = {
            "f2": ("02/12/2026", "Enter a date as YYYY-MM-DD."),
            "f5": ("Medium", rules.CHOOSE_ONE),
            "f4": (True, "Enter a number."),
            "f3": (1, rules.CHOOSE_YES_NO),
        }
        for field_id, (value, message) in cases.items():
            with self.subTest(field=field_id):
                _, errors = rules.validate_answers(self.form(), {**GOOD, field_id: value})
                self.assertEqual(errors, {field_id: [message]})
        _, errors = rules.validate_answers(self.form(), {**GOOD, "f2": "2026-02-30"})
        self.assertIn("f2", errors)
        _, errors = rules.validate_answers(self.form(), {**GOOD, "f1": "x" * (rules.MAX_TEXT + 1)})
        self.assertIn("f1", errors)

    def test_optional_blank_fields_are_left_out(self):
        cleaned, errors = rules.validate_answers(self.form(), {"f1": "XY1", "f2": "2026-12-02", "f5": "Low", "f4": None, "f6": "  "})
        self.assertEqual(errors, {})
        self.assertEqual(cleaned, {"f1": "XY1", "f2": "2026-12-02", "f5": "Low"})

    def test_body_shape_and_unknown_fields(self):
        self.assertEqual(rules.validate_answers(self.form(), ["XY1"])[1], {"answers": [rules.BODY_SHAPE]})
        _, errors = rules.validate_answers(self.form(), {**GOOD, "f99": "x"})
        self.assertEqual(errors, {"answers": ["f99 is not a field of this form."]})

    def test_malformed_forms_are_skipped(self):
        bad = [{"id": 5, "fields": [{"id": "a", "kind": "signature"}]}, {"id": "x", "fields": []},
               {"id": 6, "fields": [{"id": "c", "kind": "choice", "choices": []}]}, FORM]
        forms, skipped = rules.normalize_forms(bad)
        self.assertEqual([form["id"] for form in forms], [2])
        self.assertEqual(len(skipped), 3)

    def test_submitted_by(self):
        user = DemoAccount({"id": "P-100", "role": "pilot", "fleet": "fleet_1"})
        self.assertEqual(rules.submitted_by(user), "P-100")

        class Named:
            def get_username(self):
                return "rivera"

            def get_full_name(self):
                return "Capt. A. Rivera" + " " * 0 + "x" * 200

        self.assertEqual(len(rules.submitted_by(Named())), rules.SUBMITTED_BY_MAX)


class FormEndpointTests(TempStoreMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.portal = FakeFormsPortal()
        patcher = patch("udl_integration.views.UdlClient", return_value=self.portal)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pilot = fleet_pilot("pilot-one", "fleet_1")

    def submit(self, body, form_id=2):
        return self.client.post(f"/api/integration/forms/{form_id}/submissions/", body, format="json")

    def test_sign_in_and_enabled_integration_are_required(self):
        self.assertEqual(self.client.get("/api/integration/forms/").status_code, 401)
        self.assertEqual(self.submit({"answers": GOOD}).status_code, 401)
        self.assertEqual(self.portal.submissions, [])
        self.client.force_authenticate(self.pilot)
        with self.settings(UDL_INTEGRATION_ENABLED=False):
            self.assertEqual(self.client.get("/api/integration/forms/").status_code, 403)

    def test_list_and_detail(self):
        self.client.force_authenticate(self.pilot)
        listed = self.client.get("/api/integration/forms/").json()["forms"]
        # FM-S200 is another fleet's manual (and not installed): its form is hidden from this pilot.
        self.assertEqual([form["id"] for form in listed], [2])
        self.assertEqual([field["kind"] for field in listed[0]["fields"]], ["text", "date", "yes_no", "number", "choice", "long_text"])
        detail = self.client.get("/api/integration/forms/2/").json()
        self.assertEqual((detail["form"]["title"], detail["submittedBy"]), ("Station irregularity report", "pilot-one"))
        self.assertEqual(self.client.get("/api/integration/forms/3/").status_code, 404)
        self.client.force_authenticate(manager("boss"))
        self.assertEqual([form["id"] for form in self.client.get("/api/integration/forms/").json()["forms"]], [2, 3])

    def test_successful_submission_uses_the_signed_in_account(self):
        self.client.force_authenticate(self.pilot)
        response = self.submit({"answers": GOOD})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"formId": 2, "id": 41, "submittedAt": "2026-12-01T15:00:00.123456Z", "submittedBy": "pilot-one"})
        self.assertEqual(self.portal.submissions, [(2, "pilot-one", GOOD)])

    def test_signed_token_account_identity(self):
        self.client.force_authenticate(DemoAccount({"id": "P-100", "role": "pilot", "fleet": "fleet_1"}))
        self.assertEqual(self.submit({"answers": GOOD}).status_code, 201)
        self.assertEqual(self.portal.submissions[0][1], "P-100")

    def test_browser_supplied_submitted_by_is_refused(self):
        self.client.force_authenticate(self.pilot)
        response = self.submit({"submittedBy": "Capt. Somebody Else", "answers": GOOD})
        self.assertEqual(response.status_code, 400)
        self.assertIn("submittedBy", response.json()["error"]["details"]["fields"])
        self.assertEqual(self.portal.submissions, [])

    def test_invalid_fields_never_reach_the_portal(self):
        self.client.force_authenticate(self.pilot)
        response = self.submit({"answers": {"f2": "tomorrow", "f5": "Medium"}})
        self.assertEqual(response.status_code, 400)
        fields = response.json()["error"]["details"]["fields"]
        self.assertEqual(fields, {"f1": [rules.REQUIRED], "f2": ["Enter a date as YYYY-MM-DD."], "f5": [rules.CHOOSE_ONE]})
        self.assertEqual(self.submit({"answers": "f1=XY"}).json()["error"]["details"]["fields"], {"answers": [rules.BODY_SHAPE]})
        self.assertEqual(self.submit({"answers": GOOD, "extra": 1}).status_code, 400)
        self.assertEqual(self.portal.submissions, [])

    def test_portal_validation_errors_are_passed_through(self):
        self.client.force_authenticate(self.pilot)
        message = "This form changed while it was open. Open it again and fill it in again."
        self.portal.submit_error = UdlBadRequest("400", status=400, body={"form": [message], "f1": ["Too long."]})
        response = self.submit({"answers": GOOD})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["details"]["fields"], {"form": [message], "f1": ["Too long."]})

    def test_closed_or_unknown_form(self):
        self.client.force_authenticate(self.pilot)
        self.assertEqual(self.submit({"answers": GOOD}, form_id=9).status_code, 404)
        self.portal.submit_error = UdlNotFound("Form 2 is not open or does not exist.", status=404)
        response = self.submit({"answers": GOOD})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (404, "form_not_found"))

    def test_lost_response_is_not_retried(self):
        self.client.force_authenticate(self.pilot)
        self.portal.submit_error = UdlNetworkError("timed out")
        response = self.submit({"answers": GOOD})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "submission_outcome_unknown"))
        self.assertEqual(len(self.portal.submissions), 1)

    def test_portal_unreachable_or_refusing_token(self):
        self.client.force_authenticate(self.pilot)
        self.portal.list_error = UdlNetworkError("down")
        self.assertEqual(self.client.get("/api/integration/forms/").status_code, 503)
        self.portal.list_error = UdlAuthError("401", status=401)
        response = self.client.get("/api/integration/forms/")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("Bearer", response.content.decode())

    def test_not_configured(self):
        self.client.force_authenticate(self.pilot)
        with patch("udl_integration.views.UdlClient", side_effect=__import__("udl_integration.client", fromlist=["x"]).UdlConfigurationError("UDL_EFB_TOKEN is not set.")):
            response = self.client.get("/api/integration/forms/")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "portal_not_configured"))

    def test_submit_form_client_is_never_retried(self):
        from udl_integration.tests.test_client import client, http_error

        portal, opener = client(http_error(503, {}), (201, {"id": 1, "submittedAt": "x"}), retries=3)
        with self.assertRaises(Exception):
            portal.submit_form(2, "pilot-one", GOOD)
        self.assertEqual(len(opener.requests), 1)
