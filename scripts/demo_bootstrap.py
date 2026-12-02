#!/usr/bin/env python3
"""Synthetic demonstration bootstrap and verification for the integrated UDL + Pilot EFB demo (stdlib only).

Used by demo.sh; it talks only to the two applications' public HTTP APIs, through the real Team A flow (upload,
review, approve, publish, release) and the real consumer-key handoff. It reads passwords from the secrets file
(never from the command line) and never prints them or any key.

  populate   Pilot EFB consumer through the handoff, the sample revisions installed, then (the demonstration state):
             a synthetic P-100 note on FOM block fom-p01510, FOM Rev 13 and WOM Rev 8 published and delivered.
             WOM Rev 9 is never uploaded or published.
  verify     Non-destructive checks (authentication, connection, packages, integrity, render endpoints, poller).
  status     One-line connection summary.
"""
import argparse
import hashlib
import http.cookiejar
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

EXPECTED_INSTALLED = 12  # the demonstration state; verify takes --expect-installed (DEMO_EXPECT_INSTALLED in demo.sh) after more publications


def read_secrets(path):
    out = {}
    for line in Path(path).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class Http:
    def __init__(self, base, referer=None):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.headers = {}
        self.referer = referer or self.base + "/"

    def cookie(self, name):
        return next((c.value for c in self.jar if c.name == name), "")

    def call(self, method, path, body=None, files=None, expect=None, raw=False, timeout=60):
        headers = dict(self.headers)
        data = None
        if files:
            boundary = uuid.uuid4().hex
            parts = []
            for field, (name, content) in files.items():
                ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                             f"Content-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
            data = b"".join(parts) + f"--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.cookie("csrftoken"):
            headers["X-CSRFToken"] = self.cookie("csrftoken")
            headers["Referer"] = self.referer
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                status, payload, ctype = resp.status, resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as err:
            status, payload, ctype = err.code, err.read(), err.headers.get("Content-Type", "")
        if expect is not None and status not in (expect if isinstance(expect, (list, tuple)) else [expect]):
            raise SystemExit(f"{method} {path} answered {status}, expected {expect}: {payload[:160]!r}")
        if raw:
            return status, payload, ctype
        try:
            return status, json.loads(payload or b"{}")
        except json.JSONDecodeError:
            return status, {}


def udl_login(base, user, password):
    c = Http(base)
    c.call("GET", "/api/auth/me/")  # sets the CSRF cookie
    status, _ = c.call("POST", "/api/auth/login/", {"username": user, "password": password})
    if status != 200:
        raise SystemExit(f"Team A sign-in failed for {user} (status {status}).")
    return c


def efb_login(base, user, password):
    c = Http(base)
    status, data = c.call("POST", "/api/auth/login/", {"username": user, "password": password})
    if status != 200:
        raise SystemExit(f"Team B sign-in failed for {user} (status {status}).")
    c.headers["Authorization"] = "Token " + data["token"]
    return c


def now_ms():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def say(msg):
    print(msg, flush=True)


