"""T4: `manage.py simulate_oxygen_push` behaves as Oxygen XML Editor would: a real HTTP request
to a running server, with a token, printing the server's answer.

The live-server tests need committed data, so they run in transactions that pytest-django
empties afterwards; it runs them after all other tests. They need nothing from the sample set.
"""
import ast
import socket
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from core.models import ApiToken, AuditEvent, Revision
from ingest.management.commands import simulate_oxygen_push
from ingest.tests.pdfs import rendition_of
from ingest.tests.test_check import wom_rev8_meta

WOM8 = "WOM_Rev8_team-test.xml"
TOKEN = "synthetic-test-token-not-a-real-credential"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def push(*args, **options) -> tuple[str, CommandError | None]:
    out = StringIO()
    try:
        call_command("simulate_oxygen_push", *args, stdout=out, **options)
    except CommandError as error:
        return out.getvalue(), error
    return out.getvalue(), None


@pytest.mark.django_db(transaction=True)
def test_a_simulated_push_reaches_a_running_server_and_a_second_one_is_a_conflict(live_server, data_dir):
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    xml = str(data_dir / "team-test" / WOM8)

    output, error = push(xml, url=live_server.url, token=token)
    assert error is None, output
    assert output.splitlines() == ["HTTP 201", "WOM 15 DEC 2026 received as a draft. It is waiting for review."]
    revision = Revision.objects.get(document__doc_id="WOM", number=8)
    assert (revision.status, revision.source, revision.author) == ("draft", "oxygen", None)
    assert revision.xml_file.name.endswith(WOM8)

    output, error = push(xml, url=live_server.url, token=token)
    assert error is not None and error.returncode == 1
    assert output.splitlines() == ["HTTP 409", "WOM 15 DEC 2026 is already in United Document Library (Draft). Upload a newer revision, with a higher <revision> number."]


@pytest.mark.django_db(transaction=True)
def test_a_simulated_push_with_a_pdf_sends_both_files_and_reads_the_token_from_the_environment(
    live_server, data_dir, tmp_path, monkeypatch
):
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    monkeypatch.setenv("OXYGEN_TOKEN", token)
    data = wom_rev8_meta(data_dir, docId="OXY-LIVE")
    xml, pdf = tmp_path / "OXY-LIVE_Rev8.xml", tmp_path / "OXY-LIVE_Rev8.pdf"
    xml.write_bytes(data)
    pdf.write_bytes(rendition_of(data))

    output, error = push(str(xml), pdf=str(pdf), url=live_server.url)
    assert error is None, output
    assert output.splitlines() == ["HTTP 201", "OXY-LIVE 15 DEC 2026 received as a draft. It is waiting for review."]
    revision = Revision.objects.get(document__doc_id="OXY-LIVE", number=8)
    assert revision.pdf_file and set(revision.nodes.values_list("pdf_page", flat=True)) == {1}  # the PDF arrived intact


@pytest.mark.django_db(transaction=True)
def test_a_file_name_outside_latin1_reaches_the_server_intact(live_server, data_dir, tmp_path):
    """An HTTP header carries bytes, which Django reads as Latin-1 and the server reads back as
    UTF-8; a name such as Ωmega cannot be written in Latin-1 at all, so it is sent in UTF-8."""
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    xml = tmp_path / "Ωmega_Rev8.xml"
    xml.write_bytes(wom_rev8_meta(data_dir, docId="OXY-OMEGA"))

    output, error = push(str(xml), url=live_server.url, token=token)
    assert error is None, output
    assert output.splitlines()[0] == "HTTP 201"
    assert AuditEvent.objects.get(doc_id="OXY-OMEGA").detail.startswith("Ωmega_Rev8.xml")
    assert Revision.objects.get(document__doc_id="OXY-OMEGA").xml_file.name.endswith("Ωmega_Rev8.xml")


@pytest.mark.django_db(transaction=True)
def test_multipart_file_names_outside_ascii_reach_the_server_intact(live_server, data_dir, tmp_path):
    """email.mime writes such a name as filename*=utf-8''… (RFC 2231), which Django reads back."""
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    data = wom_rev8_meta(data_dir, docId="OXY-OMEGA")
    xml, pdf = tmp_path / "Ωmega_Rev8.xml", tmp_path / "Ωmega_Rev8.pdf"
    xml.write_bytes(data)
    pdf.write_bytes(rendition_of(data))

    output, error = push(str(xml), pdf=str(pdf), url=live_server.url, token=token)
    assert error is None, output
    revision = Revision.objects.get(document__doc_id="OXY-OMEGA")
    assert revision.xml_file.name.endswith("Ωmega_Rev8.xml") and revision.pdf_file.name.endswith("Ωmega_Rev8.pdf")


