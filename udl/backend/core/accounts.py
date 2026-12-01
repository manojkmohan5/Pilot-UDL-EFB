"""The super admin's API, mounted at /api/accounts/ and /api/demo-access/: create accounts, change their
names, role and department, enable or disable them, set passwords, and decide how the sign-in page
offers the demo accounts. Only the super admin may call these (permissions.can_manage_accounts); every
change is audited. Nobody can disable their own account or change their own role, so the super admin
cannot lock themselves out."""
from __future__ import annotations

import re

from django.contrib.auth import password_validation, update_session_auth_hash
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models.functions import Lower
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import demo, permissions, ssi
from .audit import Action, record
from .models import DemoAccess, Document, User

R = User.Role
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,48}[a-z0-9]$")
USERNAME_HELP = (
    "Use 3 to 50 lowercase letters, digits, dots, hyphens or underscores, starting and ending with a letter or digit, "
    "for example jordan.chen."
)
PASSWORD_HELP = "Give a password of at least 12 characters."


def _name_errors(what: str) -> dict:
    return {"required": f"Give the person's {what}.", "blank": f"Give the person's {what}.", "max_length": f"Keep the {what} to 150 characters or fewer."}


def _account(user: User, me: User) -> dict:
    return {
        "id": user.pk,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "name": user.display_name,
        "role": user.role,
        "role_label": user.get_role_display(),
        "department": user.department,
        "is_active": user.is_active,
        "ssi_cleared": user.ssi_cleared,
        "last_login": user.last_login,
        "date_joined": user.date_joined,
        "is_you": user.pk == me.pk,
    }


def _check_password(password: str, user: User) -> None:
    """Django's password rules (settings.AUTH_PASSWORD_VALIDATORS): a 400 on `password` saying what to fix."""
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as problems:
        raise ValidationError({"password": list(problems.messages)}) from None


def _admin_flags(user: User) -> None:
    """Administrators and the super admin may also open the Django admin; nobody else."""
    user.is_staff = user.is_superuser = user.role in User.ADMIN_ROLES


ROLE_FIELD = {"choices": R.choices, "error_messages": {"invalid_choice": "Choose one of the roles in the list.", "required": "Choose a role."}}
DEPARTMENT_FIELD = {"max_length": 120, "required": False, "allow_blank": True, "error_messages": {"max_length": "Keep the department to 120 characters or fewer."}}


class NewAccountSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=50, error_messages={"required": USERNAME_HELP, "blank": USERNAME_HELP, "max_length": USERNAME_HELP})
    first_name = serializers.CharField(max_length=150, error_messages=_name_errors("first name"))
    last_name = serializers.CharField(max_length=150, error_messages=_name_errors("last name"))
    role = serializers.ChoiceField(**ROLE_FIELD)
    department = serializers.CharField(default="", **DEPARTMENT_FIELD)
    ssi_cleared = serializers.BooleanField(default=False)
    password = serializers.CharField(trim_whitespace=False, max_length=128, error_messages={"required": PASSWORD_HELP, "blank": PASSWORD_HELP})

    def validate_username(self, value: str) -> str:
        value = value.strip().lower()
        if not USERNAME_RE.match(value):
            raise ValidationError(USERNAME_HELP)
        if User.objects.filter(username__iexact=value).exists():
            raise ValidationError(f"{value} is already taken. Choose another user ID.")
        return value


class AccountChangeSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False, error_messages=_name_errors("first name"))
    last_name = serializers.CharField(max_length=150, required=False, error_messages=_name_errors("last name"))
    role = serializers.ChoiceField(required=False, **ROLE_FIELD)
    department = serializers.CharField(**DEPARTMENT_FIELD)
    is_active = serializers.BooleanField(required=False)
    ssi_cleared = serializers.BooleanField(required=False)


class PasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False, max_length=128, error_messages={"required": PASSWORD_HELP, "blank": PASSWORD_HELP})


def _account_or_404(pk: int, *, lock: bool = False) -> User:
    users = User.objects.select_for_update() if lock else User.objects
    user = users.filter(pk=pk).first()
    if user is None:
        raise NotFound(f"There is no account {pk}.")
    return user


