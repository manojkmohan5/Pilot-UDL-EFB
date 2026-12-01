from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.audit import Action, record
from core.models import Revision, User
from core.permissions import can_comment
from core.resolve import resolve_node
from review.models import Comment

SAMPLE_COMMENTS = [
    ("jordan.chen", "fom-t0025",
     'Changing "should" to "must" makes this step mandatory on every flight. Is that intended for all fleets?'),
    ("sam.okafor", "fom-t0901", "Add the reference to the reserve fuel figure before this goes out."),
    ("priya.nair", "fom-t0217",
     "The removed caution is quoted in recurrent training material. Confirm it can go before approval."),
]


class Command(BaseCommand):
    help = "Add the three sample review comments on FOM Rev 13 (skips any already there)."

    def handle(self, *args, **options):
        try:
            rev = Revision.objects.select_related("document").get(document__doc_id="FOM", number=13)
        except Revision.DoesNotExist as e:
            raise CommandError("FOM Rev 13 is not loaded. Run: python manage.py load_samples") from e
        added = 0
        with transaction.atomic():
            for username, node_id, body in SAMPLE_COMMENTS:
                user = User.objects.filter(username=username).first()
                if user is None:
                    raise CommandError(f"Sample account {username} is missing. Run: python manage.py load_samples")
                if Comment.objects.filter(revision=rev, node_id=node_id, author=user, body=body).exists():
                    continue
                allowed = can_comment(user, rev)
                if not allowed:
                    raise CommandError(f"Cannot add the sample comments on {rev}: {allowed.why}")
                if resolve_node(rev, node_id) is None:
                    raise CommandError(f"{node_id} is not a node of {rev}.")
                Comment.objects.create(revision=rev, node_id=node_id, author=user, body=body)
                record(Action.COMMENTED, actor=user, revision=rev, node_id=node_id, detail=f"On {node_id}")
                added += 1
        self.stdout.write(self.style.SUCCESS(f"{added} sample comment(s) added on {rev}."))
