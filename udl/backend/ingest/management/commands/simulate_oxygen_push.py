"""Publish a manual into United Document Library the way Oxygen XML Editor's publishing step would.

It makes a real HTTP request to a running server with an authoring-tool token and prints the
server's answer: the HTTP status, then the message or each error on its own line. The exit code
is 0 when the manual was received (201) and 1 otherwise. It imports no Django models and uses
only the Python standard library, so it could run on a machine that has nothing but Python.

Demonstration, from backend/ (see also backend/ingest/README.md):

  1. python manage.py create_token --name "Oxygen XML Editor" --kind oxygen
  2. python manage.py runserver
  3. python manage.py simulate_oxygen_push ../data/team-test/WOM_Rev8_team-test.xml --token …
  4. Open the review queue: WOM Rev 8 is there as a draft, received from Oxygen.

The manual is sent as the request body (Content-Type: application/xml, with X-File-Name);
with --pdf, the manual and its rendition are sent as multipart/form-data (fields xml and pdf).
The token can also be given in the environment variable OXYGEN_TOKEN. A redirect is never
followed: the command reports it and stops, so the token and the manual go to --url only.
"""
import http.client
import json
import os
import urllib.error
import urllib.request
from email import policy
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

ENDPOINT = "/api/ingest/publish/"


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """urllib would repeat a request answered with 301, 302 or 303 at the new address, as a GET
    with the same headers, so the token would go wherever the redirect points. Here a redirect
    is never followed: the answer reaches the command as it is (an HTTPError with its status)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def multipart(parts: list[tuple[str, Path, str]]) -> tuple[bytes, str]:
    """A multipart/form-data body built with email.mime: (field, file, MIME subtype) per part.
    Each file is base64-encoded, so its bytes cannot be altered on the way."""
    form = MIMEMultipart("form-data")
    for field, path, subtype in parts:
        part = MIMEApplication(path.read_bytes(), subtype)
        part.add_header("Content-Disposition", "form-data", name=field, filename=path.name)
        form.attach(part)
    raw = form.as_bytes(policy=policy.HTTP)
    body = raw.split(b"\r\n\r\n", 1)[1]  # the form's own headers become the request's headers
    return body, form["Content-Type"]


class Command(BaseCommand):
    help = "Publish a manual into United Document Library the way Oxygen XML Editor would (POST /api/ingest/publish/)."

    def add_arguments(self, parser):
        parser.add_argument("xml_file", help="The manual XML file")
        parser.add_argument("--pdf", help="Its PDF rendition (sent with the manual as multipart/form-data)")
        parser.add_argument("--url", default="http://localhost:8000", help="The United Document Library server (default http://localhost:8000)")
        parser.add_argument("--token", help="The authoring-tool token (default: the OXYGEN_TOKEN environment variable)")

    def handle(self, *args, **options):
        token = options["token"] or os.environ.get("OXYGEN_TOKEN")
        if not token:
            raise CommandError(
                'Give the authoring-tool token with --token or the OXYGEN_TOKEN environment variable. '
                'Issue one with: python manage.py create_token --name "Oxygen XML Editor" --kind oxygen',
                returncode=1,
            )
        xml = Path(options["xml_file"])
        pdf = Path(options["pdf"]) if options["pdf"] else None
        for path in (xml, pdf):
            if path is not None and not path.is_file():
                raise CommandError(f"{path} is not a file.", returncode=1)

        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if pdf is None:
            body = xml.read_bytes()
            # A header carries bytes: Django reads them as Latin-1 (WSGI) and the server reads that
            # back as UTF-8, so the name is sent as its UTF-8 bytes (http.client would refuse a
            # name such as Ωmega.xml, which Latin-1 cannot write).
            headers.update({"Content-Type": "application/xml", "X-File-Name": xml.name.encode("utf-8")})
        else:
            body, headers["Content-Type"] = multipart([("xml", xml, "xml"), ("pdf", pdf, "pdf")])
        url = options["url"].rstrip("/") + ENDPOINT
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.build_opener(NoRedirects).open(request, timeout=300) as response:
                status, payload = response.status, response.read()
        except urllib.error.HTTPError as error:  # 3xx (not followed), 4xx and 5xx: the server answered
            status, payload, location = error.code, error.read(), error.headers.get("Location")
            if 300 <= status < 400:
                self.stdout.write(f"HTTP {status}")
                raise CommandError(
                    f"The server redirected the push to {location or 'another address'}; it was not followed, so "
                    f"the token was sent to {url} only. Give --url the United Document Library server's own address.",
                    returncode=1,
                ) from None
        except (OSError, http.client.HTTPException) as error:  # no answer: refused, timed out or cut off
            reason = getattr(error, "reason", None) or error
            raise CommandError(f"Could not reach {url} ({reason}). Is the server running?", returncode=1) from None

        self.stdout.write(f"HTTP {status}")
        try:
            answer = json.loads(payload)
        except ValueError:
            answer = {}
        answer = answer if isinstance(answer, dict) else {}
        if answer.get("message"):
            self.stdout.write(answer["message"])
        for line in answer.get("errors") or ([answer["detail"]] if answer.get("detail") else []):
            self.stdout.write(str(line))
        if status != 201:
            raise CommandError(f"The server did not accept the manual (HTTP {status}).", returncode=1)
