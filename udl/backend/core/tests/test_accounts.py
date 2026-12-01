"""The super admin: everything an administrator may do, plus accounts and demo access."""
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from conftest import TEST_PASSWORD
from core import permissions
from core.audit import Action
from core.demo import COOKIE
from core.models import AuditEvent, DemoAccess, User

pytestmark = pytest.mark.django_db

STRONG = "Long-enough-pass-2026"


@pytest.fixture(autouse=True)
def fresh_limits():
    cache.clear()  # sign-in and invitation attempts are rate-limited in the cache
    yield
    cache.clear()


@pytest.fixture
def boss(users):
    """The super admin, signed in."""
    user = User.objects.create_user("super.admin", password=TEST_PASSWORD, first_name="Super", last_name="Admin",
                                    role=User.Role.SUPERADMIN, is_staff=True, is_superuser=True,
                                    ssi_cleared=True)
    client = APIClient()
    client.force_authenticate(user)
    client.user = user
    return client


def new_account(client, **over):
    body = {"username": "maria.lopez", "first_name": "Maria", "last_name": "Lopez", "role": "reviewer",
            "department": "Sample Flight Standards", "password": STRONG, **over}
    return client.post("/api/accounts/", body, format="json")


def sign_in(username: str, password: str):
    return APIClient().post("/api/auth/login/", {"username": username, "password": password}, format="json")


def test_only_the_super_admin_manages_accounts_and_demo_access(client_as, boss):
    refusal = "Only the super admin can manage accounts and demo access."
    for username in ("alex.rivera", "jordan.chen", "sam.okafor", "priya.nair"):  # owner, reviewer, approver, admin
        client = client_as(username)
        for r in (
            client.get("/api/accounts/"),
            new_account(client),
            client.patch(f"/api/accounts/{boss.user.pk}/", {"role": "owner"}, format="json"),
            client.post(f"/api/accounts/{boss.user.pk}/password/", {"password": STRONG}, format="json"),
            client.get("/api/demo-access/"),
            client.put("/api/demo-access/", {"mode": "open"}, format="json"),
        ):
            assert r.status_code == 403 and r.json()["detail"] == refusal, username
    assert APIClient().get("/api/accounts/").status_code == 403  # signed out
    assert not User.objects.filter(username="maria.lopez").exists()
    assert boss.get("/api/accounts/").status_code == 200


def test_the_super_admin_may_do_everything_an_administrator_may(boss):
    me = boss.user
    assert me.is_admin_role
    for check in (permissions.can_upload, permissions.can_see_consumers, permissions.can_pick_up, permissions.can_manage_consumers):
        assert check(me).ok, check.__name__
    assert permissions.can_manage_accounts(me).ok


def test_the_accounts_list(boss):
    body = boss.get("/api/accounts/").json()
    usernames = [a["username"] for a in body["accounts"]]
    assert usernames == sorted(usernames) and "super.admin" in usernames and "priya.nair" in usernames
    mine = next(a for a in body["accounts"] if a["username"] == "super.admin")
    assert mine["is_you"] is True and mine["role_label"] == "Super admin" and mine["is_active"] is True
    assert {"value": "superadmin", "label": "Super admin"} in body["roles"]
    assert "Sample Flight Standards" in body["departments"]


def test_the_super_admin_creates_an_account_that_can_sign_in(boss):
    r = new_account(boss, username="  Maria.Lopez ")
    assert r.status_code == 201, r.json()
    created = r.json()
    assert (created["username"], created["name"], created["role_label"], created["is_active"]) == ("maria.lopez", "Maria Lopez", "Reviewer", True)
    user = User.objects.get(username="maria.lopez")
    assert not user.is_staff and not user.is_superuser  # only administrators open the Django admin
    event = AuditEvent.objects.select_related("actor").get(action=Action.ACCOUNT_CREATED)
    assert (event.detail, event.actor.username) == ("maria.lopez, Reviewer", "super.admin")
    signed_in = sign_in("maria.lopez", STRONG)
    assert signed_in.status_code == 200 and signed_in.json()["user"]["role"] == "reviewer"

    admin = new_account(boss, username="new.admin", role="admin")
    assert admin.status_code == 201
    assert User.objects.get(username="new.admin").is_staff


