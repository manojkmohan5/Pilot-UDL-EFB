# United Document Library and Pilot EFB

One system for pilot manuals, made of two applications:

- **United Document Library (UDL)**, for the document team: upload, compare, review, approve, publish and distribute manuals.
- **Pilot EFB**, for pilots: sign in and read the published manuals, online or offline, with notes, checklists and forms.

UDL's back end is the single source of truth. Pilot EFB's back end connects to it with a consumer key that UDL publishes, and receives every revision released to it. A front page asks which application to open.

All manuals, accounts and data are synthetic. Nothing here is for operational use.

## What is in this folder

| Path | What it is |
|---|---|
| `home/` | The front page: choose United Document Library or Pilot EFB. React and Framer Motion, built by setup; it shows each application's own logo and picture, taken from `udl/` and `efb/` |
| `udl/` | United Document Library (Team 1): Django back end, React front end |
| `efb/` | Pilot EFB (Team B): Django back end, React pilot app |
| `demo.ps1` | Sets up, resets, starts, checks and stops everything |
| `compose.yaml` | UDL's PostgreSQL database, in Docker |

Each application keeps its own database: UDL in PostgreSQL, Pilot EFB in SQLite. They talk only through UDL's public API, server to server.

## How the key and the manuals reach Pilot EFB

1. In UDL, the administrator opens **Distribution**, selects **New consumer**, names it `Pilot EFB`, chooses the packages to release and keeps **Send this key to Pilot EFB** ticked.
2. UDL issues the key. It stores only the key's hash, as for every key, and holds the key itself in server memory until Pilot EFB collects it.
3. Pilot EFB's back end asks UDL every few seconds. It proves who it is with a pairing secret that `demo.ps1` generates at each start and gives to both back ends. It collects the key and keeps it on its server.
4. Pilot EFB reads its packages with the key. It downloads, checks, installs and acknowledges each one. UDL shows the key as collected and each package as delivered.
5. Pilots see the manuals in Pilot EFB. Revisions released later arrive by themselves within 30 seconds.

Both applications show the key's fingerprint, for example `53AE E9D2`, so you can see they hold the same key. The key itself never reaches a browser after it is issued.

## Quick start on macOS (and Linux)

Prerequisites: Python 3.11, Node.js 20 or newer (22 was validated), PostgreSQL 17 (`brew install postgresql@17`). Docker is **not** needed on this path.

```sh
git clone <this repository>
cd Pilot-UDL-EFB
git switch <release branch>
./demo.sh bootstrap   # one command: setup (environments, locked dependencies, own PostgreSQL cluster,
                      # generated credentials, builds), synthetic data, six services, the Pilot EFB consumer
                      # through the real key handoff, and a final verify. About 2 minutes with warm caches.
./demo.sh status      # what is running
./demo.sh verify      # pre-demo check: health, sign-ins, consumer, 12 installed revisions, WOM Rev 9 still unpublished
                      # (run it once; wait a minute before running it again: the login throttle is 10 per minute)
./demo.sh stop        # stops only what it started (data kept); ./demo.sh start brings it back
```

All state (database, media, logs, generated credentials) lives in one folder, `.demo/` by default (ignored by Git). Credentials are generated at setup, in a private file; they are never printed or committed. Full recovery procedure, timings and troubleshooting: [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md).

The Windows route (`demo.ps1`, below) is unchanged. It was written by Team A and **was not tested in this validation**.

## Requirements (Windows, `demo.ps1`)

- Windows 10 or 11, with PowerShell
- Python 3.11 or newer
- Node.js 20 or newer
- Docker Desktop, running
- About 2 GB of free disk space

## Set up, once

In PowerShell, in this folder:

```powershell
.\demo.ps1 setup
```

It installs both applications, creates the four Pilot EFB accounts and builds the pilot app. It asks for the password of the Pilot EFB accounts. Keep it private. To choose a new one later, delete `efb\backend\auth_data\demo_accounts.json` and run setup again.

## Before the demonstration

1. Close any other copy of UDL or Pilot EFB on this computer. Press Ctrl+C in its windows. The demo uses ports 5170, 5173, 5174, 8000, 8001 and 5434.
2. Reset the data. It takes about a minute:

   ```powershell
   .\demo.ps1 reset
   ```

   UDL gets the client's sample manuals and two sample forms. Pilot EFB starts empty, with no key.
