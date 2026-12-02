# SSI and compliance: read-only source audit

Compared: the validated Team B baseline `7842413` and the unified application at `aff1878` (`efb/`). Method: `git grep` in both trees plus SHA-1 comparison of the three frontend files. Nothing was modified or run.

## Verdict
Nothing was lost in the import. Every SSI and compliance file is byte-identical in both trees. A first reading of the validation notes said the EFB frontend has no SSI code; that is **wrong for SSI** (the pilot reader renders an SSI note) and **right for compliance** (no pilot-facing compliance rendering exists in either tree).

## 1. Received and stored: yes
| What | Where |
|---|---|
| Package manifest `revision.compliance` must be a list; node `compliance` and `ssi` read | `efb/backend/udl_integration/package.py:173-174, 256-273` (`compliance_and_ssi`) |
| Stored on install in revision metadata: `udl.compliance`, `udl.complianceTagsUsed`, `udl.ssiTopics` | `efb/backend/udl_integration/installer.py:35, 103, 118-120` |
| Refreshed when the portal changes markings (`contentVersion`) | `efb/backend/udl_integration/markings.py:33, 152-159` |
| XML schema accepts the `compliance` attribute (NMTOKENS) on chapters, sections, topics, blocks | `efb/backend/documents/schema/udl-fltpub.xsd:4, 13`; `documents/xml_validation.py:20` |

## 2. Exposed through Team B backend APIs
- **SSI: yes.** `ssi: true` is added to a topic in the navigation payload (`efb/backend/documents/views.py:284`) and to the topic response (`views.py:375`), driven by `_ssi_topics()` (`views.py:250-254`) from the stored `ssiTopics`. Only topics marked SSI carry the key.
- **Compliance: no.** I found no pilot-facing API field for compliance tags. They are stored in revision metadata only. (Team A's UDL API and frontend expose and render them: `udl/frontend/src/features/library/DocumentPage.tsx`, `Blocks.tsx`, `SearchPage.tsx`.)

## 3. Rendered by pilot-facing components
- **SSI: yes.** `ApiReader.tsx:582` passes `ssi={topic.ssi === true}` to `TopicHeader.tsx:16-40`, which shows a note: "SSI Sensitive security information. Handle and share only as your procedures allow." Style: `styles.css:4604-4605`. Type: `types/api.ts:153-154`.
- **Compliance: no** component renders tags, a filter or a badge in Pilot EFB.

## 4. Lost during the import: no
`TopicHeader.tsx`, `ApiReader.tsx`, `types/api.ts` have identical SHA-1 in both trees (9e8e57ff3680, ece9f3a00f28, 302fb70f1241). Backend files above have identical per-file reference counts in both trees.

## 5. What earlier reports meant
Team B's own runbooks (Team B's `docs/DEMO_RUNBOOK.md:171-172` and `docs/team-a-live-runbook.md:269`) say: compliance attributes are **accepted and their tags stored with the revision** (backend only), and the reader **shows an SSI marking on SSI topics**; SSI is a visual marking, not an access restriction. So the earlier compliance claim was backend metadata only, and the SSI claim was a real reader feature.

## 6. Verification status in this validation
- SSI storage: covered by `test_installer.py:32-33`, `test_markings_and_lock.py:85-91` (pass).
- SSI API emission and the reader note: **no test found that asserts them** (no match for `ssiTopics`, `ssi-marking` or the note text in the documents or frontend tests), and **no installed revision contains an SSI topic**, so it was **not seen live**.
- Compliance: stored and API-validated during the live run; not shown in any pilot UI by design.
- Pilot-facing SSI in the demo is therefore **implemented, not verified**. Do not claim it live.
