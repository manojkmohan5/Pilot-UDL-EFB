"""T5: document details and the topic SSI marking."""
import pytest
from django.conf import settings

from core.models import AuditEvent, Document, Node, Revision
from core.samples import load_xml

pytestmark = pytest.mark.django_db

DETAILS = "/api/library/documents/FM-S100/details/"


def _audit(action: str):
    return AuditEvent.objects.filter(action=action)


def test_only_the_owner_contact_or_an_admin_may_change_details(sample_set, client_as):
    refused = client_as("dana.brooks").patch(DETAILS, {"tags": ["Weather"]}, format="json")
    department = Document.objects.get(doc_id="FM-S100").owner_department
    assert refused.status_code == 403
    assert refused.json()["detail"] == f"Only the owner contact for {department} or an administrator can change these details."
    assert client_as("priya.nair").patch(DETAILS, {"ssi": False}, format="json").status_code == 200


def test_change_list_goes_to_the_audit_trail_once(sample_set, client_as):
    client = client_as("alex.rivera")
    document = Document.objects.get(doc_id="FM-S100")
    assert document.review_cycle == "12 months" and "Weather" not in document.tags
    before = _audit("Details updated").count()
    body = {"review_cycle": "24 months", "tags": [*document.tags, "  Weather ", "weather"]}
    first = client.patch(DETAILS, body, format="json").json()
    assert first["changed"] is True and first["document"]["review_cycle"] == "24 months"
    assert first["changes"] == ["Review cycle: 12 months → 24 months", "Tags added: Weather"]
    assert first["document"]["tags"] == [*document.tags, "Weather"]
    event = _audit("Details updated").latest("id")
    assert event.detail == "Review cycle: 12 months → 24 months; Tags added: Weather"
    assert event.actor.username == "alex.rivera" and event.doc_id == "FM-S100"
    second = client.patch(DETAILS, body, format="json").json()
    assert second["changes"] == [] and second["changed"] is False and _audit("Details updated").count() == before + 1


def test_every_field_is_described_in_the_change_list(sample_set, client_as, users):
    document = Document.objects.get(doc_id="FM-S100")
    body = {"next_review": "2027-09-01", "owner_contact": users["dana.brooks"].pk, "ssi": not document.ssi, "tags": document.tags[1:], "review_cycle": ""}
    data = client_as("alex.rivera").patch(DETAILS, body, format="json").json()
    assert data["document"]["owner_contact"]["username"] == "dana.brooks" and data["document"]["ssi"] is not document.ssi
    assert _audit("Details updated").latest("id").detail == (
        f"Review cycle: 12 months → not set; Next review: {document.next_review or 'not set'} → 2027-09-01; "
        f"Owner contact: Alex Rivera → Dana Brooks; {'SSI marking removed' if document.ssi else 'Marked SSI'}; Tags removed: {document.tags[0]}"
    )


def test_invalid_values_name_the_field(sample_set, client_as):
    client = client_as("alex.rivera")
    cases = {
        "review_cycle": "18 months", "next_review": "next spring", "owner_contact": 999999, "ssi": "yes",
        "tags": ["x" * 61],
    }
    for field, value in cases.items():
        response = client.patch(DETAILS, {field: value}, format="json")
        assert response.status_code == 400 and list(response.json()) == [field], field
    assert list(client.patch(DETAILS, {"tags": [f"Tag {i}" for i in range(21)]}, format="json").json()) == ["tags"]
    assert client.patch("/api/library/documents/NOPE/details/", {"ssi": True}, format="json").status_code == 404


def test_unknown_fields_and_loose_dates_name_the_field(sample_set, client_as):
    alex = client_as("alex.rivera")
    assert list(alex.patch("/api/library/documents/FM-S100/details/", {"reviewcycle": "6 months"}, format="json").json()) == ["reviewcycle"]
    assert list(alex.patch("/api/library/documents/FM-S100/details/", {"next_review": "20270901"}, format="json").json()) == ["next_review"]


def test_a_huge_tag_list_is_refused_at_once(sample_set, client_as):
    import time

    start = time.perf_counter()
    r = client_as("alex.rivera").patch("/api/library/documents/FM-S100/details/", {"tags": [f"Tag {i}" for i in range(50_000)]}, format="json")
    assert r.status_code == 400 and list(r.json()) == ["tags"] and time.perf_counter() - start < 5


