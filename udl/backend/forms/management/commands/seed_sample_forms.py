"""Two sample forms for development and demonstrations. Safe to run again: a form whose title is
already in use is left as it is. Run `load_samples` first: the forms are sent to sample accounts."""
from django.core.management.base import BaseCommand

from core.audit import Action, record
from core.models import Document, User
from forms.fields import clean_fields
from forms.models import Form
from forms.views import names

SAMPLES = [
    {
        "title": "Manual feedback",
        "description": "Tell the owner of the Flight Operations Manual about an error, an unclear step or something missing.",
        "document": "FOM",
        "recipients": ["alex.rivera"],
        "fields": [
            {"label": "Where in the manual", "kind": "text", "required": True, "help": "The topic number or node ID, for example 03.50.4."},
            {"label": "What is wrong or unclear", "kind": "long_text", "required": True},
            {"label": "Kind of problem", "kind": "choice", "required": True, "choices": ["Error", "Unclear wording", "Missing information", "Other"]},
            {"label": "Affects safety", "kind": "yes_no"},
        ],
    },
    {
        "title": "Station irregularity report",
        "description": "Report a problem at a station: ground handling, fuel, facilities or local procedures.",
        "document": "WOM",
        "recipients": ["dana.brooks", "priya.nair"],
        "fields": [
            {"label": "Station", "kind": "text", "required": True, "help": "For example Sample Station S01."},
            {"label": "Date of the event", "kind": "date", "required": True},
            {"label": "Flight number", "kind": "text"},
            {"label": "Fuel on board (kg)", "kind": "number"},
            {"label": "What happened", "kind": "long_text", "required": True},
        ],
    },
]


class Command(BaseCommand):
    help = "Create two sample forms (development and demonstration data; safe to run again)."

    def handle(self, *args, **options):
        for sample in SAMPLES:
            if Form.objects.filter(title=sample["title"]).exists():
                self.stdout.write(f"{sample['title']}: already there")
                continue
            people = list(User.objects.filter(username__in=sample["recipients"], is_active=True).order_by("username"))
            if not people:
                self.stderr.write(f"{sample['title']}: skipped, none of {', '.join(sample['recipients'])} exists. Run load_samples first.")
                continue
            fields, next_field = clean_fields(sample["fields"])
            form = Form.objects.create(
                title=sample["title"], description=sample["description"],
                document=Document.objects.filter(doc_id=sample["document"]).first(), fields=fields, next_field=next_field,
            )
            form.recipients.set(people)
            sent_to = names([u.display_name for u in people])
            record(Action.FORM_CREATED, document=form.document, detail=f"{form.title}, sent to {sent_to} (sample)")
            self.stdout.write(f"{form.title}: created, sent to {sent_to}")
