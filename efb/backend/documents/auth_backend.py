from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from documents.auth_tokens import verify_token

class DemoAccount:
    """Represents an authenticated EFB account. This is not a Django databse user."""

    def __init__(self, account):
        self.id = account["id"]
        self.role = account["role"]
        self.fleet = account["fleet"]

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_username(self):
        return self.id

    # Django-style permission checks, so the write permissions in
    # documents/permissions.py work with these accounts too. Only an admin
    # holds model permissions; pilots and management hold none, which is
    # enough for endpoints such as annotation sync that need a signed-in
    # account and no permission.
    def has_perm(self, perm, obj=None):
        return self.role == "admin"

    def has_perms(self, perm_list, obj=None):
        return all(self.has_perm(perm, obj) for perm in perm_list)

    def __str__(self):
        return self.id

class SignedTokenAuthentication(BaseAuthentication):
    """
    Authenticate requests using EFB signed tokens.
    Expected header: 
        Authorization: Token <signed-token>
    """
    keyword = "Token"

    def authenticate(self, request):
        header = request.headers.get("Authorization", "")

        if not header:
            return None

        parts = header.split()

        if not parts or parts[0].lower() != self.keyword.lower():
            return None

        if len(parts) != 2:
            raise AuthenticationFailed("Invalid authorization header.")

        token = parts[1]
        if ":" not in token:
            # Not a signed EFB token (DRF tokens have no separator): let the
            # next authentication class try it.
            return None
        account = verify_token(token)

        if account is None:
            raise AuthenticationFailed("Invalid or expired token.")

        return (DemoAccount(account), token)

    def authenticate_header(self, request):
        return self.keyword