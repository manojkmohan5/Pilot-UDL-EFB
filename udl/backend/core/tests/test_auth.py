"""Machine credentials: issued once, stored hashed, opt-in per view, scoped by kind."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.urls import path
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from core.audit import Action, record
from core.auth import ApiTokenAuthentication, IsConsumerOrUser, token_of_kind
from core.models import ApiToken, AuditEvent

pytestmark = pytest.mark.django_db


class OxygenOnly(APIView):
    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [token_of_kind(ApiToken.Kind.OXYGEN)]

    def post(self, request):
        return Response({"principal": str(request.user)})


class PublicRead(APIView):
    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [IsConsumerOrUser]

    def get(self, request):
        return Response({"ok": True})


urlpatterns = [path("t/oxygen/", OxygenOnly.as_view()), path("t/public/", PublicRead.as_view())]


@pytest.fixture
def urls(settings):
    settings.ROOT_URLCONF = __name__


def bearer(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def test_issue_stores_only_the_hash():
    record_, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    assert record_.token_hash == ApiToken.hash(token) and token not in record_.token_hash
    assert len(token) >= 40 and record_.is_active


def test_oxygen_token_passes_the_oxygen_endpoint_and_nothing_else(urls):
    _, oxygen = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    _, efb = ApiToken.issue("Test EFB", ApiToken.Kind.EFB)
    assert bearer(oxygen).post("/t/oxygen/").status_code == 200
    assert bearer(efb).post("/t/oxygen/").status_code == 403
    assert bearer(efb).get("/t/public/").status_code == 200
    assert bearer(oxygen).get("/t/public/").status_code == 403


def test_bad_or_deactivated_tokens_are_refused(urls):
    token_record, token = ApiToken.issue("Test EFB", ApiToken.Kind.EFB)
    assert bearer("not-a-token").get("/t/public/").status_code == 401
    token_record.is_active = False
    token_record.save(update_fields=["is_active"])
    assert bearer(token).get("/t/public/").status_code == 401
    assert APIClient().get("/t/public/").status_code in (401, 403)


def test_a_signed_in_person_may_read_the_public_api_but_not_push_as_oxygen(urls, users):
    client = APIClient()
    client.force_authenticate(users["jordan.chen"])
    assert client.get("/t/public/").status_code == 200
    assert client.post("/t/oxygen/").status_code == 403


def test_using_a_token_records_last_used_and_tokens_are_not_audit_actors(urls):
    token_record, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    assert bearer(token).post("/t/oxygen/").status_code == 200
    token_record.refresh_from_db()
    assert token_record.last_used_at is not None
    event = record(Action.RECEIVED, actor=token_record, detail="WOM_Rev8.xml")
    assert event.actor is None and event.detail == "WOM_Rev8.xml (via Oxygen XML Editor, authoring tool)"


def test_create_token_command_prints_the_token_once_and_audits_it():
    out = StringIO()
    call_command("create_token", "--name", "Test EFB", "--kind", "efb", stdout=out)
    token = [line for line in out.getvalue().splitlines() if line.startswith("Authorization:") or len(line) > 40][-1].split()[-1]
    assert ApiToken.objects.get(token_hash=ApiToken.hash(token)).name == "Test EFB"
    assert AuditEvent.objects.filter(action=Action.TOKEN_ISSUED).exists()


def test_factory_request_sees_the_token_as_principal():
    token_record, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    request = APIRequestFactory().post("/t/oxygen/", HTTP_AUTHORIZATION=f"Bearer {token}")
    principal, _ = ApiTokenAuthentication().authenticate(request)
    assert principal == token_record and principal.is_authenticated
