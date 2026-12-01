# Shared content format, version 1

How United Document Library (Team 1) hands released content to pilot apps such as Pilot EFB (Team 2). It
answers the client's request for a shared format carrying the document ID, the version, the
node IDs, the effective date and a node-level record of what changed. Both technical leads own
this document; changes to it are agreed, not pushed.

The same data is available two ways, so the handoff can be live or file-based:

| Need | Live (HTTP, EFB token) | File (release package) |
|---|---|---|
| Which revisions exist and which is in force | `GET /api/public/documents/`, `GET /api/public/documents/{docId}/manifest/`, `GET /api/public/revisions/{id}/` (one revision's `manifest.json`), `GET /api/public/documents/{docId}/in-force/?on=` (the revision in force on a day; 404 when none is) | `manifest.json` |
| Where a deep link points today | `GET /api/public/resolve/?doc={docId}&node={nodeId}&on=` (the revision in force, the node, and the library URL) | `nodes.json` of the revision in force |
| The structure with permanent node IDs | `GET /api/public/revisions/{id}/tree/` | `nodes.json` |
| What changed since the previous revision | `GET /api/review/changes/?doc={docId}&from={n}&to={m}` | `changes.json` |
| The content itself | `GET /api/public/revisions/{id}/nodes/{nodeId}/` (one node) | `content.xml` (whole revision) |
| The PDF rendition | `GET /api/public/revisions/{id}/rendition.pdf` | `rendition.pdf` |
| Something new was published | `GET /api/public/events/?since=…` | the package appearing |
| Everything for one revision in one file | `GET /api/public/revisions/{id}/package.zip` | the package |
| Which packages are released to this app | `GET /api/public/packages/`: `consumer` and `packages`, each with `revisionId`, `docId`, `title`, `revision`, `label`, `effectiveDate`, `releasedAt`, `deliveredAt`, `package` (its route) and `download` (rule 9) | the consumer's outbox folder, filled by an administrator on the EFB pickup page |
| The app has a revision | `POST /api/public/ack/` with `{"revision": id}`: 201 the first time, 200 after, `{"revision", "deliveredAt"}`. Only a revision released to this app; 404 otherwise | Team 1 records the delivery |

## Ground rules

1. **Node IDs are permanent; numbers are positional.** `fm100-t0043` is the same topic in every
   revision even when its number goes from `02.20.3` to `03.50.4`. Anchor annotations, links and
   bookmarks to IDs, show numbers.
2. **A revision is immutable once released.** Content never changes; a correction is a new
   revision. `contentVersion` only changes for library-side markings (an SSI flag) and never for text.
3. **State is derived from dates.** `effectiveDate` is the truth. A released revision is
   `scheduled` before that date, `in_force` from it, `superseded` once a later one is in force.
   A pilot app may receive a scheduled revision early; it must keep showing the one in force.
4. **Only released revisions ever appear.** Drafts, revisions in review and approved-but-unpublished
   revisions are invisible to the public API and never packaged.
5. **Additive changes only within version 1.** New fields may appear; existing fields keep their
   meaning. `format` names the version. Before the product was renamed United Document Library it
   was `pilot-dms-release/1`; only the name changed, and the content is the same.
6. **A revision is named by its effective date** (the airline's convention). `revision.label` is that
   name, for example `15 JUL 2026`; `revision.number` is unchanged and still orders revisions. The
   label used to be `Rev 3`; a pilot app that shows `label` shows the new name with no change.
7. **An administrator chooses what each app is sent.** A package (one released revision) is listed
   for a pilot app, picked up for it and acknowledged by it only once an administrator has released
   it to that app's EFB consumer, when adding the consumer or later. Releasing does not hide
   content: every EFB token can still read every released revision through the other routes
   (documents, manifests, trees, nodes, renditions, packages, deep links, events), as before.
8. **Dates** are `YYYY-MM-DD`; **timestamps** are ISO 8601 in UTC (`Z`), with fractional seconds
   when the moment has them (`2026-10-07T20:14:03.418215Z`). Pass `next` back exactly as received.
9. **An administrator sets how each document downloads** (the publish priority). `download` is
   `automatic`: the app downloads a new revision's package as soon as it is released to it, without
   asking the pilot; or `user`: the app lists the package and downloads it only when the pilot chooses.
   It is `automatic` unless an administrator chooses otherwise. It is on the document
   (`GET /api/public/documents/` and `manifest.json`), on each package in `GET /api/public/packages/`
   and on each publish event. The setting can change between revisions, so read it from the package or
   event at hand. Added in November 2026 (an additive field, rule 5); Team 2 must be told before it is
   relied on.
10. **Compliance tags make content filterable.** A manual's XML may tag a chapter, section, topic
    or block (`compliance="IOSA ETOPS"`, tags separated by spaces). A tag applies to everything
    inside the element it is written on. In `nodes.json` every chapter, section, topic and block
    carries `compliance`: the tags written on it (an empty list when none). `manifest.json`'s
    `revision.compliance` lists every tag used in the revision, sorted, so an app can offer a
    filter without reading the tree; `content.xml` carries the attributes as written. For example,
    Team 1's test file WOM Rev 9 gives `{ "nodeId": "wom-p00167", "kind": "caution", "compliance": ["EASA", "FAA-121"] }`
    and chapter `wom-c03` `"compliance": ["IOSA"]`, which applies to all 80 topics in it. Tags are not
    content: adding or removing one never makes a node changed in `changes.json`. Added in November
    2026 (additive, rule 5); Team 2 must be told before it is relied on.
11. **Forms a pilot fills in.** `GET /api/public/forms/` lists the open forms: `id`, `title`,
    `description`, `docId` (the manual it belongs to, or null) and `fields`
    (`{id, label, kind, required, help, choices}`; `kind` is `text`, `long_text`, `number`, `date`,
    `choice` or `yes_no`). `POST /api/public/forms/{id}/submissions/` with an EFB token and
    `{"submittedBy": "Capt. A. Rivera (employee 12345)", "answers": {"f1": "...", "f3": true}}` sends a
    filled-in form to the people the form names: 201 `{id, submittedAt}`; 400 names each field to fix,
    keyed by its id; 404 when the form is not open. A pilot is not an account in United Document
    Library, so `submittedBy` names the pilot and the submission records which app sent it. Added in
    November 2026 (new routes, rule 5); Team 2 must be told before it is relied on.

## The release package

One ZIP per released revision, named `{docId}_{effectiveDate}.package.zip`, for example
`FM-S100_2026-12-01.package.zip`.

| File | Required | Content |
|---|---|---|
| `manifest.json` | always | Identity, dates, state, counts, file list |
| `nodes.json` | XML documents | Chapter → section → topic tree with node IDs and block IDs |
| `changes.json` | when a previous released revision exists | Node-level record of what changed |
| `content.xml` | XML documents | The original XML exactly as published (namespace `urn:sample:fltpub:1.0`) |
| `rendition.pdf` | when a PDF exists | The PDF rendition; pages referenced by `nodes.json` |

### manifest.json

```json
{
  "format": "udl-release/1",
  "document": {
    "docId": "FM-S100",
    "title": "Sample Flight Manual - SAMPLE-100",
    "docType": "FM",
    "applicability": "SAMPLE-100",
    "ownerDepartment": "Sample Flight Standards",
    "contentFormat": "xml",
    "download": "automatic"
  },
  "revision": {
    "number": 3,
    "label": "01 DEC 2026",
    "revisionDate": "2026-11-02",
    "effectiveDate": "2026-12-01",
    "publishedAt": "2026-10-07T20:14:03Z",
    "state": "scheduled",
    "contentVersion": 1,
    "changeSummary": "Text updates and two new topics.",
    "classification": "SYNTHETIC SAMPLE - NOT FOR OPERATIONAL USE",
    "compliance": []
  },
  "previousRevision": { "number": 2, "effectiveDate": "2026-07-15" },
  "counts": { "chapters": 19, "sections": 71, "topics": 1193, "blocks": 8563, "xrefs": 198, "pdfPages": 1083 },
  "files": { "nodes": "nodes.json", "changes": "changes.json", "content": "content.xml", "rendition": "rendition.pdf" },
  "source": { "system": "United Document Library", "revisionUrl": "/api/public/revisions/12/" },
  "sha256": { "nodes.json": "9f2c…", "changes.json": "41ab…", "content.xml": "c07e…", "rendition.pdf": "5d19…" }
}
```

`state` is the state at the moment of export; the receiver recomputes it from `effectiveDate`
and today's date. `previousRevision` is `null` for the first release of a document.
`publishedAt` is `null` for a revision that was loaded into United Document Library already released (the
client's sample set). `sha256` is in the package's `manifest.json` only: the SHA-256 of every
other file in the package, in hex, keyed by file name (`GET /api/public/revisions/{id}/` returns
the same manifest without it). An XML revision without a PDF rendition has `files.rendition`
`null`, no `rendition.pdf` and `null` `pdfPage` values.
`contentFormat` is `xml` or `pdf` (PDF-only bulletins have no `nodes.json`, `changes.json` or
`content.xml`; their `manifest.json` carries `outline`: `[{"title": "Section 1", "page": 1}, …]`).

### nodes.json

```json
{
  "format": "udl-release/1",
  "docId": "FM-S100",
  "revision": 3,
  "chapters": [
    {
      "nodeId": "fm100-c01", "number": "01", "title": "Introduction", "pdfPage": 2, "compliance": [],
      "sections": [
        {
          "nodeId": "fm100-s001", "number": "01.10", "title": "Manual Organization", "pdfPage": 2, "compliance": [],
          "topics": [
            {
              "nodeId": "fm100-t1193", "number": "01.10.1", "title": "New Sample Topic: Engine Anti-Ice",
              "pdfPage": 2, "ssi": false, "compliance": [],
              "blocks": [
                { "nodeId": "fm100-p10029", "kind": "para", "compliance": [] },
                { "nodeId": "fm100-p10030", "kind": "para", "compliance": [] }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

Block `kind` is one of `para`, `note`, `caution`, `warning`, `list`, `table`, `checklist`,
`melItem`. Checklist items carry their own IDs inside the content; they resolve through
`GET /api/public/revisions/{id}/nodes/{nodeId}/` like any other node. That route returns a
block's `content` (the text as written, in the shapes `content.xml` has) and its `text`, which
is plain text for display and search: whitespace collapsed for `para`, `note`, `caution` and
`warning`; for `list`, `table`, `checklist` and `melItem` one line per item or row, cells joined
with ` | `, challenge and response with ` — `, and an MEL item as "Category A. Installed 2,
required 1. Remarks". Compare `content`, not `text`, for those four kinds.

### changes.json

The node-level change record, in the same shape as the client's revision keys:

```json
{
  "format": "udl-release/1",
  "docId": "FM-S100",
  "fromRevision": 2,
  "toRevision": 3,
  "topics": {
    "added":      [ { "id": "fm100-t1199", "number": "03.30.15", "title": "New Sample Topic: Window Heat" } ],
    "removed":    [ { "id": "fm100-t0022", "number": "01.30.5",  "title": "Abbreviation Group 5" } ],
    "moved":      [ { "id": "fm100-t0043", "from": "02.20.3", "to": "03.50.4", "title": "Weight Limitation 3" } ],
    "modified":   [ { "id": "fm100-t0001", "number": "01.10.2", "title": "Organization Topic 1" } ],
    "renumbered": [ { "id": "fm100-t0050", "from": "02.20.10", "to": "02.20.9", "title": "Weight Limitation 10" } ]
  },
  "blocks": {
    "added":    [ "fm100-p10084" ],
    "removed":  [ "fm100-p00158" ],
    "modified": [ "fm100-p00006" ]
  },
  "labelOnly": 9
}
```

Rules behind it (the client's, confirmed against their answer keys):

- Nodes are matched by ID, never by number.
- A topic is **moved** when its parent section changes; it may also be modified.
- A block is **modified** when its content changes. A cross-reference counts by its target ID,
  so a label that only shows a new number is not a change (`labelOnly` counts those).
- A topic is **modified** when a block of it was added, removed, reordered or modified, or its
  title or SSI marking changed.
- A topic is **renumbered** when nothing else about it changed. `renumbered` is extra to the
  client's keys; the other seven lists match them exactly.

What a pilot app does with an annotation anchored on a block, when the new revision arrives:

| The block is… | Do |
|---|---|
| in none of the lists | carry the annotation forward silently |
| in `blocks.modified` | carry it forward and flag it for the pilot to review |
| in a topic listed in `topics.moved` (and not modified) | follow it to the new location; the number changes, the ID does not |
| in `blocks.removed` | move it to an orphan list with the original text; the pilot keeps it as a note or discards it |

`GET /api/public/annotations/classify/?doc=FM-S100&from=1&to=2&node=fm100-p00260` returns the
same answer for one node (`unchanged`, `changed`, `moved`, `removed`, `not found`).

## Publish events

`GET /api/public/events/?since=2026-10-01T00:00:00Z` (EFB token) returns, oldest first:

```json
{
  "events": [
    { "id": "15:scheduled", "at": "2026-10-07T20:14:03Z", "type": "scheduled", "docId": "FOM", "revision": 13, "revisionId": 15,
      "label": "15 NOV 2026", "effectiveDate": "2026-11-15", "manifest": "/api/public/documents/FOM/manifest/", "package": "/api/public/revisions/15/package.zip",
      "download": "automatic" },
    { "id": "15:in_force", "at": "2026-11-15T06:00:00Z", "type": "in_force", "docId": "FOM", "revision": 13, "revisionId": 15,
      "label": "15 NOV 2026", "effectiveDate": "2026-11-15", "manifest": "/api/public/documents/FOM/manifest/", "package": "/api/public/revisions/15/package.zip",
      "download": "automatic" }
  ],
  "next": "2026-11-15T06:00:00Z"
}
```

`type` is `published` (in force at once), `scheduled` (in force later) or `in_force` (a
scheduled revision's date has arrived; derived from the date, no job behind it). `revision` is the
revision number; `revisionId` is the id that the routes and `POST /api/public/ack/` take. `id` is
`"<revisionId>:<type>"` and never changes. An event shows a few seconds after the moment it
records, so a publish that is still being saved is never skipped. A pilot app polls
with the last `next` value and raises its alert from new events; `download` (rule 9) says whether it
fetches the package at once or offers it to the pilot. A webhook that POSTs the same
event to a registered URL is a stretch goal; polling is the committed path.

## Errors

Every error is JSON. A refused request names what to fix:

| Status | When | Body |
|---|---|---|
| 400 | A parameter is missing or malformed | `{"<field>": ["Give doc, for example ?doc=FM-S100."]}` |
| 401 | No token | `{"detail": "Authentication credentials were not provided."}` |
| 401 | An unknown or deactivated token | `{"detail": "This token is not valid or has been deactivated."}` |
| 401 | A malformed Authorization header | `{"detail": "Send the token as: Authorization: Bearer <token>."}` |
| 403 | An authoring-tool token, which cannot read released content | `{"detail": "Sign in, or send an EFB consumer token."}` |
| 404 | The document, revision or node is not there, or not released | `{"detail": "Revision 11 is not released or does not exist."}` |
| 404 | An acknowledgement of a revision not released to this app | `{"detail": "WOM Rev 8 has not been released to Team 2. An administrator releases packages to it on the Distribution page of United Document Library."}` |

Every 401 carries `WWW-Authenticate: Bearer`. The tree, classify and changes routes answer 404
for a PDF-only document, which has no node IDs.

## Worked example

FM-S100 Rev 2 → Rev 3 in the client's sample set is the reference fixture for both teams: 1,193
topics, 1,083 PDF pages, 5.4 MB of XML, and a client-supplied answer key
(`data/revision-keys/FM-S100_Rev2_to_Rev3.json`) that `changes.json` must match. It is also the
full-size manual for Team 2's offline test.

The ids, counts and dates in this document's examples are illustrative: ids differ on every
server, and the counts of the real files are in `data/catalog.json`. Never hard-code them.

## Open items for the two technical leads

- Any field Team 2 needs that is not here (for example a per-topic plain-text excerpt for
  search indexes on the device).
- Whether Team 2 imports the package file, polls the API, or both, for the demonstration.
- The client's preferences for the handoff, when they arrive.