@pytest.mark.parametrize(
    "over, field, message",
    [
        ({"username": "x"}, "username", "Use 3 to 50 lowercase letters"),
        ({"username": "bad name!"}, "username", "Use 3 to 50 lowercase letters"),
        ({"username": "JORDAN.CHEN"}, "username", "jordan.chen is already taken. Choose another user ID."),
        ({"first_name": " "}, "first_name", "Give the person's first name."),
        ({"role": "pilot"}, "role", "Choose one of the roles in the list."),
        ({"password": "short-1"}, "password", "This password is too short."),
        ({"password": "password1234"}, "password", "This password is too common."),
        ({"password": "maria.lopez.1"}, "password", "The password is too similar to the username."),
    ],
)
def test_a_new_account_that_breaks_a_rule_names_the_field_and_says_how_to_fix_it(boss, over, field, message):
    r = new_account(boss, **over)
    assert r.status_code == 400 and r.json()[field][0].startswith(message), r.json()
    assert not AuditEvent.objects.filter(action=Action.ACCOUNT_CREATED).exists()


def test_the_super_admin_changes_a_role_and_disables_and_enables_an_account(boss):
    jordan = User.objects.get(username="jordan.chen")
    r = boss.patch(f"/api/accounts/{jordan.pk}/", {"role": "admin", "department": "Content systems"}, format="json")
    assert r.status_code == 200 and r.json()["role_label"] == "Administrator"
    jordan.refresh_from_db()
    assert jordan.role == "admin" and jordan.is_staff and jordan.department == "Content systems"
    assert AuditEvent.objects.get(action=Action.ACCOUNT_UPDATED).detail == "jordan.chen: department changed; role changed from Reviewer to Administrator"

    assert boss.patch(f"/api/accounts/{jordan.pk}/", {"is_active": False}, format="json").json()["is_active"] is False
    assert sign_in("jordan.chen", TEST_PASSWORD).status_code == 400  # a disabled account cannot sign in
    assert boss.patch(f"/api/accounts/{jordan.pk}/", {"is_active": True}, format="json").json()["is_active"] is True
    assert sign_in("jordan.chen", TEST_PASSWORD).status_code == 200
    assert [e.action for e in AuditEvent.objects.filter(action__in=[Action.ACCOUNT_DISABLED, Action.ACCOUNT_ENABLED]).order_by("at", "id")] == [
        Action.ACCOUNT_DISABLED, Action.ACCOUNT_ENABLED,
    ]
    assert boss.patch("/api/accounts/999999/", {"is_active": False}, format="json").status_code == 404


def test_a_disabled_account_is_signed_out_at_once(boss, users):
    jordan = APIClient()
    assert jordan.post("/api/auth/login/", {"username": "jordan.chen", "password": TEST_PASSWORD}, format="json").status_code == 200
    assert jordan.get("/api/auth/me/").json()["user"]["username"] == "jordan.chen"
    boss.patch(f"/api/accounts/{users['jordan.chen'].pk}/", {"is_active": False}, format="json")
    assert jordan.get("/api/auth/me/").json() == {"user": None}


def test_nobody_locks_themselves_out(boss):
    me = boss.user.pk
    role = boss.patch(f"/api/accounts/{me}/", {"role": "owner"}, format="json")
    assert role.status_code == 400 and role.json()["role"] == ["You cannot change your own role. Another super admin can."]
    off = boss.patch(f"/api/accounts/{me}/", {"is_active": False}, format="json")
    assert off.status_code == 400 and off.json()["is_active"] == ["You cannot disable your own account. Another super admin can."]
    same = boss.patch(f"/api/accounts/{me}/", {"role": "superadmin", "first_name": "Head"}, format="json")
    assert same.status_code == 200 and same.json()["name"] == "Head Admin"


def test_the_super_admin_sets_a_password(boss, users):
    dana = users["dana.brooks"]
    weak = boss.post(f"/api/accounts/{dana.pk}/password/", {"password": "short"}, format="json")
    assert weak.status_code == 400 and weak.json()["password"][0].startswith("This password is too short.")
    r = boss.post(f"/api/accounts/{dana.pk}/password/", {"password": STRONG}, format="json")
    assert r.status_code == 200
    assert sign_in("dana.brooks", TEST_PASSWORD).status_code == 400 and sign_in("dana.brooks", STRONG).status_code == 200
    assert AuditEvent.objects.get(action=Action.PASSWORD_SET).detail == "dana.brooks"


