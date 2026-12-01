"""Fillable forms sent to named recipients (the stakeholder's question 14): building a form,
filling it in, the inbox, handling, and pilot apps sending one for a pilot."""
from io import StringIO

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from core.audit import Action
from core.models import ApiToken, AuditEvent, User
from forms.models import Form, Recipient, Submission

pytestmark = pytest.mark.django_db
URL = "/api/forms/"

FIELDS = [
    {"label": "Station", "kind": "text", "required": True, "help": "For example Sample Station S01."},
    {"label": "Date of the event", "kind": "date", "required": True},
    {"label": "Fuel on board (kg)", "kind": "number"},
    {"label": "Kind of problem", "kind": "choice", "required": True, "choices": ["Ground handling", "Fuel", "Other"]},
    {"label": "Affects safety", "kind": "yes_no"},
    {"label": "What happened", "kind": "long_text", "required": True},
]
ANSWERS = {"f1": "Sample Station S01", "f2": "2026-11-16", "f3": "1250.5", "f4": "Fuel", "f5": True, "f6": "The fuel truck arrived late."}


@pytest.fixture
def made(sample_set, users, client_as):
    """A form created by dana.brooks (a document owner), sent to alex.rivera and priya.nair."""
    body = {
        "title": "Station irregularity report", "description": "Report a problem at a station.", "document": "WOM",
        "fields": FIELDS, "recipients": [users["alex.rivera"].pk, users["priya.nair"].pk],
    }
    r = client_as("dana.brooks").post(URL, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def send(client, form: dict, answers=ANSWERS):
    return client.post(f"{URL}{form['id']}/submit/", {"answers": answers}, format="json")


def test_an_owner_creates_a_form_and_its_fields_get_ids(made):
    assert [f["id"] for f in made["fields"]] == ["f1", "f2", "f3", "f4", "f5", "f6"]
    assert made["fields"][3]["choices"] == ["Ground handling", "Fuel", "Other"] and made["fields"][2]["required"] is False
    assert [r["name"] for r in made["recipients"]] == ["Alex Rivera", "Priya Nair"]
    assert made["document"] == {"doc_id": "WOM", "title": "Sample Worldwide Operations Manual"} and made["is_open"] is True
    event = AuditEvent.objects.get(action=Action.FORM_CREATED)
    assert (event.actor.username, event.doc_id, event.detail) == ("dana.brooks", "WOM", "Station irregularity report, sent to Alex Rivera and Priya Nair")


def test_only_owners_and_administrators_create_forms(sample_set, users, client_as):
    jordan = client_as("jordan.chen")  # a reviewer
    r = jordan.post(URL, {"title": "X", "fields": FIELDS, "recipients": [users["alex.rivera"].pk]}, format="json")
    assert r.status_code == 403 and r.json()["detail"] == "Only document owners and administrators can create forms."
    assert jordan.get(URL).json()["can_create"] == {"ok": False, "why": "Only document owners and administrators can create forms."}
    assert client_as("priya.nair").get(URL).json()["can_create"]["ok"] is True


@pytest.mark.parametrize("change, field, message", [
    ({"title": "  "}, "title", "Give the form a title, for example Station irregularity report."),
    ({"fields": []}, "fields", "Add at least one field."),
    ({"fields": [{"label": "", "kind": "text"}]}, "fields", "Field 1: give it a label, for example Flight number."),
    ({"fields": [{"label": "Station", "kind": "colour"}]}, "fields",
     "Field 1 (Station): choose what it takes: short text, long text, number, date, one of a list, yes or no."),
    ({"fields": [{"label": "Kind", "kind": "choice", "choices": ["Only one"]}]}, "fields", "Field 1 (Kind): give at least 2 choices, one on each line."),
    ({"recipients": []}, "recipients", "Choose at least one person to send the form to."),
    ({"recipients": [999999]}, "recipients", "Choose people whose accounts are active."),
    ({"document": "NOPE"}, "document", "Choose a document from the library, or none."),
    ({"colour": "blue"}, "colour", "colour is not part of a form. Send any of title, description, document, fields, recipients, is_open."),
])
def test_a_form_that_cannot_be_built_says_how_to_fix_it(sample_set, users, client_as, change, field, message):
    body = {"title": "Station irregularity report", "fields": FIELDS, "recipients": [users["alex.rivera"].pk], **change}
    r = client_as("dana.brooks").post(URL, body, format="json")
    assert r.status_code == 400 and r.json() == {field: [message]}
    assert not Form.objects.exists()


def test_every_problem_with_a_form_is_reported_at_once(sample_set, users, client_as):
    body = {"title": "", "document": "NOPE", "fields": [{"label": "", "kind": "text"}], "recipients": []}
    r = client_as("dana.brooks").post(URL, body, format="json")
    assert r.status_code == 400 and r.json() == {
        "title": ["Give the form a title, for example Station irregularity report."],
        "document": ["Choose a document from the library, or none."],
        "fields": ["Field 1: give it a label, for example Flight number."],
        "recipients": ["Choose at least one person to send the form to."],
    }
    assert not Form.objects.exists()


def test_filling_in_a_form_sends_it_to_its_recipients(made, client_as):
    r = send(client_as("sam.okafor"), made)
    assert r.status_code == 201, r.json()
    sent = r.json()
    assert sent["answers"] == {"f1": "Sample Station S01", "f2": "2026-11-16", "f3": 1250.5, "f4": "Fuel", "f5": True,
                               "f6": "The fuel truck arrived late."}
    assert (sent["submitted_by"], sent["read"], sent["handled"]) == ("Sam Okafor", None, None)
    assert [r["name"] for r in sent["recipients"]] == ["Alex Rivera", "Priya Nair"]
    assert Recipient.objects.filter(submission_id=sent["id"]).count() == 2
    event = AuditEvent.objects.get(action=Action.FORM_SUBMITTED)
    assert event.detail == "Station irregularity report, sent to Alex Rivera and Priya Nair"  # never the answers


def test_answers_are_checked_field_by_field(made, client_as):
    bad = {"f1": "", "f2": "16/11/2026", "f3": "lots", "f4": "Snow", "f5": "yes", "f6": "x" * 4001}
    r = send(client_as("sam.okafor"), made, bad)
    assert r.status_code == 400
    assert r.json() == {
        "f1": ["Station: required. Fill it in."],
        "f2": ["Date of the event: enter a date such as 2026-11-16."],
        "f3": ["Fuel on board (kg): enter a number, for example 12 or 12.5."],
        "f4": ["Kind of problem: choose one of: Ground handling, Fuel, Other."],
        "f5": ["Affects safety: choose yes or no."],
        "f6": ["What happened: shorten it to 4000 characters or fewer."],
    }
    left_empty = send(client_as("sam.okafor"), made, {**ANSWERS, "f4": ""})
    assert left_empty.json() == {"f4": ["Kind of problem: required. Choose one."]}
    stale = send(client_as("sam.okafor"), made, {**ANSWERS, "f99": "x"})
    assert stale.json() == {"answers": ["This form changed while it was open. Open it again and fill it in again."]}
    optional_left_out = send(client_as("sam.okafor"), made, {k: v for k, v in ANSWERS.items() if k not in ("f3", "f5")})
    assert optional_left_out.status_code == 201 and set(optional_left_out.json()["answers"]) == {"f1", "f2", "f4", "f6"}


def test_the_inbox_shows_what_is_new_and_opening_marks_it_read(made, client_as):
    sent = send(client_as("sam.okafor"), made).json()
    alex = client_as("alex.rivera")
    inbox = alex.get(f"{URL}inbox/").json()
    assert inbox["unread"] == 1 and [s["id"] for s in inbox["received"]] == [sent["id"]] and inbox["sent"] == []
    assert inbox["received"][0]["read"] is False and "answers" not in inbox["received"][0]
    assert alex.get(f"{URL}unread/").json() == {"unread": 1}
    opened = alex.get(f"{URL}submissions/{sent['id']}/").json()
    assert opened["answers"]["f6"] == "The fuel truck arrived late." and opened["read"] is True
    assert alex.get(f"{URL}unread/").json() == {"unread": 0}
    assert client_as("priya.nair").get(f"{URL}unread/").json() == {"unread": 1}  # each recipient reads it for themselves
    assert [s["id"] for s in client_as("sam.okafor").get(f"{URL}inbox/").json()["sent"]] == [sent["id"]]


def test_only_the_sender_and_recipients_read_a_form_that_was_sent(made, client_as):
    sent = send(client_as("sam.okafor"), made).json()
    for username in ("jordan.chen", "dana.brooks"):  # dana created the form but is not a recipient
        r = client_as(username).get(f"{URL}submissions/{sent['id']}/")
        assert r.status_code == 404 and r.json()["detail"] == f"There is no form {sent['id']} sent by you or to you."
    assert client_as("sam.okafor").get(f"{URL}submissions/{sent['id']}/").status_code == 200


def test_a_recipient_marks_it_handled_once_with_a_note(made, client_as):
    sent = send(client_as("sam.okafor"), made).json()
    refused = client_as("sam.okafor").post(f"{URL}submissions/{sent['id']}/handle/", {}, format="json")
    assert refused.status_code == 403 and refused.json()["detail"] == "Only the people this form was sent to can mark it handled."
    done = client_as("priya.nair").post(f"{URL}submissions/{sent['id']}/handle/", {"note": "Spoke to the fuel supplier."}, format="json").json()
    assert (done["handled"]["by"], done["handled"]["note"]) == ("Priya Nair", "Spoke to the fuel supplier.")
    assert client_as("sam.okafor").get(f"{URL}submissions/{sent['id']}/").json()["handled"]["note"] == "Spoke to the fuel supplier."
    again = client_as("alex.rivera").post(f"{URL}submissions/{sent['id']}/handle/", {}, format="json")
    assert again.status_code == 403 and again.json()["detail"] == "This form is already marked handled."
    event = AuditEvent.objects.get(action=Action.FORM_HANDLED)
    assert event.detail == "Station irregularity report from Sam Okafor, with a note"  # never the note itself


def test_only_its_creator_or_an_administrator_changes_a_form_and_what_was_sent_keeps_its_fields(made, client_as):
    url = f"{URL}{made['id']}/"
    sent = send(client_as("sam.okafor"), made).json()
    refused = client_as("alex.rivera").patch(url, {"title": "Renamed"}, format="json")
    assert refused.status_code == 403 and refused.json()["detail"] == "Only the person who created this form or an administrator can change it."
    fewer = [made["fields"][0], {"label": "Remarks", "kind": "long_text"}]
    changed = client_as("dana.brooks").patch(url, {"fields": fewer}, format="json").json()
    assert [f["id"] for f in changed["fields"]] == ["f1", "f7"]  # f1 keeps its id; a new field takes the next free one
    assert len(client_as("alex.rivera").get(f"{URL}submissions/{sent['id']}/").json()["fields"]) == 6  # as it was sent
    closed = client_as("priya.nair").patch(url, {"is_open": False}, format="json").json()  # an administrator
    assert closed["is_open"] is False and closed["can"]["fill"] == {"ok": False, "why": "This form is closed, so it takes no more submissions."}
    assert send(client_as("sam.okafor"), made, {"f1": "S01"}).status_code == 404  # closed: shown only to who may change it
    assert client_as("sam.okafor").get(URL).json()["forms"] == []
    assert [f["id"] for f in client_as("dana.brooks").get(URL).json()["forms"]] == [made["id"]]
    details = [e.detail for e in AuditEvent.objects.filter(action=Action.FORM_UPDATED).order_by("id")]
    assert details == ["Station irregularity report: fields changed (2 now)", "Station irregularity report: closed"]


def test_a_manual_lists_its_forms(made, client_as):
    assert [f["title"] for f in client_as("jordan.chen").get(URL, {"doc": "WOM"}).json()["forms"]] == ["Station irregularity report"]
    assert client_as("jordan.chen").get(URL, {"doc": "FOM"}).json()["forms"] == []


def test_a_pilot_app_lists_open_forms_and_sends_one_for_a_pilot(made, client_as):
    _, key = ApiToken.issue("Pilot EFB forms test", ApiToken.Kind.EFB)
    app = APIClient()
    app.credentials(HTTP_AUTHORIZATION=f"Bearer {key}")
    [form] = app.get("/api/public/forms/").json()
    assert (form["id"], form["docId"], [f["id"] for f in form["fields"]]) == (made["id"], "WOM", ["f1", "f2", "f3", "f4", "f5", "f6"])
    r = app.post(f"/api/public/forms/{made['id']}/submissions/", {"submittedBy": "Capt. J. Doe (12345)", "answers": ANSWERS}, format="json")
    assert r.status_code == 201 and set(r.json()) == {"id", "submittedAt"} and r.json()["submittedAt"].endswith("Z")
    received = client_as("alex.rivera").get(f"{URL}inbox/").json()["received"][0]
    assert (received["submitted_by"], received["via"]) == ("Capt. J. Doe (12345)", "Pilot EFB forms test")
    assert AuditEvent.objects.get(action=Action.FORM_SUBMITTED).detail.endswith("(via Pilot EFB forms test, pilot app)")
    nameless = app.post(f"/api/public/forms/{made['id']}/submissions/", {"answers": ANSWERS}, format="json")
    assert nameless.status_code == 400 and nameless.json() == {
        "submittedBy": ["Give submittedBy: the name of the pilot who filled in the form, for example Capt. A. Rivera (employee 12345)."]
    }
    person = client_as("sam.okafor").post(f"/api/public/forms/{made['id']}/submissions/", {"submittedBy": "x", "answers": ANSWERS}, format="json")
    assert person.status_code == 403  # people send forms in UDL itself; this route is for pilot apps
    assert app.post("/api/public/forms/999999/submissions/", {"submittedBy": "x", "answers": {}}, format="json").status_code == 404


def test_a_form_whose_recipients_are_all_disabled_cannot_be_sent(made, client_as, users):
    User.objects.filter(pk__in=[users["alex.rivera"].pk, users["priya.nair"].pk]).update(is_active=False)
    r = send(client_as("sam.okafor"), made)
    assert r.status_code == 400 and r.json()["recipients"][0].startswith("Nobody can receive this form")
    assert not Submission.objects.exists()


def test_the_sample_forms_command_is_safe_to_run_again(sample_set, users):
    out = StringIO()
    call_command("seed_sample_forms", stdout=out)
    call_command("seed_sample_forms", stdout=out)
    assert sorted(Form.objects.values_list("title", flat=True)) == ["Manual feedback", "Station irregularity report"]
    assert "Manual feedback: already there" in out.getvalue()
    feedback = Form.objects.get(title="Manual feedback")
    assert feedback.document.doc_id == "FOM" and [u.username for u in feedback.recipients.all()] == ["alex.rivera"]
