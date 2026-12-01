"""Forms from the admin portal (integration spec section 13).

The pilot app lists the portal's open forms and submits them on behalf of
the signed-in pilot. ``submittedBy`` is always built on the server from the
authenticated account; a value sent by the browser is refused. Answers are
checked here first, with the portal's own messages where the spec gives
them, so a pilot sees every problem at once without a round trip; the portal
checks again and its errors are passed through unchanged.

A submission is never retried automatically: the portal does not make it
idempotent, so a retry after a lost response could file it twice.
"""

from __future__ import annotations

from datetime import date
import math
import re

KINDS = {"text", "long_text", "number", "date", "choice", "yes_no"}
MAX_TEXT = 10_000
MAX_LONG_TEXT = 50_000
SUBMITTED_BY_MAX = 120

# Messages the spec quotes (section 13); the others are ours.
CHOOSE_ONE = "Choose one."
CHOOSE_YES_NO = "Choose yes or no."
BODY_SHAPE = "Send the answers as {field id: value}."
REQUIRED = "This field is required."

_FIELD_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class FormShapeError(ValueError):
    """The portal returned a form this app cannot render safely."""


def normalize_field(raw) -> dict:
    if not isinstance(raw, dict):
        raise FormShapeError("A form field is not an object.")
    field_id, kind = raw.get("id"), raw.get("kind")
    if not isinstance(field_id, str) or not _FIELD_ID.match(field_id):
        raise FormShapeError(f"Form field id {field_id!r} is not usable.")
    if kind not in KINDS:
        raise FormShapeError(f"Form field {field_id} has unsupported kind {kind!r}.")
    choices = raw.get("choices") or []
    if not isinstance(choices, list) or not all(isinstance(choice, str) for choice in choices):
        raise FormShapeError(f"Form field {field_id} has invalid choices.")
    if kind == "choice" and not choices:
        raise FormShapeError(f"Choice field {field_id} has no choices.")
    return {
        "id": field_id,
        "label": str(raw.get("label") or field_id),
        "kind": kind,
        "required": raw.get("required") is True,
        "help": str(raw.get("help") or ""),
        "choices": list(choices),
    }


def normalize_form(raw) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), int) or isinstance(raw.get("id"), bool):
        raise FormShapeError("A form has no whole-number id.")
    fields = raw.get("fields")
    if not isinstance(fields, list):
        raise FormShapeError(f"Form {raw['id']} has no fields list.")
    normalized = [normalize_field(field) for field in fields]
    ids = [field["id"] for field in normalized]
    if len(ids) != len(set(ids)):
        raise FormShapeError(f"Form {raw['id']} repeats a field id.")
    doc_id = raw.get("docId")
    return {
        "id": raw["id"],
        "title": str(raw.get("title") or f"Form {raw['id']}"),
        "description": str(raw.get("description") or ""),
        "docId": doc_id if isinstance(doc_id, str) else None,
        "fields": normalized,
    }


def normalize_forms(raw) -> tuple[list[dict], list[str]]:
    """The usable forms, and a note for each one skipped as malformed."""
    if not isinstance(raw, list):
        raise FormShapeError("GET /api/public/forms/ did not return a list.")
    forms, skipped = [], []
    for item in raw:
        try:
            forms.append(normalize_form(item))
        except FormShapeError as error:
            skipped.append(str(error))
    return forms, skipped


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _check_value(field: dict, value) -> tuple[object, str | None]:
    """The value to send, or an error message."""
    kind = field["kind"]
    if kind in {"text", "long_text"}:
        if not isinstance(value, str):
            return None, "Enter text."
        limit = MAX_TEXT if kind == "text" else MAX_LONG_TEXT
        if len(value) > limit:
            return None, f"Use at most {limit} characters."
        return value, None
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, "Enter a number."
        if isinstance(value, float) and not math.isfinite(value):
            return None, "Enter a number."
        return value, None
    if kind == "date":
        if not isinstance(value, str) or len(value) != 10:
            return None, "Enter a date as YYYY-MM-DD."
        try:
            date.fromisoformat(value)
        except ValueError:
            return None, "Enter a date as YYYY-MM-DD."
        return value, None
    if kind == "choice":
        if not isinstance(value, str) or value not in field["choices"]:
            return None, CHOOSE_ONE
        return value, None
    if kind == "yes_no":
        if not isinstance(value, bool):
            return None, CHOOSE_YES_NO
        return value, None
    return None, "Unsupported field."  # normalize_field already refuses this


def validate_answers(form: dict, answers) -> tuple[dict, dict[str, list[str]]]:
    """Clean answers to send, and errors keyed by field id (or ``answers``)."""
    if not isinstance(answers, dict):
        return {}, {"answers": [BODY_SHAPE]}
    fields = {field["id"]: field for field in form["fields"]}
    errors: dict[str, list[str]] = {}
    cleaned: dict = {}
    for key in answers:
        if key not in fields:
            errors.setdefault("answers", []).append(f"{key} is not a field of this form.")
    for field_id, field in fields.items():
        value = answers.get(field_id)
        if _blank(value):
            if field["required"]:
                errors[field_id] = [CHOOSE_YES_NO if field["kind"] == "yes_no" else REQUIRED]
            continue
        clean, message = _check_value(field, value)
        if message:
            errors[field_id] = [message]
        else:
            cleaned[field_id] = clean
    return cleaned, errors


def submitted_by(user) -> str:
    """Who the portal records as the submitter: the verified account, never the browser."""
    username = user.get_username()
    full_name = (user.get_full_name() or "").strip() if hasattr(user, "get_full_name") else ""
    label = f"{full_name} ({username})" if full_name and full_name != username else username
    return label[:SUBMITTED_BY_MAX]


def portal_field_errors(body) -> dict[str, list[str]]:
    """Errors from a portal 400, keyed by field id, ``submittedBy`` or ``answers``."""
    if not isinstance(body, dict):
        return {"form": ["The admin portal refused the submission."]}
    errors: dict[str, list[str]] = {}
    for key, value in body.items():
        if isinstance(value, list):
            errors[str(key)] = [str(item) for item in value]
        elif isinstance(value, str):
            errors[str(key)] = [value]
        else:
            errors[str(key)] = [str(value)]
    return errors
