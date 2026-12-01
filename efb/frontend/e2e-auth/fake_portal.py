"""A stand-in for Team A's admin portal, for the signed-in browser tests only.

Synthetic forms, standard library only, on 127.0.0.1:8199. It never talks to
the real portal. The token below is a fixed test value, not a credential.

Forms:
  2  every field kind, accepts submissions
  3  accepts the request but answers 500, so delivery is uncertain
  4  listed, but a submission answers 404 (closed while open)
  5  tied to FM-S200, so only fleet 2, management and administrators see it
GET /_test/submissions lists what was received; DELETE clears it.
"""

import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "e2e-fake-token-not-a-secret"
FIELDS = [
    {"id": "f1", "label": "Flight number", "kind": "text", "required": True},
    {"id": "f2", "label": "Date of event", "kind": "date", "required": True},
    {"id": "f3", "label": "Crew notified", "kind": "yes_no", "required": True},
    {"id": "f4", "label": "Fuel on board", "kind": "number", "required": False, "help": "Kilograms"},
    {"id": "f5", "label": "Severity", "kind": "choice", "required": True, "choices": ["Low", "High"]},
    {"id": "f6", "label": "What happened", "kind": "long_text", "required": False},
]
FORMS = [
    {"id": 2, "title": "Station irregularity report", "description": "Synthetic test form.", "docId": None, "fields": FIELDS},
    {"id": 3, "title": "Uncertain delivery test", "description": "", "docId": None, "fields": FIELDS[:1]},
    {"id": 4, "title": "Closed form test", "description": "", "docId": None, "fields": FIELDS[:1]},
    {"id": 5, "title": "Fleet 2 manual feedback", "description": "", "docId": "FM-S200", "fields": FIELDS[:1]},
]
received: list[dict] = []
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        if self.headers.get("Authorization") == f"Bearer {TOKEN}":
            return True
        self.send(401, {"detail": "This token is not valid or has been deactivated."})
        return False

    def do_GET(self):
        if self.path == "/_health":
            return self.send(200, {"ok": True})
        if self.path == "/_test/submissions":
            with lock:
                return self.send(200, received)
        if not self.authorized():
            return
        if self.path == "/api/public/forms/":
            return self.send(200, FORMS)
        if self.path.startswith("/api/public/packages/"):
            return self.send(200, {"consumer": "Pilot app (browser tests)", "packages": []})
        if self.path.startswith("/api/public/events/"):
            return self.send(200, {"events": [], "next": None})
        if self.path.startswith("/api/public/documents/"):
            return self.send(200, [])
        self.send(404, {"detail": "Not found."})

    def do_DELETE(self):
        if self.path == "/_test/submissions":
            with lock:
                received.clear()
            return self.send(200, {"cleared": True})
        self.send(404, {"detail": "Not found."})

    def do_POST(self):
        if not self.authorized():
            return
        parts = self.path.strip("/").split("/")
        if len(parts) == 5 and parts[:3] == ["api", "public", "forms"] and parts[4] == "submissions":
            form_id = int(parts[3])
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            with lock:
                received.append({"formId": form_id, **body})
                number = len(received)
            if form_id == 3:
                return self.send(500, {"detail": "Server error."})
            if form_id not in (2, 5):
                return self.send(404, {"detail": "This form is not open."})
            now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            return self.send(201, {"id": 100 + number, "submittedAt": now})
        self.send(404, {"detail": "Not found."})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8199), Handler).serve_forever()
