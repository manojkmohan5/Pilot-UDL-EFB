from django.core.management.base import BaseCommand, CommandError

from core.models import Revision
from review.compare import compare
from review.keys import check_keys, load_key

PAIRS = [("FM-S100", 0, 1), ("FM-S100", 1, 2), ("FM-S100", 2, 3)]


class Command(BaseCommand):
    help = (
        "Check the compare engine against the client's three FM-S100 revision keys; exits non-zero on any "
        "mismatch. Runs the engine itself, never a cached comparison."
    )

    def handle(self, *args, **options):
        failed = 0
        for doc_id, a, b in PAIRS:
            key = load_key(doc_id, a, b)
            if key is None:
                raise CommandError(f"No key file for {doc_id} Rev {a} to Rev {b}. Check SAMPLE_DATA_DIR.")
            try:
                rev_a, rev_b = (Revision.objects.select_related("document").get(document__doc_id=doc_id, number=n) for n in (a, b))
            except Revision.DoesNotExist as e:
                raise CommandError(f"{doc_id} Rev {a} or Rev {b} is not loaded. Run: python manage.py load_samples") from e
            self.stdout.write(f"\n{doc_id} Rev {a} to Rev {b}")
            for row in check_keys(compare(rev_a, rev_b), key):
                verdict = "Pass" if row["ok"] else "Fail"
                self.stdout.write(f"  {row['name']:<16} ours {row['ours']:>4}  theirs {row['theirs']:>4}  {verdict}")
                if not row["ok"]:
                    failed += 1
                    self.stdout.write(f"    only ours: {', '.join(row['only_ours']) or '-'}")
                    self.stdout.write(f"    only theirs: {', '.join(row['only_theirs']) or '-'}")
        total = len(PAIRS) * 7
        if failed:
            raise CommandError(f"{failed} of {total} rows failed.")
        self.stdout.write(self.style.SUCCESS(f"\nAll {total} rows pass."))
