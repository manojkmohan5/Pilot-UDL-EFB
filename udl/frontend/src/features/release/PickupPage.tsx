/** /pickup, for administrators only: picks up, for a pilot app, the packages an administrator released
 * to it. Paste the EFB consumer's key: United Document Library lists those packages, and Pick up packages writes the
 * ones the app downloads by itself (documents set to automatic download) into the consumer's outbox folder on the server
 * and records the delivery in your name. A package of a document set to user download waits for the pilot: Pick up in
 * its row writes it, as the pilot's choice. The key is sent in
 * the body of the request and kept in this page's memory only; it is never stored or put in an address.
 * Anyone else gets a page that says so, never the form (and the server refuses them too). */
import { useMutation } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../../app/api";
import { useMe } from "../../app/auth";
import { formatDay, formatMoment, formatNumber } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { isAdmin, PILOT_DOWNLOAD_LABEL } from "../../app/types";
import { fieldError, nextProblem, useRefresh, type Problem } from "./queries";
import type { Pickup } from "./types";

/** Every key United Document Library issues is made of these; anything else came in with the copy. */
const KEY_CHARACTERS = /^[A-Za-z0-9_-]+$/;
const COPY_AGAIN = "Paste it again as Copy token copied it. If you no longer have it, an administrator can add a new consumer.";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What went wrong, in words that say what to do; `field` when it is about the key. Never echoes
 * the browser's own message, which could quote the key. */
function problemText(error: Error): { text: string; field: boolean } {
  if (!(error instanceof ApiError)) {
    return { text: "Could not reach United Document Library. Check that you are online and that the server is running, then try again.", field: false };
  }
  const key = fieldError(error, "key");
  if (key) return { text: `Consumer key: ${key}`, field: true };
  if (error.status >= 500) {
    return { text: `United Document Library had a problem (error ${error.status}). Try again; if it happens again, tell an administrator.`, field: false };
  }
  return { text: error.message, field: false }; // a refusal (403) or a pickup already running (409) says what to do
}

/** Show (pick_up false), pick up what the app downloads by itself, or pick up the packages the pilot chose. */
interface PickupRequest {
  pickUp: boolean;
  revisions?: number[];
  /** The chosen package's name, for the message. */
  label?: string;
}

function summary(result: Pickup, request: PickupRequest): string {
  const name = result.consumer.name;
  const count = result.packages.length;
  if (count === 0) return `No package has been released to ${name} yet.`;
  const waiting = result.waiting
    ? ` ${plural(result.waiting, "package waits", "packages wait")} for the pilot to choose ${result.waiting === 1 ? "it" : "them"}: use Pick up in ${result.waiting === 1 ? "its" : "their"} row.`
    : "";
  if (!request.pickUp) {
    const what = result.waiting ? "the ones it downloads by itself" : "them";
    return `${name} has ${plural(count, "package", "packages")} released to it. Pick up packages writes ${what} into its folder.${waiting}`;
  }
  const failed = result.packages.filter((p) => p.problem).length;
  let head: string;
  if (request.revisions) {
    head = result.delivered
      ? `Picked up ${request.label} for ${name}, as the pilot chose. Its folder has the latest copy.`
      : `${name} already had ${request.label}. Its folder has the latest copy.`;
  } else if (result.waiting) {
    head = result.delivered
      ? `Picked up ${plural(result.delivered, "new package", "new packages")} for ${name}: the ones it downloads by itself.`
      : `Nothing new for ${name} to download by itself.`;
  } else {
    head = result.delivered
      ? `Picked up ${plural(result.delivered, "new package", "new packages")} for ${name}. Its folder has the latest copy of each.`
      : `Nothing new for ${name}: it had every package already. Its folder has the latest copy of each.`;
  }
  const problems = failed ? ` ${plural(failed, "package", "packages")} could not be picked up; the table says why.` : "";
  return `${head}${problems}${waiting}`;
}

function kilobytes(size: number | null): string {
  return size === null ? "" : `${formatNumber(Math.max(1, Math.round(size / 1024)))} KB`;
}

