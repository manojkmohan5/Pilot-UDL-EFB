"""The forms API for signed-in people, mounted at /api/forms/: the forms, filling one in and sending
it, and the inbox of what was sent to you. Pilot apps use forms.public."""
from __future__ import annotations

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import permissions
from core.audit import Action, record
from core.models import Document, User

from .fields import clean_answers, clean_fields
from .models import Form, Recipient, Submission

TITLE_MAX = 200
DESCRIPTION_MAX = 2000
NOTE_MAX = 4000
MAX_RECIPIENTS = 20
FORM_KEYS = ("title", "description", "document", "fields", "recipients", "is_open")


def _decision(d: permissions.Decision) -> dict:
    return {"ok": d.ok, "why": d.why}


def names(people: list[str]) -> str:
    """Alex Rivera; Alex Rivera and Dana Brooks; Alex Rivera, Dana Brooks and Priya Nair."""
    return people[0] if len(people) == 1 else f"{', '.join(people[:-1])} and {people[-1]}"


def _forms():
    return Form.objects.select_related("document", "created_by").prefetch_related("recipients")


def form_data(form: Form, user) -> dict:
    return {
        "id": form.pk,
        "title": form.title,
        "description": form.description,
        "document": {"doc_id": form.document.doc_id, "title": form.document.title} if form.document else None,
        "fields": form.fields,
        "recipients": [{"id": u.pk, "name": u.display_name} for u in form.recipients.all()],
        "is_open": form.is_open,
        "created_by": form.created_by.display_name if form.created_by else None,
        "created_at": form.created_at,
        "updated_at": form.updated_at,
        "can": {"edit": _decision(permissions.can_edit_form(user, form)), "fill": _decision(permissions.can_fill_form(form))},
    }


def _visible(form: Form, user) -> bool:
    """An open form is everyone's; a closed one is shown only to whoever may change it."""
    return form.is_open or permissions.can_edit_form(user, form).ok


def _text(data: dict, key: str, limit: int, what: str) -> str:
    value = data.get(key)
    text = value.strip() if isinstance(value, str) else ""
    if len(text) > limit:
        raise ValidationError({key: [f"Shorten the {what} to {limit} characters or fewer."]})
    return text


def _title(data: dict) -> str:
    title = " ".join(_text(data, "title", TITLE_MAX, "title").split())
    if not title:
        raise ValidationError({"title": ["Give the form a title, for example Station irregularity report."]})
    return title


def _document(data: dict) -> Document | None:
    doc_id = data["document"]
    if doc_id in (None, ""):
        return None
    document = Document.objects.filter(doc_id=doc_id).first() if isinstance(doc_id, str) else None
    if document is None:
        raise ValidationError({"document": ["Choose a document from the library, or none."]})
    return document


def _recipients(data: dict) -> list[User]:
    ids = data.get("recipients")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ValidationError({"recipients": ["Choose at least one person to send the form to."]})
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_RECIPIENTS:
        raise ValidationError({"recipients": [f"Choose at most {MAX_RECIPIENTS} people to send the form to."]})
    people = list(User.objects.filter(pk__in=ids, is_active=True))
    if len(people) != len(ids):
        raise ValidationError({"recipients": ["Choose people whose accounts are active."]})
    return sorted(people, key=lambda u: ids.index(u.pk))


def _is_open(data: dict) -> bool:
    if not isinstance(data["is_open"], bool):
        raise ValidationError({"is_open": ["Send true to open the form, or false to close it."]})
    return data["is_open"]


NEEDED = ("title", "fields", "recipients")  # what a new form must have