def wait(label, fn, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        value = fn()
        if value:
            return value
        time.sleep(1)
    raise SystemExit(f"Timed out after {timeout} s waiting for: {label}")


def efb_status(efb):
    return efb.call("GET", "/api/integration/status/", expect=200)[1]


# ---------- populate ----------
def release_and_wait(priya, efb, cid, revision_id, label, timeout):
    t0 = time.time()
    before = efb_status(efb)["packages"]["installed"]
    priya.call("POST", f"/api/release/consumers/{cid}/release/", {"revisions": [revision_id]}, expect=200)
    wait(f"{label} installed in Pilot EFB",
         lambda: efb_status(efb)["packages"]["installed"] > before, timeout)
    say(f"  {label}: released, installed by Pilot EFB in {time.time() - t0:.1f} s")


def team_a_publish(root, accounts, filename, effective, label):
    """Upload, submit, approve, publish through the real Team A flow. Returns the revision id."""
    path = root / "udl" / "data" / "team-test" / filename
    owner, reviewer, approver = accounts
    status, results = owner.call("POST", "/api/ingest/upload/", files={"files": (filename, path.read_bytes())}, expect=200)
    result = results[0]
    if not result.get("ok"):
        raise SystemExit(f"Upload of {filename} was refused: {result.get('errors')}")
    rev = result["revision"]["id"]
    owner.call("POST", f"/api/review/revisions/{rev}/submit/", expect=200)
    reviewer.call("POST", f"/api/review/revisions/{rev}/approve/", {}, expect=200)
    approver.call("POST", f"/api/release/revisions/{rev}/publish/", {"effective_date": effective}, expect=200)
    say(f"  {label}: uploaded, reviewed, approved and published (effective {effective})")
    return rev


def run_populate(args, secrets, root):
    pw = secrets["UDL_SAMPLE_PASSWORD"]
    dana, jordan, sam, priya = (udl_login(args.udl, u, pw) for u in ("dana.brooks", "jordan.chen", "sam.okafor", "priya.nair"))
    efb = efb_login(args.efb, "P-100", secrets["EFB_DEMO_PASSWORD"])
    dist = priya.call("GET", "/api/release/distribution/", expect=200)[1]
    released = [r["id"] for r in dist["releases"] if r["status"] == "released"]
    if not released or dist["consumers"]:
        raise SystemExit("Expected a fresh Team A with released sample revisions and no consumer. Use ./demo.sh reset --yes first.")
    say("  Creating the 'Pilot EFB' consumer and sending its key through the handoff")
    t0 = time.time()
    created = priya.call("POST", "/api/release/consumers/", {"name": "Pilot EFB", "revisions": released, "send_to_efb": True}, expect=201)[1]
    cid, fingerprint = created["id"], created["fingerprint"]
    wait("Pilot EFB collecting the key", lambda: efb_status(efb)["connection"]["state"] == "connected", args.timeout)
    say(f"  key collected by Pilot EFB in {time.time() - t0:.1f} s (fingerprint {fingerprint} on both sides)")
    wait(f"{len(released)} sample revisions installed", lambda: efb_status(efb)["packages"]["installed"] >= len(released), args.timeout)
    say(f"  {len(released)} sample revisions installed after {time.time() - t0:.1f} s")

    say("  Synthetic P-100 note on FOM block fom-p01510 (FOM Rev 12), for the removed-node demonstration")
    topic = efb.call("GET", "/api/documents/FOM/revisions/12/topics/fom-t0217/", expect=200)[1]["topic"]
    block = next(b for b in topic["blocks"] if b["id"] == "fom-p01510")
    text = "".join(s.get("text", "") for s in block["segments"])
    end = min(39, len(text)); stamp = now_ms()
    change = {"id": str(uuid.uuid4()), "kind": "note", "documentId": "FOM", "revision": 12, "topicId": topic["id"],
              "topicNumber": topic["number"], "nodeId": "fom-p01510", "start": 0, "end": end, "quote": text[:end],
              "anchorText": text, "note": "Synthetic demonstration note: this block is removed in FOM Rev 13.",
              "detached": False, "createdAt": stamp, "updatedAt": stamp, "deleted": False}
    res = efb.call("POST", "/api/annotations/sync/", {"changes": [change]}, expect=200)[1]
    if res.get("rejected"):
        raise SystemExit(f"The note was rejected: {res['rejected']}")

    say("  FOM Rev 13 (already in review from the sample load): approved and published through the real Team A flow")
    fom = next(r["id"] for r in priya.call("GET", "/api/review/queue/", expect=200)[1]["in_review"] if r["doc_id"] == "FOM" and r["number"] == 13)
    jordan.call("POST", f"/api/review/revisions/{fom}/approve/", {}, expect=200)
    sam.call("POST", f"/api/release/revisions/{fom}/publish/", {"effective_date": "2026-11-15"}, expect=200)
    release_and_wait(priya, efb, cid, fom, "FOM Rev 13", args.timeout)
    say("  WOM Rev 8 through the real Team A flow (uploader: Dana Brooks, owner of WOM); WOM Rev 9 is never published")
    wom = team_a_publish(root, (dana, jordan, sam), "WOM_Rev8_team-test.xml", "2026-12-15", "WOM Rev 8")
    release_and_wait(priya, efb, cid, wom, "WOM Rev 8", args.timeout)
    wait("all acknowledged", lambda: efb_status(efb)["acknowledgmentsPending"] == 0, args.timeout)
    st = efb_status(efb)["packages"]
    if st["installed"] != EXPECTED_INSTALLED or st["failed"]:
        raise SystemExit(f"Expected {EXPECTED_INSTALLED} installed and 0 failed, got {st}.")
    say(f"  demonstration state reached: {st['installed']} revisions installed, {st['failed']} failed")


# ---------- verify ----------
def verify(args, secrets, root):
    problems = []

    def ok(msg):
        say(f"  ok    {msg}")

    def fail(msg):
        problems.append(msg)
        say(f"  FAIL  {msg}")

    pw, efb_pw = secrets["UDL_SAMPLE_PASSWORD"], secrets["EFB_DEMO_PASSWORD"]
    sessions = {}
    for u in ("dana.brooks", "jordan.chen", "sam.okafor", "priya.nair", "alex.rivera"):
        try:
            sessions[u] = udl_login(args.udl, u, pw); ok(f"Team A sign-in {u}")
        except SystemExit as e:
            fail(str(e))
    try:
        c = Http(args.udl); c.call("GET", "/api/auth/me/")
        s, _ = c.call("POST", "/api/auth/login/", {"username": "super.admin", "password": secrets["UDL_SUPER_PASSWORD"]})
        ok("Team A sign-in super.admin") if s == 200 else fail("Team A super.admin sign-in")
    except Exception as e:  # noqa: BLE001
        fail(f"super.admin: {e}")
    efbs = {}
    for u in ("P-100", "P-200", "M-001", "A-001"):
        try:
            efbs[u] = efb_login(args.efb, u, efb_pw); ok(f"Team B sign-in {u}")
        except SystemExit as e:
            fail(str(e))
    if "priya.nair" not in sessions or "P-100" not in efbs:
        return problems
    priya, pilot = sessions["priya.nair"], efbs["P-100"]

    consumers = [c for c in priya.call("GET", "/api/release/consumers/")[1].get("consumers", []) if c["is_active"]]
    st = efb_status(pilot)
    conn = st["connection"]
    if consumers and conn["state"] == "connected" and conn.get("fingerprint") == consumers[0].get("fingerprint"):
        ok(f"consumer '{consumers[0]['name']}' connected, fingerprints match ({conn['fingerprint']})")
    else:
        fail(f"consumer connection: state {conn.get('state')}, Team A consumers {[c['name'] for c in consumers]}")
    p = st["packages"]
    want = args.expect_installed
    (ok if p["installed"] == want and p["failed"] == 0 else fail)(f"{p['installed']} packages installed, {p['failed']} failed (expected {want}, 0)")
    (ok if st["acknowledgmentsPending"] == 0 else fail)(f"{st['acknowledgmentsPending']} acknowledgments pending")
    last = st.get("lastEventsPoll")
    if last:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds()
        (ok if age < 3 * args.poll_interval + 30 else fail)(f"poller cycling (last events poll {age:.0f} s ago)")
    else:
        fail("poller has not polled yet")

    dist = priya.call("GET", "/api/release/distribution/")[1]
    undelivered = [(r["doc_id"], r["number"]) for r in dist["releases"] if r["status"] == "released" and not all(d["delivered_at"] for d in r["deliveries"])]
    (ok if not undelivered else fail)(f"every released revision shows Delivered in Team A ({undelivered or 'none missing'})")
    wom = sorted(r["number"] for r in dist["releases"] if r["doc_id"] == "WOM")
    (ok if 9 not in wom else fail)(f"WOM Rev 9 is not released (WOM revisions {wom})")
    queue = priya.call("GET", "/api/review/queue/")[1]
    pending = [(x["doc_id"], x["number"]) for k in ("in_review", "my_drafts", "approved") for x in queue.get(k, [])]
    (ok if ("WOM", 9) not in pending else fail)("WOM Rev 9 is not uploaded (no draft, review or approved entry)")

    # SHA-256 integrity of every installed package file
    store = root / "efb" / "backend" / "udl_store" / "packages"
    checked = bad = 0
    for manifest in store.glob("*/*/manifest.json"):
        digests = json.loads(manifest.read_text()).get("sha256", {})
        for name, digest in digests.items():
            f = manifest.parent / name
            checked += 1
            if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != digest.lower():
                bad += 1
    (ok if checked and not bad else fail)(f"SHA-256 integrity of installed files: {checked} checked, {bad} bad")

    # render endpoints (XML navigation and topic, PDF) and the service worker
    s, nav, _ = pilot.call("GET", "/api/documents/FM-S100/revisions/3/navigation/", raw=True)
    (ok if s == 200 else fail)(f"XML render: navigation of FM-S100 Rev 3 ({s})")
    s, pdf, ctype = pilot.call("GET", "/api/documents/FM-S100/revisions/3/pdf/", raw=True)
    (ok if s == 200 and pdf[:4] == b"%PDF" else fail)(f"PDF render: FM-S100 Rev 3 ({s}, {ctype.split(';')[0]})")
    s, pdf, _ = pilot.call("GET", "/api/documents/BUL-26-01/revisions/1/pdf/", raw=True)
    (ok if s == 200 and pdf[:4] == b"%PDF" else fail)(f"PDF-only document BUL-26-01 renders ({s})")
    web = Http(args.efb_web)
    s, sw, ctype = web.call("GET", "/sw.js", raw=True)
    (ok if s == 200 and b"self" in sw else fail)(f"service worker /sw.js served by the built app ({s})")
    s, page, _ = web.call("GET", "/", raw=True)
    (ok if s == 200 and b"<div id=\"root\"" in page else fail)(f"Pilot EFB app shell served ({s})")
    # fleet scoping
    docs = lambda c: sorted(d.get("docId") or d.get("id") for d in (lambda r: r if isinstance(r, list) else r["documents"])(c.call("GET", "/api/documents/", expect=200)[1]))
    p100, p200 = docs(pilot), docs(efbs["P-200"]) if "P-200" in efbs else []
    (ok if "FM-S100" in p100 and "FM-S100" not in p200 and "FM-S200" in p200 else fail)(f"fleet scoping: P-100 {p100}, P-200 {p200}")
    if "A-001" in efbs:
        hist = [r["revision"] for d in (lambda r: r if isinstance(r, list) else r["documents"])(efbs["A-001"].call("GET", "/api/documents/")[1]) if (d.get("docId") or d.get("id")) == "FM-S100" for r in d["availableRevisions"]]
        (ok if sorted(hist) == [0, 1, 2, 3] else fail)(f"historical revisions visible to the administrator: FM-S100 {sorted(hist)}")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["populate", "verify", "status"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--secrets", required=True)
    ap.add_argument("--udl", required=True)
    ap.add_argument("--efb", required=True)
    ap.add_argument("--efb-web", required=True)
    ap.add_argument("--poll-interval", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--expect-installed", type=int, default=EXPECTED_INSTALLED)
    args = ap.parse_args()
    root, secrets = Path(args.root), read_secrets(args.secrets)
    if args.mode == "populate":
        run_populate(args, secrets, root)
    elif args.mode == "status":
        efb = efb_login(args.efb, "P-100", secrets["EFB_DEMO_PASSWORD"])
        st = efb_status(efb)
        c = st["connection"]
        say(f"Pilot EFB: {c.get('state')} ({c.get('consumer', '-')}, key {c.get('fingerprint', '-')}), "
            f"{st['packages']['installed']} installed, {st['packages']['failed']} failed, {st['acknowledgmentsPending']} acknowledgments pending")
    else:
        problems = verify(args, secrets, root)
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
