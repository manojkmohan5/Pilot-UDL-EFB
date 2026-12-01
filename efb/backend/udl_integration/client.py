"""HTTP client for the admin portal's public API (integration spec v1.0, section 7).

Standard library only. The consumer token is sent as ``Authorization: Bearer``
on every request and nowhere else: it is not logged, not included in
exception messages or ``repr``, and redirects are refused so it is never
forwarded to another address. Routes taken from responses (``package``) must
be portal-relative ``/api/public/`` paths.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import socket
import time
from typing import Any
from urllib import error as urlerror
from urllib import parse, request

from django.conf import settings

logger = logging.getLogger(__name__)

_CHUNK = 64 * 1024


class UdlError(Exception):
    """Base class. ``retryable`` marks failures worth trying again later."""

    retryable = False

    def __init__(self, message: str, *, status: int | None = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


class UdlConfigurationError(UdlError):
    pass


class UdlNetworkError(UdlError):
    retryable = True


class UdlServerError(UdlError):
    retryable = True


class UdlAuthError(UdlError):
    """401 (missing, malformed, unknown or deactivated token) or 403."""


class UdlNotFound(UdlError):
    pass


class UdlBadRequest(UdlError):
    pass


class UdlResponseError(UdlError):
    """The portal answered, but not with what the specification describes."""


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise urlerror.HTTPError(req.full_url, code, "Redirects are not followed", headers, fp)


@dataclass(frozen=True)
class UdlConfig:
    base_url: str
    token: str
    timeout: float = 30.0
    download_timeout: float = 300.0
    max_retries: int = 3
    max_package_bytes: int = 64 * 1024 * 1024

    def __repr__(self) -> str:  # never show the token
        return f"UdlConfig(base_url={self.base_url!r}, token=<redacted>)"

    @classmethod
    def from_settings(cls) -> "UdlConfig":
        from udl_integration.handoff import current_key  # handoff.py imports this module

        base_url = (getattr(settings, "UDL_BASE_URL", "") or "").rstrip("/")
        if not base_url:
            raise UdlConfigurationError("UDL_BASE_URL is not set.")
        scheme = parse.urlsplit(base_url).scheme
        if scheme not in {"http", "https"}:
            raise UdlConfigurationError("UDL_BASE_URL must start with http:// or https://.")
        token = current_key()  # the key collected from the portal, else UDL_EFB_TOKEN
        if not token:
            raise UdlConfigurationError(
                "No consumer key yet: United Document Library has not sent one (Distribution, New consumer, "
                "Send this key to Pilot EFB), and UDL_EFB_TOKEN is not set."
            )
        return cls(
            base_url=base_url,
            token=token,
            timeout=float(settings.UDL_REQUEST_TIMEOUT),
            download_timeout=float(settings.UDL_DOWNLOAD_TIMEOUT),
            max_retries=max(0, int(settings.UDL_MAX_RETRIES)),
            max_package_bytes=int(settings.UDL_MAX_PACKAGE_BYTES),
        )


def take_handoff(base_url: str, secret: str, *, timeout: float = 10.0, opener=None) -> dict | None:
    """``POST /api/public/handoff/``: the consumer key the portal holds for this app, or None when none waits.

    The pairing secret is sent in its own header, never a Bearer token, and
    redirects are refused as everywhere else. The answer carries a key, so
    it is never logged.
    """
    req = request.Request(
        f"{base_url.rstrip('/')}/api/public/handoff/",
        data=b"",
        method="POST",
        headers={"X-Handoff-Secret": secret, "Accept": "application/json", "User-Agent": "pilot-efb-udl-client/1"},
    )
    try:
        with (opener or request.build_opener(_NoRedirect)).open(req, timeout=timeout) as response:
            if response.status == 204:
                return None
            raw = UdlClient._read(response, 64 * 1024)
    except urlerror.HTTPError as error:
        label = f"POST /api/public/handoff/ returned {error.code}"
        if error.code in (401, 403):
            raise UdlAuthError(f"{label}: the portal refused the pairing secret.", status=error.code) from None
        if error.code == 404:
            raise UdlNotFound(f"{label}: the portal was not started with a pairing secret.", status=404) from None
        if error.code >= 500 or error.code == 429:
            raise UdlServerError(label, status=error.code) from None
        raise UdlResponseError(label, status=error.code) from None
    except (urlerror.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as error:
        raise UdlNetworkError(f"POST /api/public/handoff/ failed: {getattr(error, 'reason', error)}") from None
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise UdlResponseError("POST /api/public/handoff/ did not return JSON.") from None
    if not isinstance(body, dict) or not isinstance(body.get("key"), str) or not body["key"].strip():
        raise UdlResponseError("POST /api/public/handoff/ did not return a key.")
    return body


def _error_detail(body: Any) -> str:
    if isinstance(body, dict):
        if isinstance(body.get("detail"), str):
            return body["detail"]
        return "; ".join(f"{key}: {value}" for key, value in body.items())[:500]
    return ""


class UdlClient:
    def __init__(self, config: UdlConfig | None = None, *, opener=None, sleep=time.sleep):
        self.config = config or UdlConfig.from_settings()
        self._opener = opener or request.build_opener(_NoRedirect)
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"UdlClient({self.config.base_url!r})"

    # -- transport -------------------------------------------------------

    def _url(self, route: str, params: dict | None = None) -> str:
        if not route.startswith("/") or route.startswith("//"):
            raise UdlResponseError(f"Refusing route {route!r}: it must be a path on the portal.")
        query = f"?{parse.urlencode(params)}" if params else ""
        return f"{self.config.base_url}{route}{query}"

    def _open(self, method: str, route: str, *, params=None, body=None, timeout=None, limit=None):
        url = self._url(route, params)
        data = None
        headers = {
            "Authorization": f"Bearer {self.config.token}",
            "Accept": "application/json",
            "User-Agent": "pilot-efb-udl-client/1",
        }
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout or self.config.timeout) as response:
                status = response.status
                payload = self._read(response, limit)
        except urlerror.HTTPError as error:
            status = error.code
            raw = error.read() if error.fp else b""
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = None
            detail = _error_detail(parsed)
            label = f"{method} {route} returned {status}" + (f": {detail}" if detail else "")
            if status in (401, 403):
                raise UdlAuthError(label, status=status, body=parsed) from None
            if status == 404:
                raise UdlNotFound(label, status=status, body=parsed) from None
            if status == 400:
                raise UdlBadRequest(label, status=status, body=parsed) from None
            if 300 <= status < 400:
                raise UdlResponseError(f"{method} {route} redirected; redirects are not followed.", status=status) from None
            if status >= 500 or status == 429:
                raise UdlServerError(label, status=status, body=parsed) from None
            raise UdlResponseError(label, status=status, body=parsed) from None
        except (urlerror.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise UdlNetworkError(f"{method} {route} failed: {reason}") from None
        return status, payload

    @staticmethod
    def _read(response, limit: int | None) -> bytes:
        declared = response.headers.get("Content-Length")
        if limit is not None and declared and declared.isdigit() and int(declared) > limit:
            raise UdlResponseError(f"Response of {declared} bytes is larger than the {limit}-byte limit.")
        chunks, total = [], 0
        while True:
            chunk = response.read(_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if limit is not None and total > limit:
                raise UdlResponseError(f"Response is larger than the {limit}-byte limit.")
            chunks.append(chunk)
        return b"".join(chunks)

    def _request(self, method: str, route: str, *, retry: bool = True, **kwargs):
        attempts = 1 + (self.config.max_retries if retry else 0)
        for attempt in range(1, attempts + 1):
            try:
                return self._open(method, route, **kwargs)
            except UdlError as error:
                if not error.retryable or attempt == attempts:
                    raise
                delay = min(2 ** (attempt - 1), 10)
                logger.warning("UDL %s %s failed (%s); retry %d in %ss", method, route, error, attempt, delay)
                self._sleep(delay)
        raise AssertionError("unreachable")

    def _json(self, method: str, route: str, **kwargs):
        status, raw = self._request(method, route, limit=8 * 1024 * 1024, **kwargs)
        try:
            return status, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise UdlResponseError(f"{method} {route} did not return JSON.", status=status) from None

    # -- routes used by the processing cycle (spec 5.1) -------------------

    def events(self, since: str | None = None) -> tuple[list[dict], str]:
        params = {"since": since} if since else None
        _, body = self._json("GET", "/api/public/events/", params=params)
        if not isinstance(body, dict) or not isinstance(body.get("events"), list) or not isinstance(body.get("next"), str):
            raise UdlResponseError("GET /api/public/events/ did not return {events, next}.")
        return body["events"], body["next"]

    def packages(self) -> dict:
        _, body = self._json("GET", "/api/public/packages/")
        if not isinstance(body, dict) or not isinstance(body.get("packages"), list):
            raise UdlResponseError("GET /api/public/packages/ did not return {consumer, packages}.")
        return body

    def download_package(self, route: str) -> bytes:
        path = parse.urlsplit(route)
        if path.scheme or path.netloc or not path.path.startswith("/api/public/") or ".." in path.path.split("/"):
            raise UdlResponseError(f"Refusing package route {route!r}: not a portal /api/public/ path.")
        _, raw = self._request(
            "GET", route, timeout=self.config.download_timeout, limit=self.config.max_package_bytes
        )
        return raw

    def acknowledge(self, revision_id: int) -> dict:
        """POST /api/public/ack/. Idempotent on the portal: 201 first, then 200."""
        status, body = self._json("POST", "/api/public/ack/", body={"revision": int(revision_id)})
        if status not in (200, 201) or not isinstance(body, dict) or "deliveredAt" not in body:
            raise UdlResponseError(f"POST /api/public/ack/ returned {status} without deliveredAt.", status=status)
        return {"status": status, **body}

    # -- other read routes (spec 7) ----------------------------------------

    def documents(self) -> list:
        return self._json("GET", "/api/public/documents/")[1]

    def in_force(self, doc_id: str, on: str | None = None) -> dict:
        return self._json("GET", f"/api/public/documents/{parse.quote(doc_id, safe='')}/in-force/", params={"on": on} if on else None)[1]

    def document_manifest(self, doc_id: str) -> dict:
        return self._json("GET", f"/api/public/documents/{parse.quote(doc_id, safe='')}/manifest/")[1]

    def revision(self, revision_id: int) -> dict:
        return self._json("GET", f"/api/public/revisions/{int(revision_id)}/")[1]

    def tree(self, revision_id: int) -> dict:
        return self._json("GET", f"/api/public/revisions/{int(revision_id)}/tree/")[1]

    def node(self, revision_id: int, node_id: str) -> dict:
        return self._json("GET", f"/api/public/revisions/{int(revision_id)}/nodes/{parse.quote(node_id, safe='')}/")[1]

    def changes(self, doc_id: str, from_revision: int, to_revision: int) -> dict:
        return self._json("GET", "/api/review/changes/", params={"doc": doc_id, "from": from_revision, "to": to_revision})[1]

    def classify(self, doc_id: str, from_revision: int, to_revision: int, node_id: str) -> dict:
        params = {"doc": doc_id, "from": from_revision, "to": to_revision, "node": node_id}
        return self._json("GET", "/api/public/annotations/classify/", params=params)[1]

    def resolve(self, doc_id: str, node_id: str, on: str | None = None) -> dict:
        params = {"doc": doc_id, "node": node_id, **({"on": on} if on else {})}
        return self._json("GET", "/api/public/resolve/", params=params)[1]

    def forms(self) -> list:
        return self._json("GET", "/api/public/forms/")[1]

    def submit_form(self, form_id: int, submitted_by: str, answers: dict) -> dict:
        # Not retried: a submission is not idempotent on the portal.
        body = {"submittedBy": submitted_by, "answers": answers}
        return self._json("POST", f"/api/public/forms/{int(form_id)}/submissions/", body=body, retry=False)[1]
