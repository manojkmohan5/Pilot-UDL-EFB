# Client demonstration runbook (2 December 2026)

Application: the release branch of this repository (application code `aff1878`). Keep a second, independently started environment as the fallback if you have one.
Rule for this runbook: it claims only what was implemented **and** verified. Items marked **[not verified]** are not to be promised.

## Addresses
Default ports (overridable with the `DEMO_*_PORT` variables): front page 5180, Pilot EFB 5183, UDL web 5184, UDL API 8010, EFB API 8011, PostgreSQL 5436. Use the same host name (`localhost`) throughout.

## Before the meeting
1. From the repository root: `./demo.sh status` (six services up, PostgreSQL accepting), then `./demo.sh verify` (health, both sign-ins, consumer connected, 12 packages installed, WOM Rev 9 absent). Run `verify` **once**, then wait about a minute before signing in by hand or running it again: it signs in six Team A accounts and UDL's login throttle is 10 per minute (an immediate second run fails with HTTP 429). Start with `./demo.sh start`; stop with `./demo.sh stop`. Never run `./demo.sh reset --yes` before a meeting: it deletes the demo state.
2. Expected state: consumer `Pilot EFB` connected, 12 installed revisions, WOM Rev 7 in force, **WOM Rev 8 scheduled** (15 DEC 2026), **WOM Rev 9 absent** (reserved; its source file is `udl/data/team-test/WOM_Rev9_compliance-test.xml`).
3. Credentials are generated at setup into `.demo/secrets.env` (`./demo.sh credentials` says where). Read it privately; do not display it. Enter the invitation code from that file once in UDL so the account list shows, and set the theme to Light.
4. Real device checks to do yourself: airplane-mode offline reading on the demo device; the library search box with a real keyboard.

`verify` is a **pre-demo** check. After the live WOM Rev 9 publication it correctly reports "WOM Rev 9 is not released/absent" as a failure, and the installed count as a failure unless you run `DEMO_EXPECT_INSTALLED=13 ./demo.sh verify`.

## Part A: Team A, live (uses WOM Rev 9, the only reserved revision)
Open the front page, choose United Document Library. Say "the airline", never its name.
| Step | Account | Action | Expect (verified in rehearsal for Rev 8-11) |
|---|---|---|---|
| 1 | dana.brooks | Upload `udl/data/team-test/WOM_Rev9_compliance-test.xml` and the two `broken_*` files; Check files; Upload | 1 accepted (draft); 2 refused with the fix in plain words |
| 2 | dana.brooks | Submit for review | "Submitted for review"; uploader cannot approve |
| 3 | jordan.chen | Review queue, open, comment, Approve | change summary shown; "Approved" |
| 4 | sam.okafor | Releases, Publish | scheduled |
| 5 | priya.nair | Distribution: release the package to the Pilot EFB consumer | Pilot EFB appears as delivered when Team B acknowledges |
Before step 4, open P-100 in Pilot EFB in a second window and **leave it open**.

## Part B: Pilot EFB, live
1. Without reloading: the library table, the "Next revision" card and the **New releases** list update by themselves (8.5 s in the verified run; allow up to about 45 s). The manual auto-saves for offline. There is deliberately no toast.
2. Open the new WOM revision: the new topic's text is shown with a "New topic in Revision" badge (verified on Rev 8).
3. Back in Team A, Distribution shows Delivered (about 4.5 s in the verified run): this is the delivery acknowledgment.
4. What the client can see in Team A only: the compliance tags (EASA, ETOPS, FAA-121, IOSA) and filter on Rev 9. **Pilot EFB does not display compliance tags** (same as the validated baseline).

## Pilot-facing tour (all verified live unless marked)
Greetings for P-100, P-200, M-001, A-001. Fleet access: P-100 sees 6 manuals, P-200 sees 5 (no FM-S100, no MEL), M-001 and A-001 see 7 (A-001 also FM-S100 Rev 0-3). Revision selectors and states. XML reader, PDF view (Bulletin 26-01), search (`/search?q=`). Deep links: six of seven match the older script; `fm100-t0196` shows 03.50.6 because FM-S100 Rev 3 is now current: say so. Notes on a topic, and the removed-node notice: open FOM Rev 13 as P-100 to see the "Annotations affected" dialog and the "Removed in Revision 13" section (the QA note was removed, so create a fresh note on `fom-p01510` in Rev 12 first if you want to show it). Cross-device sync of notes. Checklists. Forms: send one from P-100; it appears in Team A's Forms inbox "via Pilot EFB". Offline saving starts at sign-in ("N revisions saved"); wait for it before switching the network off. Offline reading and search (verified with DevTools offline; **real airplane mode [not verified]**).

## Do not claim
SSI marking in the pilot reader (code exists, **[not verified]** live: no installed SSI topic); compliance tags in Pilot EFB (not implemented); physical iPad behaviour (DevTools only); live notice in an already-open reader of an older revision; connection status when Team A is down (stays "connected"). Acknowledgment retry, offline annotation sync, highlights, bookmarks and compare/audit are covered by automated suites only.

## If something goes wrong
Hard refresh (Cmd+Shift+R) the pilot window. If the "New releases" list is slow, wait one more poll (30 s). If the unified stack misbehaves, switch to the fallback on 5173/5174 with its own controller; do not restart services mid-meeting. If Rev 9 upload is refused for a duplicate, do not retry blindly: stop and use the fallback.
