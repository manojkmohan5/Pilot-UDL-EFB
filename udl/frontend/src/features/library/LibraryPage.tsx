import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useDocuments } from "../../app/Dashboard";
import { usePageTitle } from "../../app/pageTitle";
import { DOC_TYPE_LABEL, type DocType, type Document, type RevisionState } from "../../app/types";

const STATE_OPTIONS: { value: RevisionState; label: string }[] = [
  { value: "in_force", label: "In force" },
  { value: "scheduled", label: "Scheduled" },
  { value: "review", label: "In review" },
  { value: "draft", label: "Draft" },
  { value: "approved", label: "Approved" },
];
const IN_PROGRESS = ["draft", "review", "approved"];

export function SsiChip() {
  return (
    <span className="chip" title="Sensitive security information">
      SSI
    </span>
  );
}

export function LibraryPage() {
  usePageTitle("Library");
  const documents = useDocuments();
  const [type, setType] = useState("");
  const [state, setState] = useState("");
  const [applicability, setApplicability] = useState("");
  const [tag, setTag] = useState("");
  const [text, setText] = useState("");

  const docs = useMemo(() => documents.data ?? [], [documents.data]);
  const types = useMemo(() => [...new Set(docs.map((d) => d.doc_type))].sort(), [docs]);
  const applicabilities = useMemo(() => [...new Set(docs.map((d) => d.applicability).filter(Boolean))].sort(), [docs]);
  const tags = useMemo(() => [...new Set(docs.flatMap((d) => d.tags))].sort(), [docs]);

  if (documents.isPending) {
    return (
      <p className="page-status" role="status">
        Loading documents…
      </p>
    );
  }
  // A failed refresh keeps the list; only a first load that failed replaces the page.
  if (!documents.data) {
    return (
      <p className="page-status" role="alert">
        Could not load documents: {documents.error?.message}
      </p>
    );
  }

  const needle = text.trim().toLowerCase();
  const shown = docs.filter(
    (d: Document) =>
      (!type || d.doc_type === type) &&
      (!state || d.revisions.some((r) => r.state === state)) &&
      (!applicability || d.applicability === applicability) &&
      (!tag || d.tags.includes(tag)) &&
      (!needle || d.title.toLowerCase().includes(needle) || d.doc_id.toLowerCase().includes(needle)),
  );
  const filtered = Boolean(type || state || applicability || tag || needle);
  const clear = () => {
    setType("");
    setState("");
    setApplicability("");
    setTag("");
    setText("");
    document.getElementById("f-text")?.focus(); // the Clear filters button is about to disappear
  };

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Library</p>
        <h1>Library</h1>
        <p className="lede">Every document and its revisions. Open a document to read it chapter by chapter.</p>
      </header>

      {documents.isError && (
        <p className="banner" role="alert">
          Could not refresh the documents: {documents.error.message} The list shows what was loaded before.
        </p>
      )}

      <section className="panel" aria-labelledby="library-heading">
        <div className="panel-head">
          <h2 id="library-heading" className="panel-title">
            Documents
          </h2>
          <p className="muted" role="status">
            Showing {shown.length} of {docs.length} documents
          </p>
        </div>
        <div className="filters">
          <div className="field">
            <label htmlFor="f-text">Title or document ID</label>
            <input id="f-text" type="search" value={text} onChange={(e) => setText(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="f-type">Type</label>
            <select id="f-type" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {DOC_TYPE_LABEL[t as DocType]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="f-state">State</label>
            <select id="f-state" value={state} onChange={(e) => setState(e.target.value)}>
              <option value="">Any state</option>
              {STATE_OPTIONS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="f-applicability">Applicability</label>
            <select id="f-applicability" value={applicability} onChange={(e) => setApplicability(e.target.value)}>
              <option value="">All fleets</option>
              {applicabilities.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="f-tag">Tag</label>
            <select id="f-tag" value={tag} onChange={(e) => setTag(e.target.value)}>
              <option value="">Any tag</option>
              {tags.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
        </div>

        {shown.length === 0 ? (
          <div className="empty">
            <p>No documents match these filters. Change a filter or clear them to see every document.</p>
            {filtered && (
              <button type="button" className="btn btn-sm" onClick={clear}>
                Clear filters
              </button>
            )}
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Type</th>
                  <th scope="col">In force</th>
                  <th scope="col">Next</th>
                  <th scope="col">In progress</th>
                  <th scope="col">Owner contact</th>
                  <th scope="col">Tags</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((doc) => {
                  const next = doc.upcoming[0];
                  const inProgress = doc.revisions.filter((r) => IN_PROGRESS.includes(r.state));
                  return (
                    <tr key={doc.doc_id}>
                      <th scope="row">
                        <Link to={`/library/${encodeURIComponent(doc.doc_id)}`}>{doc.title}</Link>
                        <span className="block">
                          <span className="mono muted">{doc.doc_id}</span> {doc.ssi && <SsiChip />}
                        </span>
                      </th>
                      <td>{DOC_TYPE_LABEL[doc.doc_type]}</td>
                      <td>
                        {doc.in_force ? (
                          <>
                            {doc.in_force.label}
                            {doc.in_force.issue && <span className="muted block">{doc.in_force.issue}</span>}
                          </>
                        ) : (
                          "None"
                        )}
                      </td>
                      <td>
                        {next ? (
                          <>
                            {next.label} <span className="state" data-state="scheduled">Scheduled</span>
                            {next.issue && <span className="muted block">{next.issue}</span>}
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {inProgress.length
                          ? inProgress.map((r) => (
                              <span key={r.id} className="block">
                                {r.label} <span className="state" data-state={r.state}>{r.state_label}</span>
                              </span>
                            ))
                          : "—"}
                      </td>
                      <td>{doc.owner_contact?.name ?? "Not set"}</td>
                      <td>
                        {doc.tags.length ? (
                          <ul className="chips" aria-label={`Tags of ${doc.doc_id}`}>
                            {doc.tags.map((t) => (
                              <li key={t} className="chip">
                                {t}
                              </li>
                            ))}
                          </ul>
                        ) : (
                          "No tags"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
