from django.core.management.base import BaseCommand

from core.audit import Action, record
from core.models import ApiToken


class Command(BaseCommand):
    help = "Issue a machine credential: --kind oxygen for the authoring tool that publishes into the ingestion API, --kind efb for a pilot app that reads released content. The token is printed once."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True, help='Who holds it, e.g. "Oxygen XML Editor" or "Test EFB"')
        parser.add_argument("--kind", required=True, choices=[k.value for k in ApiToken.Kind])

    def handle(self, *args, **options):
        token_record, token = ApiToken.issue(options["name"], options["kind"])
        record(Action.TOKEN_ISSUED, detail=f"{token_record} (command line)")
        self.stdout.write(self.style.SUCCESS(f"Issued {token_record}."))
        self.stdout.write("Token (shown once, store it safely):")
        self.stdout.write(token)
        self.stdout.write(f"Use it as:  Authorization: Bearer {token}")
