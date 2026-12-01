/** /upload: check and upload manual XML files and their PDF renditions, file PDF-only documents,
 * see recent uploads, and read how Oxygen XML Editor publishes into United Document Library. */
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useId, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../../app/api";
import { useMe } from "../../app/auth";
import { formatMoment } from "../../app/format";
import { Loaded } from "../../app/Loaded";
import { usePageTitle } from "../../app/pageTitle";
import { DOC_TYPE_LABEL, isAdmin, type DocType, type Revision } from "../../app/types";
import type { CheckResult, UploadResult, Uploads } from "./types";
import "./ingest.css";

export const UPLOADS_KEY = ["ingest", "uploads"] as const;
const DOC_ID = /^[A-Z0-9]+(?:-[A-Z0-9]+)*$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const MAX_FILES = 100; // per request: Django's DATA_UPLOAD_MAX_NUMBER_FILES

type Kind = "XML" | "PDF" | "Other";

function kindOf(name: string): Kind {
  const extension = name.toLowerCase().split(".").pop();
  return extension === "xml" ? "XML" : extension === "pdf" ? "PDF" : "Other";
}

function sizeOf(bytes: number): string {
  if (bytes === 0) return "empty";
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** A message from a failed request that says what to do: a field's first message, or the error's own. */
function reason(error: unknown): string {
  if (error instanceof TypeError) return "United Document Library could not be reached. Check the connection and try again."; // fetch itself failed
  if (error instanceof ApiError && error.status >= 500) {
    return "The server could not finish the request. Try again, and if it fails again, tell an administrator.";
  }
  if (error instanceof ApiError && error.status === 413) return "The files are too large to send together. Upload fewer at a time.";
  if (error instanceof ApiError && error.message === "Authentication credentials were not provided.") {
    return "You are signed out. Sign in again, then try again.";
  }
  if (error instanceof ApiError && error.body && typeof error.body === "object") {
    const body = error.body as Record<string, unknown>;
    const first = Object.values(body)[0];
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(first) && typeof first[0] === "string") return first[0];
  }
  return error instanceof Error ? error.message : String(error);
}

interface Row {
  id: number; // two files may share a name
  file: string;
  ok: boolean;
  result: string;
  messages: { text: string; warning?: boolean }[];
  revision?: { id: number; doc_id: string; label: string };
  needsDetails?: boolean;
  replace?: { revision: number; name: string };
  failed?: boolean; // the request failed: no verdict
  attempt: number; // a new attempt is a new node, so a repeated message is announced again
}

function fromUpload(result: UploadResult, id: number, attempt = 0): Row {
  return {
    id,
    file: result.file,
    ok: result.ok,
    result: result.ok ? result.message : "Refused",
    messages: [...result.errors.map((text) => ({ text })), ...result.warnings.map((text) => ({ text, warning: true }))],
    revision: result.revision ? { id: result.revision.id, doc_id: result.revision.doc_id, label: result.revision.label } : undefined,
    needsDetails: result.needs_details,
    replace: result.replace,
    attempt,
  };
}

function fromCheck(result: CheckResult, id: number): Row {
  const name =
    result.document && result.revision ? `${result.document.doc_id} ${result.revision.label ?? `revision ${result.revision.number}`}` : result.file;
  return {
    id,
    file: result.file,
    ok: result.ok,
    result: result.ok ? `Would be accepted as ${name} (draft)` : "Would be refused",
    messages: [...result.errors.map((text) => ({ text })), ...result.warnings.map((text) => ({ text, warning: true }))],
    attempt: 0,
  };
}

function uploadFiles(files: File[], details?: Record<string, string>): Promise<UploadResult[]> {
  const body = new FormData();
  for (const file of files) body.append("files", file);
  for (const [field, value] of Object.entries(details ?? {})) body.append(field, value);
  return api<UploadResult[]>("/api/ingest/upload/", { method: "POST", body });
}

function libraryLink(revision: { id: number; doc_id: string }): string {
  return `/library/${encodeURIComponent(revision.doc_id)}/rev/${revision.id}`;
}