def test_owner_contact_must_be_a_user_id_not_true(sample_set, client_as):
    r = client_as("alex.rivera").patch("/api/library/documents/FM-S100/details/", {"owner_contact": True}, format="json")
    assert r.status_code == 400 and "owner_contact" in r.json()


def test_topic_ssi_marking_on_a_draft_only(sample_set, client_as, users):
    released = Revision.objects.get(document__doc_id="FM-S100", number=2)
    refused = client_as("alex.rivera").patch(f"/api/library/revisions/{released.pk}/topics/fm100-t0098/", {"ssi": True}, format="json")
    assert refused.status_code == 403 and "only be changed while the revision is a draft" in refused.json()["detail"]

    draft = load_xml(settings.SAMPLE_DATA_DIR / "team-test" / "WOM_Rev8_team-test.xml", status="draft", source="upload", author=users["dana.brooks"])
    topic = draft.nodes.filter(kind=Node.Kind.TOPIC).first()
    url = f"/api/library/revisions/{draft.pk}/topics/{topic.node_id}/"
    assert draft.content_version == 1
    assert client_as("alex.rivera").patch(url, {"ssi": True}, format="json").status_code == 403

    dana = client_as("dana.brooks")
    assert list(dana.patch(url, {"ssi": "true"}, format="json").json()) == ["ssi"]
    marked = dana.patch(url, {"ssi": True}, format="json").json()
    topic.refresh_from_db(); draft.refresh_from_db()
    assert marked["changed"] is True and topic.ssi is True and draft.content_version == marked["content_version"] == 2
    event = _audit("Topic updated").latest("id")
    assert event.detail == f"{topic.node_id}: Marked SSI" and event.node_id == topic.node_id and event.revision_number == 8
    again = dana.patch(url, {"ssi": True}, format="json").json()
    draft.refresh_from_db()
    assert again["changed"] is False and draft.content_version == 2 and _audit("Topic updated").filter(node_id=topic.node_id).count() == 1
    assert dana.patch(url, {"ssi": False}, format="json").json()["content_version"] == 3
    assert _audit("Topic updated").latest("id").detail == f"{topic.node_id}: SSI marking removed"
    assert dana.patch(f"/api/library/revisions/{draft.pk}/topics/nope-t1/", {"ssi": True}, format="json").status_code == 404


# The publish priority: how pilot apps download a document's new revisions


def test_documents_download_automatically_until_an_administrator_says_otherwise(sample_set, client_as):
    assert {d["pilot_download"] for d in client_as("alex.rivera").get("/api/documents/").json()} == {"automatic"}
    admin = client_as("priya.nair")
    data = admin.patch(DETAILS, {"pilot_download": "user"}, format="json").json()
    assert data["changed"] is True and data["changes"] == ["Pilot app download: Automatic → User download"]
    assert data["document"]["pilot_download"] == "user"
    assert Document.objects.get(doc_id="FM-S100").pilot_download == Document.PilotDownload.USER
    event = _audit("Details updated").latest("id")
    assert (event.detail, event.actor.username, event.doc_id) == ("Pilot app download: Automatic → User download", "priya.nair", "FM-S100")
    back = admin.patch(DETAILS, {"pilot_download": "automatic"}, format="json").json()
    assert back["changes"] == ["Pilot app download: User download → Automatic"]


def test_only_administrators_choose_how_pilot_apps_download(sample_set, client_as):
    alex = client_as("alex.rivera")  # FM-S100's owner contact: may change its other details
    refused = alex.patch(DETAILS, {"pilot_download": "user", "tags": ["Weather"]}, format="json")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only administrators can choose how pilot apps download a document."
    document = Document.objects.get(doc_id="FM-S100")
    assert document.pilot_download == "automatic" and "Weather" not in document.tags  # nothing was saved
    assert alex.patch(DETAILS, {"pilot_download": "automatic"}, format="json").json()["changed"] is False  # unchanged
    assert client_as("sam.okafor").patch(DETAILS, {"pilot_download": "user"}, format="json").status_code == 403


def test_a_download_setting_other_than_automatic_or_user_is_refused(sample_set, client_as):
    admin = client_as("priya.nair")
    for value in ("sometimes", "", None, True, ["user"]):
        response = admin.patch(DETAILS, {"pilot_download": value}, format="json")
        assert response.status_code == 400, value
        assert response.json() == {"pilot_download": ["Choose automatic or user for pilot_download."]}, value