def clean_form(data, *, partial: bool, form: Form | None = None) -> dict:
    """A form from the editor, checked. Creating needs a title, fields and recipients; a change
    sends only what changed. `form` is the form being changed, whose field ids are kept. Every
    problem is reported at once, each under the part it is about, so the editor can mark them all."""
    data = data if isinstance(data, dict) else {}
    unknown = sorted(set(data) - set(FORM_KEYS))
    if unknown:
        raise ValidationError({unknown[0]: [f"{unknown[0]} is not part of a form. Send any of {', '.join(FORM_KEYS)}."]})
    existing = {f["id"] for f in form.fields} if form else set()
    checks = {
        "title": lambda: _title(data),
        "description": lambda: _text(data, "description", DESCRIPTION_MAX, "description"),
        "document": lambda: _document(data),
        "fields": lambda: clean_fields(data.get("fields"), existing=existing, next_number=form.next_field if form else 1),
        "recipients": lambda: _recipients(data),
        "is_open": lambda: _is_open(data),
    }
    out: dict = {}
    problems: dict = {}
    for key, check in checks.items():
        if key not in data and (partial or key not in NEEDED):
            continue
        try:
            out[key] = check()
        except ValidationError as error:
            problems.update(error.detail)
    if problems:
        raise ValidationError(problems)
    if "fields" in out:
        out["fields"], out["next_field"] = out["fields"]
    return out


