# Final validation report: unified Pilot-UDL-EFB (demo of 2 December 2026)

## Status at the time of the demonstration validation
Validated application commit **`aff1878`**. Team B code in `efb/` is identical to validated commit `7842413` except Manoj's three integration commits and the two commits below. Application code was frozen at `aff1878`; later commits on the release branch add portable scripts and documentation only.

| Commit | Content |
|---|---|
| `f8e8d7e` | Manoj's unified repository (base) |
| `a9589aa` | 11 sample PDFs restored byte for byte from `7842413` (SHA-256 verified; Manoj's import had added CRLF, breaking their xref tables) |
| `aff1878` | New releases list refreshes in an open window (`UdlConnection` `onChange` to `AdminPortalReleases` `refreshKey`); signed-in e2e heading locator `exact: true` (3 files); both `efb/scripts/e2e-*.sh` made 755; 3 regression tests |

## Root cause fixed
`AdminPortalReleases` loaded once on mount. The table and Next revision card refresh from `UdlConnection`'s status poll, which never reached it. No new notification mechanism, no toast. A failed reload keeps what is shown. Verified live: 8.5 s after release, table and list updated together with no reload.

## Automated results at `aff1878` (pass counts are real runs)
| Suite | Result |
|---|---|
| UDL backend, PostgreSQL | 593 passed (run on `a9589aa`; no UDL files changed since) |
| EFB backend, SQLite | 438 OK |
| EFB backend, PostgreSQL | 438 OK |
| UDL frontend + typecheck | 160 passed, clean |
| EFB frontend + `tsc -b` | 157 passed at `a9589aa`; 160 at `aff1878` after the 3 added tests; clean |
| EFB regression Playwright | 4 full runs: 37/38, 38/38, 38/38, 38/38 (`regression.e2e.ts:164` failed once; cause unproven) |
| EFB signed-in Playwright | 27/28; the 1 failure `session.e2e.ts:49` is date-dependent (FM-S100 Rev 3 effective 2026-12-01) |
The earlier 644-case figure is not comparable; do not quote it for this build.

## Formal acceptance tests (14)
13 PASS at API or live level; **#12 PASS** live in the pilot UI (FOM Rev 13 removes `fom-p01510`; "Annotations affected" dialog and "Removed in Revision 13" section on Rev 13; cross-device). Tests 1-11, 13, 14 as recorded in the live validation report of 1 December 2026. Live publication chain: key handoff 3 s, install +4.4 s, Delivered in Team A +4.46 s, one install and one ack, SHA-256 verified on every installed file.

## Verified vs not verified
- **Live-verified:** landing page; greetings for four accounts; fleet access (6/5/7/7); library and selectors; XML and PDF (Bulletin 26-01); search; deep links 6 of 7 (7th renumbers today by design); notes and #12 on two devices; cross-device sync; checklists; forms to Team A; Rev 8 timings; offline reading and search (DevTools); offline saving after sign-in; iPad portrait/landscape (emulation).
- **Automated suites only:** superseded revisions, acknowledgment retry, offline annotation sync, highlights, bookmarks, compare/audit.
- **Not verified:** SSI note in the reader (implemented, no SSI topic installed, no test asserts API emission or rendering); compliance indicators in Pilot EFB (not implemented in either tree); physical devices; real airplane mode; library search box under human input.
SSI and compliance audit: `SSI-COMPLIANCE-SOURCE-AUDIT.md`. All limitations and token findings: `KNOWN-LIMITATIONS-AND-SECURITY.md`.

## Reproducing the validated state
The demonstration state (one active consumer, 12 installed revisions, WOM Rev 7 in force, WOM Rev 8 scheduled, WOM Rev 9 reserved and unpublished) is recreated by `./demo.sh setup` and `./demo.sh bootstrap`; see [../DISASTER_RECOVERY.md](../DISASTER_RECOVERY.md) for the commands, timings and any difference from the validated state. The presenter's script and "do not claim" list are in [CLIENT-DEMO-RUNBOOK.md](CLIENT-DEMO-RUNBOOK.md).

## Items to confirm by hand
Real airplane-mode offline reading on the demo device, the library search box with a real keyboard, and physical iPad behaviour.
