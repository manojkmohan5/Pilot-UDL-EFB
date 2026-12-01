"""Demo access: the sample accounts reach a device only after it gives the invitation code, once."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core.demo import COOKIE
from core.samples import sample_password

pytestmark = pytest.mark.django_db

CODE = "$SAMPLE_INVITE_CODE$"
WRONG = "That code is not right. Check it with the demonstration host, then try again."


@pytest.fixture(autouse=True)
def invite(settings, users):
    """The sample accounts exist and the server has an invitation code; no earlier attempt counts."""
    settings.DEMO_INVITE_CODE = CODE
    cache.clear()  # the rate limit remembers attempts in the cache
    yield
    cache.clear()


def unlock(client: APIClient, code: str):
    return client.post("/api/auth/demo/unlock/", {"code": code}, format="json")


def test_a_new_device_sees_no_accounts_and_no_password():
    r = APIClient().get("/api/auth/demo/")
    assert r.status_code == 200 and r.json() == {"unlocked": False, "invite": True}
    assert r["Cache-Control"] == "no-store"


def test_the_right_code_unlocks_the_device_once_and_for_good():
    device = APIClient()
    r = unlock(device, CODE)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["unlocked"] is True and body["password"] == sample_password()
    assert [(a["username"], a["role"], a["role_label"]) for a in body["accounts"]] == [
        ("alex.rivera", "owner", "Document owner"),
        ("dana.brooks", "owner", "Document owner"),
        ("jordan.chen", "reviewer", "Reviewer"),
        ("sam.okafor", "approver", "Approver"),
        ("priya.nair", "admin", "Administrator"),
    ]
    assert body["accounts"][0]["name"] == "Alex Rivera"
    cookie = r.cookies[COOKIE]
    assert cookie["httponly"] and cookie["samesite"] == "Lax" and int(cookie["max-age"]) == 365 * 24 * 60 * 60
    assert r["Cache-Control"] == "no-store"
    # Every later visit from this device: the accounts at once, no code asked.
    later = device.get("/api/auth/demo/").json()
    assert later == body


def test_a_wrong_or_missing_code_names_the_field_and_unlocks_nothing():
    device = APIClient()
    for code in ("SAMPLE_INVITE_CODE", "$sample_invite_code$", f" {CODE}x"):
        r = unlock(device, code)
        assert r.status_code == 400 and r.json() == {"code": [WRONG]}, code
        assert COOKIE not in r.cookies
    for body in ({}, {"code": ""}, {"code": "   "}):
        r = device.post("/api/auth/demo/unlock/", body, format="json")
        assert r.status_code == 400 and r.json()["code"] == ["Enter the invitation code from the demonstration host."], body
    assert device.get("/api/auth/demo/").json() == {"unlocked": False, "invite": True}


def test_spaces_around_a_pasted_code_do_not_matter():
    assert unlock(APIClient(), f"  {CODE}\n").status_code == 200


def test_a_forged_or_old_mark_is_not_enough(settings):
    forged = APIClient()
    forged.cookies[COOKIE] = "1"
    assert forged.get("/api/auth/demo/").json() == {"unlocked": False, "invite": True}

    device = APIClient()
    unlock(device, CODE)
    settings.DEMO_INVITE_CODE = "A-NEW-CODE"  # the host changes the code: every device is asked again
    assert device.get("/api/auth/demo/").json() == {"unlocked": False, "invite": True}


def test_no_code_on_the_server_means_no_demo_access(settings):
    settings.DEMO_INVITE_CODE = ""
    r = unlock(APIClient(), "")
    assert r.status_code == 400
    r = unlock(APIClient(), "anything")
    assert r.status_code == 400 and r.json() == {"code": ["Demo access is closed. Ask the demonstration host."]}
    assert APIClient().get("/api/auth/demo/").json() == {"unlocked": False, "invite": False}


def test_guessing_is_rate_limited():
    device = APIClient()
    statuses = [unlock(device, f"guess-{n}").status_code for n in range(12)]
    assert statuses[:10] == [400] * 10 and statuses[10:] == [429, 429]
    assert unlock(device, CODE).status_code == 429  # even the right code waits its turn
