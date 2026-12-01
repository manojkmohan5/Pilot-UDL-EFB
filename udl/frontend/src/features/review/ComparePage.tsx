/** /compare: what changed between two revisions of a document. State lives in the URL:
 * ?doc=&from=&to=&kind=&q=&topic=&renum=&pair= */
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { useDocuments } from "../../app/Dashboard";
import type { Document, Revision } from "../../app/types";
import { ChangeRows, ChangeSummary, chapterId, chapterOf, chapterWords, focusRow, TopicPanel, type GroupStat } from "./Changes";
import { usePageTitle } from "../../app/pageTitle";
import { useCompare, useKeyCheck, useReviewMarks, useToggleMark, useTopicDetail } from "./queries";
import { ROW_FILTERS, type CompareResult, type CompareRow, type RowFilter } from "./types";

/** Rows shown at a time; "Show the next 50" adds more. */
const PAGE = 50;

const KIND_BUTTONS: { value: RowFilter; label: string; count: (r: CompareResult) => number }[] = [
  { value: "all", label: "All changes", count: (r) => r.changed },
  { value: "added", label: "Added", count: (r) => r.topics.added.length },
  { value: "removed", label: "Removed", count: (r) => r.topics.removed.length },
  { value: "moved", label: "Moved", count: (r) => r.topics.moved.length },
  { value: "modified", label: "Modified", count: (r) => r.topics.modified.length },
];

function isRenumberedOnly(row: CompareRow): boolean {
  return row.kinds.length === 1 && row.kinds[0] === "renumbered";
}

/** Every changed topic of the comparison, whatever the filter: what "Reviewed n of m" counts. */
function changedIds(result: CompareResult): Set<string> {
  const { added, removed, moved, modified } = result.topics;
  return new Set([...added, ...removed, ...moved, ...modified].map((t) => t.id));
}

const NOT_TEXT = new Set(["checkbox", "radio", "button", "submit", "reset", "range", "color", "file", "image"]);

/** Whether a key press came from somewhere the person is typing, where N and P are letters. A
 * checkbox (the Reviewed tick) is not typing, so the keys keep working after a tick. */
function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target.tagName === "TEXTAREA" || target.tagName === "SELECT") return true;
  if (target instanceof HTMLInputElement) return !NOT_TEXT.has(target.type);
  return ["textbox", "combobox", "searchbox"].includes(target.getAttribute("role") ?? "");
}

function HowCompareWorks() {
  return (
    <details className="panel rv-howto" open>
      <summary>How compare works</summary>
      <ol>
        <li>Topics and blocks are matched by their permanent ID, never by their number.</li>
        <li>
          <strong>Moved</strong>: the topic now sits in a different section. Its ID is the same, so annotations and links still find it. A
          moved row says whether its text changed too.
        </li>
        <li>
          <strong>Renumbered</strong>: only its number changed, because topics before it were added or removed. Hidden unless you ask for it.
        </li>
        <li>
          <strong>Modified</strong>: its title, its text or its SSI marking changed. Open the topic to see the changed words.
        </li>
        <li>A cross-reference that only shows a new number is not a change.</li>
        <li>
          A removed and an added topic that share most of their text are flagged as a <strong>possible hidden move</strong>: the author may have
          re-created the text under a new ID. It is a hint for you to check; the IDs still count one removed and one added topic.
        </li>
      </ol>
    </details>
  );
}

