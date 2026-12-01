from django.core.management.base import BaseCommand, CommandError

from core.samples import SAMPLE_USERS, load_all


class Command(BaseCommand):
    help = "Load the client's synthetic sample set and the five sample accounts (development and test data)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Remove every document and the audit history first")
        parser.add_argument("--data-dir", help="Folder holding xml/, pdf/, pdf-only/ and team-test/ (default: settings.SAMPLE_DATA_DIR)")

    def handle(self, *args, **options):
        try:
            load_all(options["data_dir"], reset=options["reset"], log=self.stdout.write)
        except (ValueError, FileNotFoundError) as e:
            raise CommandError(str(e)) from e
        names = ", ".join(u[0] for u in SAMPLE_USERS)
        self.stdout.write(self.style.SUCCESS(f"Sample set loaded. Sample accounts: {names} (password from UDL_SAMPLE_PASSWORD)."))
