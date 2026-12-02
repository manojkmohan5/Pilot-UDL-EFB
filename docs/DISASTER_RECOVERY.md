# Disaster recovery: the integrated demo on another Mac, from GitHub

`demo.sh` is the macOS and Linux counterpart of `demo.ps1`. It builds the whole demo from a fresh clone in about
two minutes and leaves the state the demonstration needs. `demo.ps1` and the Windows setup are untouched; this
document does not claim anything about Windows.

## Prerequisites (checked first; nothing is installed for you)

| Need | macOS |
|---|---|
| Python 3.11, 3.12 or 3.13 | `brew install python@3.11` |
| Node.js 20 or newer | `brew install node@22` |
| PostgreSQL 16 or 17 (own cluster, never the system one) | `brew install postgresql@17` |
| `curl`, `lsof`, `git` | included with macOS |
| Internet for `pip` and `npm ci` the first time | |

If something is missing, `demo.sh` lists exactly what and stops. Python 3.14 is not accepted (untested).

## Recover from scratch

```bash
git clone <the GitHub repository> Pilot-UDL-EFB
cd Pilot-UDL-EFB
./demo.sh bootstrap
```

`bootstrap` runs setup, creates the synthetic data, starts the six services, connects Pilot EFB through the real
key handoff, brings the library to the demonstration state, and runs `verify`. It prints the front page address,
for example `http://localhost:5180/?udl=5184&efb=5183`, and the time each phase took.

Everything lives in `<repo>/.demo` (git-ignored; override with `DEMO_HOME=/some/dir`): the PostgreSQL cluster,
media, logs, process list and `secrets.env`. The apps also keep three git-ignored items inside the checkout:
`efb/backend/db.sqlite3`, `efb/backend/udl_store/` and `efb/backend/auth_data/`.

## Recovery routes

**From GitHub** (tested on 1 December 2026 at commit `f7baf60`: fresh clone, `./demo.sh bootstrap`, 114 s with warm caches, verify all good, 12 installed, 0 failed, 0 pending acknowledgments, WOM Rev 9 absent):

```bash
git clone -b release/demo-2026-12-02 https://github.com/manojkmohan5/Pilot-UDL-EFB.git
cd Pilot-UDL-EFB
./demo.sh bootstrap
```

**From the git bundle** when GitHub is unavailable (tested at `8512b66`, whose application code and scripts are identical to `f7baf60`; 103 s with warm caches):

```bash
shasum -a 256 -c Pilot-UDL-EFB-demo-2026-12-02.bundle.sha256     # the checksum file is kept beside the bundle
git bundle verify Pilot-UDL-EFB-demo-2026-12-02.bundle
git clone -b release/demo-2026-12-02 Pilot-UDL-EFB-demo-2026-12-02.bundle Pilot-UDL-EFB
cd Pilot-UDL-EFB && ./demo.sh bootstrap
```

Needs Python 3.11 to 3.13, Node.js 20 or newer (22 validated) and PostgreSQL 16 or 17 (Homebrew). Passwords are in `.demo/secrets.env` (`./demo.sh credentials` says where). Front page: `http://localhost:5180/?udl=5184&efb=5183` with the default ports. One separate synthetic publication through the live flow reached "Delivered" in 5.6 s.

**Not tested:** a cold-cache install (no `pip` or `npm` caches), Linux, Windows, Python 3.14. After the recovery tests, `f7baf60` changed documentation only.

## Daily commands

| Command | What it does |
|---|---|
| `./demo.sh start` | Starts PostgreSQL and the six services (detached). Refuses if a port is busy. |
| `./demo.sh status` | Process list, PostgreSQL, and the Pilot EFB connection summary. |
| `./demo.sh verify` | Non-destructive health check (see below). Exit code 1 if anything fails. |
| `./demo.sh stop` | Stops only the processes this script recorded. Data stays. `stop all` also stops its PostgreSQL. |
| `./demo.sh credentials` | Says where the generated passwords are. It never prints them. |
| `./demo.sh reset --yes` | Stops everything and deletes this demo's own state directory and runtime data. Then run `bootstrap`. |

`setup` and `bootstrap` refuse to run if the state directory exists, so they can never overwrite a working demo.
To start over: `./demo.sh reset --yes && ./demo.sh bootstrap`.

`setup` and `bootstrap` also refuse, and change nothing, when the checkout already has runtime data but no `.demo`:
if `efb/backend/db.sqlite3`, `efb/backend/udl_store` or `efb/backend/auth_data` exist, they belong to another run (a demo
started by hand, or another copy). Use a fresh clone, or move or delete those items yourself. `reset --yes` only acts
when `.demo` exists; in a checkout without `.demo` it prints "Nothing to reset" and touches nothing.

## Ports and isolation

