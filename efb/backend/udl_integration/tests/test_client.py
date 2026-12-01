import io
import json
from urllib import error as urlerror

from django.test import SimpleTestCase, override_settings

from udl_integration.client import (
    UdlAuthError,
    UdlClient,
    UdlConfig,
    UdlConfigurationError,
    UdlNetworkError,
    UdlNotFound,
    UdlResponseError,
    UdlServerError,
)

TOKEN = "test-token-not-real-0123456789"


class FakeResponse:
    def __init__(self, status, body: bytes, headers=None):
        self.status = status
        self._body = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, size=-1):
        return self._body.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Plays back a list of responses/exceptions and records requests."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        status, body = outcome
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        return FakeResponse(status, data)


def http_error(code, body):
    return urlerror.HTTPError("http://portal/x", code, "err", {"WWW-Authenticate": "Bearer"}, io.BytesIO(json.dumps(body).encode()))


def client(*outcomes, retries=2):
    opener = FakeOpener(*outcomes)
    config = UdlConfig(base_url="http://portal:8000", token=TOKEN, max_retries=retries, max_package_bytes=1000)
    return UdlClient(config, opener=opener, sleep=lambda s: None), opener


class ClientTests(SimpleTestCase):
    def test_sends_bearer_token_and_reads_packages(self):
        c, opener = client((200, {"consumer": "Pilot app (demo)", "packages": []}))
        self.assertEqual(c.packages()["consumer"], "Pilot app (demo)")
        req = opener.requests[0]
        self.assertEqual(req.get_header("Authorization"), f"Bearer {TOKEN}")
        self.assertEqual(req.full_url, "http://portal:8000/api/public/packages/")

    def test_events_passes_since_unchanged(self):
        c, opener = client((200, {"events": [], "next": "2026-11-24T20:14:03.270835Z"}))
        events, next_value = c.events("2026-11-24T20:00:00.5Z")
        self.assertEqual(next_value, "2026-11-24T20:14:03.270835Z")
        self.assertIn("since=2026-11-24T20%3A00%3A00.5Z", opener.requests[0].full_url)

    def test_first_events_call_omits_since(self):
        c, opener = client((200, {"events": [], "next": "x"}))
        c.events(None)
        self.assertNotIn("since", opener.requests[0].full_url)

    def test_invalid_token_is_an_auth_error_without_the_token(self):
        c, _ = client(http_error(401, {"detail": "This token is not valid or has been deactivated."}))
        with self.assertRaises(UdlAuthError) as caught:
            c.packages()
        self.assertIn("not valid", str(caught.exception))
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertNotIn(TOKEN, repr(c) + repr(c.config))

    def test_auth_errors_are_not_retried(self):
        c, opener = client(http_error(403, {"detail": "This endpoint is for a machine credential of kind: efb."}))
        with self.assertRaises(UdlAuthError):
            c.packages()
        self.assertEqual(len(opener.requests), 1)

    def test_server_error_is_retried_then_succeeds(self):
        c, opener = client(http_error(503, {}), (200, {"consumer": "c", "packages": []}))
        self.assertEqual(c.packages()["packages"], [])
        self.assertEqual(len(opener.requests), 2)

    def test_network_error_retries_then_raises(self):
        c, opener = client(urlerror.URLError("connection refused"), TimeoutError("timed out"), urlerror.URLError("down"))
        with self.assertRaises(UdlNetworkError):
            c.events()
        self.assertEqual(len(opener.requests), 3)

    def test_not_found(self):
        c, _ = client(http_error(404, {"detail": "WOM 15 DEC 2026 has not been released to Pilot app (demo)."}))
        with self.assertRaisesMessage(UdlNotFound, "has not been released"):
            c.acknowledge(99)

    def test_acknowledge_first_and_repeat(self):
        c, opener = client((201, {"revision": 15, "deliveredAt": "2026-11-24T20:16:02Z"}), (200, {"revision": 15, "deliveredAt": "2026-11-24T20:16:02Z"}))
        self.assertEqual(c.acknowledge(15)["status"], 201)
        self.assertEqual(c.acknowledge(15)["status"], 200)
        self.assertEqual(json.loads(opener.requests[0].data), {"revision": 15})

    def test_redirect_is_refused(self):
        c, _ = client(http_error(302, {}))
        with self.assertRaises(UdlResponseError):
            c.packages()

    def test_package_route_must_stay_on_the_portal(self):
        c, opener = client()
        for route in ("http://evil.example/api/public/x.zip", "//evil.example/api/public/x", "/admin/x", "/api/public/../admin/"):
            with self.subTest(route=route), self.assertRaises(UdlResponseError):
                c.download_package(route)
        self.assertEqual(opener.requests, [])

    def test_package_size_limit(self):
        c, _ = client((200, b"x" * 1001))
        with self.assertRaisesMessage(UdlResponseError, "larger than the 1000-byte limit"):
            c.download_package("/api/public/revisions/1/package.zip")

    def test_malformed_events_response(self):
        c, _ = client((200, {"items": []}))
        with self.assertRaises(UdlResponseError):
            c.events()

    def test_rate_limit_is_retryable(self):
        c, _ = client(http_error(429, {}), http_error(500, {}), http_error(502, {}))
        with self.assertRaises(UdlServerError):
            c.packages()


class ConfigTests(SimpleTestCase):
    databases = {"default"}  # the key may also be one collected from the portal (handoff.py)

    @override_settings(UDL_BASE_URL="", UDL_EFB_TOKEN=TOKEN)
    def test_base_url_required(self):
        with self.assertRaisesMessage(UdlConfigurationError, "UDL_BASE_URL"):
            UdlConfig.from_settings()

    @override_settings(UDL_BASE_URL="http://localhost:8000", UDL_EFB_TOKEN="")
    def test_token_required(self):
        with self.assertRaisesMessage(UdlConfigurationError, "UDL_EFB_TOKEN"):
            UdlConfig.from_settings()

    @override_settings(UDL_BASE_URL="ftp://portal", UDL_EFB_TOKEN=TOKEN)
    def test_scheme_checked(self):
        with self.assertRaises(UdlConfigurationError):
            UdlConfig.from_settings()
