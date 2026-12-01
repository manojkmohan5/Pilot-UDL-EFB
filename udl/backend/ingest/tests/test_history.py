"""T7: GET /api/ingest/uploads/ lists browser and Oxygen uploads, newest first, by department."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.models import ApiToken, Revision
from ingest.tests.test_check import wom_rev8_meta
from ingest.tests.test_upload import WOM8, upload

pytestmark = pytest.mark.django_db
URL = "/api/ingest/uploads/"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def seen(client) -> list[tuple[str, int, str]]:
    return [(r["doc_id"], r["number"], r["source"]) for r in client.get(URL).json()["uploads"]]


def test_uploads_are_listed_newest_first_for_their_department(sample_set, client_as, data_dir):
    wom8 = (data_dir / "team-test" / WOM8).read_bytes()
    assert upload(client_as("dana.brooks"), (WOM8, wom8)).json()[0]["ok"]
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    oxygen = APIClient()
    oxygen.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    rev9 = wom8.replace(b"<revision>8</revision>", b"<revision>9</revision>", 1)  # one number per revision is a database rule
    assert oxygen.post("/api/ingest/publish/", rev9, content_type="application/xml").status_code == 201

    expected = [("WOM", 9, "oxygen"), ("WOM", 8, "upload")]
    assert seen(client_as("dana.brooks")) == expected
    assert seen(client_as("priya.nair")) == expected  # every department's; client and team revisions are not uploads
    assert ("WOM", 9, "oxygen") not in seen(client_as("alex.rivera"))  # Flight Standards
    first = client_as("dana.brooks").get(URL).json()["uploads"][0]
    assert first["author"] is None and first["state"] == "draft"  # a machine is not a person


def test_the_list_says_who_may_upload(sample_set, client_as):
    assert client_as("dana.brooks").get(URL).json()["can_upload"] == {"ok": True, "why": ""}
    assert client_as("jordan.chen").get(URL).json()["can_upload"] == {
        "ok": False, "why": "Only document owners and administrators can upload revisions.",
    }


@pytest.mark.parametrize("limit", ["0", "201", "ten", "9999999"])
def test_a_bad_limit_names_the_field(sample_set, client_as, limit):
    response = client_as("priya.nair").get(URL, {"limit": limit})
    assert response.status_code == 400 and response.json() == {"limit": ["Give limit as a whole number from 1 to 200."]}


def test_signed_in_people_only(sample_set):
    assert APIClient().get(URL).status_code == 403


def test_an_upload_into_another_department_is_in_the_uploaders_list(sample_set, client_as, data_dir):
    """Dana creates a new document whose <owner> is Flight Standards: it is Flight Standards',
    and it is still in Dana's list."""
    xml = wom_rev8_meta(data_dir, docId="WOM-FS", owner="Sample Flight Standards")
    assert upload(client_as("dana.brooks"), ("WOM-FS_Rev8.xml", xml)).json()[0]["ok"]
    assert ("WOM-FS", 8, "upload") in seen(client_as("dana.brooks"))
    assert ("WOM-FS", 8, "upload") in seen(client_as("alex.rivera"))


def test_limit_caps_the_list(sample_set, client_as, data_dir):
    dana = client_as("dana.brooks")
    assert upload(dana, (WOM8, (data_dir / "team-test" / WOM8).read_bytes())).json()[0]["ok"]
    assert upload(dana, ("WOM-B_Rev8.xml", wom_rev8_meta(data_dir, docId="WOM-B"))).json()[0]["ok"]
    assert [r["doc_id"] for r in dana.get(URL, {"limit": "1"}).json()["uploads"]] == ["WOM-B"]


def test_released_uploads_cost_no_query_each(sample_set, client_as, data_dir):
    """The state of a released revision depends on the revision in force: read once for the page."""
    priya = client_as("priya.nair")
    for doc_id in ("WOM-B", "WOM-C", "WOM-D"):
        assert upload(priya, (f"{doc_id}_Rev8.xml", wom_rev8_meta(data_dir, docId=doc_id))).json()[0]["ok"]
    Revision.objects.filter(source=Revision.Source.UPLOAD).update(status=Revision.Status.RELEASED)
    with CaptureQueriesContext(connection) as one:
        assert len(priya.get(URL, {"limit": "1"}).json()["uploads"]) == 1
    with CaptureQueriesContext(connection) as three:
        body = priya.get(URL, {"limit": "3"}).json()["uploads"]
    assert len(three) == len(one)
    assert {r["state"] for r in body} == {"scheduled"}  # effective 2026-12-15, after TEST_TODAY
