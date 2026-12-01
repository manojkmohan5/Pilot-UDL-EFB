"""The Django admin shows the content but does not change it: a revision's status, dates and
files and a document's details change only in the app, where the role rules apply and every
change is audited. A token can be switched off there, once, on the record."""
import importlib

import pytest
from django.urls import Resolver404, clear_url_caches, resolve

import config.urls
from core.audit import Action
from core.models import ApiToken, AuditEvent, Revision

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(client, users):
    client.force_login(users["priya.nair"])  # staff and superuser
    return client


def test_revisions_and_documents_can_be_looked_at_but_not_changed(admin_client, sample_set):
    rev = Revision.objects.get(document__doc_id="FOM", number=13)
    assert admin_client.get(f"/admin/core/revision/{rev.pk}/change/").status_code == 200
    assert admin_client.post(f"/admin/core/revision/{rev.pk}/change/", {"status": "released"}).status_code == 403
    assert admin_client.post(f"/admin/core/revision/{rev.pk}/delete/", {"post": "yes"}).status_code == 403
    assert admin_client.get("/admin/core/revision/add/").status_code == 403
    assert admin_client.post(f"/admin/core/document/{rev.document.pk}/change/", {"ssi": ""}).status_code == 403
    rev.refresh_from_db()
    assert rev.status == "review" and rev.document.ssi is True


def test_a_token_is_switched_off_once_and_on_the_record(admin_client, users):
    token, _ = ApiToken.issue("Pilot EFB test", ApiToken.Kind.EFB)
    page = f"/admin/core/apitoken/{token.pk}/change/"
    admin_client.post(page, {"is_active": "", "kind": "oxygen", "name": "Renamed"})  # kind and name are not editable
    token.refresh_from_db()
    assert (token.is_active, token.kind, token.name) == (False, "efb", "Pilot EFB test")
    event = AuditEvent.objects.get(action=Action.TOKEN_DEACTIVATED)
    assert event.actor == users["priya.nair"] and event.detail == "Pilot EFB test, pilot app (admin)"
    admin_client.post(page, {"is_active": "on"})  # a token that was switched off stays off: issue a new one
    token.refresh_from_db()
    assert token.is_active is False


def test_stored_files_are_served_only_through_views_that_check_access(settings):
    """No /media/ route, not even on the development server: drafts and SSI manuals are files there."""
    settings.DEBUG = True
    try:
        importlib.reload(config.urls)
        clear_url_caches()
        with pytest.raises(Resolver404):
            resolve("/media/pdf/FM-S100_Rev2.pdf")
    finally:
        settings.DEBUG = False
        importlib.reload(config.urls)
        clear_url_caches()
