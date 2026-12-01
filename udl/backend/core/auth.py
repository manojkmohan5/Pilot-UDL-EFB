"""Bearer-token authentication for machines (core.models.ApiToken).

Token authentication is opt-in per view: the project default stays session-only, so a token
can never be used on a screen meant for a signed-in person. A view that accepts machines sets

    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [token_of_kind(ApiToken.Kind.OXYGEN)]          # machines of one kind only
    permission_classes = [IsConsumerOrUser]                              # EFB tokens or signed-in users
"""
from __future__ import annotations

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission

from .models import ApiToken, User


class ApiTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <token>`. Returns (ApiToken, token) or None when no bearer header."""

    keyword = "Bearer"

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise AuthenticationFailed("Send the token as: Authorization: Bearer <token>.")
        token = header[1].decode("utf-8", errors="replace")
        record = ApiToken.objects.filter(token_hash=ApiToken.hash(token), is_active=True).first()
        if record is None:
            raise AuthenticationFailed("This token is not valid or has been deactivated.")
        record.touch()
        return record, token

    def authenticate_header(self, request):
        return self.keyword


class ApiTokenScheme(OpenApiAuthenticationExtension):
    """Shows ApiTokenAuthentication in /api/docs/ as an HTTP Bearer scheme."""

    target_class = ApiTokenAuthentication
    name = "bearerAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "description": "A machine token issued by United Document Library: kind efb for pilot apps, kind oxygen for the authoring tool.",
        }


def token_of_kind(*kinds: str) -> type[BasePermission]:
    """Permission class that admits only an ApiToken of the given kind(s)."""

    class TokenOfKind(BasePermission):
        message = "This endpoint is for a machine credential of kind: " + ", ".join(kinds) + "."

        def has_permission(self, request, view):
            principal = request.user
            return isinstance(principal, ApiToken) and principal.kind in kinds

    TokenOfKind.__name__ = "TokenOfKind_" + "_".join(kinds)
    return TokenOfKind


class IsConsumerOrUser(BasePermission):
    """An EFB consumer token, or any signed-in person (so staff can try the public API too)."""

    message = "Sign in, or send an EFB consumer token."

    def has_permission(self, request, view):
        principal = request.user
        if isinstance(principal, ApiToken):
            return principal.kind == ApiToken.Kind.EFB
        return isinstance(principal, User) and principal.is_authenticated