Defaults: front page 5180, Pilot EFB 5183, UDL 5184, UDL API 8010, Pilot EFB API 8011, PostgreSQL 5436 (TCP on
127.0.0.1 only). **These defaults collide with the live demo on the
rehearsal laptop that was used for validation** (the script's port check refuses to start there, which is right):
set the `DEMO_*_PORT` variables below to test on that machine. Another set, for example to run beside a live demo:

```bash
DEMO_HOME_PORT=5190 DEMO_EFB_WEB_PORT=5193 DEMO_UDL_WEB_PORT=5194 DEMO_UDL_API_PORT=8020 \
DEMO_EFB_API_PORT=8021 DEMO_PG_PORT=5456 ./demo.sh bootstrap
```

Use the same variables for every later command on that copy.

## Credentials

Generated at setup from the operating system's random source into `.demo/secrets.env` (mode 600, directory mode 700):
the PostgreSQL password, the UDL sample password, the super admin password, the Pilot EFB password, the pairing secret
and the invitation code. They are never committed, printed, logged or passed on a command line. **They are different
on every machine, so the passwords in `README.md` do not apply to a bootstrapped copy.** Read them from the file:

```bash
cat .demo/secrets.env
```

UDL accounts `dana.brooks` (uploader), `jordan.chen` (reviewer), `sam.okafor` (approver), `priya.nair` (administrator),
`alex.rivera` use `UDL_SAMPLE_PASSWORD`; the invitation code is `INVITE_CODE`. Pilot EFB accounts `P-100`, `P-200`,
`M-001`, `A-001` use `EFB_DEMO_PASSWORD`.

## The state `bootstrap` produces

1. UDL's synthetic sample manuals and two sample forms; Pilot EFB empty.
2. The consumer `Pilot EFB` created in UDL with the key sent through the handoff (Pilot EFB collects it itself) and
   the 10 sample revisions released and installed.
3. A synthetic P-100 note on block `fom-p01510` of FOM Rev 12.
4. Through the real UDL flow (review, approve, publish, release): FOM Rev 13 (which removes that block) and WOM Rev 8,
   from `udl/data/team-test`. End state: 12 revisions installed, 0 failed, 0 acknowledgments pending.
5. **WOM Rev 9 is never uploaded or published.** `udl/data/team-test/WOM_Rev9_compliance-test.xml` stays ready for
   the live publication; `verify` checks both facts.

Differences from the hand-built demo environment: random passwords and invitation code (above); a different key
fingerprint; the QA form submission and QA note of the validation runs are not reproduced (a synthetic note is
created instead); WOM Rev 8 is a scheduled release only until its effective date, 2026-12-15, and FOM Rev 13 is dated
2026-11-15 so it is in force at once. No clock is changed.

## What `verify` checks

Each of the six processes and PostgreSQL; HTTP on every service; sign-in for the five UDL accounts, `super.admin` and
the four Pilot EFB accounts; the consumer is connected and both sides show the same key fingerprint; 12 packages
installed (change with `DEMO_EXPECT_INSTALLED=13 ./demo.sh verify` after more publications), 0 failed, 0 pending
acknowledgments; the poller ran in the last 2 minutes; every released revision shows Delivered in UDL; SHA-256 of every
installed package file; an XML document, a PDF and a PDF-only document render; `/sw.js` (the service worker) and the
app shell are served by the built app; fleet scoping (P-100 and P-200 differ); history visible to the administrator;
WOM Rev 9 is neither released nor uploaded (0 rows) and its file is present.

## Measured recovery times (this MacBook, Apple silicon, warm `pip` and `npm` caches)

| Test | Result |
|---|---|
| Fresh clone, `./demo.sh bootstrap`, no spaces in the path | setup 38 s, data 17 s, start 1 s, connection and scenario 67 s, **total 124 s** |
| `reset --yes` then `bootstrap` on the same clone | reset under 1 s, bootstrap **92 s** |
| Fresh clone in a path with spaces | **105 s** |
| `stop` then `start` (data kept) | **1 to 2 s**, then `verify` passes after the next poller cycle (up to 30 s) |
| One more live publication through the full flow (WOM Rev 10, synthetic) | 16.5 s from upload to Delivered in UDL |

Most of the 67 s scenario phase is Pilot EFB's 30-second poll interval (twice). A cold network install (no caches)
was not measured and will be slower, mainly `npm ci` and `pip`.

## Two things to know about `verify`

- It signs in six Team A accounts, and UDL's login throttle is 10 per minute. `bootstrap` already runs `verify` once, so a second run within about a minute can fail with HTTP 429. Wait a minute and run it again.
- It is a pre-demo check. After WOM Rev 9 is published live it reports "WOM Rev 9 is not released/absent" as a failure, and 12 installed as a failure unless you set `DEMO_EXPECT_INSTALLED=13`. Both are expected.

The recovery of this exact release commit from a git bundle (clone, `bootstrap`, `verify`) took 103 s with warm caches on 1 December 2026; bootstrap ended with `verify` all good, 12 installed, 0 failed.

## If something goes wrong

| Symptom | Do |
|---|---|
| `Port N is in use` | Another program holds it. Choose other ports with the `DEMO_*_PORT` variables. |
| `Missing prerequisites` | Install what it lists, run again. |
| A service did not start | `.demo/logs/<service>.log` |
| `verify` fails on a process | `./demo.sh stop && ./demo.sh start` |
| Panel says "Waiting for the consumer key" after a restart of UDL before Pilot EFB collected it | In UDL, Distribution, New consumer, tick "Send this key to Pilot EFB" |
| Start over | `./demo.sh reset --yes && ./demo.sh bootstrap` |