function HiddenMoves({ result, onOpen }: { result: CompareResult; onOpen: (removed: string, added: string) => void }) {
  const { removed, added, complete } = result.possible_moves_checked;
  if (removed === 0 || added === 0) return null;
  const moves = result.possible_moves;
  return (
    <section className="panel" aria-labelledby="rv-hidden-heading">
      <div className="panel-head">
        <h2 id="rv-hidden-heading" className="panel-title" tabIndex={-1}>
          Possible hidden moves
        </h2>
        <span className="chip">{complete ? `${moves.length} found` : "Not checked"}</span>
      </div>
      {!complete ? (
        <p className="panel-body muted">
          Not checked: {removed} removed and {added} added topics are too many pairs to compare. Each removed and added topic is still listed below.
        </p>
      ) : moves.length === 0 ? (
        <p className="panel-body muted">
          None found. The {removed} removed {removed === 1 ? "topic was" : "topics were"} checked against the {added} added{" "}
          {added === 1 ? "one" : "ones"}, and none share their text.
        </p>
      ) : (
        <ul className="panel-body rv-pairs">
          {moves.map((move) => (
            <li key={`${move.removed}-${move.added}`} className="rv-pair">
              <p>
                <span className="chip rv-maybe">Possibly moved</span> {Math.round(move.similarity * 100)}% of the text is the same.
              </p>
              <div className="rv-pair-sides">
                <div>
                  <p className="rv-side-label">Removed</p>
                  <p>
                    <span className="mono">{move.a.number}</span> {move.a.title}
                  </p>
                  <p className="muted">
                    {move.a.section} · {chapterWords(move.a.chapter)}
                  </p>
                </div>
                <div>
                  <p className="rv-side-label">Added</p>
                  <p>
                    <span className="mono">{move.b.number}</span> {move.b.title}
                  </p>
                  <p className="muted">
                    {move.b.section} · {chapterWords(move.b.chapter)}
                  </p>
                </div>
              </div>
              <div>
                <button type="button" className="btn btn-sm" onClick={() => onOpen(move.removed, move.added)}>
                  Open both side by side <span className="sr-only">: {move.a.title} and {move.b.title}</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** A removed topic and an added one side by side, to judge whether the text moved. */
function PairPanel({ from, to, removed, added, onClose }: { from: number; to: number; removed: string; added: string; onClose: () => void }) {
  const a = useTopicDetail(from, to, removed);
  const b = useTopicDetail(from, to, added);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [removed, added]);
  const side = (label: string, detail: typeof a, which: "a" | "b") => {
    const topic = detail.data?.topic[which];
    return (
      <div className="rv-pair-col">
        <p className="rv-side-label">{label}</p>
        {detail.isPending && <p role="status">Loading the topic…</p>}
        {detail.isError && <p role="alert">Could not load the topic: {detail.error.message}</p>}
        {topic && (
          <>
            <p>
              <span className="mono">{topic.number}</span> {topic.title}
            </p>
            {detail.data!.blocks.map((block) => {
              const text = block[which]?.text;
              return text ? (
                <p key={block.block_id} className="rv-text">
                  {text}
                </p>
              ) : null;
            })}
          </>
        )}
      </div>
    );
  };
  return (
    <section className="panel" aria-labelledby="rv-pair-heading">
      <div className="panel-head">
        <h2 id="rv-pair-heading" className="panel-title" tabIndex={-1} ref={heading}>
          Possible hidden move, side by side
        </h2>
        <button type="button" className="btn btn-sm" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="panel-body rv-pair-cols">
        {side("Removed", a, "a")}
        {side("Added", b, "b")}
      </div>
    </section>
  );
}

function revisionOption(rev: Revision) {
  return `${rev.label} · ${rev.state_label}`;
}

/** Defaults: From is the revision in force, To the latest revision. */
function defaults(doc: Document): { from: number | null; to: number | null } {
  const sorted = [...doc.revisions].sort((a, b) => a.number - b.number);
  const latest = sorted.at(-1) ?? null;
  let from = doc.in_force && doc.in_force.id !== latest?.id ? doc.in_force : null;
  if (!from && sorted.length > 1) from = sorted.at(-2) ?? null;
  return { from: from?.id ?? null, to: latest?.id ?? null };
}

function KeyCheckPanel({ from, to }: { from: number; to: number }) {
  const check = useKeyCheck(from, to);
  if (check.isError && !check.data) {
    return (
      <p className="banner" role="alert">
        Could not run the answer-key check: {check.error.message}
      </p>
    );
  }
  if (!check.data?.available) return null;
  const rows = check.data.rows;
  const passed = rows.filter((row) => row.ok).length;
  return (
    <section className="panel" aria-labelledby="rv-key-heading">
      <div className="panel-head">
        <h2 id="rv-key-heading" className="panel-title">
          Answer-key check
        </h2>
        <span className="chip">
          {passed} of {rows.length} categories pass
        </span>
      </div>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Answer-key check table">
        <table>
          <caption className="sr-only">This comparison against the client's revision key</caption>
          <thead>
            <tr>
              <th scope="col">Category</th>
              <th scope="col">United Document Library</th>
              <th scope="col">Client key</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <th scope="row">{row.name}</th>
                <td>{row.ours}</td>
                <td>{row.theirs}</td>
                <td>
                  <strong>{row.ok ? "Pass" : "Fail"}</strong>
                  {!row.ok && (
                    <span className="block muted">
                      Only United Document Library: {row.only_ours.join(", ") || "none"}. Only the key: {row.only_theirs.join(", ") || "none"}.
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function ComparePage() {
  usePageTitle("Compare revisions");
  const documents = useDocuments();
  const [params, setParams] = useSearchParams();

  const docs = useMemo(
    () => (documents.data ?? []).filter((d) => d.format === "xml" && d.revisions.length > 1),
    [documents.data],
  );
  const doc = docs.find((d) => d.doc_id === params.get("doc")) ?? docs[0] ?? null;
  const fallback = doc ? defaults(doc) : { from: null, to: null };
  const pick = (name: "from" | "to") => {
    const id = Number(params.get(name));
    return doc?.revisions.some((r) => r.id === id) ? id : fallback[name];
  };
  const from = pick("from");
  const to = pick("to");
  const kind = (ROW_FILTERS.some((f) => f.value === params.get("kind")) ? params.get("kind") : "all") as RowFilter;
  const q = params.get("q") ?? "";
  const topic = params.get("topic");
  const showRenumbered = params.get("renum") === "1";
  const [pairRemoved, pairAdded] = (params.get("pair") ?? "").split(",");

  // The box leads and the URL follows after a pause. The box follows the URL only when q changes
  // for another reason (back, forward, another document), never after the box's own write, so a
  // trailing space or a key typed meanwhile is never lost.
  const [text, setText] = useState(q);
  const ownQ = useRef(q);
  useEffect(() => {
    if (q !== ownQ.current) {
      ownQ.current = q;
      setText(q);
    }
  }, [q]);

  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
    }
    setParams(next, { replace: true });
  };

  // Debounce the text filter. `params` is a dependency so the timer always writes into the
  // current URL: a filter chosen while it waits is kept.
  useEffect(() => {
    const next = text.trim();
    if (next === q) return;
    const timer = window.setTimeout(() => {
      ownQ.current = next;
      update({ q: next || null });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [text, q, params]);

  const compare = useCompare(from, to, kind, q);
  const marks = useReviewMarks(from, to);
  const toggle = useToggleMark(from ?? 0, to ?? 0);
  const mutateTick = toggle.mutate;

  // Paging restarts whenever the list changes; keyed state, so the first render is already right.
  const listKey = [from, to, kind, q, showRenumbered].join("|");
  const [paging, setPaging] = useState({ key: listKey, limit: PAGE });
  const limit = paging.key === listKey ? paging.limit : PAGE;
  const setLimit = (next: number) => setPaging({ key: listKey, limit: next });

  // Renumbered topics changed only their number: hidden unless asked for, or unless they are the filter.
  // Rows come chapter by chapter (a removed topic joins its old chapter), so each chapter is one group.
  const rows = useMemo(() => {
    const visible = (compare.data?.rows ?? []).filter((row) => kind !== "all" || showRenumbered || !isRenumberedOnly(row));
    const order: string[] = [];
    const byChapter = new Map<string, CompareRow[]>();
    for (const row of visible) {
      const chapter = chapterOf(row);
      if (!byChapter.has(chapter)) {
        byChapter.set(chapter, []);
        order.push(chapter);
      }
      byChapter.get(chapter)!.push(row);
    }
    return order.flatMap((chapter) => byChapter.get(chapter)!);
  }, [compare.data, kind, showRenumbered]);
  const reviewed = useMemo(() => new Set(marks.data?.node_ids ?? []), [marks.data]);
  const changed = useMemo(() => (compare.data ? changedIds(compare.data) : new Set<string>()), [compare.data]);
  const reviewedCount = useMemo(() => [...reviewed].filter((id) => changed.has(id)).length, [reviewed, changed]);
  const groups = useMemo(() => {
    const stats = new Map<string, GroupStat>();
    for (const row of rows) {
      const stat = stats.get(chapterOf(row)) ?? { total: 0, reviewed: 0 };
      stat.total += 1;
      if (reviewed.has(row.node_id)) stat.reviewed += 1;
      stats.set(chapterOf(row), stat);
    }
    return stats;
  }, [rows, reviewed]);
  const chapters = useMemo(() => {
    const out: { chapter: string; count: number; first: number }[] = [];
    rows.forEach((row, index) => {
      const last = out.at(-1);
      if (last && last.chapter === chapterOf(row)) last.count += 1;
      else out.push({ chapter: chapterOf(row), count: 1, first: index });
    });
    return out;
  }, [rows]);
  const onToggle = useCallback((nodeId: string, value: boolean) => mutateTick({ nodeId, reviewed: value }), [mutateTick]);
  const ticks = useMemo(() => ({ isReviewed: (id: string) => reviewed.has(id), onToggle }), [reviewed, onToggle]);
  const paramsRef = useRef(params);
  useEffect(() => {
    paramsRef.current = params;
  });
  const onSelect = useCallback(
    (nodeId: string) => {
      const next = new URLSearchParams(paramsRef.current);
      next.set("topic", nodeId);
      next.delete("pair");
      setParams(next, { replace: true });
    },
    [setParams],
  );

  // Previous and Next walk the rows on screen, opening each topic in turn.
  const step = (by: 1 | -1) => {
    if (rows.length === 0) return;
    const at = rows.findIndex((row) => row.node_id === topic);
    const next = at === -1 ? (by === 1 ? 0 : -1) : at + by;
    if (next < 0 || next >= rows.length) return;
    if (next >= limit) setLimit(next + PAGE);
    update({ topic: rows[next].node_id, pair: null });
  };
  // N and P do the same while focus is in the list or the open topic (WCAG 2.1.4: only where they apply),
  // never while typing, and not again on a held key.
  const onListKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.repeat || event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
    if (event.key === "n" || event.key === "N") {
      event.preventDefault();
      step(1);
    } else if (event.key === "p" || event.key === "P") {
      event.preventDefault();
      step(-1);
    }
  };

  const jumpTo = (chapter: string, first: number) => {
    if (first >= limit) setLimit(first + PAGE);
    window.requestAnimationFrame(() => {
      const heading = document.getElementById(chapterId(chapter));
      heading?.scrollIntoView({ block: "start" });
      heading?.focus();
    });
  };

  if (documents.isPending) return <p className="page-status" role="status">Loading documents…</p>;
  // A failed refresh keeps what is on screen; only a first load that failed replaces the page.
  if (!documents.data) return <p className="page-status" role="alert">Could not load documents: {documents.error?.message}</p>;

  const revisions = doc ? [...doc.revisions].sort((a, b) => a.number - b.number) : [];
  const same = from !== null && from === to;

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Compare and review</p>
        <h1>Compare revisions</h1>
        <p className="lede">
          What changed between two revisions, matched by permanent node id: a topic that moved is shown as moved, and a
          cross-reference that only shows a new number is not a change.
        </p>
      </header>

      {documents.isError && (
        <p className="banner" role="alert">
          Could not refresh the documents: {documents.error.message} The page shows what was loaded before.
        </p>
      )}

      <section className="panel" aria-label="Revisions to compare">
        <div className="panel-body rv-pickers">
          <div className="field">
            <label htmlFor="rv-doc">Document</label>
            <select id="rv-doc" value={doc?.doc_id ?? ""} onChange={(e) => update({ doc: e.target.value, from: null, to: null, topic: null, q: null, kind: null, pair: null, renum: null })}>
              {docs.map((d) => (
                <option key={d.doc_id} value={d.doc_id}>
                  {d.doc_id} · {d.title}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="rv-from">From</label>
            <select id="rv-from" value={from ?? ""} onChange={(e) => update({ from: e.target.value, topic: null, pair: null })}>
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>
                  {revisionOption(r)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="rv-to">To</label>
            <select id="rv-to" value={to ?? ""} onChange={(e) => update({ to: e.target.value, topic: null, pair: null })}>
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>
                  {revisionOption(r)}
                </option>
              ))}
            </select>
          </div>
        </div>
        {same && (
          <p className="panel-body form-error" role="alert">
            From and To are the same revision. Choose a different revision in To.
          </p>
        )}
      </section>

      {compare.isError && (
        <p className="banner" role="alert">
          Could not compare: {compare.error.message}
        </p>
      )}

      {compare.data && !same && (
        <>
          <section className="panel" aria-labelledby="rv-summary-heading">
            <div className="panel-head">
              <h2 id="rv-summary-heading" className="panel-title">
                {compare.data.from.doc_id}: {compare.data.from.label} <span aria-hidden="true">→</span>
                <span className="sr-only"> to </span> {compare.data.to.label}
              </h2>
              <span className="chip">{compare.data.changed} topics changed</span>
            </div>
            <div className="panel-body">
              <ChangeSummary result={compare.data} />
            </div>
          </section>

          {from !== null && to !== null && <KeyCheckPanel from={from} to={to} />}

          <HowCompareWorks />

          {(kind === "all" || kind === "added" || kind === "removed") && (
            <HiddenMoves result={compare.data} onOpen={(removed, added) => update({ pair: `${removed},${added}`, topic: null })} />
          )}

          {pairRemoved && pairAdded && from !== null && to !== null && (
            <PairPanel
              from={from}
              to={to}
              removed={pairRemoved}
              added={pairAdded}
              onClose={() => {
                update({ pair: null });
                window.requestAnimationFrame(() => document.getElementById("rv-hidden-heading")?.focus());
              }}
            />
          )}

          <div onKeyDown={onListKey}>
          <section className="panel" aria-labelledby="rv-rows-heading">
            <div className="panel-head rv-rows-head">
              <h2 id="rv-rows-heading" className="panel-title">
                Topics
              </h2>
              <div className="rv-filters">
                <div className="rv-toggle" role="group" aria-label="Show topics">
                  {KIND_BUTTONS.map((f) => (
                    <button key={f.value} type="button" className="btn btn-sm" aria-pressed={kind === f.value} onClick={() => update({ kind: f.value === "all" ? null : f.value })}>
                      {f.label} <span className="cnt">{f.count(compare.data!)}</span>
                    </button>
                  ))}
                </div>
                <label className="check rv-renum">
                  <input
                    type="checkbox"
                    checked={showRenumbered || kind === "renumbered"}
                    disabled={kind !== "all" && kind !== "renumbered"}
                    aria-describedby={kind !== "all" && kind !== "renumbered" ? "rv-renum-hint" : undefined}
                    onChange={(e) => update({ renum: e.target.checked ? "1" : null, kind: kind === "renumbered" ? null : kind === "all" ? null : kind })}
                  />
                  Show renumbered topics ({compare.data.topics.renumbered.length})
                </label>
                {kind !== "all" && kind !== "renumbered" && (
                  <p id="rv-renum-hint" className="hint">
                    Choose All changes to show renumbered topics.
                  </p>
                )}
                <div className="field rv-search">
                  <label htmlFor="rv-q">Filter by number, title or node id</label>
                  <input id="rv-q" type="search" value={text} onChange={(e) => setText(e.target.value)} />
                </div>
              </div>
            </div>
            {kind === "moved" && (
              <p className="panel-body rv-note">
                {compare.data.topics.moved.length} {compare.data.topics.moved.length === 1 ? "topic moved" : "topics moved"} to another section.{" "}
                {rows.filter((row) => !row.kinds.includes("modified")).length} of {rows.length} kept their text, so they need no text review.
              </p>
            )}
            <div className="rv-review-bar">
              <strong id="rv-reviewed-count">
                Reviewed {reviewedCount} of {compare.data.changed}
              </strong>
              <progress className="rv-progress" max={Math.max(compare.data.changed, 1)} value={reviewedCount} aria-labelledby="rv-reviewed-count" />
              <button type="button" className="btn btn-sm" onClick={() => step(-1)} disabled={rows.findIndex((row) => row.node_id === topic) <= 0}>
                Previous change
              </button>
              <button type="button" className="btn btn-sm btn-primary" onClick={() => step(1)} disabled={rows.length === 0 || rows.at(-1)?.node_id === topic}>
                Next change
              </button>
              <span className="muted rv-keys">Keys in the list and the open topic: N next, P previous</span>
              {marks.isError && (
                <span role="alert" className="form-error">
                  Could not load your ticks: {marks.error.message}
                </span>
              )}
              {toggle.isError && (
                <span role="alert" className="form-error">
                  Could not save the tick: {toggle.error.message}
                </span>
              )}
            </div>
            <p className="sr-only" role="status">
              {rows.length} topics shown
            </p>
            <div className="rv-layout">
              {chapters.length > 1 && (
                <nav className="rv-chapters" aria-label="Chapters with changes">
                  <p className="rv-chapters-title">
                    {chapters.length} chapters with changes
                  </p>
                  <ul>
                    {chapters.map((c) => (
                      <li key={c.chapter}>
                        <button type="button" onClick={() => jumpTo(c.chapter, c.first)}>
                          <span>{c.chapter || "No chapter"}</span>
                          <span className="cnt">{c.count}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </nav>
              )}
              <div className="rv-rows-wrap">
                <ChangeRows
                  rows={rows.slice(0, limit)}
                  selected={topic}
                  onSelect={onSelect}
                  caption={`Changed topics, ${compare.data.from.label} to ${compare.data.to.label}`}
                  groups={groups}
                  ticks={ticks}
                />
                {rows.length > limit && (
                  <div className="rv-more">
                    <span>
                      Showing {limit} of {rows.length} topics
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        const first = rows[limit];
                        setLimit(limit + PAGE);
                        // Focus moves to the first new row, so keyboard users carry on where the list grew.
                        if (first) window.requestAnimationFrame(() => document.getElementById(`rv-row-${first.node_id}`)?.focus());
                      }}
                    >
                      Show the next {Math.min(PAGE, rows.length - limit)}
                    </button>
                  </div>
                )}
              </div>
            </div>
          </section>

          {topic && from !== null && to !== null && doc && (
            <TopicPanel
              docId={doc.doc_id}
              from={from}
              to={to}
              nodeId={topic}
              onClose={() => {
                update({ topic: null });
                focusRow(topic);
              }}
              reviewed={{ checked: reviewed.has(topic), onChange: (value) => onToggle(topic, value) }}
            />
          )}
          </div>
        </>
      )}
      {compare.isPending && !same && from !== null && <p role="status">Comparing…</p>}
    </div>
  );
}
