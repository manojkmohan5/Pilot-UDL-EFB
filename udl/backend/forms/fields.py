"""The fields of a form and the answers to them: what may be built and what may be sent. Every
refusal names the field and says how to fix it."""
from __future__ import annotations

import re
from datetime import date

from rest_framework.exceptions import ValidationError

KINDS = {
    "text": "short text",
    "long_text": "long text",
    "number": "number",
    "date": "date",
    "choice": "one of a list",
    "yes_no": "yes or no",
}
KIND_NAMES = ", ".join(KINDS.values())
MAX_FIELDS = 30
LABEL_MAX = 120
HELP_MAX = 300
MAX_CHOICES = 20
CHOICE_MAX = 80
TEXT_MAX = 500
LONG_TEXT_MAX = 4000
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _text(value, limit: int) -> str:
    return " ".join(value.split())[:limit + 1] if isinstance(value, str) else ""


def clean_fields(raw, *, existing: frozenset[str] | set[str] = frozenset(), next_number: int = 1) -> tuple[list[dict], int]:
    """A form's fields from the editor, checked, and the form's next field number. A field keeps
    its id only when the form already has it (`existing`), so a form keeps its ids when it is
    edited; a new field takes the next number, and a number is never used twice: an answer sent
    from a form opened before an edit can never land in a different field."""
    if not isinstance(raw, list) or not raw:
        raise ValidationError({"fields": ["Add at least one field."]})
    if len(raw) > MAX_FIELDS:
        raise ValidationError({"fields": [f"A form can have at most {MAX_FIELDS} fields. Remove {len(raw) - MAX_FIELDS}."]})
    errors: list[str] = []
    cleaned: list[dict] = []
    used: set[str] = set()
    for n, item in enumerate(raw, start=1):
        item = item if isinstance(item, dict) else {}
        label = _text(item.get("label"), LABEL_MAX)
        name = f"Field {n}" + (f" ({label[:40]})" if label else "")
        if not label:
            errors.append(f"Field {n}: give it a label, for example Flight number.")
        elif len(label) > LABEL_MAX:
            errors.append(f"{name}: shorten the label to {LABEL_MAX} characters or fewer.")
        kind = item.get("kind")
        if kind not in KINDS:
            errors.append(f"{name}: choose what it takes: {KIND_NAMES}.")
        help_text = _text(item.get("help"), HELP_MAX)
        if len(help_text) > HELP_MAX:
            errors.append(f"{name}: shorten the help text to {HELP_MAX} characters or fewer.")
        choices: list[str] = []
        if kind == "choice":
            given = item.get("choices") if isinstance(item.get("choices"), list) else []
            choices = list(dict.fromkeys(c for c in (_text(c, CHOICE_MAX) for c in given) if c))
            if len(choices) < 2:
                errors.append(f"{name}: give at least 2 choices, one on each line.")
            elif len(choices) > MAX_CHOICES:
                errors.append(f"{name}: give at most {MAX_CHOICES} choices.")
            elif any(len(c) > CHOICE_MAX for c in choices):
                errors.append(f"{name}: shorten each choice to {CHOICE_MAX} characters or fewer.")
        field_id = item.get("id")
        field_id = field_id if isinstance(field_id, str) and field_id in existing and field_id not in used else None
        if field_id:
            used.add(field_id)
        cleaned.append({
            "id": field_id, "label": label, "kind": kind, "required": item.get("required") is True,
            "help": help_text, "choices": choices,
        })
    if errors:
        raise ValidationError({"fields": errors[:10]})
    for f in cleaned:
        if not f["id"]:
            f["id"] = f"f{next_number}"
            next_number += 1
    return cleaned, next_number


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


# How to answer a required field that was left empty: a list or yes-or-no is chosen, not filled in.
REQUIRED_HOW = {"choice": "Choose one.", "yes_no": "Choose yes or no."}


def clean_answers(fields: list[dict], raw) -> dict:
    """The answers to a form, checked against its fields. Errors are keyed by field id, all at once."""
    if not isinstance(raw, dict):
        raise ValidationError({"answers": ["Send the answers as {field id: value}."]})
    known = {f["id"] for f in fields}
    if set(raw) - known:
        raise ValidationError({"answers": ["This form changed while it was open. Open it again and fill it in again."]})
    errors: dict[str, list[str]] = {}
    answers: dict = {}
    for f in fields:
        value, label = raw.get(f["id"]), f["label"]
        if _empty(value):
            if f["required"]:
                errors[f["id"]] = [f"{label}: required. {REQUIRED_HOW.get(f['kind'], 'Fill it in.')}"]
            continue
        kind = f["kind"]
        if kind in ("text", "long_text"):
            limit = TEXT_MAX if kind == "text" else LONG_TEXT_MAX
            if not isinstance(value, str):
                errors[f["id"]] = [f"{label}: enter text."]
            elif len(value.strip()) > limit:
                errors[f["id"]] = [f"{label}: shorten it to {limit} characters or fewer."]
            else:
                answers[f["id"]] = value.strip()
        elif kind == "number":
            number = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
            if number is None and isinstance(value, str):
                try:
                    number = float(value.strip())
                except ValueError:
                    number = None
            if number is None or number != number or number in (float("inf"), float("-inf")):
                errors[f["id"]] = [f"{label}: enter a number, for example 12 or 12.5."]
            else:
                answers[f["id"]] = int(number) if float(number).is_integer() else float(number)
        elif kind == "date":
            day = value.strip() if isinstance(value, str) else ""
            try:
                if not DATE_RE.match(day):
                    raise ValueError(day)
                answers[f["id"]] = date.fromisoformat(day).isoformat()
            except ValueError:
                errors[f["id"]] = [f"{label}: enter a date such as 2026-11-16."]
        elif kind == "choice":
            if value not in f["choices"]:
                errors[f["id"]] = [f"{label}: choose one of: {', '.join(f['choices'])}."]
            else:
                answers[f["id"]] = value
        elif kind == "yes_no":
            if not isinstance(value, bool):
                errors[f["id"]] = [f"{label}: choose yes or no."]
            else:
                answers[f["id"]] = value
    if errors:
        raise ValidationError(errors)
    return answers
