"""Create the super admin, who manages accounts and demo access, from the environment:
UDL_SUPER_ADMIN_USERNAME (default super.admin) and UDL_SUPER_ADMIN_PASSWORD.
    python manage.py ensure_super_admin                 create it when it is missing
    python manage.py ensure_super_admin --set-password  also give it the password from the environment again
The password is set as given, without the password rules new accounts must meet.
"""
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.audit import Action, record
from core.models import User

NO_PASSWORD = "Set UDL_SUPER_ADMIN_PASSWORD in backend/.env (in single quotes if it has a $), then run this again."


class Command(BaseCommand):
    help = "Create the super admin account from UDL_SUPER_ADMIN_USERNAME and UDL_SUPER_ADMIN_PASSWORD."

    def add_arguments(self, parser):
        parser.add_argument("--set-password", action="store_true", help="Give an existing super admin the password from the environment again")

    def handle(self, *args, set_password=False, **options):
        username = (os.environ.get("UDL_SUPER_ADMIN_USERNAME") or "super.admin").strip().lower()
        password = os.environ.get("UDL_SUPER_ADMIN_PASSWORD", "")
        with transaction.atomic():
            user = User.objects.select_for_update().filter(username=username).first()
            if user is None:
                if not password:
                    raise CommandError(NO_PASSWORD)
                user = User(username=username, first_name="Super", last_name="Admin", role=User.Role.SUPERADMIN, ssi_cleared=True,
                            department="Administration", is_staff=True, is_superuser=True)
                user.set_password(password)
                user.save()
                record(Action.ACCOUNT_CREATED, detail=f"{username}, Super admin (ensure_super_admin)")
                self.stdout.write(self.style.SUCCESS(f"Created the super admin {username}."))
                return
            changes = []
            if user.role != User.Role.SUPERADMIN or not (user.is_active and user.is_staff and user.is_superuser):
                user.role = User.Role.SUPERADMIN
                user.is_active = user.is_staff = user.is_superuser = True
                changes.append("made the super admin and enabled")
            if set_password:
                if not password:
                    raise CommandError(NO_PASSWORD)
                user.set_password(password)
                changes.append("password set")
            if changes:
                user.save()
                record(Action.ACCOUNT_UPDATED, detail=f"{username}: {', '.join(changes)} (ensure_super_admin)")
        done = f": {', '.join(changes)}" if changes else ", nothing to change"
        self.stdout.write(self.style.SUCCESS(f"The super admin {username} exists{done}."))