const FIELDS = [
  { name: "doc_id", label: "Document ID", hint: "Capital letters, digits and hyphens, for example BUL-26-03." },
  { name: "title", label: "Title" },
  { name: "doc_type", label: "Type" },
  { name: "applicability", label: "Applicability", hint: "Optional, for example ALL." },
  { name: "owner_department", label: "Owner department", hint: "Optional. If empty, your own department is used." },
  { name: "effective_date", label: "Effective date" },
  { name: "label", label: "Label", hint: "How the issue is named, for example Issue 1." },
] as const;
type Field = (typeof FIELDS)[number]["name"];

/** The details of a PDF-only document (T6), for a lone PDF that matched no revision. */
function DetailsForm({
  row, sending, held, onSend,
}: { row: Row; sending: boolean; held: boolean; onSend: (details: Record<Field, string>) => void }) {
  const base = useId();
  const id = (field: string) => `${base}-${field}`;
  const [values, setValues] = useState<Record<Field, string>>({
    doc_id: "", title: "", doc_type: "BUL", applicability: "", owner_department: "", effective_date: "", label: "Issue 1",
  });
  const [problems, setProblems] = useState<{ field: Field; text: string }[]>([]);
  const [tries, setTries] = useState(0);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (held) return;
    const found: { field: Field; text: string }[] = [];
    if (!values.doc_id.trim()) found.push({ field: "doc_id", text: "Document ID: give the document's ID, for example BUL-26-03." });
    else if (!DOC_ID.test(values.doc_id.trim())) {
      found.push({ field: "doc_id", text: "Document ID: use capital letters and digits, with single hyphens between them, for example BUL-26-03." });
    }
    if (!values.title.trim()) found.push({ field: "title", text: "Title: give the document's title." });
    if (!DAY.test(values.effective_date)) found.push({ field: "effective_date", text: "Effective date: enter the whole date, month, day and year." });
    setProblems(found);
    setTries((n) => n + 1);
    if (found.length) {
      document.getElementById(id(found[0].field))?.focus();
      return;
    }
    onSend({ ...values, doc_id: values.doc_id.trim(), title: values.title.trim() });
  };

  const problemOf = (field: Field) => problems.find((p) => p.field === field)?.text;
  // The server's messages for this file, after a try that reached it.
  const refused = !row.ok && row.attempt > 0 ? row.messages : [];

  return (
    <section className="ig-details" aria-labelledby={id("heading")}>
      <h3 id={id("heading")}>Details for {row.file}</h3>
      <p className="muted">No XML revision matches this PDF. If it is a PDF-only document, such as a crew bulletin, give its details and upload it again.</p>
      <form noValidate onSubmit={submit} className="ig-details-form">
        {FIELDS.map((f) => (
          <div className="field" key={f.name}>
            <label htmlFor={id(f.name)}>
              {f.label}
              {(f.name === "doc_id" || f.name === "title" || f.name === "effective_date") && <span className="ig-required"> (required)</span>}
            </label>
            {f.name === "doc_type" ? (
              <select id={id(f.name)} value={values.doc_type} onChange={(e) => setValues({ ...values, doc_type: e.target.value })}>
                {(Object.keys(DOC_TYPE_LABEL) as DocType[]).map((type) => (
                  <option key={type} value={type}>
                    {type} · {DOC_TYPE_LABEL[type]}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id={id(f.name)}
                type={f.name === "effective_date" ? "date" : "text"}
                value={values[f.name]}
                autoComplete="off"
                aria-invalid={problemOf(f.name) ? true : undefined}
                aria-describedby={
                  [("hint" in f ? id(`${f.name}-hint`) : ""), problemOf(f.name) ? id(`${f.name}-error`) : ""].filter(Boolean).join(" ") ||
                  undefined
                }
                onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
              />
            )}
            {"hint" in f && (
              <p id={id(`${f.name}-hint`)} className="hint">
                {f.hint}
              </p>
            )}
            {problemOf(f.name) && (
              <p id={id(`${f.name}-error`)} className="error">
                {problemOf(f.name)}
              </p>
            )}
          </div>
        ))}
        {(problems.length > 0 || refused.length > 0) && (
          <div key={`${tries}-${row.attempt}`} id={id("problems")} role="alert" className="form-error ig-problems">
            <ul className="ig-messages">
              {(problems.length ? problems.map((p) => p.text) : refused.map((m) => m.text)).map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        )}
        <div className="ig-actions">
          <button type="submit" className="btn btn-primary" aria-disabled={held}>
            {sending ? "Uploading…" : "Upload with details"}
          </button>
        </div>
      </form>
    </section>
  );
}

function UploadPanel() {
  const ids = { input: useId(), hint: useId(), results: useId(), status: useId() };
  const queryClient = useQueryClient();
  const [files, setFiles] = useState<File[]>([]);
  const [rows, setRows] = useState<Row[]>([]);
  const [mode, setMode] = useState<"check" | "upload">("upload");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<number | null>(null); // the row a details or replace request is for
  const [status, setStatus] = useState({ text: "", n: 0 });
  const [failure, setFailure] = useState({ text: "", n: 0 });
  const [dragging, setDragging] = useState(false);
  const sent = useRef(new Map<number, File>()); // the file behind each uploaded row
  const nextId = useRef(1);
  const input = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLHeadingElement>(null);
  // Focus goes to the results once they are on screen: the control that was used may be gone
  // (Upload with nothing left to upload, Replace PDF, the details form).
  const focusResults = useRef(false);
  useLayoutEffect(() => {
    if (focusResults.current && results.current) {
      focusResults.current = false;
      results.current.focus();
    }
  }, [rows]);

  const working = busy || pending !== null; // one request at a time
  const say = (text: string) => setStatus((s) => ({ text, n: s.n + 1 }));
  const quiet = () => setStatus((s) => ({ text: "", n: s.n })); // a failure: no progress message beside its alert
  const fail = (text: string) => setFailure((f) => ({ text, n: f.n + 1 }));
  const refresh = () => {
    for (const key of [["documents"], [...UPLOADS_KEY], ["review"], ["library"]]) queryClient.invalidateQueries({ queryKey: key });
  };
  const replaceRow = (row: Row) => setRows((current) => current.map((r) => (r.id === row.id ? row : r)));

  const add = (list: FileList | null) => {
    if (!list || list.length === 0) return;
    const same = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
    const added = Array.from(list).filter((file) => !files.some((chosen) => same(chosen, file)));
    setFailure((f) => ({ text: "", n: f.n }));
    if (added.length === 0) {
      say(list.length === 1 ? `${list[0].name} is already in the list.` : "These files are already in the list.");
      return;
    }
    setFiles((current) => [...current, ...added]);
    say(added.length === 1 ? `Added ${added[0].name}.` : `Added ${plural(added.length, "file")}.`);
  };

  const remove = (index: number) => {
    const name = files[index]?.name;
    setFiles((current) => current.filter((_, i) => i !== index));
    say(`Removed ${name}.`);
    input.current?.focus(); // the Remove button is about to go
  };

  const check = async () => {
    if (working) return;
    const xmls = files.filter((f) => kindOf(f.name) === "XML");
    if (xmls.length === 0) {
      fail("Choose at least one XML file to check. A PDF is checked when it is uploaded with its XML file.");
      return;
    }
    setBusy(true);
    setFailure((f) => ({ text: "", n: f.n }));
    say(`Checking ${plural(xmls.length, "XML file")}…`);
    const checked = await Promise.all(
      xmls.map(async (file) => {
        const body = new FormData();
        body.append("file", file);
        try {
          return fromCheck(await api<CheckResult>("/api/ingest/check/", { method: "POST", body }), nextId.current++);
        } catch (error) {
          return {
            id: nextId.current++, file: file.name, ok: false, result: "Could not be checked", messages: [{ text: reason(error) }],
            failed: true, attempt: 0,
          };
        }
      }),
    );
    setMode("check");
    sent.current.clear(); // the rows these were for are gone
    setRows(checked);
    setBusy(false);
    const accepted = checked.filter((r) => r.ok).length;
    const failed = checked.filter((r) => r.failed).length;
    const others = files.length - xmls.length;
    say(
      `Checked ${plural(xmls.length, "XML file")}: ${accepted} would be accepted, ${xmls.length - accepted - failed} would be refused` +
        `${failed ? `, ${failed} could not be checked` : ""}. Nothing was stored.` +
        (others ? ` ${plural(others, "other file")} will be checked when uploaded.` : ""),
    );
    if (failed) fail(`${plural(failed, "file")} could not be checked. ${failed === 1 ? "Its row says" : "Their rows say"} why.`);
  };

  const upload = async () => {
    if (working) return;
    if (files.length === 0) {
      fail("Choose one or more XML or PDF files to upload.");
      return;
    }
    if (files.length > MAX_FILES) {
      const over = files.length - MAX_FILES;
      fail(
        `Upload at most ${MAX_FILES} files at a time. You chose ${files.length}: remove ${plural(over, "file")} and upload ` +
          `${over === 1 ? "it" : "them"} afterwards.`,
      );
      return;
    }
    const chosen = files;
    setBusy(true);
    setFailure((f) => ({ text: "", n: f.n }));
    say(`Uploading ${plural(chosen.length, "file")}…`);
    try {
      const answer = await uploadFiles(chosen);
      sent.current.clear(); // the rows these were for are about to go
      const uploaded = answer.map((result, i) => {
        const id = nextId.current++;
        sent.current.set(id, chosen[i]); // the server answers in the order the files were sent
        return fromUpload(result, id);
      });
      setMode("upload");
      focusResults.current = true; // before the rows: React may render them at once
      setRows(uploaded);
      setFiles((current) => current.filter((file) => !chosen.includes(file))); // keep any chosen meanwhile
      refresh();
      const accepted = uploaded.filter((r) => r.ok).length;
      const needs = uploaded.filter((r) => r.needsDetails).length;
      const swaps = uploaded.filter((r) => r.replace).length;
      say(
        `Uploaded ${plural(uploaded.length, "file")}: ${accepted} accepted, ${uploaded.length - accepted} refused.` +
          (needs === 1 ? " 1 PDF can be filed as a PDF-only document: give its details below." : "") +
          (needs > 1 ? ` ${needs} PDFs can be filed as PDF-only documents: give their details below.` : "") +
          (swaps ? ` ${plural(swaps, "PDF")} can replace a draft's PDF: use the Replace button in ${swaps === 1 ? "its row" : "their rows"}.` : ""),
      );
    } catch (error) {
      quiet();
      fail(`Could not upload the files: ${reason(error)}`);
      refresh(); // the server may have stored some before the answer was lost
    } finally {
      setBusy(false);
    }
  };

  const sendDetails = async (row: Row, details: Record<string, string>) => {
    const file = sent.current.get(row.id);
    if (!file || working) return;
    setPending(row.id);
    say(`Uploading ${row.file} with its details…`);
    try {
      const [result] = await uploadFiles([file], details);
      focusResults.current = result.ok; // the details form goes with an accepted file
      replaceRow({ ...fromUpload(result, row.id, row.attempt + 1), needsDetails: !result.ok }); // refused: the form stays
      if (result.ok) {
        refresh();
        say(`${row.file}: ${result.message}`);
      } else {
        say(`${row.file} was not accepted. The messages are listed with its details.`);
      }
    } catch (error) {
      quiet();
      replaceRow({ ...row, messages: [{ text: reason(error) }], attempt: row.attempt + 1 });
    } finally {
      setPending(null);
    }
  };

  const replacePdf = async (row: Row) => {
    const file = sent.current.get(row.id);
    if (!file || !row.replace || working) return;
    setPending(row.id);
    say(`Replacing the PDF of ${row.replace.name}…`);
    const body = new FormData();
    body.append("file", file);
    try {
      const revision = await api<Revision>(`/api/ingest/revisions/${row.replace.revision}/pdf/`, { method: "POST", body });
      const text = `Replaced the PDF rendition of ${row.replace.name}.`;
      focusResults.current = true; // the Replace button goes with this change
      replaceRow({ ...row, ok: true, result: text, messages: [], replace: undefined, revision: { id: revision.id, doc_id: revision.doc_id, label: revision.label } });
      refresh();
      say(text);
    } catch (error) {
      quiet();
      replaceRow({ ...row, messages: [{ text: reason(error) }], attempt: row.attempt + 1 });
      fail(`Could not replace the PDF of ${row.replace.name}: ${reason(error)}`);
    } finally {
      setPending(null);
    }
  };

  return (
    <>
      <div className="panel-body ig-stack">
        <div
          className={`ig-drop${dragging ? " ig-drop-active" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            add(event.dataTransfer.files);
          }}
        >
          <label htmlFor={ids.input}>Manual XML files and their PDF renditions</label>
          <input
            id={ids.input}
            ref={input}
            type="file"
            multiple
            accept=".xml,.pdf"
            aria-describedby={ids.hint}
            onChange={(event) => {
              add(event.target.files);
              event.target.value = ""; // the same file can be chosen again
            }}
          />
          <p id={ids.hint} className="hint">
            Choose files, or drop them here. Up to 64 MB each. A PDF goes with the XML file of the same name, or with the
            revision it is named after, for example FM-S100_Rev4.pdf.
          </p>
        </div>

        {files.length > 0 && (
          <ul className="ig-files" aria-label="Chosen files">
            {files.map((file, index) => (
              <li key={`${index}-${file.name}`}>
                <span className="ig-file-name">{file.name}</span>
                <span className="muted">
                  {sizeOf(file.size)} · {kindOf(file.name) === "Other" ? "not an XML or PDF file" : kindOf(file.name)}
                </span>
                <button type="button" className="btn btn-sm" onClick={() => remove(index)}>
                  Remove <span className="sr-only">{file.name}</span>
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="ig-actions">
          <button type="button" className="btn" aria-disabled={working} onClick={check}>
            Check files
          </button>
          <button type="button" className="btn btn-primary" aria-disabled={working} onClick={upload}>
            Upload
          </button>
        </div>
        <p id={ids.status} role="status" className="ig-status">
          {status.text && <span key={status.n}>{status.text}</span>}
        </p>
        {failure.text && (
          <p key={failure.n} role="alert" className="form-error">
            {failure.text}
          </p>
        )}
      </div>

      {rows.length > 0 && (
        <div className="ig-results">
          {/* Described by the outcome: moving focus here can cut off the polite status before it is read. */}
          <h3 id={ids.results} ref={results} tabIndex={-1} aria-describedby={ids.status} className="panel-body ig-results-heading">
            {mode === "check" ? "Check results (nothing stored)" : "Upload results"}
          </h3>
          <div className="table-wrap" tabIndex={0} role="region" aria-labelledby={ids.results}>
            <table>
              <thead>
                <tr>
                  <th scope="col">File</th>
                  <th scope="col">Result</th>
                  <th scope="col">Messages</th>
                  <th scope="col">Revision</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <th scope="row" className="ig-file-name">
                      {row.file}
                    </th>
                    <td>{row.result}</td>
                    <td>
                      {row.messages.length ? (
                        <ul className="ig-messages">
                          {row.messages.map((m, i) => (
                            <li key={i}>
                              {m.warning && <span className="ig-tag">Warning</span>} {m.text}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {row.revision ? (
                        <Link to={libraryLink(row.revision)}>
                          Open {row.revision.doc_id} {row.revision.label}
                        </Link>
                      ) : row.replace ? (
                        <button type="button" className="btn btn-sm" aria-disabled={working} onClick={() => replacePdf(row)}>
                          {pending === row.id ? "Replacing…" : `Replace the PDF of ${row.replace.name}`}
                        </button>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows
            .filter((row) => row.needsDetails)
            .map((row) => (
              <DetailsForm key={row.id} row={row} sending={pending === row.id} held={working} onSend={(details) => sendDetails(row, details)} />
            ))}
        </div>
      )}
    </>
  );
}

function RecentUploads({ uploads }: { uploads: UseQueryResult<Uploads> }) {
  const user = useMe().data?.user;
  const scope = user && !isAdmin(user.role) && user.department ? ` for ${user.department}` : ""; // administrators see every department
  return (
    <section className="panel" aria-labelledby="recent-heading">
      <div className="panel-head">
        <h2 id="recent-heading">Recent uploads</h2>
      </div>
      <Loaded query={uploads} what="the recent uploads">
        {(data) =>
          data.uploads.length === 0 ? (
            <p className="panel-body muted">Nothing has been uploaded{scope} yet.</p>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Recent uploads table">
              <table>
                <thead>
                  <tr>
                    <th scope="col">When</th>
                    <th scope="col">Who</th>
                    <th scope="col">Revision</th>
                    <th scope="col">State</th>
                  </tr>
                </thead>
                <tbody>
                  {data.uploads.map((rev) => (
                    <tr key={rev.id}>
                      <td>{formatMoment(rev.created_at)}</td>
                      <td>{rev.author?.name ?? (rev.source === "oxygen" ? "Oxygen XML Editor" : "—")}</td>
                      <th scope="row">
                        <Link to={libraryLink(rev)}>
                          {rev.doc_id} {rev.label}
                        </Link>
                      </th>
                      <td>
                        <span className="state" data-state={rev.state}>{rev.state_label}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
    </section>
  );
}

export function UploadPage() {
  usePageTitle("Upload");
  const uploads = useQuery({
    queryKey: UPLOADS_KEY,
    queryFn: ({ signal }) => api<Uploads>("/api/ingest/uploads/?limit=20", { signal }),
    refetchInterval: false, // refreshed after each upload and on window focus; a timer would only move the table under the reader
  });
  const allowed = uploads.data?.can_upload;
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Work</p>
        <h1>Upload</h1>
        <p className="lede">
          Check and upload manual XML files and their PDF renditions. Each file is checked against the schema, its node
          IDs and its cross-references, and becomes a draft that goes through review, or is refused with a message that
          says how to fix it.
        </p>
      </header>

      <section className="panel" aria-labelledby="upload-heading">
        <div className="panel-head">
          <h2 id="upload-heading">Files</h2>
        </div>
        {allowed?.ok ? (
          <UploadPanel />
        ) : allowed ? (
          <p className="panel-body">{allowed.why}</p>
        ) : uploads.isError ? (
          <p role="alert" className="panel-body form-error">
            Could not find out whether you may upload: {uploads.error.message}
          </p>
        ) : (
          <p className="panel-body muted">Loading…</p>
        )}
      </section>

      <RecentUploads uploads={uploads} />

      <section className="panel" aria-labelledby="oxygen-heading">
        <div className="panel-head">
          <h2 id="oxygen-heading">Publishing from Oxygen XML Editor</h2>
        </div>
        <div className="panel-body ig-stack">
          <p>
            Oxygen XML Editor publishes a manual into United Document Library with <span className="mono">POST /api/ingest/publish/</span>.
            The manual goes through the same checks as an upload and becomes a draft that waits for review; nothing skips
            the review gate.
          </p>
          <p>
            The call needs an authoring-tool token, sent as <span className="mono">Authorization: Bearer</span>. An
            administrator issues it with{" "}
            <span className="mono">python manage.py create_token --name "Oxygen XML Editor" --kind oxygen</span> and hands
            it over privately; it is never shown here.
          </p>
          <p>
            <a href="/api/docs/">The API documentation</a> shows both ways to send a manual and every answer.
          </p>
        </div>
      </section>
    </div>
  );
}
