"""Demo access. How the sign-in page offers the sample accounts and their password is the super admin's
choice (DemoAccess): shown after the invitation code, hidden, or shown to everyone. Until they choose,
UDL_DEMO_INVITE_CODE decides: the code is asked when it is set, demo access is hidden when not.
The server checks the code and marks the device with a signed cookie, so a device gives it once; the
accounts and the password never reach a device that may not see them. A new code asks every device again."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from django.conf import settings

from .models import DemoAccess, User
from .samples import SAMPLE_USERS, sample_password

COOKIE = "udl_demo"
SALT = "udl.demo-access"
MAX_AGE = 60 * 60 * 24 * 365  # a device keeps demo access for a year
M = DemoAccess.Mode


@dataclass(frozen=True)
class Setting:
    mode: str
    code: str

    @property
    def asks_code(self) -> bool:
        return self.mode == M.CODE and bool(self.code)


def current() -> Setting:
    """The super admin's choice, or until they make one, the invitation code in the environment."""
    row = DemoAccess.objects.filter(pk=1).first()
    if row is not None:
        return Setting(row.mode, row.code)
    code = settings.DEMO_INVITE_CODE
    return Setting(M.CODE if code else M.HIDDEN, code)


def _fingerprint(code: str) -> str:
    """Which code a device gave, without the code itself."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:24]


def code_matches(setting: Setting, given: str) -> bool:
    return setting.asks_code and hmac.compare_digest(given.encode("utf-8"), setting.code.encode("utf-8"))


def unlocked(request, setting: Setting) -> bool:
    """Shown to everyone, or this device gave the current invitation code within the last year."""
    if setting.mode == M.OPEN:
        return True
    if not setting.asks_code:
        return False
    given = request.get_signed_cookie(COOKIE, default=None, salt=SALT, max_age=MAX_AGE)
    return given is not None and hmac.compare_digest(given, _fingerprint(setting.code))


def remember(response, setting: Setting) -> None:
    """Mark the device: signed with the secret key, out of reach of scripts, sent to this site only."""
    response.set_signed_cookie(
        COOKIE, _fingerprint(setting.code), salt=SALT, max_age=MAX_AGE,
        httponly=True, samesite="Lax", secure=settings.SESSION_COOKIE_SECURE,
    )


def accounts() -> dict:
    """The sample accounts that exist and are enabled (manage.py load_samples) and the password they share."""
    active = set(User.objects.filter(username__in=[u[0] for u in SAMPLE_USERS], is_active=True).values_list("username", flat=True))
    return {
        "accounts": [
            {"username": username, "name": f"{first} {last}", "role": role, "role_label": User.Role(role).label}
            for username, first, last, role, _ in SAMPLE_USERS
            if username in active
        ],
        "password": sample_password(),  # as ensure_users and set_sample_passwords set it
    }


def access(request) -> dict:
    """What the sign-in page may show this device: the demo accounts; or that they are locked, and
    whether the invitation code would unlock them (`invite`)."""
    setting = current()
    if unlocked(request, setting):
        return {"unlocked": True, **accounts()}
    return {"unlocked": False, "invite": setting.asks_code}
