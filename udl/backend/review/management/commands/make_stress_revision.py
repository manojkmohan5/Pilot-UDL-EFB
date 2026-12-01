"""Write a stress-test revision of a manual with several hundred known changes, and its answer key.

    python manage.py make_stress_revision                # files into MEDIA_ROOT/stress/
    python manage.py make_stress_revision --load         # also store it as a draft and check it

With --load the revision is stored as a draft of the same document (through the normal upload
path, so every check runs), compared with the revision it was made from, and the result is checked
against the key in the seven answer-key categories. The command exits with 1 if any category fails.
The files are generated output: they are written outside the repository and never committed.
"""
import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import Revision, User
from ingest.intake import Refused, receive_xml
from review.compare import compare
from review.keys import check_keys
from review.stress import Plan, build


class Command(BaseCommand):
    help = "Write a stress-test revision (several hundred known changes) and its answer key; --load stores and checks it."

    def add_arguments(self, parser):
        parser.add_argument("--source", help="XML file to start from (default: the sample FM-S100 Rev 3)")
        parser.add_argument("--out", help="Folder for the XML and the key (default: MEDIA_ROOT/stress)")
        parser.add_argument("--modified", type=int, default=Plan.modified)
        parser.add_argument("--added", type=int, default=Plan.added)
        parser.add_argument("--removed", type=int, default=Plan.removed)
        parser.add_argument("--moved", type=int, default=Plan.moved)
        parser.add_argument("--hidden", type=int, default=Plan.hidden, help="hidden moves: text re-created under a new id")
        parser.add_argument("--seed", type=int, default=Plan.seed)
        parser.add_argument("--load", action="store_true", help="store it as a draft and check the compare engine against the key")
        parser.add_argument("--as", dest="username", help="who uploads it with --load (default: the first administrator)")

    def handle(self, *args, **opts):
        source = Path(opts["source"] or Path(settings.SAMPLE_DATA_DIR) / "xml" / "FM-S100_Rev3.xml")
        if not source.is_file():
            raise CommandError(f"{source} is not a file. Give --source the manual XML to start from.")
        plan = Plan(modified=opts["modified"], added=opts["added"], removed=opts["removed"], moved=opts["moved"],
                    moved_edited=min(10, opts["moved"]), hidden=opts["hidden"], seed=opts["seed"])
        result = build(source.read_bytes(), plan)
        key = result.key
        out = Path(opts["out"] or Path(settings.MEDIA_ROOT) / "stress")
        out.mkdir(parents=True, exist_ok=True)
        stem = f"{key['docId']}_Rev{key['toRevision']}"
        xml_path = out / f"{stem}_stress.xml"
        key_path = out / f"{key['docId']}_Rev{key['fromRevision']}_to_Rev{key['toRevision']}_stress_key.json"
        xml_path.write_bytes(result.xml)
        key_path.write_text(json.dumps(key, indent=2), encoding="utf-8")
        c = result.counts
        self.stdout.write(
            f"Wrote {xml_path} and {key_path}: {c['changed']} topics changed "
            f"({c['added']} added, {c['removed']} removed, {c['moved']} moved, {c['modified']} modified)."
        )
        if not opts["load"]:
            return

        author = self._author(opts["username"])
        try:
            draft = receive_xml(result.xml, xml_path.name, source=Revision.Source.UPLOAD, author=author, actor=author)
        except Refused as refused:
            raise CommandError("The stress revision was refused: " + " ".join(refused.errors)) from None
        base = Revision.objects.filter(document=draft.document, number=key["fromRevision"]).first()
        if base is None:
            raise CommandError(f"{key['docId']} has no revision {key['fromRevision']} to compare with. Load the sample set first.")
        started = time.perf_counter()
        compared = compare(base, draft)
        seconds = time.perf_counter() - started
        rows = check_keys(compared, key)
        self.stdout.write(f"Stored as {draft.document.doc_id} {draft.display_label} (draft, id {draft.pk}). Compared in {seconds:.2f} s.")
        for row in rows:
            self.stdout.write(f"  {row['name']:16} ours {row['ours']:4}  key {row['theirs']:4}  {'Pass' if row['ok'] else 'Fail'}")
        found = {(m["removed"], m["added"]) for m in compared["possible_moves"]}
        expected = {(m["removed"], m["added"]) for m in key["hiddenMoves"]}
        self.stdout.write(f"  Hidden moves     found {len(found & expected)} of {len(expected)}, other pairs flagged {len(found - expected)}")
        if not all(row["ok"] for row in rows) or found != expected:
            raise CommandError("The compare engine does not match the stress-test key.")

    def _author(self, username: str | None) -> User:
        if username:
            user = User.objects.filter(username=username).first()
            if user is None:
                raise CommandError(f"There is no account {username}. Give --as an existing user ID.")
            return user
        user = User.objects.filter(role__in=User.ADMIN_ROLES, is_active=True).order_by("pk").first()
        if user is None:
            raise CommandError("No administrator account exists. Give --as a user ID, or run load_samples first.")
        return user
