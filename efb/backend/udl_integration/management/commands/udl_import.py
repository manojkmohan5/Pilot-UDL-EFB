"""File-based delivery (spec 16): import package ZIPs from the portal's outbox."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from udl_integration.installer import Expected, InstallError, install_bytes
from udl_integration.models import ReleasedPackage


class Command(BaseCommand):
    help = "Verify and install one or more udl-release/1 package ZIP files."

    def add_arguments(self, parser):
        parser.add_argument("paths", nargs="+", help="Package .zip files or folders holding them.")
        parser.add_argument("--revision-id", type=int, help="The portal revision id (single file only).")

    def handle(self, *args, paths, revision_id=None, **options):
        files: list[Path] = []
        for raw in paths:
            path = Path(raw)
            if path.is_dir():
                files.extend(sorted(path.glob("*.package.zip")) or sorted(path.glob("*.zip")))
            elif path.is_file():
                files.append(path)
            else:
                raise CommandError(f"{raw} does not exist.")
        if revision_id is not None and len(files) != 1:
            raise CommandError("--revision-id can only be given with a single package.")
        failures = 0
        for path in files:
            size = path.stat().st_size
            if size > settings.UDL_MAX_PACKAGE_BYTES:
                self.stderr.write(f"FAILED {path.name}: {size} bytes is over the package size limit.")
                failures += 1
                continue
            try:
                result = install_bytes(
                    path.read_bytes(),
                    expected=Expected(revision_id=revision_id) if revision_id is not None else None,
                    source=ReleasedPackage.Source.FILE,
                )
            except InstallError as error:
                self.stderr.write(f"FAILED {path.name}: {error}")
                failures += 1
                continue
            record = result.package
            state = "already installed" if result.already_installed else "installed"
            self.stdout.write(f"{state}: {record.doc_id} {record.label} (revision {record.revision_number}) from {path.name}")
        if failures:
            raise CommandError(f"{failures} package(s) were not installed.")
