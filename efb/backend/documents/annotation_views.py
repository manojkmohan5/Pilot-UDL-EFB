"""API for pilots' annotations. See documents/annotations.py."""

from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from documents import access, annotations
from documents.api_errors import INVALID_REQUEST, ApiError
from documents.permissions import AUTHENTICATION, AnnotationSyncAccess
from documents.views import _get_readable_version


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["POST"])
@authentication_classes(AUTHENTICATION)
@permission_classes([AnnotationSyncAccess])
def sync(request):
    """Sync the signed-in account's annotations. An owner in the body is ignored."""
    body = _body(request)
    reader = access.reader_for(request)
    try:
        return Response(
            annotations.sync(
                request.user.get_username(),
                body.get("changes", []),
                can_read=lambda doc_id: access.may_annotate(reader, doc_id),
            )
        )
    except annotations.AnnotationError as error:
        raise ApiError(400, INVALID_REQUEST, str(error)) from error


@api_view(["POST"])
@authentication_classes(AUTHENTICATION)
def status(request, doc_id: str, revision: str):
    version = _get_readable_version(request, doc_id, revision)
    try:
        return Response({"statuses": annotations.status_for(version, _body(request).get("annotations"))})
    except annotations.AnnotationError as error:
        raise ApiError(400, INVALID_REQUEST, str(error)) from error
