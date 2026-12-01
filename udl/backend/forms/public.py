"""Forms for pilot apps, mounted at /api/public/forms/ (shared content format, rule 11): the open
forms, and sending one filled in by a pilot. A pilot is not an account in United Document Library,
so the app names the pilot in `submittedBy`; the submission records which app sent it."""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from core.auth import token_of_kind
from core.models import ApiToken
from release.format import iso_timestamp
from release.public import PublicView

from .fields import clean_answers
from .models import Form
from .views import send

SUBMITTER_MAX = 120
SUBMITTER_HELP = "Give submittedBy: the name of the pilot who filled in the form, for example Capt. A. Rivera (employee 12345)."


def public_form(form: Form) -> dict:
    return {
        "id": form.pk,
        "title": form.title,
        "description": form.description,
        "docId": form.document.doc_id if form.document else None,
        "fields": form.fields,
    }


@extend_schema(tags=["public"])
class PublicFormsView(PublicView):
    @extend_schema(
        summary="The open forms a pilot can fill in",
        description=(
            "Each with `id`, `title`, `description`, `docId` (the manual it belongs to, or null) and `fields` "
            "({id, label, kind, required, help, choices}; kind is text, long_text, number, date, choice or yes_no). "
            "EFB token or a signed-in session. See docs/shared-content-format.md, rule 11."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        forms = Form.objects.filter(is_open=True).select_related("document")
        return Response([public_form(f) for f in forms])


@extend_schema(tags=["public"])
class PublicSubmitView(PublicView):
    permission_classes = [token_of_kind(ApiToken.Kind.EFB)]  # the pilot app itself, never a person

    @extend_schema(
        summary="Send a form a pilot filled in",
        description=(
            "`submittedBy` (the pilot's name, 1 to 120 characters) and `answers` ({field id: value}). 201 "
            "`{id, submittedAt}`; 400 names each field to fix, keyed by its id; 404 when the form is not open. "
            "The form goes to its recipients' inbox, marked as sent by this app. EFB token only."
        ),
        request=OpenApiTypes.OBJECT,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        form = Form.objects.filter(pk=pk, is_open=True).select_related("document").first()
        if form is None:
            raise NotFound(f"Form {pk} is not open or does not exist. GET /api/public/forms/ lists the open forms.")
        body = request.data if isinstance(request.data, dict) else {}
        name = body.get("submittedBy")
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not name or len(name) > SUBMITTER_MAX:
            raise ValidationError({"submittedBy": [SUBMITTER_HELP if not name else f"Shorten submittedBy to {SUBMITTER_MAX} characters or fewer."]})
        answers = clean_answers(form.fields, body.get("answers"))
        submission = send(form, answers, submitted_by=None, via=request.user, name=name, actor=request.user)
        return Response({"id": submission.pk, "submittedAt": iso_timestamp(submission.submitted_at)}, status=status.HTTP_201_CREATED)
