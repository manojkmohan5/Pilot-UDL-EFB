import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { api } from "../../app/api";
import { useMe } from "../../app/auth";
import { DOCUMENTS_KEY, useDocuments } from "../../app/Dashboard";
import { usePageTitle } from "../../app/pageTitle";
import { formatDay } from "../../app/format";
import {
  DOC_TYPE_LABEL, isAdmin, PILOT_DOWNLOAD_LABEL, PILOT_DOWNLOAD_MEANING, type DocType, type Document, type PilotDownload, type User,
} from "../../app/types";
import { SsiChip } from "./LibraryPage";
import { REVIEW_CYCLES, type DetailsResponse } from "./types";

function today(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

/** What still needs attention on a document, as words. */
export function issuesOf(doc: Document, on: string = today()): string[] {
  const issues: string[] = [];
  if (doc.tags.length === 0) issues.push("No tags");
  if (!doc.review_cycle) issues.push("No review cycle");
  if (!doc.next_review) issues.push("No review date");
  else if (doc.next_review < on) issues.push(`Review overdue since ${formatDay(doc.next_review)}`);
  return issues;
}

/** core.permissions.can_edit_details, in the same words. Null when the user may edit. */
export function editRefusal(user: User | null | undefined, doc: Document): string | null {
  if (user && (isAdmin(user.role) || doc.owner_contact?.id === user.id)) return null;
  return `Only the owner contact for ${doc.owner_department} or an administrator can change these details.`;
}

/** core.permissions.can_set_pilot_download, in the same words. Null when the user may choose. */
export function downloadRefusal(user: User | null | undefined): string | null {
  return user && isAdmin(user.role) ? null : "Only administrators can choose how pilot apps download a document.";
}

const PILOT_DOWNLOADS: PilotDownload[] = ["automatic", "user"];

/** The stored details, in the shape the PATCH takes. */
function detailsOf(doc: Document) {
  return {
    tags: doc.tags, review_cycle: doc.review_cycle, next_review: doc.next_review, owner_contact: doc.owner_contact?.id ?? null, ssi: doc.ssi,
    pilot_download: doc.pilot_download,
  };
}

function parseTags(text: string): string[] {
  return text.split(",").map((t) => t.trim().replace(/\s+/g, " ")).filter(Boolean);
}

function DetailsForm({ doc, user }: { doc: Document; user: User | null | undefined }) {
  const queryClient = useQueryClient();
  const users = useQuery({ queryKey: ["library", "users"], queryFn: ({ signal }) => api<User[]>("/api/users/", { signal }) });
  const refusal = editRefusal(user, doc);
  const downloadLocked = downloadRefusal(user);
  const [tags, setTags] = useState(doc.tags);
  const [newTags, setNewTags] = useState("");
  const [cycle, setCycle] = useState(doc.review_cycle);
  const [nextReview, setNextReview] = useState(doc.next_review ?? "");
  const [contact, setContact] = useState(doc.owner_contact ? String(doc.owner_contact.id) : "");
  const [ssi, setSsi] = useState(doc.ssi);
  const [download, setDownload] = useState<PilotDownload>(doc.pilot_download);
  const [saved, setSaved] = useState("");
  // What the server had when the form opened or last saved: only fields that differ from it are sent,
  // so a form opened earlier does not undo a change someone else saved meanwhile.
  const [base, setBase] = useState(() => detailsOf(doc));
  const heading = useRef<HTMLHeadingElement>(null);

  // The form opens below the table: move keyboard focus to it, which also scrolls it into view.
  useEffect(() => {
    heading.current?.focus();
  }, []);

  const save = useMutation({
    mutationFn: () => {
      const now = {
        tags: [...tags, ...parseTags(newTags)],
        review_cycle: cycle,
        next_review: nextReview || null,
        owner_contact: contact ? Number(contact) : null,
        ssi,
        pilot_download: download,
      };
      const changed = Object.fromEntries(
        Object.entries(now).filter(([field, value]) => JSON.stringify(value) !== JSON.stringify(base[field as keyof typeof base])),
      );
      return api<DetailsResponse>(`/api/library/documents/${encodeURIComponent(doc.doc_id)}/details/`, { method: "PATCH", body: changed });
    },
    onSuccess: (data) => {
      setSaved(data.changed ? `Saved. ${data.changes.join("; ")}.` : "Nothing to save: these details are already stored.");
      setBase(detailsOf(data.document));
      setTags(data.document.tags);
      setNewTags("");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY });
    },
    onError: () => setSaved(""),
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    setSaved("");
    save.mutate();
  };
  const id = (name: string) => `org-${doc.doc_id}-${name}`;

  return (
    <section className="panel" aria-labelledby="form-heading">
      <div className="panel-head">
        <h2 id="form-heading" className="panel-title" tabIndex={-1} ref={heading}>
          Details of {doc.title} <span className="mono muted">{doc.doc_id}</span>
        </h2>
      </div>
      <form className="panel-body organize-form" onSubmit={submit}>
        {refusal && (
          <p className="banner" id={id("refusal")}>
            {refusal} You can read these details but not change them.
          </p>
        )}
        <fieldset className="plain stack" disabled={Boolean(refusal)} aria-describedby={refusal ? id("refusal") : undefined}>
          <legend className="sr-only">Details of {doc.doc_id}</legend>
          <div className="field">
            <span id={id("tags-label")}>Current tags</span>
            {tags.length ? (
              <ul className="chips" aria-labelledby={id("tags-label")}>
                {tags.map((tag) => (
                  <li key={tag} className="chip">
                    {tag}
                    <button
                      type="button"
                      aria-label={`Remove tag ${tag}`}
                      onClick={() => {
                        setTags(tags.filter((t) => t !== tag));
                        setSaved(`Removed tag ${tag}. Save details to keep this change.`);
                        document.getElementById(id("tags"))?.focus(); // this button is about to disappear
                      }}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <span className="muted">No tags</span>
            )}
          </div>
          <div className="field">
            <label htmlFor={id("tags")}>Add tags</label>
            <input id={id("tags")} value={newTags} onChange={(e) => setNewTags(e.target.value)} aria-describedby={id("tags-hint")} />
            <span className="hint" id={id("tags-hint")}>
              Separate tags with commas, for example: Fuel Policy, Weather. Each tag can have up to 60 characters.
            </span>
          </div>
          <div className="field">
            <label htmlFor={id("cycle")}>Review cycle</label>
            <select id={id("cycle")} value={cycle} onChange={(e) => setCycle(e.target.value)}>
              <option value="">Not set</option>
              {REVIEW_CYCLES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={id("next")}>Next review</label>
            <input id={id("next")} type="date" value={nextReview} onChange={(e) => setNextReview(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={id("contact")}>Owner contact</label>
            <select id={id("contact")} value={contact} onChange={(e) => setContact(e.target.value)}>
              <option value="">Not set</option>
              {(users.data ?? (doc.owner_contact ? [doc.owner_contact] : [])).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="check" htmlFor={id("ssi")}>
              <input id={id("ssi")} type="checkbox" checked={ssi} onChange={(e) => setSsi(e.target.checked)} aria-describedby={id("ssi-hint")} />
              Sensitive security information (SSI)
            </label>
            <span className="hint" id={id("ssi-hint")}>
              Mark the document when it contains sensitive security information. The word SSI is then shown beside it wherever it is listed.
            </span>
          </div>
          <fieldset
            className="plain field"
            disabled={Boolean(downloadLocked)}
            aria-describedby={downloadLocked ? `${id("download-hint")} ${id("download-refusal")}` : id("download-hint")}
          >
            <legend>Pilot app download</legend>
            {PILOT_DOWNLOADS.map((value) => (
              <div key={value}>
                <label className="check" htmlFor={id(`download-${value}`)}>
                  <input
                    id={id(`download-${value}`)}
                    type="radio"
                    name={id("download")}
                    value={value}
                    checked={download === value}
                    onChange={() => setDownload(value)}
                    aria-describedby={id(`download-${value}-meaning`)}
                  />
                  {PILOT_DOWNLOAD_LABEL[value]}
                </label>
                <span className="hint block" id={id(`download-${value}-meaning`)}>
                  {PILOT_DOWNLOAD_MEANING[value]}
                </span>
              </div>
            ))}
            <span className="hint" id={id("download-hint")}>
              The publish priority. It travels with every package of this document, so each pilot app follows it.
            </span>
            {downloadLocked && (
              <span className="hint block" id={id("download-refusal")}>
                {downloadLocked}
              </span>
            )}
          </fieldset>
          <div className="actions">
            <button type="submit" className="btn btn-primary">
              {save.isPending ? "Saving…" : "Save details"}
            </button>
          </div>
        </fieldset>
        <p role="status" className="ok">
          {saved}
        </p>
        {save.isError && (
          <p role="alert" className="form-error">
            Not saved. {save.error.message}
          </p>
        )}
      </form>
    </section>
  );
}

export function OrganizePage() {
  usePageTitle("Organize");
  const documents = useDocuments();
  const me = useMe();
  const [type, setType] = useState("");
  const [tag, setTag] = useState("");
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  const docs = useMemo(() => documents.data ?? [], [documents.data]);
  const types = useMemo(() => [...new Set(docs.map((d) => d.doc_type))].sort(), [docs]);
  const tags = useMemo(() => [...new Set(docs.flatMap((d) => d.tags))].sort(), [docs]);
  const chosen = docs.find((d) => d.doc_id === selected);

  if (documents.isPending) {
    return (
      <p className="page-status" role="status">
        Loading documents…
      </p>
    );
  }
  // A failed refresh keeps the table and any form being filled in; only a first load that failed
  // replaces the page.
  if (!documents.data) {
    return (
      <p className="page-status" role="alert">
        Could not load documents: {documents.error?.message}
      </p>
    );
  }

  const shown = docs.filter((d) => (!type || d.doc_type === type) && (!tag || d.tags.includes(tag)) && (!onlyIssues || issuesOf(d).length > 0));

  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">Library</p>
        <h1>Organize</h1>
        <p className="lede">Keep each document's tags, review dates, owner contact, SSI marking and pilot app download up to date.</p>
      </header>

      {documents.isError && (
        <p className="banner" role="alert">
          Could not refresh the documents: {documents.error.message} The table shows what was loaded before.
        </p>
      )}

      <section className="panel" aria-labelledby="organize-heading">
        <div className="panel-head">
          <h2 id="organize-heading" className="panel-title">
            Documents
          </h2>
          <p className="muted" role="status">
            Showing {shown.length} of {docs.length} documents
          </p>
        </div>
        <div className="filters">
          <div className="field">
            <label htmlFor="o-type">Type</label>
            <select id="o-type" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {DOC_TYPE_LABEL[t as DocType]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="o-tag">Tag</label>
            <select id="o-tag" value={tag} onChange={(e) => setTag(e.target.value)}>
              <option value="">Any tag</option>
              {tags.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <label className="check" htmlFor="o-issues">
            <input id="o-issues" type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />
            With issues only
          </label>
        </div>
        {shown.length === 0 ? (
          <p className="empty">No documents match these filters. Change a filter to see more documents.</p>
        ) : (
          <div className="table-wrap">
            <table className="organize-table">
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Type</th>
                  <th scope="col">Tags</th>
                  <th scope="col">Review cycle</th>
                  <th scope="col">Next review</th>
                  <th scope="col">Owner contact</th>
                  <th scope="col">Pilot app download</th>
                  <th scope="col">Issues</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((doc) => {
                  const issues = issuesOf(doc);
                  return (
                    <tr key={doc.doc_id}>
                      <th scope="row">
                        {doc.title}
                        <span className="block">
                          <span className="mono muted">{doc.doc_id}</span> {doc.ssi && <SsiChip />}
                        </span>
                      </th>
                      <td>{DOC_TYPE_LABEL[doc.doc_type]}</td>
                      <td>{doc.tags.length ? doc.tags.join(", ") : "—"}</td>
                      <td>{doc.review_cycle || "—"}</td>
                      <td>{doc.next_review ? formatDay(doc.next_review) : "—"}</td>
                      <td>{doc.owner_contact?.name ?? "Not set"}</td>
                      <td>{PILOT_DOWNLOAD_LABEL[doc.pilot_download]}</td>
                      <td>{issues.length ? issues.join("; ") : "None"}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          aria-current={doc.doc_id === selected ? "true" : undefined}
                          aria-label={`${editRefusal(me.data?.user, doc) ? "View" : "Edit"} details of ${doc.doc_id}`}
                          onClick={() => setSelected(doc.doc_id)}
                        >
                          {editRefusal(me.data?.user, doc) ? "View details" : "Edit details"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {chosen ? (
        <DetailsForm key={chosen.doc_id} doc={chosen} user={me.data?.user} />
      ) : (
        <p className="muted">Choose a document in the table to see and change its details.</p>
      )}
    </div>
  );
}
