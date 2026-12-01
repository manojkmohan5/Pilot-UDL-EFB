"""Shared API: sign-in, users, documents and revisions (read-only).
Workstreams add their own endpoints in their own apps."""
from django.contrib.auth import authenticate, login, logout
from django.db.models import Prefetch
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from . import demo
from .models import DemoAccess, Document, Revision, User
from .serializers import DocumentSerializer, InviteSerializer, LoginSerializer, RevisionSerializer, UserSerializer


class LoginThrottle(AnonRateThrottle):
    scope = "login"


class InviteThrottle(AnonRateThrottle):
    scope = "invite"


@method_decorator(ensure_csrf_cookie, name="dispatch")
class MeView(APIView):
    """Who is signed in. Also sets the CSRF cookie the SPA sends back as X-CSRFToken."""

    permission_classes = [AllowAny]

    @extend_schema(
        summary="Who is signed in",
        description="The signed-in person, or null. Also sets the CSRF cookie that every write sends back as X-CSRFToken.",
        responses={200: UserSerializer(allow_null=True)},
    )
    def get(self, request):
        user = None
        if request.user.is_authenticated:
            user = {**UserSerializer(request.user).data, "ssi_cleared": request.user.ssi_cleared}
        return Response({"user": user})


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    @extend_schema(
        summary="Sign in",
        description="Starts a session. A wrong username or password gives 400 with one message for both; attempts are rate-limited.",
        request=LoginSerializer, responses={200: UserSerializer},
    )
    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = authenticate(request, username=data.validated_data["username"], password=data.validated_data["password"])
        if user is None or not user.is_active:
            return Response(
                {"detail": "Sign-in failed. Check the username and password and try again."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        login(request, user)
        return Response({"user": UserSerializer(user).data})


DEMO_HELP = (
    "On a device that may see them (it gave the invitation code, or the super admin shows them to everyone): `unlocked` "
    "true, the sample `accounts` (username, name, role, role_label) and the `password` they share. Otherwise `unlocked` "
    "false and `invite`: whether the invitation code would unlock them. Never cached."
)


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"  # the accounts and their password stay out of every cache
    return response


class DemoAccessView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(summary="Demo access on this device", description=DEMO_HELP, responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return _no_store(Response(demo.access(request)))


class DemoUnlockView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [InviteThrottle]

    @extend_schema(
        summary="Unlock demo access on this device with the invitation code",
        description=(
            "Checks `code` against the invitation code the super admin set (until they set one, UDL_DEMO_INVITE_CODE). "
            "When it matches, marks this device with a signed cookie for a year (a new code asks every device again) and "
            "answers as GET /api/auth/demo/. A wrong code, or demo access the super admin closed, is a 400 on `code`; "
            "attempts are rate-limited."
        ),
        request=InviteSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        body = InviteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        setting = demo.current()
        if setting.mode == DemoAccess.Mode.OPEN:  # shown to everyone: nothing to unlock
            return _no_store(Response(demo.access(request)))
        if not setting.asks_code:
            return Response(
                {"code": ["Demo access is closed. Ask the demonstration host."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not demo.code_matches(setting, body.validated_data["code"]):
            return Response(
                {"code": ["That code is not right. Check it with the demonstration host, then try again."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response = Response({"unlocked": True, **demo.accounts()})
        demo.remember(response, setting)
        return _no_store(response)


class LogoutView(APIView):
    @extend_schema(summary="Sign out", description="Ends the session.", request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema_view(get=extend_schema(summary="Active accounts", description="For owner-contact pickers."))
class UserListView(generics.ListAPIView):
    """Active accounts, for owner-contact pickers."""

    queryset = User.objects.filter(is_active=True).order_by("last_name", "first_name")
    serializer_class = UserSerializer


@extend_schema_view(
    list=extend_schema(summary="Documents with every revision and its state"),
    retrieve=extend_schema(summary="One document by its docId"),
)
class DocumentViewSet(viewsets.ReadOnlyModelViewSet):
    """Documents with every revision and its derived state. Looked up by the client's docId."""

    serializer_class = DocumentSerializer
    lookup_field = "doc_id"
    lookup_value_regex = r"[A-Za-z0-9\-]+"
    queryset = Document.objects.select_related("owner_contact").prefetch_related(
        Prefetch("revisions", queryset=Revision.objects.select_related("author", "approved_by", "published_by"))
    )


@extend_schema_view(get=extend_schema(summary="One revision", description="A revision with its derived state."))
class RevisionDetailView(generics.RetrieveAPIView):
    serializer_class = RevisionSerializer
    queryset = Revision.objects.select_related("document", "author", "approved_by", "published_by")
