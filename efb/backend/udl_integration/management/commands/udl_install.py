"""Install a ``user``-download package on a pilot's behalf (same as the download endpoint)."""

import json

from django.core.management.base import BaseCommand, CommandError

from udl_integration.client import UdlClient, UdlError
from udl_integration.locking import SyncBusy
from udl_integration.models import ReleasedPackage
from udl_integration.sync import refresh_packages, request_download


class Command(BaseCommand):
    help = "Download, verify, install and acknowledge one released revision by its portal revision id."

    def add_arguments(self, parser):
        parser.add_argument("revision_id", type=int)

    def handle(self, *args, revision_id, **options):
        try:
            client = UdlClient()
            if not ReleasedPackage.objects.filter(revision_id=revision_id).exists():
                refresh_packages(client)
            record, report = request_download(revision_id, client)
        except ReleasedPackage.DoesNotExist as error:
            raise CommandError(str(error)) from None
        except (UdlError, SyncBusy) as error:
            raise CommandError(str(error)) from None
        self.stdout.write(json.dumps(report.as_dict(), default=str))
        if record.status != ReleasedPackage.Status.INSTALLED:
            raise CommandError(f"Not installed: {record.last_error}")
