/** /links: resolve a deep link (document id + permanent node id), and run the client's sample links
 * and annotation cases live against the public API. */
import { useQueries, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../../app/api";
import { useDocuments } from "../../app/Dashboard";
import { formatDay } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { isDay, nextProblem, releaseKeys, type Problem } from "./queries";
import type { Classification, Resolution, Samples } from "./types";

const STATE_WORDS: Record<string, string> = { scheduled: "Scheduled", in_force: "In force", superseded: "Superseded" };

function resolveUrl(doc: string, node: string, on = "") {
  return `/api/public/resolve/?${new URLSearchParams({ doc, node, ...(on ? { on } : {}) })}`;
}

function ResolutionCard({ result, on }: { result: Resolution; on: string }) {
  const { revision, node } = result;
  return (
    <div className="rl-card">
      <dl className="rl-facts">
        <div>
          <dt>For</dt>
          <dd>{on ? formatDay(on) : "Today"}</dd>
        </div>
        <div>
          <dt>Revision</dt>
          <dd>
            {revision.label} <span className="state" data-state={revision.state}>{STATE_WORDS[revision.state] ?? revision.state}</span>, effective {formatDay(revision.effectiveDate)}
          </dd>
        </div>
        <div>
          <dt>Number</dt>
          <dd>{node.number}</dd>
        </div>
        <div>
          <dt>Title</dt>
          <dd>{node.title}</dd>
        </div>
        <div>
          <dt>Kind</dt>
          <dd>{node.kind === "topic" ? "Topic" : node.topic ? `${node.kind} in topic ${node.topic.nodeId}` : node.kind}</dd>
        </div>
        <div>
          <dt>PDF page</dt>
          <dd>{node.pdfPage ?? "No PDF rendition"}</dd>
        </div>
      </dl>
      <p>
        <Link to={result.url}>Open {node.nodeId} in the reader</Link>
      </p>
    </div>
  );
}

function ResolvePanel() {
  const documents = useDocuments();
  const [form, setForm] = useState({ doc: "FM-S100", node: "", on: "" });
  const [asked, setAsked] = useState<typeof form | null>(null);
  const [problem, setProblem] = useState<(Problem & { input: "node" | "on" }) | null>(null);
  const [asks, setAsks] = useState(0); // each Resolve is a new answer, announced even when it repeats
  const result = useQuery({
    queryKey: releaseKeys.resolve(asked?.doc ?? "", asked?.node ?? "", asked?.on ?? ""),
    queryFn: ({ signal }) => api<Resolution>(resolveUrl(asked!.doc, asked!.node, asked!.on), { signal }),
    enabled: asked !== null,
    retry: false,
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const node = form.node.trim();
    // A half-typed date reads as "" from a date input; badInput tells it apart from an empty one.
    const partial = (document.getElementById("resolve-on") as HTMLInputElement | null)?.validity.badInput;
    const wrong = !node
      ? ({ input: "node", text: "Node id: enter a permanent node id, for example fm100-p00673." } as const)
      : partial || (form.on && !isDay(form.on))
        ? ({ input: "on", text: "On date: enter the whole date, month, day and year, or clear it for today." } as const)
        : null;
    if (wrong) {
      setProblem((p) => ({ ...nextProblem(p, wrong.text, true), input: wrong.input }));
      document.getElementById(`resolve-${wrong.input}`)?.focus();
      return;
    }
    setProblem(null);
    setAsked({ ...form, node });
    setAsks((n) => n + 1);
  };

  return (
    <section className="panel" aria-labelledby="resolve-heading">
      <div className="panel-head">
        <h2 id="resolve-heading">Resolve a deep link</h2>
      </div>
      <form className="panel-body rl-form" noValidate onSubmit={submit}>
        <div className="field">
          <label htmlFor="resolve-doc">Document</label>
          <select id="resolve-doc" value={form.doc} onChange={(event) => setForm({ ...form, doc: event.target.value })}>
            {(documents.data ?? [{ doc_id: "FM-S100", title: "" }]).map((d) => (
              <option key={d.doc_id} value={d.doc_id}>
                {d.doc_id}
                {d.title ? ` · ${d.title}` : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="resolve-node">Node id</label>
          <input
            id="resolve-node"
            className="mono"
            value={form.node}
            autoComplete="off"
            spellCheck={false}
            aria-describedby={problem?.input === "node" ? "resolve-node-hint resolve-problem" : "resolve-node-hint"}
            aria-invalid={problem?.input === "node" ? true : undefined}
            onChange={(event) => setForm({ ...form, node: event.target.value })}
          />
          <p id="resolve-node-hint" className="hint">
            A topic, block or checklist item id, for example fm100-p00673.
          </p>
        </div>
        <div className="field">
          <label htmlFor="resolve-on">On date (optional)</label>
          <input
            id="resolve-on"
            type="date"
            value={form.on}
            aria-describedby={problem?.input === "on" ? "resolve-on-hint resolve-problem" : "resolve-on-hint"}
            aria-invalid={problem?.input === "on" ? true : undefined}
            onChange={(event) => setForm({ ...form, on: event.target.value })}
          />
          <p id="resolve-on-hint" className="hint">
            Empty means today.
          </p>
        </div>
        <div className="rl-form-submit">
          <button type="submit" className="btn btn-primary">
            Resolve
          </button>
        </div>
      </form>
      <div className="panel-body rl-stack">
        {problem && (
          <p key={problem.n} id="resolve-problem" role="alert" className="form-error">
            {problem.text}
          </p>
        )}
        {!problem && asked && result.isError && (
          <p key={`error-${asks}`} role="alert" className="form-error">
            {result.error.message}
          </p>
        )}
        {/* Always mounted, so each new answer is announced; failures go to the alert above. */}
        <p role="status">
          {!problem && asked && !result.isError && (
            <span key={asks}>
              {result.isPending
                ? "Resolving…"
                : `Found ${result.data.node.number} ${result.data.node.title} in ${asked.doc} ${result.data.revision.label}.`}
            </span>
          )}
        </p>
        {!problem && asked && result.data && <ResolutionCard result={result.data} on={asked.on} />}
      </div>
    </section>
  );
}

function Verdict({ pass }: { pass: boolean }) {
  return <span className={`state ${pass ? "rl-pass" : "rl-fail"}`}>{pass ? "Pass" : "Fail"}</span>;
}

/** The client wrote the sample links for FM-S100 Rev 2 (the note in data/deep_link_samples.json),
 * so they are checked on a day Rev 2 is in force: from Dec 1, 2026 Rev 3 renumbers one of them. */
const SAMPLES_WRITTEN_FOR = { docId: "FM-S100", number: 2 };

function SampleLinksPanel({ samples }: { samples: Samples }) {
  const links = samples.deep_links.links;
  const documents = useDocuments();
  const written = documents.data
    ?.find((d) => d.doc_id === SAMPLES_WRITTEN_FOR.docId)
    ?.revisions.find((r) => r.number === SAMPLES_WRITTEN_FOR.number);
  const on = written?.effective_date ?? "";
  const results = useQueries({
    queries: links.map((link) => ({
      queryKey: releaseKeys.resolve(link.docId, link.nodeId, on),
      queryFn: ({ signal }: { signal: AbortSignal }) => api<Resolution>(resolveUrl(link.docId, link.nodeId, on), { signal }),
      enabled: !documents.isPending, // the date comes from the documents list
      retry: false,
      refetchInterval: false as const, // an answer changes only when another revision comes into force
      staleTime: 5 * 60_000,
    })),
  });
  const done = results.filter((r) => r.data || r.isError);
  const passed = links.filter((link, i) => {
    const node = results[i].data?.node;
    return node !== undefined && node.number === link.expectedNumber && (node.kind !== "topic" || node.title === link.expectedTitle);
  });

  return (
    <section className="panel" aria-labelledby="samples-heading">
      <div className="panel-head">
        <h2 id="samples-heading">Client sample links</h2>
      </div>
      <div className="panel-body rl-stack">
        <p className="muted">
          The client&apos;s {links.length} deep links (data/deep_link_samples.json), resolved against{" "}
          {written ? `${SAMPLES_WRITTEN_FOR.docId} ${written.label}, the revision they were written for` : "the revision in force today"}.
          A link passes when the number matches, and the title too when it names a topic.
        </p>
        <p role="status">{done.length < links.length ? `Resolving ${links.length} links…` : `${passed.length} of ${links.length} pass.`}</p>
      </div>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Client sample link results">
        <table>
          <thead>
            <tr>
              <th scope="col">Node id</th>
              <th scope="col">Expected</th>
              <th scope="col">Found</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {links.map((link, i) => {
              const r = results[i];
              const node = r.data?.node;
              return (
                <tr key={`${link.docId}:${link.nodeId}`}>
                  <th scope="row" className="mono">
                    {link.docId} {link.nodeId}
                  </th>
                  <td>
                    {link.expectedNumber} {link.expectedTitle}
                  </td>
                  <td>
                    {node
                      ? `${node.number} ${node.title} (${node.kind}, ${r.data!.revision.label})`
                      : r.isError
                        ? r.error.message
                        : "Resolving…"}
                  </td>
                  <td>{node || r.isError ? <Verdict pass={passed.includes(link)} /> : "…"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function revisionNumber(label: string): number {
  return Number(label.replace(/\D/g, "")); // the client writes "Rev1"
}

function AnnotationCasesPanel({ samples }: { samples: Samples }) {
  const { docId, from, to, cases } = samples.annotation_cases;
  const older = revisionNumber(from);
  const newer = revisionNumber(to);
  const results = useQueries({
    queries: cases.map((c) => ({
      queryKey: releaseKeys.classify(docId, older, newer, c.anchorNodeId),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api<Classification>(
          `/api/public/annotations/classify/?${new URLSearchParams({ doc: docId, from: String(older), to: String(newer), node: c.anchorNodeId })}`,
          { signal },
        ),
      retry: false,
      refetchInterval: false as const, // the two revisions never change
      staleTime: Infinity,
    })),
  });
  const pass = (i: number) => results[i].data?.case === cases[i].case && results[i].data?.guidance === cases[i].expected;
  const done = results.every((r) => r.data || r.isError);

  return (
    <section className="panel" aria-labelledby="cases-heading">
      <div className="panel-head">
        <h2 id="cases-heading">Annotation cases</h2>
      </div>
      <div className="panel-body rl-stack">
        <p className="muted">
          The client&apos;s {cases.length} cases on {docId} {from} to {to}: what happens to a pilot&apos;s annotation
          anchored on each block when the newer revision arrives.
        </p>
        <p role="status">{done ? `${cases.filter((_, i) => pass(i)).length} of ${cases.length} pass.` : `Running ${cases.length} cases…`}</p>
      </div>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Annotation case results">
        <table>
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Anchor</th>
              <th scope="col">Expected</th>
              <th scope="col">Found</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {cases.map((c, i) => {
              const r = results[i];
              return (
                <tr key={c.anchorNodeId}>
                  <th scope="row">{c.case}</th>
                  <td className="mono">{c.anchorNodeId}</td>
                  <td>{c.expected}</td>
                  <td>{r.data ? `${r.data.case}: ${r.data.guidance}` : r.isError ? r.error.message : "Running…"}</td>
                  <td>{r.data || r.isError ? <Verdict pass={pass(i)} /> : "…"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function LinksPage() {
  usePageTitle("Deep links");
  const samples = useQuery({
    queryKey: releaseKeys.samples,
    queryFn: ({ signal }) => api<Samples>("/api/release/samples/", { signal }),
    staleTime: Infinity, // the client's files do not change while the app runs
    refetchInterval: false,
  });
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Release</p>
        <h1>Deep links</h1>
        <p className="lede">
          A deep link is a document id and a permanent node id, never a page or topic number. It opens the revision in
          force on the day, so it keeps working when numbers change. Pilot apps resolve links the same way through
          GET /api/public/resolve/.
        </p>
      </header>
      <ResolvePanel />
      {samples.data ? (
        <>
          <SampleLinksPanel samples={samples.data} />
          <AnnotationCasesPanel samples={samples.data} />
        </>
      ) : samples.isError ? (
        <p role="alert" className="form-error">
          Could not load the client&apos;s samples: {samples.error.message}
        </p>
      ) : (
        <p className="muted" role="status">
          Loading the client&apos;s samples…
        </p>
      )}
    </div>
  );
}
