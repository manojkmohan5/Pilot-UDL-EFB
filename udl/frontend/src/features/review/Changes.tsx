/** Compare building blocks shared by the Compare page and the revision review page: the change
 * summary, the changed-topics list and the topic detail panel. Change kinds are always words. */
import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { BlockDiff } from "./Diff";
import { useTopicDetail } from "./queries";
import { KIND_LABEL, type CompareResult, type CompareRow, type RowSide } from "./types";

/** Return focus to a row's button after its topic panel closes. */
export function focusRow(nodeId: string) {
  window.requestAnimationFrame(() => document.getElementById(`rv-row-${nodeId}`)?.focus());
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`;
}

export function ChangeSummary({ result }: { result: CompareResult }) {
  const { topics, blocks, label_only } = result;
  const topicChips = [
    plural(topics.added.length, "topic added", "topics added"),
    `${topics.removed.length} removed`,
    `${topics.moved.length} moved`,
    `${topics.modified.length} modified`,
    `${topics.renumbered.length} renumbered`,
  ];
  const blockChips = [
    plural(blocks.added.length, "block added", "blocks added"),
    `${blocks.removed.length} removed`,
    `${blocks.modified.length} modified`,
  ];
  return (
    <div className="rv-summary">
      <ul className="rv-chips" aria-label="Topic changes">
        {topicChips.map((text) => (
          <li key={text} className="chip">
            {text}
          </li>
        ))}
      </ul>
      <ul className="rv-chips" aria-label="Block changes">
        {blockChips.map((text) => (
          <li key={text} className="chip">
            {text}
          </li>
        ))}
      </ul>
      <p className="muted">
        {label_only === 1
          ? "1 cross-reference label changed number only and is not counted as a change."
          : `${label_only} cross-reference labels changed number only and are not counted as changes.`}
      </p>
    </div>
  );
}

function Numbers({ row }: { row: CompareRow }) {
  if (row.a && row.b && row.a.number !== row.b.number) {
    return (
      <span className="mono">
        {row.a.number} <span aria-hidden="true">→</span>
        <span className="sr-only"> becomes </span> {row.b.number}
      </span>
    );
  }
  return <span className="mono">{(row.b ?? row.a)?.number}</span>;
}

/** "04 Supplementary Procedures" -> "Chapter 04, Supplementary Procedures". */
export function chapterWords(chapter: string): string {
  const [number, ...title] = chapter.split(" ");
  return chapter ? `Chapter ${number}, ${title.join(" ")}` : "";
}

/** The chapter a row belongs to on screen: where the topic is now, or was if it was removed. */
export function chapterOf(row: CompareRow): string {
  return (row.b ?? row.a)?.chapter ?? "";
}

function Section({ row }: { row: CompareRow }) {
  if (row.kinds.includes("moved") && row.a && row.b) {
    return (
      <>
        {row.a.section} <span aria-hidden="true">→</span>
        <span className="sr-only"> moved to </span> {row.b.section}
        {row.a.chapter !== row.b.chapter && (
          <span className="block muted">
            {chapterWords(row.a.chapter)} <span aria-hidden="true">→</span>
            <span className="sr-only"> to </span> {chapterWords(row.b.chapter)}
          </span>
        )}
      </>
    );
  }
  return <>{(row.b ?? row.a)?.section}</>;
}

/** On a moved row: whether the text came along unchanged, so a reviewer knows if it needs reading. */
function MovedText({ row }: { row: CompareRow }) {
  if (!row.kinds.includes("moved")) return null;
  return <span className="block muted rv-textstate">{row.kinds.includes("modified") ? "Text edited" : "Text unchanged"}</span>;
}

export function KindChips({ kinds }: { kinds: CompareRow["kinds"] }) {
  return (
    <span className="rv-kinds">
      {kinds.map((kind) => (
        <span key={kind} className="chip">
          {KIND_LABEL[kind]}
        </span>
      ))}
    </span>
  );
}

export interface Ticks {
  isReviewed: (nodeId: string) => boolean;
  onToggle: (nodeId: string, reviewed: boolean) => void;
}

/** A chapter's numbers over the whole list, not just the rows shown so far. */
export interface GroupStat {
  total: number;
  reviewed: number;
}

export const ChangeRows = memo(function ChangeRows({
  rows,
  selected,
  onSelect,
  extra,
  caption,
  ticks,
  groups,
  empty = "No topics match. Choose another filter or clear the text filter.",
}: {
  rows: CompareRow[];
  selected: string | null;
  onSelect: (nodeId: string) => void;
  /** Optional extra cell per row (the review page shows comment counts). */
  extra?: { header: string; cell: (row: CompareRow) => ReactNode };
  caption: string;
  /** A Reviewed tick on each row, saved for the person reviewing. */
  ticks?: Ticks;
  /** Group the rows under their chapter (rows must come chapter by chapter), with each chapter's totals. */
  groups?: Map<string, GroupStat>;
  /** What to say when there are no rows. */
  empty?: string;
}) {
  if (rows.length === 0) {
    return <p className="panel-body muted">{empty}</p>;
  }
  const columns = 4 + (ticks ? 1 : 0) + (extra ? 1 : 0);
  const row = (row: CompareRow) => {
    const side = (row.b ?? row.a) as RowSide;
    const isSelected = row.node_id === selected;
    return (
      <tr key={row.node_id} className={isSelected ? "rv-selected" : undefined}>
        {ticks && (
          <td className="rv-tick">
            <input
              type="checkbox"
              aria-label={`Reviewed: ${side.title}`}
              checked={ticks.isReviewed(row.node_id)}
              onChange={(event) => ticks.onToggle(row.node_id, event.target.checked)}
            />
          </td>
        )}
        <td>
          <KindChips kinds={row.kinds} />
          <MovedText row={row} />
        </td>
        <td>
          <Numbers row={row} />
        </td>
        <th scope="row">
          <button
            type="button"
            id={`rv-row-${row.node_id}`}
            className="rv-link"
            aria-current={isSelected ? "true" : undefined}
            onClick={() => onSelect(row.node_id)}
          >
            {side.title}
          </button>
          <span className="mono muted block">{row.node_id}</span>
        </th>
        <td>
          <Section row={row} />
        </td>
        {extra && <td>{extra.cell(row)}</td>}
      </tr>
    );
  };
  let bodies: ReactNode;
  if (groups) {
    const runs: { chapter: string; rows: CompareRow[] }[] = [];
    for (const r of rows) {
      const last = runs.at(-1);
      if (last && last.chapter === chapterOf(r)) last.rows.push(r);
      else runs.push({ chapter: chapterOf(r), rows: [r] });
    }
    bodies = runs.map((run) => {
      const stat = groups.get(run.chapter) ?? { total: run.rows.length, reviewed: 0 };
      return (
        <tbody key={`chapter-${run.chapter}`}>
          <tr className="rv-group">
            <th colSpan={columns} scope="rowgroup" id={chapterId(run.chapter)} tabIndex={-1}>
              {run.chapter || "No chapter"}
              <span className="muted">
                {" "}· {stat.total} {stat.total === 1 ? "change" : "changes"}
                {ticks ? ` · ${stat.reviewed} reviewed` : ""}
              </span>
            </th>
          </tr>
          {run.rows.map(row)}
        </tbody>
      );
    });
  } else {
    bodies = <tbody>{rows.map(row)}</tbody>;
  }
  return (
    <div className="table-wrap">
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {ticks && <th scope="col">Reviewed</th>}
            <th scope="col">Change</th>
            <th scope="col">Number</th>
            <th scope="col">Topic</th>
            <th scope="col">Section</th>
            {extra && <th scope="col">{extra.header}</th>}
          </tr>
        </thead>
        {bodies}
      </table>
    </div>
  );
});

/** The id of a chapter's heading row, for the chapter list to jump to. */
export function chapterId(chapter: string): string {
  return `rv-ch-${chapter.split(" ")[0] || "none"}`;
}

export function TopicPanel({
  docId,
  from,
  to,
  nodeId,
  onClose,
  children,
  reviewed,
}: {
  docId: string;
  from: number;
  to: number;
  nodeId: string;
  onClose: () => void;
  /** Extra content under the blocks (the review page puts comments here). */
  children?: ReactNode;
  /** The Reviewed tick for this topic, so it can be ticked where it is read. */
  reviewed?: { checked: boolean; onChange: (value: boolean) => void };
}) {
  const detail = useTopicDetail(from, to, nodeId);
  const [layout, setLayout] = useState<"side" | "inline">("side");
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
  }, [nodeId]);

  const topic = detail.data?.topic;
  const side = topic ? ((topic.b ?? topic.a) as RowSide) : null;
  const readIn = topic?.b ? to : from;

  return (
    <section className="panel rv-topic" aria-labelledby="rv-topic-heading" id="rv-topic">
      <div className="panel-head">
        <h2 id="rv-topic-heading" className="panel-title" tabIndex={-1} ref={heading}>
          {side ? (
            <>
              <span className="mono">{side.number}</span> {side.title}
            </>
          ) : (
            `Topic ${nodeId}`
          )}
        </h2>
        <div className="rv-topic-actions">
          {reviewed && (
            <label className="check">
              <input type="checkbox" checked={reviewed.checked} onChange={(e) => reviewed.onChange(e.target.checked)} />
              Reviewed
            </label>
          )}
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Close topic
          </button>
        </div>
      </div>
      <div className="panel-body rv-topic-body">
        {detail.isPending && <p role="status">Loading the topic…</p>}
        {detail.isError && <p role="alert">Could not load the topic: {detail.error.message}</p>}
        {detail.data && topic && (
          <>
            <div className="rv-topic-tools">
              <KindChips kinds={topic.kinds} />
              <div className="rv-toggle" role="group" aria-label="Layout">
                <button type="button" className="btn btn-sm" aria-pressed={layout === "side"} onClick={() => setLayout("side")}>
                  Side by side
                </button>
                <button type="button" className="btn btn-sm" aria-pressed={layout === "inline"} onClick={() => setLayout("inline")}>
                  Inline
                </button>
              </div>
              <Link to={`/library/${encodeURIComponent(docId)}/rev/${readIn}?node=${encodeURIComponent(nodeId)}`}>Read in library</Link>
            </div>
            {topic.a && topic.b && topic.a.title !== topic.b.title && (
              <p>
                Title: <del><span className="sr-only">Removed: </span>{topic.a.title}</del>{" "}
                <ins><span className="sr-only">Added: </span>{topic.b.title}</ins>
              </p>
            )}
            <div className="rv-blocks">
              {detail.data.blocks.map((block) => (
                <BlockDiff key={block.block_id} block={block} layout={layout} />
              ))}
            </div>
          </>
        )}
        {children}
      </div>
    </section>
  );
}