@pytest.mark.django_db(transaction=True)
def test_a_refused_push_prints_each_error_and_exits_with_1(live_server, data_dir):
    _, token = ApiToken.issue("Oxygen XML Editor", ApiToken.Kind.OXYGEN)
    output, error = push(str(data_dir / "team-test" / "broken_missing-node-id.xml"), url=live_server.url, token=token)
    assert error is not None and error.returncode == 1
    lines = output.splitlines()
    assert lines[0] == "HTTP 400" and any("has no id" in line for line in lines[1:])


def test_without_a_token_nothing_is_sent(data_dir, monkeypatch):
    monkeypatch.delenv("OXYGEN_TOKEN", raising=False)
    output, error = push(str(data_dir / "team-test" / WOM8), url="http://127.0.0.1:9")
    assert error is not None and error.returncode == 1 and output == ""
    assert "OXYGEN_TOKEN" in str(error)


def test_the_command_imports_nothing_but_the_standard_library_and_the_command_base():
    """So it could run on a machine with nothing but Python (and here, Django's command runner)."""
    tree = ast.parse(Path(simulate_oxygen_push.__file__).read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    outside = {m for m in modules if m.split(".")[0] not in sys.stdlib_module_names and m != "django.core.management.base"}
    assert outside == set()


# Redirects and transport failures: local servers only, no network and no database


@contextmanager
def http_server(answer):
    """A server on 127.0.0.1 that records each request (method, path, headers, body) and answers
    with answer(handler) -> (status, headers)."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._answer(b"")

        def do_POST(self):
            self._answer(self.rfile.read(int(self.headers.get("Content-Length") or 0)))

        def _answer(self, body):
            seen.append((self.command, self.path, dict(self.headers), body))
            status, headers = answer(self)
            self.send_response(status)
            for name, value in {**headers, "Content-Length": "0"}.items():
                self.send_header(name, value)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("with_pdf", [False, True], ids=["xml-body", "multipart"])
def test_a_redirect_is_not_followed_so_the_token_goes_to_the_given_server_only(data_dir, tmp_path, code, with_pdf):
    """urllib on its own repeats a POST answered with 301, 302 or 303 at the new address, as a GET
    with the Authorization header. The command must not: the token and the manual reach --url only."""
    xml = data_dir / "team-test" / WOM8
    options = {"token": TOKEN}
    if with_pdf:
        pdf = tmp_path / "WOM_Rev8_team-test.pdf"
        pdf.write_bytes(b"%PDF-1.7 synthetic")
        options["pdf"] = str(pdf)
    with http_server(lambda handler: (200, {})) as (elsewhere, reached):
        target = elsewhere + "/collect/"
        with http_server(lambda handler: (code, {"Location": target})) as (given, asked):
            output, error = push(str(xml), url=given, **options)
    assert reached == []  # nothing, and so no token, went to the redirect's address
    assert [(method, path, headers["Authorization"]) for method, path, headers, _ in asked] == [
        ("POST", "/api/ingest/publish/", f"Bearer {TOKEN}")
    ]
    assert error is not None and error.returncode == 1
    assert output.splitlines() == [f"HTTP {code}"]
    assert str(error) == (
        f"The server redirected the push to {target}; it was not followed, so the token was sent to "
        f"{given}/api/ingest/publish/ only. Give --url the United Document Library server's own address."
    )
    assert TOKEN not in output + str(error)


def test_a_server_that_cannot_be_reached_is_reported_without_the_token(data_dir):
    with socket.socket() as unused:  # a port with nothing listening on it
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    output, error = push(str(data_dir / "team-test" / WOM8), url=f"http://127.0.0.1:{port}", token=TOKEN)
    assert error is not None and error.returncode == 1 and output == ""
    assert str(error).startswith(f"Could not reach http://127.0.0.1:{port}/api/ingest/publish/ (")
    assert str(error).endswith("). Is the server running?") and TOKEN not in str(error)


def test_a_connection_cut_off_before_the_answer_is_reported_not_raised(data_dir):
    """The server closes the connection without answering (http.client's RemoteDisconnected)."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def hang_up():
            connection, _ = listener.accept()
            with connection:
                connection.recv(65536)

        threading.Thread(target=hang_up, daemon=True).start()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        output, error = push(str(data_dir / "team-test" / WOM8), url=url, token=TOKEN)
    assert error is not None and error.returncode == 1 and output == ""
    assert str(error).startswith(f"Could not reach {url}/api/ingest/publish/ (") and TOKEN not in str(error)