3. Start everything:

   ```powershell
   .\demo.ps1 start
   ```

   The front page opens at http://localhost:5170. Pointing at a side, or tabbing to its button, widens that side and lists what the application does. Both applications should say **Running**.
4. In the browser:
   - Open United Document Library once. Enter the invitation code `UDL-DEMO-2026` and select **Unlock Demo Access**, so the sign-in page lists the demo accounts.
   - Set the theme to **Light**, which reads better on a projector.
   - Return to the front page.

Run steps 2 and 3 again after every rehearsal, with `.\demo.ps1 stop` first, so the meeting starts clean.

### Accounts

| Application | Account | Role | Password |
|---|---|---|---|
| UDL | `dana.brooks` | Document owner (WOM) | `pass-udl-dev` |
| UDL | `jordan.chen` | Reviewer | `pass-udl-dev` |
| UDL | `sam.okafor` | Approver | `pass-udl-dev` |
| UDL | `priya.nair` | Administrator | `pass-udl-dev` |
| UDL | `alex.rivera` | Document owner (FM, FOM) | `pass-udl-dev` |
| UDL | `super.admin` | Super admin | `udl-demo-2026` |
| Pilot EFB | `P-100`, `P-200` | Pilots of fleet 1 and fleet 2 | chosen at setup |
| Pilot EFB | `M-001`, `A-001` | Management, administrator | chosen at setup |

The UDL passwords work only on this demo copy.

## The demonstration

### Part A: United Document Library (Team 1)

On the front page, select **Open United Document Library**. Say "the airline", never its name.

| # | Sign in as | Do | You will see |
|---|---|---|---|
| 1 | `dana.brooks` | **Upload**. Choose the three files in `udl\data\team-test`: `WOM_Rev9_compliance-test.xml`, `broken_missing-node-id.xml` and `broken_wrong-namespace.xml`. Select **Check files**, then **Upload** | 1 accepted as WOM 15 JAN 2027 (draft); 2 refused, with the fix in plain words |
| 2 | `dana.brooks` | **Library**, Sample Worldwide Operations Manual, tab 15 JAN 2027. Show the SSI notice and the IOSA compliance filter. Then **Review queue**, **Open**, **Submit for review** | "Submitted for review"; Approve is off for the uploader |
| 3 | `jordan.chen` | **Review queue**, open WOM 15 JAN 2027. Show what changed, add a comment, **Approve** | 1 topic added, 1 modified; "Approved" |
| 4 | `sam.okafor` | **Releases**, **Publish** on WOM. Effective date 15 January 2027 | "It will be the 15 JAN 2027 revision, scheduled." |
| 5 | `sam.okafor`, then `priya.nair` | Optional: send the **Station irregularity report** form, then handle it in Priya's **Forms** inbox | "Forms, 1 new" for Priya |
| 6 | `priya.nair` | **Distribution**, **New consumer**. Name `Pilot EFB`. **Select all 11**. Keep **Send this key to Pilot EFB** ticked. **Add consumer** | The key and its fingerprint. Within seconds: "Pilot EFB collected the key at …" |
| 7 | `priya.nair` | Select **Done**. Show the Pilot EFB row and **Who has which release** | "Collected by Pilot EFB"; every package delivered, WOM 15 JAN 2027 "ahead of its effective date" |
| 8 | `priya.nair` | Optional: **Audit trail** | "Key sent to Pilot EFB", "Key collected by Pilot EFB", "Delivered to EFB" |

> What to say at step 6: "UDL publishes Pilot EFB's key. Pilot EFB collects it by itself, and no one copies or pastes it. UDL keeps only a fingerprint of the key and holds the key in memory only until Pilot EFB has it."

### Part B: Pilot EFB (Team B)

Return to the front page and select **Open Pilot EFB**.

