import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../../app/api";
import { useDocuments } from "../../app/Dashboard";
import { usePageTitle } from "../../app/pageTitle";
import { SsiChip } from "./LibraryPage";
import { KIND_LABEL, pdfUrl, type SearchResponse, type SearchResult } from "./types";

/** The text exactly as given, with every query word wrapped in <mark>. With `wholeWords` a word is
 * marked only where it stands as a word, as the text search matches it ("to" not inside "autopilot");
 * without it, anywhere, as the title search matches. */
export function highlight(text: string, query: string, wholeWords = false): ReactNode[] {
  const words = [...new Set(query.replace(/"/g, " ").split(/\s+/).filter(Boolean))];
  if (!words.length || !text) return [text];
  const escaped = words.sort((a, b) => b.length - a.length).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const alternatives = `(${escaped.join("|")})`;
  const pattern = wholeWords
    ? new RegExp(`(?<![\\p{L}\\p{N}])${alternatives}(?![\\p{L}\\p{N}])`, "giu")
    : new RegExp(alternatives, "gi");
  return text.split(pattern).map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part));
}

/** What the results line says: the words, the tag, and how many are shown. */
function statusText(data: SearchResponse, q: string, tag: string, shown: number): string {
  const about = [q ? `for “${q}”` : "", tag ? `tagged ${tag}` : ""].filter(Boolean).join(" ");
  if (data.total === 0) return q ? `No results ${about}.` : `Nothing in these revisions is tagged ${tag}.`;
  const showing = shown < data.total ? `, showing the first ${shown}` : "";
  return `${data.total} ${data.total === 1 ? "result" : "results"} ${about}${showing}.`;
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const scope = params.get("scope") === "all" ? "all" : "in_force";
  const docParam = params.get("doc") ?? "";
  const tagParam = (params.get("compliance") ?? "").trim();
  usePageTitle(q ? `Search: ${q}` : tagParam ? `Search: ${tagParam}` : "Search");
  const documents = useDocuments();
  // A document that is not in the list (an old or mistyped link) searches every document, as the
  // select shows, instead of quietly finding nothing.
  const doc = documents.data && !documents.data.some((d) => d.doc_id === docParam) ? "" : docParam;
  const [text, setText] = useState(q);
  const [scopeChoice, setScopeChoice] = useState(scope);
  const [docChoice, setDocChoice] = useState(doc);
  const [tagChoice, setTagChoice] = useState(tagParam);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    setText(q);
    setScopeChoice(scope);
    setDocChoice(doc);
    setTagChoice(tagParam);
  }, [q, scope, doc, tagParam]);
  // The compliance tags used in the revisions this search would cover: the filter offers only these.
  const tagOptions = useMemo(() => {
    const docs = (documents.data ?? []).filter((d) => !docChoice || d.doc_id === docChoice);
    const revisions = docs.flatMap((d) => (scopeChoice === "all" ? d.revisions : d.in_force ? [d.in_force] : []));
    return [...new Set([...revisions.flatMap((r) => r.compliance), ...(tagParam ? [tagParam] : [])])].sort();
  }, [documents.data, docChoice, scopeChoice, tagParam]);

  // A compliance tag alone lists everything it applies to; words need at least 2 characters.
  const active = q.length >= 2 || Boolean(tagParam);
  const search = useQuery({
    queryKey: ["library", "search", q, scope, doc, tagParam],
    queryFn: ({ signal }) =>
      api<SearchResponse>(
        `/api/library/search/?${new URLSearchParams({ ...(q ? { q } : {}), scope, ...(doc ? { doc } : {}), ...(tagParam ? { compliance: tagParam } : {}) })}`,
        { signal },
      ),
    enabled: active,
    refetchInterval: false,
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = text.trim();
    if (value.length < 2 && !(tagChoice && !value)) {
      setProblem(
        tagChoice
          ? `Search text: enter at least 2 characters, or leave it empty to list everything tagged ${tagChoice}.`
          : "Search text: enter at least 2 characters, then search again.",
      );
      return;
    }
    setProblem("");
    setParams({
      ...(value ? { q: value } : {}),
      scope: scopeChoice,
      ...(docChoice ? { doc: docChoice } : {}),
      ...(tagChoice ? { compliance: tagChoice } : {}),
    });
  };

  const groups = new Map<number, SearchResult[]>();
  for (const result of search.data?.results ?? []) {
    groups.set(result.revision.id, [...(groups.get(result.revision.id) ?? []), result]);
  }
  const docOf = (docId: string) => documents.data?.find((d) => d.doc_id === docId);
  const titleOf = (docId: string) => docOf(docId)?.title ?? docId;
  const shownCount = search.data?.results.length ?? 0;

  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">Library</p>
        <h1>Search</h1>
        <p className="lede">Find a node ID, a topic title or the exact words of a manual. Results show the text as written.</p>
      </header>

      <form className="panel panel-body stack" role="search" onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="s-q">Search text</label>
          <input
            id="s-q"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? "s-hint s-problem" : "s-hint"}
          />
          <span className="hint" id="s-hint">
            At least 2 characters. Every word must be in the text; put a phrase in double quotes to match it exactly.
          </span>
        </div>
        <div className="filters-inline">
          <fieldset className="plain">
            <legend>Revisions to search</legend>
            <label className="check">
              <input type="radio" name="scope" checked={scopeChoice === "in_force"} onChange={() => setScopeChoice("in_force")} /> In force today
            </label>
            <label className="check">
              <input type="radio" name="scope" checked={scopeChoice === "all"} onChange={() => setScopeChoice("all")} /> All revisions
            </label>
          </fieldset>
          <div className="field">
            <label htmlFor="s-doc">Document</label>
            <select id="s-doc" value={docChoice} onChange={(e) => setDocChoice(e.target.value)}>
              <option value="">All documents</option>
              {(documents.data ?? []).map((d) => (
                <option key={d.doc_id} value={d.doc_id}>
                  {d.doc_id} · {d.title}
                </option>
              ))}
            </select>
          </div>
          {tagOptions.length > 0 && (
            <div className="field">
              <label htmlFor="s-compliance">Compliance tag</label>
              <select id="s-compliance" value={tagChoice} onChange={(e) => setTagChoice(e.target.value)} aria-describedby="s-compliance-hint">
                <option value="">Any content</option>
                {tagOptions.map((tag) => (
                  <option key={tag} value={tag}>
                    {tag}
                  </option>
                ))}
              </select>
              <span className="hint" id="s-compliance-hint">
                Only content the tag applies to. With a tag, the search text may be empty: everything tagged is listed.
              </span>
            </div>
          )}
          <button type="submit" className="btn btn-primary">
            Search
          </button>
        </div>
        {problem && (
          <p role="alert" className="form-error" id="s-problem">
            {problem}
          </p>
        )}
      </form>

      <p role="status">
        {!active ? "" : search.isPending ? "Searching…" : search.data ? statusText(search.data, q, tagParam, shownCount) : ""}
      </p>
      {search.isError && (
        <p role="alert" className="form-error">
          The search did not run. {search.error.message}
        </p>
      )}
      {!active && <p className="muted">Enter a word, a phrase or a node ID such as fm100-t0098 to start.</p>}
      {search.data?.total === 0 && (
        <p className="muted">
          Check the spelling, use fewer words, or {scope === "in_force" ? "search all revisions instead of only those in force today" : "choose all documents"}.
        </p>
      )}

      {[...groups.values()].map((results) => {
        const revision = results[0].revision;
        return (
          <section key={revision.id} className="panel result-group" aria-labelledby={`group-${revision.id}`}>
            <div className="panel-head">
              <h2 id={`group-${revision.id}`} className="panel-title">
                {titleOf(revision.doc_id)} <span className="mono muted">{revision.doc_id}</span>
                {docOf(revision.doc_id)?.ssi && (
                  <>
                    {" "}
                    <SsiChip />
                  </>
                )}{" "}
                · {revision.label}{" "}
                <span className="state" data-state={revision.state}>{revision.state_label}</span>
              </h2>
              <span className="muted">
                {results.length} {results.length === 1 ? "result" : "results"}
              </span>
            </div>
            <ul className="results">
              {results.map((result) => (
                <li key={`${result.match}-${result.node_id}`}>
                  <h3>
                    {result.number} {result.match === "title" ? highlight(result.title, q) : result.title}
                  </h3>
                  <span className="muted">
                    {KIND_LABEL[result.kind] ?? result.kind} · <span className="mono">{result.node_id}</span>
                  </span>
                  {result.snippet && <p className="snippet">{highlight(result.snippet, q, true)}</p>}
                  <span className="actions">
                    <Link to={`/library/${encodeURIComponent(revision.doc_id)}/rev/${revision.id}?node=${encodeURIComponent(result.node_id)}`}>
                      Open{" "}
                      <span className="sr-only">
                        {result.number} {result.title}
                      </span>
                    </Link>
                    {result.pdf_page && (
                      <a href={pdfUrl(revision.id, result.pdf_page)} target="_blank" rel="noreferrer">
                        Open PDF page {result.pdf_page} <span className="muted">(opens in a new tab)</span>
                      </a>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