@extend_schema(tags=["forms"])
class FormsView(APIView):
    @extend_schema(
        summary="The forms",
        operation_id="forms_list",
        description=(
            "Every open form, and the closed ones this person may change: `{forms, can_create}`. Each form has "
            "`fields` ({id, label, kind, required, help, choices}), `recipients`, the `document` it belongs to (or "
            "null) and `can` {edit, fill}. `doc` limits the list to one document's forms."
        ),
        parameters=[OpenApiParameter("doc", OpenApiTypes.STR, description="Only the forms of this document, e.g. FOM")],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        forms = _forms()
        doc_id = (request.query_params.get("doc") or "").strip()
        if doc_id:
            forms = forms.filter(document__doc_id=doc_id)
        return Response({
            "forms": [form_data(f, request.user) for f in forms if _visible(f, request.user)],
            "can_create": _decision(permissions.can_create_forms(request.user)),
        })

    @extend_schema(
        summary="Create a form",
        description=(
            "Document owners and administrators. `title`, `fields` (1 to 30: label, kind = text, long_text, number, "
            "date, choice or yes_no, required, help, choices for a choice) and `recipients` (1 to 20 user ids) are "
            "required; `description` and `document` (a doc_id) are optional. Audited as Form created."
        ),
        request=OpenApiTypes.OBJECT,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        permissions.require(permissions.can_create_forms(request.user))
        data = clean_form(request.data, partial=False)
        with transaction.atomic():
            form = Form.objects.create(
                title=data["title"], description=data.get("description", ""), document=data.get("document"),
                fields=data["fields"], next_field=data["next_field"], created_by=request.user,
            )
            form.recipients.set(data["recipients"])
            record(Action.FORM_CREATED, actor=request.user, document=form.document,
                   detail=f"{form.title}, sent to {names([u.display_name for u in data['recipients']])}")
        return Response(form_data(_forms().get(pk=form.pk), request.user), status=status.HTTP_201_CREATED)


def _form_for(request, pk: int) -> Form:
    form = _forms().filter(pk=pk).first()
    if form is None or not _visible(form, request.user):
        raise NotFound(f"There is no form {pk}, or it is closed.")
    return form


@extend_schema(tags=["forms"])
class FormView(APIView):
    @extend_schema(summary="One form", operation_id="form_retrieve", responses={200: OpenApiTypes.OBJECT})
    def get(self, request, pk: int):
        return Response(form_data(_form_for(request, pk), request.user))

    @extend_schema(
        summary="Change a form",
        description=(
            "Its creator or an administrator. Send only what changes: title, description, document, fields, "
            "recipients, is_open (false closes it). What was already sent keeps the fields it was sent with. "
            "Audited as Form updated."
        ),
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT},
    )
    def patch(self, request, pk: int):
        with transaction.atomic():
            form = Form.objects.select_for_update().filter(pk=pk).first()
            if form is None or not _visible(form, request.user):
                raise NotFound(f"There is no form {pk}, or it is closed.")
            permissions.require(permissions.can_edit_form(request.user, form))
            data = clean_form(request.data, partial=True, form=form)
            changes: list[str] = []
            if "title" in data and data["title"] != form.title:
                changes.append(f"title: {form.title} → {data['title']}")
                form.title = data["title"]
            if "description" in data and data["description"] != form.description:
                changes.append("description changed")
                form.description = data["description"]
            if "document" in data and data["document"] != form.document:
                changes.append(f"document: {form.document or 'none'} → {data['document'] or 'none'}")
                form.document = data["document"]
            if "fields" in data and data["fields"] != form.fields:
                changes.append(f"fields changed ({len(data['fields'])} now)")
                form.fields, form.next_field = data["fields"], data["next_field"]
            if "is_open" in data and data["is_open"] != form.is_open:
                changes.append("opened" if data["is_open"] else "closed")
                form.is_open = data["is_open"]
            if "recipients" in data and {u.pk for u in data["recipients"]} != set(form.recipients.values_list("pk", flat=True)):
                changes.append(f"sent to {names([u.display_name for u in data['recipients']])}")
                form.recipients.set(data["recipients"])
            if changes:
                form.save()
                record(Action.FORM_UPDATED, actor=request.user, document=form.document, detail=f"{form.title}: {'; '.join(changes)}")
        return Response(form_data(_forms().get(pk=form.pk), request.user))


def send(form: Form, answers: dict, *, submitted_by: User | None, via, name: str, actor) -> Submission:
    """Send a filled-in form to the form's recipients whose accounts are active, as one submission
    with one inbox row each, and audit it. The answers are never written to the audit trail."""
    with transaction.atomic():
        people = list(form.recipients.filter(is_active=True))
        if not people:
            raise ValidationError({"recipients": [
                "Nobody can receive this form: the accounts it is sent to are disabled. Ask the person who created it to choose recipients."
            ]})
        submission = Submission.objects.create(
            form=form, form_title=form.title, fields=form.fields, answers=answers,
            submitted_by=submitted_by, via=via, submitter_name=name,
        )
        Recipient.objects.bulk_create([Recipient(submission=submission, user=u) for u in people])
        record(Action.FORM_SUBMITTED, actor=actor, document=form.document,
               detail=f"{form.title}, sent to {names([u.display_name for u in people])}")
    return submission


def _rows(submission: Submission) -> list[Recipient]:
    return list(submission.sent_to.select_related("user"))


def submission_data(submission: Submission, user, rows: list[Recipient], *, full: bool = True) -> dict:
    """One submission as its sender or a recipient sees it. `read` is null for the sender."""
    mine = next((r for r in rows if r.user_id == user.id), None)
    data = {
        "id": submission.pk,
        "form": submission.form_id,
        "form_title": submission.form_title,
        "submitted_by": submission.submitter_name,
        "via": submission.via.name if submission.via else None,
        "submitted_at": submission.submitted_at,
        "recipients": [{"id": r.user_id, "name": r.user.display_name, "read_at": r.read_at} for r in rows],
        "read": (mine.read_at is not None) if mine else None,
        "handled": {
            "at": submission.handled_at,
            "by": submission.handled_by.display_name if submission.handled_by else None,
            "note": submission.handled_note,
        } if submission.handled_at else None,
        "can": {"handle": _decision(permissions.can_handle_submission(user, submission, {r.user_id for r in rows}))},
    }
    if full:
        data["fields"] = submission.fields
        data["answers"] = submission.answers
    return data


@extend_schema(tags=["forms"])
class SubmitView(APIView):
    @extend_schema(
        summary="Fill in a form and send it",
        description=(
            "Anyone signed in, while the form is open. `answers`: {field id: value}. A refusal names each field "
            "that needs fixing, keyed by its id. The submission is sent to the form's recipients and audited as "
            "Form submitted (without the answers)."
        ),
        request=OpenApiTypes.OBJECT,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        form = _form_for(request, pk)
        permissions.require(permissions.can_fill_form(form))
        body = request.data if isinstance(request.data, dict) else {}
        answers = clean_answers(form.fields, body.get("answers"))
        submission = send(form, answers, submitted_by=request.user, via=None, name=request.user.display_name, actor=request.user)
        return Response(submission_data(submission, request.user, _rows(submission)), status=status.HTTP_201_CREATED)


def _with_relations(queryset):
    return queryset.select_related("via", "handled_by").prefetch_related("sent_to__user")


@extend_schema(tags=["forms"])
class InboxView(APIView):
    @extend_schema(
        summary="Forms sent to you, and forms you sent",
        description="`unread` (sent to you and not opened yet), `received` and `sent`, newest first, at most 200 each, without the answers.",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        user = request.user
        received = _with_relations(Submission.objects.filter(sent_to__user=user))[:200]
        sent = _with_relations(Submission.objects.filter(submitted_by=user))[:200]
        return Response({
            "unread": Recipient.objects.filter(user=user, read_at__isnull=True).count(),
            "received": [submission_data(s, user, list(s.sent_to.all()), full=False) for s in received],
            "sent": [submission_data(s, user, list(s.sent_to.all()), full=False) for s in sent],
        })


@extend_schema(tags=["forms"])
class UnreadView(APIView):
    @extend_schema(summary="How many forms sent to you are not opened yet", responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response({"unread": Recipient.objects.filter(user=request.user, read_at__isnull=True).count()})


def _readable(request, pk: int, *, lock: bool = False) -> tuple[Submission, list[Recipient]]:
    """A submission its sender or a recipient may read; anyone else is told there is none."""
    queryset = Submission.objects.select_for_update(of=("self",)) if lock else Submission.objects  # its row only
    submission = queryset.filter(pk=pk).select_related("via", "handled_by").first()
    rows = _rows(submission) if submission else []
    if submission is None or not permissions.can_read_submission(request.user, submission, {r.user_id for r in rows}).ok:
        raise NotFound(f"There is no form {pk} sent by you or to you.")
    return submission, rows


def _mark_read(rows: list[Recipient], user) -> None:
    for row in rows:
        if row.user_id == user.id and row.read_at is None:
            row.read_at = timezone.now()
            row.save(update_fields=["read_at"])


@extend_schema(tags=["forms"])
class SubmissionView(APIView):
    @extend_schema(
        summary="One form that was sent",
        description="Its sender or a recipient only, with the fields and answers as sent. A recipient opening it marks it read.",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, pk: int):
        submission, rows = _readable(request, pk)
        _mark_read(rows, request.user)
        return Response(submission_data(submission, request.user, rows))


@extend_schema(tags=["forms"])
class HandleView(APIView):
    @extend_schema(
        summary="Mark a form you received as handled",
        description="A recipient, once. Optional `note` (up to 4000 characters), shown to its sender and recipients. Audited as Form handled.",
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        body = request.data if isinstance(request.data, dict) else {}
        with transaction.atomic():
            submission, rows = _readable(request, pk, lock=True)
            permissions.require(permissions.can_handle_submission(request.user, submission, {r.user_id for r in rows}))
            note = body.get("note", "")
            note = note.strip() if isinstance(note, str) else ""
            if len(note) > NOTE_MAX:
                raise ValidationError({"note": [f"Shorten the note to {NOTE_MAX} characters or fewer."]})
            submission.handled_at, submission.handled_by, submission.handled_note = timezone.now(), request.user, note
            submission.save(update_fields=["handled_at", "handled_by", "handled_note"])
            _mark_read(rows, request.user)
            record(Action.FORM_HANDLED, actor=request.user, document=submission.form.document,
                   detail=f"{submission.form_title} from {submission.submitter_name}" + (", with a note" if note else ""))
        return Response(submission_data(submission, request.user, rows))