1. Sign in as `P-100`. The library opens with a **United Document Library** panel: "Connected as Pilot EFB with key …, sent by Priya Nair and collected at …". It shows the same fingerprint as UDL.
2. The manuals for fleet 1 are in the library. **New releases** shows "WOM 15 JAN 2027, Scheduled, takes effect 15 Jan 2027". WOM 15 MAR 2026 stays current until then.
3. Open WOM and show the upcoming 15 JAN 2027 revision in the revision selector, with its compliance tags. A note on block `wom-p00001` in 15 MAR 2026 is carried forward and flagged, because that block changed.
4. Continue with Pilot EFB's own demonstration: fleet access (`P-200` does not see FM-S100), reader, PDF view, search, deep links, checklists, notes, comparison, forms and offline reading. Offline saving starts at sign-in. Wait for "N revisions saved" under **Saved on this iPad** before you switch the network off.

A revision UDL releases during Part B arrives in Pilot EFB within 30 seconds, and the library updates itself.

## If something goes wrong

| What happens | What to do |
|---|---|
| `start` says a port is in use | Another copy of UDL or Pilot EFB is running. Press Ctrl+C in its window, then start again |
| The Pilot EFB panel keeps saying "Waiting for the consumer key" | The key was not sent, or UDL restarted before Pilot EFB collected it. In UDL, add another consumer, for example `Pilot EFB 2`, with **Send this key to Pilot EFB** ticked |
| The panel says "Key refused" | Its consumer was deactivated in UDL. Add a new consumer with the box ticked |
| A manual is missing in Pilot EFB | It was not released to Pilot EFB. In UDL, **Distribution**, **Release packages** on its row. It arrives within 30 seconds |
| A page is stuck | Press F5. If that does not help: `.\demo.ps1 stop`, then `.\demo.ps1 start`. The data stays, and Pilot EFB keeps its key |
| Start over completely | `.\demo.ps1 stop`, `.\demo.ps1 reset`, `.\demo.ps1 start` |

`.\demo.ps1 status` shows what is running. Each service writes its log to `%LOCALAPPDATA%\UDL-EFB-Integrated\logs`. Pilot EFB's `efb-sync.log` shows each key collection and each cycle: what was installed and acknowledged.

## Other laptops on the same network

```powershell
.\demo.ps1 start -Lan
```

It prints an address such as `http://192.168.1.20:5170` that other laptops can open. If Windows asks whether Python and Node may use the network, choose **Allow** for private networks. Offline reading needs `localhost` or HTTPS, so show it on the computer that runs the demo.

## What was added to each application

**Front page** (`home/`): a split screen, United Document Library on one side and Pilot EFB on the other. It follows the reader's motion settings: with reduced motion on, sides change without movement. Below 860 pixels wide, the two sides are stacked, with everything shown.

**United Document Library** (`udl/`)

- `backend/release/handoff.py` holds a key that the administrator sent to Pilot EFB, in memory only, until Pilot EFB collects it.
- `POST /api/public/handoff/` lets Pilot EFB collect the key with the pairing secret. Without the setting `UDL_EFB_HANDOFF_SECRET`, it answers 404 and the box is not offered.
- Distribution:
  - the **Send this key to Pilot EFB** box when adding a consumer;
  - a live "collected" status and each key's fingerprint;
  - **Select all** for packages;
  - two new audit actions.
- `frontend/vite.config.ts` reads `UDL_API_TARGET`, so the front end can reach a back end on another port.

**Pilot EFB** (`efb/`)

- `backend/udl_integration/handoff.py` and the `ConsumerKey` model collect and keep the key. A collected key takes precedence over `UDL_EFB_TOKEN`.
- `manage.py udl_sync --loop` asks for a key every few seconds until it has one, then uses a new key from its next cycle.
- `GET /api/integration/status/` reports the connection with the key's fingerprint, never the key.
- The library's **United Document Library** panel shows the connection. The library reloads, and saves new revisions for offline reading, as soon as they are installed.
- Installing a package retries a rename that Windows blocks for a moment (a virus scanner or the search indexer holding a new file).
- Offline saving starts at sign-in instead of at the next page load.

Tests cover each of these:

| Suite | Command |
|---|---|
| UDL back end | `cd udl\backend; .venv\Scripts\python -m pytest` |
| UDL front end | `cd udl\frontend; npm test; npm run typecheck` |
| Pilot EFB back end | `cd efb\backend; .venv\Scripts\python manage.py test` |
| Pilot EFB front end | `cd efb\frontend; npm test; npx tsc -b` |