def test_the_super_admin_decides_how_the_sign_in_page_offers_the_demo_accounts(boss, settings):
    settings.DEMO_INVITE_CODE = "first-code"
    start = boss.get("/api/demo-access/").json()
    assert (start["mode"], start["code"], start["updated_by"]) == ("code", "first-code", None)  # from the environment
    device = APIClient()
    assert device.post("/api/auth/demo/unlock/", {"code": "first-code"}, format="json").status_code == 200
    assert device.get("/api/auth/demo/").json()["unlocked"] is True

    changed = boss.put("/api/demo-access/", {"mode": "code", "code": "  second-code "}, format="json").json()
    assert (changed["code"], changed["updated_by"]) == ("second-code", "Super Admin")
    assert device.get("/api/auth/demo/").json() == {"unlocked": False, "invite": True}  # asked again
    assert device.post("/api/auth/demo/unlock/", {"code": "first-code"}, format="json").status_code == 400
    assert device.post("/api/auth/demo/unlock/", {"code": "second-code"}, format="json").status_code == 200

    boss.put("/api/demo-access/", {"mode": "hidden", "code": "second-code"}, format="json")
    assert device.get("/api/auth/demo/").json() == {"unlocked": False, "invite": False}
    closed = APIClient().post("/api/auth/demo/unlock/", {"code": "second-code"}, format="json")
    assert closed.status_code == 400 and closed.json()["code"] == ["Demo access is closed. Ask the demonstration host."]

    boss.put("/api/demo-access/", {"mode": "open", "code": "second-code"}, format="json")
    stranger = APIClient().get("/api/auth/demo/").json()
    assert stranger["unlocked"] is True and stranger["password"]  # no code, no cookie
    assert COOKIE not in APIClient().post("/api/auth/demo/unlock/", {"code": "anything"}, format="json").cookies

    boss.put("/api/demo-access/", {"mode": "code", "code": "second-code"}, format="json")
    assert device.get("/api/auth/demo/").json()["unlocked"] is True  # the same code again: no need to ask

    details = list(AuditEvent.objects.filter(action=Action.DEMO_ACCESS_CHANGED).order_by("at", "id").values_list("detail", flat=True))
    assert details == [
        "Invitation code changed, so every device is asked for it again",
        "Demo accounts now hidden: nobody can unlock them",
        "Demo accounts now shown to everyone, no code",
        "Demo accounts now shown after the invitation code",
    ]
    assert DemoAccess.objects.count() == 1


@pytest.mark.parametrize("body", [{"mode": "code", "code": "abc"}, {"mode": "code"}, {"mode": "later"}, {}])
def test_demo_access_needs_a_real_choice(boss, body):
    r = boss.put("/api/demo-access/", body, format="json")
    assert r.status_code == 400 and ("code" in r.json() or "mode" in r.json())
    assert not DemoAccess.objects.exists()


def test_ensure_super_admin_creates_the_account_from_the_environment(db, monkeypatch):
    monkeypatch.delenv("UDL_SUPER_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("UDL_SUPER_ADMIN_PASSWORD", raising=False)
    with pytest.raises(CommandError, match="Set UDL_SUPER_ADMIN_PASSWORD"):
        call_command("ensure_super_admin", stdout=StringIO())

    monkeypatch.setenv("UDL_SUPER_ADMIN_PASSWORD", "$ample-pw!")  # set as given, shorter than the rules ask
    out = StringIO()
    call_command("ensure_super_admin", stdout=out)
    assert out.getvalue().strip() == "Created the super admin super.admin."
    boss = User.objects.get(username="super.admin")
    assert boss.role == User.Role.SUPERADMIN and boss.is_superuser and boss.check_password("$ample-pw!")

    out = StringIO()
    call_command("ensure_super_admin", stdout=out)
    assert out.getvalue().strip() == "The super admin super.admin exists, nothing to change."

    boss.set_password("changed-on-the-page")
    boss.role = User.Role.OWNER
    boss.save()
    out = StringIO()
    call_command("ensure_super_admin", "--set-password", stdout=out)
    assert out.getvalue().strip() == "The super admin super.admin exists: made the super admin and enabled, password set."
    boss.refresh_from_db()
    assert boss.role == User.Role.SUPERADMIN and boss.check_password("$ample-pw!")
    assert AuditEvent.objects.filter(action__in=[Action.ACCOUNT_CREATED, Action.ACCOUNT_UPDATED], actor=None).count() == 2
