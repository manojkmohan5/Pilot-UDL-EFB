"""Check the connection to the admin portal (acceptance tests 1-3) without installing anything."""

from django.core.management.base import BaseCommand, CommandError

from udl_integration.client import UdlClient, UdlError


class Command(BaseCommand):
    help = "Call GET /api/public/packages/ and GET /api/public/events/ and summarise the answers."

    def handle(self, *args, **options):
        try:
            client = UdlClient()
            body = client.packages()
            events, next_value = client.events()
        except UdlError as error:
            raise CommandError(f"{type(error).__name__}: {error}") from None
        self.stdout.write(f"Base URL: {client.config.base_url}")
        self.stdout.write(f"Consumer: {body.get('consumer')}")
        self.stdout.write(f"Packages released to this app: {len(body['packages'])}")
        for item in body["packages"]:
            delivered = item.get("deliveredAt") or "not delivered"
            self.stdout.write(
                f"  revisionId={item.get('revisionId')} {item.get('docId')} {item.get('label')} "
                f"(revision {item.get('revision')}, download={item.get('download')}, {delivered})"
            )
        self.stdout.write(f"Events in the last 30 days: {len(events)}; next={next_value}")