export function PickupPage() {
  const me = useMe();
  if (me.isPending) {
    return (
      <p className="page-status" role="status">
        Loading…
      </p>
    );
  }
  return isAdmin(me.data?.user?.role) ? <Pickup /> : <AdminsOnly />;
}

function AdminsOnly() {
  usePageTitle("Not available");
  return (
    <div className="page">
      <header className="page-head">
        <h1>Only administrators can use EFB pickup</h1>
        <p className="lede">
          Picking up packages for a pilot app is an administrator&apos;s task. If a pilot app needs its packages, ask an
          administrator.
        </p>
      </header>
      <p>
        <Link to="/">Go to the dashboard</Link>
      </p>
    </div>
  );
}

function Pickup() {
  usePageTitle("EFB pickup");
  const refresh = useRefresh();
  const ids = { key: useId(), hint: useId(), error: useId() };
  const keyField = useRef<HTMLInputElement>(null);
  const [key, setKey] = useState("");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [result, setResult] = useState<Pickup | null>(null);
  const [message, setMessage] = useState({ text: "", ok: true, n: 0 });
  const say = (text: string, ok = true) => setMessage((m) => ({ text, ok, n: m.n + 1 }));
  const quiet = () => setMessage((m) => ({ text: "", ok: true, n: m.n }));

  const call = useMutation({
    mutationFn: ({ pickUp, revisions }: PickupRequest) =>
      api<Pickup>("/api/release/pickup/", { method: "POST", body: { key: key.trim(), pick_up: pickUp, ...(revisions ? { revisions } : {}) } }),
    gcTime: 0, // what the key unlocked leaves memory with the page
    onSuccess: (data, request) => {
      setResult(data);
      say(summary(data, request), !data.packages.some((p) => p.problem));
      if (request.pickUp) refresh(); // Distribution and Releases show the new deliveries
    },
    onError: (e) => {
      const { text, field } = problemText(e);
      setResult(null);
      setProblem((p) => nextProblem(p, text, field));
      if (field) keyField.current?.focus();
    },
  });

  const run = (request: PickupRequest) => {
    if (call.isPending) return;
    quiet();
    const trimmed = key.trim();
    const wrong = !trimmed
      ? "Consumer key: paste the key shown once when the consumer was added on the Distribution page."
      : !KEY_CHARACTERS.test(trimmed)
        ? `Consumer key: it has a space or a character a key never has. ${COPY_AGAIN}`
        : null;
    if (wrong) {
      setResult(null);
      setProblem((p) => nextProblem(p, wrong, true));
      keyField.current?.focus();
      return;
    }
    setProblem(null);
    call.mutate(request);
  };

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      say("Copied the folder path.");
    } catch {
      say("Could not copy. Select the folder path and copy it yourself.", false);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Release</p>
        <h1>EFB pickup</h1>
        <p className="lede">
          Pick up, for a pilot app, the packages released to it. Paste the consumer&apos;s key: Pick up packages writes each package
          the app downloads by itself into its outbox folder on the server, ready to hand to the app&apos;s team, and records the
          delivery in your name. A package of a document set to user download waits until the pilot chooses it: Pick up in its
          row writes it. Administrators choose which packages a consumer gets on the <Link to="/distribution">Distribution</Link>{" "}
          page, and how each document downloads on <Link to="/organize">Organize</Link>.
        </p>
      </header>

      <section className="panel" aria-labelledby="pickup-key-heading">
        <div className="panel-head">
          <h2 id="pickup-key-heading">Pick up for a pilot app</h2>
        </div>
        {/* Enter shows the packages; only the Pick up button writes files and records deliveries. */}
        <form
          className="panel-body rl-stack"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            run({ pickUp: false });
          }}
        >
          <div className="field">
            <label htmlFor={ids.key}>Consumer key</label>
            <input
              id={ids.key}
              ref={keyField}
              className="mono"
              value={key}
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              readOnly={call.isPending}
              aria-describedby={problem?.field ? `${ids.hint} ${ids.error}` : ids.hint}
              aria-invalid={problem?.field ? true : undefined}
              onChange={(event) => {
                setKey(event.target.value);
                setProblem(null);
                setResult(null); // what one key unlocked never stays on screen under another
                quiet();
              }}
            />
            <p id={ids.hint} className="hint">
              Shown once when the consumer was added (Copy token). It is kept on this page only, never stored.
            </p>
          </div>
          {problem && (
            <p key={problem.n} id={ids.error} role="alert" className="form-error">
              {problem.text}
            </p>
          )}
          <div className="rl-buttons">
            <button type="submit" className="btn" aria-disabled={call.isPending}>
              Show packages
            </button>
            <button type="button" className="btn btn-primary" aria-disabled={call.isPending} onClick={() => run({ pickUp: true })}>
              {call.isPending ? "Working…" : "Pick up packages"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel" aria-labelledby="pickup-result-heading">
        <div className="panel-head">
          <h2 id="pickup-result-heading">{result ? `Packages for ${result.consumer.name}` : "Packages"}</h2>
        </div>
        <p role="status" className="rl-status ok">
          {message.ok && message.text && <span key={message.n}>{message.text}</span>}
        </p>
        {!message.ok && (
          <p key={message.n} role="alert" className="rl-status form-error">
            {message.text}
          </p>
        )}
        {!result ? (
          <p className="panel-body muted">Paste a consumer key above, then Show packages or Pick up packages.</p>
        ) : (
          <>
            <dl className="panel-body rl-facts">
              <div>
                <dt>Outbox folder</dt>
                <dd className="rl-folder">
                  <span className="mono rl-path">{result.folder}</span>
                  <button type="button" className="btn btn-sm" onClick={() => copy(result.folder)}>
                    Copy folder path
                  </button>
                </dd>
              </div>
            </dl>
            {result.packages.length === 0 ? (
              <p className="panel-body muted">
                An administrator releases packages to {result.consumer.name} on the <Link to="/distribution">Distribution</Link> page.
              </p>
            ) : (
              <div className="table-wrap" tabIndex={0} role="region" aria-label="Package list">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Package</th>
                      <th scope="col">Effective</th>
                      <th scope="col">Download</th>
                      <th scope="col">Delivered</th>
                      <th scope="col">File on the server</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.packages.map((pkg) => (
                      <tr key={pkg.revision}>
                        <th scope="row">
                          {pkg.doc_id} {pkg.label}
                          <span className="block muted">{pkg.title}</span>
                        </th>
                        <td>{formatDay(pkg.effective_date)}</td>
                        <td>{PILOT_DOWNLOAD_LABEL[pkg.download]}</td>
                        <td>
                          {pkg.delivered_at ? (
                            formatMoment(pkg.delivered_at)
                          ) : pkg.download === "user" ? (
                            <>
                              <span className="block">Waiting for the pilot</span>
                              <button
                                type="button"
                                className="btn btn-sm"
                                aria-disabled={call.isPending}
                                onClick={() => run({ pickUp: true, revisions: [pkg.revision], label: `${pkg.doc_id} ${pkg.label}` })}
                              >
                                Pick up <span className="sr-only">{pkg.doc_id} {pkg.label}</span>
                              </button>
                            </>
                          ) : (
                            "Not picked up yet"
                          )}
                        </td>
                        <td>
                          {pkg.problem && <span className="block form-error">{pkg.problem}</span>}
                          {pkg.file ? (
                            <>
                              <span className="mono rl-path">{pkg.file}</span>
                              <span className="block muted">{kilobytes(pkg.size)}</span>
                            </>
                          ) : (
                            !pkg.problem && <span className="muted">Written when picked up</span>
                          )}
                          {pkg.downloads_allowed ? (
                            <a className="block" href={pkg.package_url} download>
                              Download <span className="sr-only">{pkg.doc_id} {pkg.label}</span> package
                            </a>
                          ) : (
                            <span className="block muted">Downloads are off for SSI manuals.</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
