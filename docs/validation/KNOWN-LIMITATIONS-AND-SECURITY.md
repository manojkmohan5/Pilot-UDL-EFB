# Known limitations and consumer-token security findings

Validated at `aff1878`. No redesign was undertaken for the demonstration.

## Functional limitations
| # | Item | Impact |
|---|---|---|
| L1 | Connection status stays "connected" while Team A is down (`/api/integration/status/` shows only a stale `lastEventsPoll`) | A pilot gets no hint that updates stopped. Documented, not fixed |
| L2 | An already-open reader of a superseded revision shows no live notice of a newer one | Existing behaviour |
| L3 | `session.e2e.ts:49` fails today: FM-S100 Rev 3 is effective 2026-12-01, so Rev 2 is no longer offered to P-100 | Date-dependent fixture, not an app regression |
| L4 | Deep link `fm100-t0196` shows 03.50.6 (not 03.50.5) from today, because Rev 3 is current | Expected renumbering. Say so in the demo |
| L5 | `regression.e2e.ts:164` failed once in 4 full runs (37/38, then 38/38 three times); passes alone | Cause unproven, timing suspected |
| L6 | Console 404 when opening Bulletin 26-01 is `GET /api/documents/BUL-26-01/changes/nodes/<id>/?to=1` returning `NO_PREVIOUS_REVISION` | **Expected**: Rev 1 is the earliest revision and the UI says "nothing to compare with". Not a missing PDF asset; cosmetic console error only |
| L7 | Library search box did not navigate under DevTools automation, even online; `/search?q=` works | Unconfirmed as a defect. Check by hand |
| L8 | Direct deep link while DevTools-emulating offline shows "server not responding" | Probably an emulation artifact. Needs a real airplane-mode check |
| L9 | iPad results are DevTools emulation (820x1180, 1180x820), not a physical iPad | |
| L10 | Compliance tags and filters exist only in Team A's UDL UI, not in Pilot EFB | Same in the validated baseline. See SSI-COMPLIANCE-SOURCE-AUDIT.md |
| L11 | SSI note in the pilot reader is implemented but not exercised live (no installed SSI topic) | Do not claim it live |
| L12 | Only Python 3.11 tested; default `python3` here is 3.14. Paths with spaces break naive scripts. `UDL_STORE_DIR` must be inside the project folder | |
| L13 | The 11 Pilot EFB sample PDFs on Team A's original `main` (`f8e8d7e`) were corrupted by a line-ending conversion; restored in this release | Use the release branch |

## Consumer-token security findings
No credential exposure or unauthorized access was found. Token and pairing secret appear in no log, URL or query string (sanitized service logs were checked).

| # | Finding | Severity | Note |
|---|---|---|---|
| S1 | A consumer token can read package and tree of released revisions never allocated to it (only the package list and acknowledgments are gated) | Medium | Present in Team A's `23e6090` code too; report to Team A |
| S2 | EFB stores the consumer key in plaintext in SQLite (`ConsumerKey`) because it must call UDL; file is mode 644, gitignored; never sent to a browser | Low-medium | UDL stores only the hash |
| S3 | UDL's "add consumer" response still returns the key once to the admin's browser (`Cache-Control: no-store`), so the README claim "never reaches a browser" is too strong | Low | Same as before the unified repo |
| S4 | UDL holds a waiting key in process memory only: one server process required (`--noreload`); a UDL restart before collection loses it (add a new consumer) | Low | By design |
| S5 | `POST /api/public/handoff/` has no rate limit; protected by a per-start random pairing secret (header, constant-time compare), localhost only | Low | |
| S6 | EFB session token is in `localStorage` (`efb.auth.session.v1`) | Low | Existing design |
| S7 | `DJANGO_DEBUG=1` in the demo leaves the browsable API on; demo passwords are the README ones | Low | Demo only |
| S8 | No token expiry mechanism exists, only deactivation | Info | |

## Not verified in this validation
Physical iPad; real airplane mode; SSI note; compliance display in Pilot EFB (does not exist); library search box under human input; PDF page-level behaviour beyond Bulletin 26-01.
