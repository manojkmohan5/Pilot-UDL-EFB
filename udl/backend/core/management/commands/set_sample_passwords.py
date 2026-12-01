"""Give the five sample accounts the sample password (UDL_SAMPLE_PASSWORD, default pass-udl-dev),
for a database whose accounts were created with an earlier one:
    python manage.py set_sample_passwords
"""
from django.core.management.base import BaseCommand

from core.models import User
from core.samples import SAMPLE_USERS, sample_password


class Command(BaseCommand):
    help = "Set the password of the five sample accounts to UDL_SAMPLE_PASSWORD (default pass-udl-dev). Development only."

    def handle(self, *args, **options):
        password = sample_password()
        accounts = list(User.objects.filter(username__in=[u[0] for u in SAMPLE_USERS]).order_by("username"))
        for user in accounts:
            user.set_password(password)
            user.save(update_fields=["password"])
        if not accounts:
            self.stdout.write("No sample account yet: run python manage.py load_samples first.")
            return
        names = ", ".join(user.username for user in accounts)
        self.stdout.write(self.style.SUCCESS(f"Sample password set for {names}."))