## Stop

```powershell
.\demo.ps1 stop
```

It stops the services and UDL's database. The data stays until the next `reset`.

## Architecture

```
 Browser ──► front page (home/, static)
   │
   ├──► UDL web (React) ──► UDL back end (Django) ──► PostgreSQL (UDL's data: manuals, reviews, releases, forms)
   │                              ▲   public API (Bearer consumer key)
   │                              │   POST /api/public/handoff/  (pairing secret, once)
   └──► Pilot EFB app (React, service worker) ──► Pilot EFB back end (Django, SQLite)
                                                   └─ udl_sync --loop: events, packages, acknowledgments
```

- **UDL** (`udl/`) is the single source of truth: upload, review, approval, publication, distribution, forms. PostgreSQL.
- **Pilot EFB** (`efb/`) keeps its own SQLite database and installed package store. It reads UDL only through UDL's public API, server to server.
- **Offline:** the Pilot EFB app is built and served with a service worker; installed manuals are saved on the device after sign-in.

## Validation results (by stage)

Not every suite was rerun at every commit. Stages: `a9589aa` = Team A's `f8e8d7e` plus the sample-PDF restore; `aff1878` = plus the "New releases" refresh fix.

| Result | Stage |
|---|---|
| UDL back end 593 passed (PostgreSQL) | `a9589aa` |
| Pilot EFB back end 438 passed on SQLite and 438 on PostgreSQL | `a9589aa` |
| UDL front end 160 passed; Pilot EFB front end 157 passed | `a9589aa` (EFB front end: 160 at `aff1878` after 3 added tests) |
| Playwright regression 38/38 (37/38 in one earlier full run) | `aff1878`, final run |
| Playwright signed-in 27/28 (one date-dependent failure) | `aff1878` |
| Formal integration acceptance 14/14 | combined evidence: live API and UI checks on `a9589aa` and `aff1878` |
| Consumer-key handoff about 3 s; WOM Rev 8 installed about 4.4 s after release | live runs on `a9589aa` |
| "New releases" list updates in an open window about 8.5 s after release | live run on `aff1878` |

Details and limits: [docs/validation/FINAL-VALIDATION-REPORT.md](docs/validation/FINAL-VALIDATION-REPORT.md).

## Known limitations

- One signed-in Playwright test is date-dependent (FM-S100 Rev 3 became effective on 2026-12-01) and fails; not an application defect.
- Physical iPad testing was not independently completed (browser emulation only).
- Opening Bulletin 26-01 logs an expected `NO_PREVIOUS_REVISION` 404 (Rev 1 is the earliest revision).
- The SSI reader note is implemented in Pilot EFB but was not verified live; compliance tags are stored as backend metadata and are not rendered in Pilot EFB.
- Offline annotation sync and pilot revision acknowledgment are covered by automated tests, not live validation.
- Prototype consumer-token limits: the key is stored in plaintext in Pilot EFB's SQLite database (never sent to a browser); UDL's "add consumer" response shows it once to the administrator; a consumer token can read released revisions not allocated to it; there is no token expiry. Connection status stays "connected" while UDL is down.
- Full list: [docs/validation/KNOWN-LIMITATIONS-AND-SECURITY.md](docs/validation/KNOWN-LIMITATIONS-AND-SECURITY.md).

## Documentation index

| Document | Purpose |
|---|---|
| [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md) | Recreate the demonstration on another laptop |
| [docs/validation/CLIENT-DEMO-RUNBOOK.md](docs/validation/CLIENT-DEMO-RUNBOOK.md) | Presenter's script and what not to claim |
| [docs/validation/FINAL-VALIDATION-REPORT.md](docs/validation/FINAL-VALIDATION-REPORT.md) | Test and acceptance results by stage |
| [docs/validation/KNOWN-LIMITATIONS-AND-SECURITY.md](docs/validation/KNOWN-LIMITATIONS-AND-SECURITY.md) | Limitations and token findings |
| [docs/validation/SSI-COMPLIANCE-SOURCE-AUDIT.md](docs/validation/SSI-COMPLIANCE-SOURCE-AUDIT.md) | SSI and compliance source audit |
