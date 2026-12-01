"""The sample accounts' password: pass-udl-dev unless UDL_SAMPLE_PASSWORD says otherwise, and
set_sample_passwords gives it to accounts created with an earlier one."""
from io import StringIO

import pytest
from django.core.management import call_command

from core.models import User
from core.samples import SAMPLE_USERS, sample_password

pytestmark = pytest.mark.django_db

USERNAMES = [u[0] for u in SAMPLE_USERS]


def test_the_sample_password_is_pass_udl_dev_unless_set(monkeypatch):
    monkeypatch.delenv("UDL_SAMPLE_PASSWORD", raising=False)
    assert sample_password() == "pass-udl-dev"
    monkeypatch.setenv("UDL_SAMPLE_PASSWORD", "")
    assert sample_password() == "pass-udl-dev"  # empty is not a password
    monkeypatch.setenv("UDL_SAMPLE_PASSWORD", "another-one")
    assert sample_password() == "another-one"


def test_set_sample_passwords_gives_existing_accounts_the_sample_password(users, monkeypatch):
    monkeypatch.delenv("UDL_SAMPLE_PASSWORD", raising=False)
    for user in User.objects.filter(username__in=USERNAMES):
        user.set_password("an-earlier-password")
        user.save(update_fields=["password"])
    out = StringIO()
    call_command("set_sample_passwords", stdout=out)
    for username in USERNAMES:
        user = User.objects.get(username=username)
        assert user.check_password("pass-udl-dev") and not user.check_password("an-earlier-password"), username
    assert out.getvalue().strip() == f"Sample password set for {', '.join(sorted(USERNAMES))}."


def test_set_sample_passwords_says_what_to_do_when_there_are_no_accounts(db, monkeypatch):
    # Other tests share a database that has the sample accounts: ask for accounts nobody has made.
    monkeypatch.setattr("core.management.commands.set_sample_passwords.SAMPLE_USERS", [("nobody.here", "No", "Body", "owner", "None")])
    out = StringIO()
    call_command("set_sample_passwords", stdout=out)
    assert out.getvalue().strip() == "No sample account yet: run python manage.py load_samples first."
