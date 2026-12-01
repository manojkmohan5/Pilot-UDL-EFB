"""Write the release package of a released revision to a folder, for a file-based handoff:
    python manage.py export_release FM-S100 3 --out <folder>
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import NotFound

from core.audit import Action, record
from core.models import Revision
from release.package import build_package, package_name


class Command(BaseCommand):
    help = "Write the release package (ZIP) of a released revision to a folder."

    def add_arguments(self, parser):
        parser.add_argument("doc_id", help="Document id, e.g. FM-S100")
        parser.add_argument("number", type=int, help="Revision number (a bulletin's issue number)")
        parser.add_argument("--out", default=".", help="Folder to write into; created when missing")

    def handle(self, *args, doc_id, number, out, **options):
        rev = (
            Revision.objects.select_related("document")
            .filter(document__doc_id=doc_id, number=number, status=Revision.Status.RELEASED, effective_date__isnull=False)
            .first()
        )
        if rev is None:
            raise CommandError(f"{doc_id} has no released revision {number}.")
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / package_name(rev)
        try:
            data = build_package(rev)
        except NotFound as missing:
            raise CommandError(str(missing.detail)) from None
        path.write_bytes(data)
        record(Action.EXPORTED, revision=rev, detail=f"{path.name} written by export_release")
        self.stdout.write(f"Wrote {path} ({len(data):,} bytes).")