@extend_schema(tags=["accounts"])
class AccountsView(APIView):
    @extend_schema(
        summary="Every account, for the super admin",
        description=(
            "`accounts` (name, user ID, role, department, enabled or not, last sign-in; `is_you` marks the super admin's "
            "own), `roles` to choose from, and the `departments` already in use. The super admin only."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        permissions.require(permissions.can_manage_accounts(request.user))
        users = User.objects.order_by(Lower("username"))
        used = set(User.objects.exclude(department="").values_list("department", flat=True))
        used |= set(Document.objects.exclude(owner_department="").values_list("owner_department", flat=True))
        return Response({
            "accounts": [_account(user, request.user) for user in users],
            "roles": [{"value": value, "label": label} for value, label in R.choices],
            "departments": sorted(used, key=str.lower),
        })

    @extend_schema(
        summary="Create an account",
        description=(
            "The super admin only. `username` is the user ID people sign in with (lowercase); the password must meet the "
            "password rules (at least 12 characters, not too common, not like the name). Audited."
        ),
        request=NewAccountSerializer,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        permissions.require(permissions.can_manage_accounts(request.user))
        body = NewAccountSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        if data["ssi_cleared"]:
            ssi.require_cleared(request.user, "clear an account for SSI")
        user = User(
            username=data["username"], first_name=data["first_name"].strip(), last_name=data["last_name"].strip(),
            role=data["role"], department=data["department"].strip(), ssi_cleared=data["ssi_cleared"],
        )
        _check_password(data["password"], user)
        _admin_flags(user)
        user.set_password(data["password"])
        try:
            with transaction.atomic():
                user.save()
                cleared = ", cleared for SSI" if user.ssi_cleared else ""
                record(Action.ACCOUNT_CREATED, actor=request.user, detail=f"{user.username}, {user.get_role_display()}{cleared}")
        except IntegrityError:  # the same user ID created at the same moment
            raise ValidationError({"username": [f"{user.username} is already taken. Choose another user ID."]}) from None
        return Response(_account(user, request.user), status=status.HTTP_201_CREATED)


@extend_schema(tags=["accounts"])
class AccountView(APIView):
    @extend_schema(
        summary="Change an account",
        description=(
            "The super admin only. Any of `first_name`, `last_name`, `role`, `department`, `is_active` (false disables "
            "the account: it can no longer sign in, and is signed out) and `ssi_cleared` (may open manuals marked SSI). "
            "Nobody can change their own role or SSI clearance, or disable their own account. Audited."
        ),
        request=AccountChangeSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def patch(self, request, pk: int):
        permissions.require(permissions.can_manage_accounts(request.user))
        body = AccountChangeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        with transaction.atomic():
            user = _account_or_404(pk, lock=True)
            if user.pk == request.user.pk:
                if "role" in data and data["role"] != user.role:
                    raise ValidationError({"role": ["You cannot change your own role. Another super admin can."]})
                if data.get("is_active") is False:
                    raise ValidationError({"is_active": ["You cannot disable your own account. Another super admin can."]})
                if "ssi_cleared" in data and data["ssi_cleared"] != user.ssi_cleared:
                    raise ValidationError({"ssi_cleared": ["You cannot change your own SSI clearance. Another super admin can."]})
            changes = []
            for field, label in (("first_name", "first name"), ("last_name", "last name"), ("department", "department")):
                if field in data and data[field].strip() != getattr(user, field):
                    setattr(user, field, data[field].strip())
                    changes.append(f"{label} changed")
            if "role" in data and data["role"] != user.role:
                was = user.get_role_display()
                user.role = data["role"]
                _admin_flags(user)
                changes.append(f"role changed from {was} to {user.get_role_display()}")
            if "ssi_cleared" in data and data["ssi_cleared"] != user.ssi_cleared:
                ssi.require_cleared(request.user, "change an account's SSI clearance")
                user.ssi_cleared = data["ssi_cleared"]
                changes.append("cleared for SSI" if user.ssi_cleared else "SSI clearance withdrawn")
            switched = "is_active" in data and data["is_active"] != user.is_active
            if switched:
                user.is_active = data["is_active"]
            user.save()
            if changes:
                record(Action.ACCOUNT_UPDATED, actor=request.user, detail=f"{user.username}: {'; '.join(changes)}")
            if switched:
                record(Action.ACCOUNT_ENABLED if user.is_active else Action.ACCOUNT_DISABLED, actor=request.user, detail=user.username)
        return Response(_account(user, request.user))


@extend_schema(tags=["accounts"])
class AccountPasswordView(APIView):
    @extend_schema(
        summary="Set an account's password",
        description="The super admin only. The password must meet the password rules. Its other sessions are signed out. Audited.",
        request=PasswordSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        permissions.require(permissions.can_manage_accounts(request.user))
        body = PasswordSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        with transaction.atomic():
            user = _account_or_404(pk, lock=True)
            if user.ssi_cleared and user.pk != request.user.pk:  # whoever knows the password could read SSI
                ssi.require_cleared(request.user, "set the password of an account cleared for SSI")
            _check_password(body.validated_data["password"], user)
            user.set_password(body.validated_data["password"])
            user.save(update_fields=["password"])
            record(Action.PASSWORD_SET, actor=request.user, detail=user.username)
        if user.pk == request.user.pk:
            update_session_auth_hash(request, user)  # keep the super admin signed in here
        return Response(_account(user, request.user))


CODE_HELP = "Give an invitation code of 6 to 200 characters, or choose another option for the demo accounts."


class DemoSettingSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=DemoAccess.Mode.choices, error_messages={"invalid_choice": "Choose one of the options for the demo accounts.", "required": "Choose one of the options for the demo accounts."})
    code = serializers.CharField(max_length=200, required=False, allow_blank=True, default="", error_messages={"max_length": CODE_HELP})

    def validate(self, attrs):
        attrs["code"] = attrs["code"].strip()
        if attrs["mode"] == DemoAccess.Mode.CODE and len(attrs["code"]) < 6:
            raise ValidationError({"code": [CODE_HELP]})
        return attrs


def _demo_setting() -> dict:
    row = DemoAccess.objects.select_related("updated_by").filter(pk=1).first()
    setting = demo.current()
    return {
        "mode": setting.mode,
        "code": setting.code,
        "modes": [{"value": value, "label": label} for value, label in DemoAccess.Mode.choices],
        "updated_at": row.updated_at if row else None,
        "updated_by": row.updated_by.display_name if row and row.updated_by else None,
    }


@extend_schema(tags=["accounts"])
class DemoSettingView(APIView):
    @extend_schema(
        summary="How the sign-in page offers the demo accounts",
        description="The super admin only. `mode` (code, hidden or open), the invitation `code`, the `modes` to choose from, and who changed it last.",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        permissions.require(permissions.can_manage_accounts(request.user))
        response = Response(_demo_setting())
        response["Cache-Control"] = "no-store"
        return response

    @extend_schema(
        summary="Change how the sign-in page offers the demo accounts",
        description=(
            "The super admin only. `mode`: `code` (shown after the invitation code), `hidden` (nobody can unlock them) or "
            "`open` (shown to everyone). `code` is required for `code`. A new code asks every device for it again. Audited."
        ),
        request=DemoSettingSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def put(self, request):
        permissions.require(permissions.can_manage_accounts(request.user))
        body = DemoSettingSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        mode, code = body.validated_data["mode"], body.validated_data["code"]
        with transaction.atomic():
            before = demo.current()
            DemoAccess.objects.update_or_create(pk=1, defaults={"mode": mode, "code": code, "updated_by": request.user})
            notes = []
            if mode != before.mode:
                notes.append(f"demo accounts now {DemoAccess.Mode(mode).label.lower()}")
            if code != before.code:
                notes.append("invitation code changed, so every device is asked for it again")
            if notes:
                record(Action.DEMO_ACCESS_CHANGED, actor=request.user, detail="; ".join(notes).capitalize())
        response = Response(_demo_setting())
        response["Cache-Control"] = "no-store"
        return response
