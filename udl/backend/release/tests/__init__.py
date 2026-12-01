"""Helpers shared by the WS4 tests. Fixtures are in conftest.py."""
from rest_framework.test import APIClient

from core.models import ApiToken, Revision
from release.models import Allocation


def rev(doc_id: str, number: int) -> Revision:
    return Revision.objects.select_related("document").get(document__doc_id=doc_id, number=number)


def bearer(token: str) -> APIClient:
    """An API client that sends `Authorization: Bearer <token>`, as a pilot app does."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def release(consumer: ApiToken, *revisions: Revision) -> None:
    """Release `revisions` to `consumer`, as an administrator does on the Distribution page."""
    for revision in revisions:
        Allocation.objects.get_or_create(revision=revision, consumer=consumer)
