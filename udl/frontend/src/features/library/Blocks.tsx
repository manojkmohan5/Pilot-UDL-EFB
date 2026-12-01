import { Link } from "react-router-dom";

import { KIND_LABEL, type Block, type Segment } from "./types";

/** Text is shown exactly as stored: no trimming, rewording or cleaning. */
function Segments({ segments }: { segments: Segment[] }) {
  return (
    <>
      {segments.map((segment, i) => {
        if ("text" in segment) return <span key={i}>{segment.text}</span>;
        if (!segment.resolved) {
          return (
            <span key={i}>
              {segment.label} <span className="muted">(this reference is not in this revision)</span>
            </span>
          );
        }
        return (
          <Link key={i} to={`?node=${encodeURIComponent(segment.xref)}`}>
            {segment.label}
          </Link>
        );
      })}
    </>
  );
}

function Body({ block, focus }: { block: Block; focus: string | null }) {
  switch (block.kind) {
    case "para":
      return (
        <p>
          <Segments segments={block.content.segments} />
        </p>
      );
    case "note":
    case "caution":
    case "warning":
      return (
        <p className="callout">
          <strong>{KIND_LABEL[block.kind]}</strong> <Segments segments={block.content.segments} />
        </p>
      );
    case "list":
      return (
        <ul>
          {block.content.items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      );
    case "table": {
      // Header rows that open the table form its head; a header row further down (a sub-heading)
      // stays where it is, so the rows keep the order they have in the manual.
      const rows = block.content.rows;
      const firstBody = rows.findIndex((row) => !row.header);
      const head = firstBody === -1 ? rows : rows.slice(0, firstBody);
      const body = firstBody === -1 ? [] : rows.slice(firstBody);
      return (
        // Focusable and named: at narrow widths the table scrolls sideways, and the keyboard has to reach it.
        <div className="table-wrap" tabIndex={0} role="region" aria-label={`Table ${block.block_id}`}>
          <table className="reader-table">
            {head.length > 0 && (
              <thead>
                {head.map((row, r) => (
                  <tr key={r}>
                    {row.cells.map((cell, c) => (
                      <th scope="col" key={c}>
                        {cell}
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
            )}
            <tbody>
              {body.map((row, r) => (
                <tr key={r}>
                  {row.cells.map((cell, c) =>
                    row.header ? (
                      <th scope="col" key={c}>
                        {cell}
                      </th>
                    ) : (
                      <td key={c}>{cell}</td>
                    ),
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }
    case "checklist":
      return (
        <div className="table-wrap" tabIndex={0} role="region" aria-label={`Checklist ${block.block_id}`}>
          <table className="reader-table">
            <thead>
              <tr>
                <th scope="col">Challenge</th>
                <th scope="col">Response</th>
              </tr>
            </thead>
            <tbody>
              {block.content.checks.map((check) => (
                <tr
                  key={check.id}
                  id={`block-${check.id}`}
                  className={check.id === focus ? "focused" : undefined}
                  tabIndex={check.id === focus ? -1 : undefined}
                >
                  <td>{check.challenge}</td>
                  <td>{check.response}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "melItem":
      return (
        <dl className="mel">
          <dt>Category</dt>
          <dd>{block.content.category}</dd>
          <dt>Installed</dt>
          <dd>{block.content.installed}</dd>
          <dt>Required</dt>
          <dd>{block.content.required}</dd>
          <dt>Remarks</dt>
          <dd>{block.content.remarks}</dd>
        </dl>
      );
    default:
      // A kind this page does not know yet: show its text as written rather than nothing.
      return <p>{(block as { text: string }).text}</p>;
  }
}

/** Compliance tags as words after a label, so they never rely on their look. */
export function ComplianceTags({ tags, label = "Compliance" }: { tags: string[]; label?: string }) {
  return (
    <p className="compliance-tags">
      <span className="muted">{label}:</span>{" "}
      {tags.map((tag, i) => (
        <span key={tag}>
          {i > 0 && " "}
          <span className="chip chip-compliance">{tag}</span>
        </span>
      ))}
    </p>
  );
}

export function BlockView({ block, showIds, focus }: { block: Block; showIds: boolean; focus: string | null }) {
  return (
    <div
      id={`block-${block.block_id}`}
      className={`reader-block${block.block_id === focus ? " focused" : ""}`}
      tabIndex={block.block_id === focus ? -1 : undefined}
    >
      {showIds && <span className="mono muted block-id">{block.block_id}</span>}
      <Body block={block} focus={focus} />
      {block.compliance.length > 0 && <ComplianceTags tags={block.compliance} />}
    </div>
  );
}
