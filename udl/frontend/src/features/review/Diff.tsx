/** Renders the block-level differences of one topic. Every removed or added piece is a <del> or
 * <ins> carrying a visually hidden "Removed:" / "Added:" prefix, so it reads correctly without
 * color. Manual text is shown exactly as stored. */
import type { ReactNode } from "react";

import type { BlockChange, BlockKind, Check, MelField, RowOp, TableRow, WordPiece } from "./types";

/** Which side to draw: the older revision, the newer one, or both merged inline. */
export type Side = "a" | "b" | "inline";

const BLOCK_LABEL: Record<BlockKind, string> = {
  para: "Paragraph",
  note: "Note",
  caution: "Caution",
  warning: "Warning",
  list: "List",
  table: "Table",
  checklist: "Checklist",
  melItem: "MEL item",
};

const CHANGE_LABEL: Record<BlockChange["change"], string> = {
  added: "Added",
  removed: "Removed",
  modified: "Modified",
  unchanged: "Unchanged",
};

export function Removed({ children }: { children: ReactNode }) {
  return (
    <del>
      <span className="sr-only">Removed: </span>
      {children}
    </del>
  );
}

export function Added({ children }: { children: ReactNode }) {
  return (
    <ins>
      <span className="sr-only">Added: </span>
      {children}
    </ins>
  );
}

export function WordDiff({ pieces, side }: { pieces: WordPiece[]; side: Side }) {
  return (
    <>
      {pieces.map((piece, i) => {
        if (piece.op === "eq") return <span key={i}>{piece.text}</span>;
        if (piece.op === "del") return side === "b" ? null : <Removed key={i}>{piece.text}</Removed>;
        return side === "a" ? null : <Added key={i}>{piece.text}</Added>;
      })}
    </>
  );
}

/** Wrap a whole value as removed or added, or leave it plain. */
function Mark({ as, children }: { as: "del" | "ins" | null; children: ReactNode }) {
  if (as === "del") return <Removed>{children}</Removed>;
  if (as === "ins") return <Added>{children}</Added>;
  return <>{children}</>;
}

function visible<T, D>(ops: RowOp<T, D>[], side: Side): RowOp<T, D>[] {
  return ops.filter((op) => !(side === "a" && op.op === "ins") && !(side === "b" && op.op === "del"));
}

function markOf(op: RowOp<unknown, unknown>["op"]): "del" | "ins" | null {
  return op === "del" ? "del" : op === "ins" ? "ins" : null;
}

// Plain structures (unchanged, or wholly added or removed blocks)

function PlainContent({ kind, text, content, mark }: { kind: BlockKind; text: string; content: Record<string, unknown>; mark: "del" | "ins" | null }) {
  if (kind === "list") {
    const items = (content.items as string[]) ?? [];
    return (
      <ul className="rv-list">
        {items.map((item, i) => (
          <li key={i}>
            <Mark as={mark}>{item}</Mark>
          </li>
        ))}
      </ul>
    );
  }
  if (kind === "table") {
    const rows = (content.rows as TableRow[]) ?? [];
    return <TableView ops={rows.map((row) => ({ op: mark ?? "eq", a: row, b: row }) as RowOp<TableRow, WordPiece[][]>)} side="inline" />;
  }
  if (kind === "checklist") {
    const checks = (content.checks as Check[]) ?? [];
    return <ChecklistView ops={checks.map((c) => ({ op: mark ?? "eq", a: c, b: c }) as RowOp<Check, Record<"challenge" | "response", WordPiece[]>>)} side="inline" />;
  }
  if (kind === "melItem") {
    const fields = ["category", "installed", "required", "remarks"].map((f) => ({ field: f, value: String(content[f] ?? "") }));
    return (
      <dl className="rv-mel">
        {fields.map((f) => (
          <div key={f.field}>
            <dt>{MEL_LABEL[f.field] ?? f.field}</dt>
            <dd>
              <Mark as={mark}>{f.value}</Mark>
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return (
    <p className="rv-text">
      <Mark as={mark}>{text}</Mark>
    </p>
  );
}

// Structures with row-level changes

function ListView({ ops, side }: { ops: RowOp<string, WordPiece[]>[]; side: Side }) {
  return (
    <ul className="rv-list">
      {visible(ops, side).map((op, i) => (
        <li key={i}>
          {op.op === "mod" && op.diff ? <WordDiff pieces={op.diff} side={side} /> : <Mark as={markOf(op.op)}>{op.b ?? op.a}</Mark>}
        </li>
      ))}
    </ul>
  );
}

/** A name for a table that may scroll sideways at narrow widths: it is focusable, so the keyboard can scroll it. */
function regionName(what: string, side: Side): string {
  return side === "a" ? `${what}, before` : side === "b" ? `${what}, after` : what;
}

function TableView({ ops, side }: { ops: RowOp<TableRow, WordPiece[][]>[]; side: Side }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={regionName("Table", side)}>
      <table className="rv-table">
        <tbody>
          {visible(ops, side).map((op, i) => {
            const row = (op.b ?? op.a) as TableRow;
            const Cell = row.header ? "th" : "td";
            const scope = row.header ? "col" : undefined;
            return (
              <tr key={i}>
                {op.op === "mod" && op.diff
                  ? op.diff.map((pieces, c) => (
                      <Cell key={c} scope={scope}>
                        <WordDiff pieces={pieces} side={side} />
                      </Cell>
                    ))
                  : row.cells.map((cell, c) => (
                      <Cell key={c} scope={scope}>
                        <Mark as={markOf(op.op)}>{cell}</Mark>
                      </Cell>
                    ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ChecklistView({ ops, side }: { ops: RowOp<Check, Record<"challenge" | "response", WordPiece[]>>[]; side: Side }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={regionName("Checklist", side)}>
      <table className="rv-table">
        <thead>
          <tr>
            <th scope="col">Challenge</th>
            <th scope="col">Response</th>
          </tr>
        </thead>
        <tbody>
          {visible(ops, side).map((op, i) => {
            const check = (op.b ?? op.a) as Check;
            return (
              <tr key={check.id || i}>
                {(["challenge", "response"] as const).map((field) => (
                  <td key={field}>
                    {op.op === "mod" && op.diff ? (
                      <WordDiff pieces={op.diff[field]} side={side} />
                    ) : (
                      <Mark as={markOf(op.op)}>{check[field]}</Mark>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const MEL_LABEL: Record<string, string> = {
  category: "Category",
  installed: "Installed",
  required: "Required",
  remarks: "Remarks",
};

function MelView({ fields, side }: { fields: MelField[]; side: Side }) {
  return (
    <dl className="rv-mel">
      {fields.map((f) => (
        <div key={f.field}>
          <dt>{MEL_LABEL[f.field] ?? f.field}</dt>
          <dd>
            {side !== "b" && <Removed>{f.a}</Removed>}
            {side === "inline" && " "}
            {side !== "a" && <Added>{f.b}</Added>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** A word diff is a list of {op, text} pieces; row, check and MEL diffs have no `text`. */
function isWordDiff(diff: unknown[]): diff is WordPiece[] {
  return diff.length > 0 && diff.every((piece) => typeof (piece as Partial<WordPiece>).text === "string");
}

/** Whether a modified block shows any marked difference. It may not: a cross-reference that now
 * points to another topic under the same label, or a table row that became a header row. */
function showsAChange(block: BlockChange): boolean {
  return (block.diff ?? []).some((piece) => "field" in piece || piece.op !== "eq");
}

function ModifiedContent({ block, side }: { block: BlockChange; side: Side }) {
  const diff = block.diff ?? [];
  // A block whose kind changed (a paragraph that became a list) comes as a word diff of its whole
  // text, whatever its new kind is.
  if (isWordDiff(diff)) {
    return (
      <p className="rv-text">
        <WordDiff pieces={diff} side={side} />
      </p>
    );
  }
  switch (block.kind) {
    case "list":
      return <ListView ops={diff as RowOp<string, WordPiece[]>[]} side={side} />;
    case "table":
      return <TableView ops={diff as RowOp<TableRow, WordPiece[][]>[]} side={side} />;
    case "checklist":
      return <ChecklistView ops={diff as RowOp<Check, Record<"challenge" | "response", WordPiece[]>>[]} side={side} />;
    case "melItem":
      return <MelView fields={diff as MelField[]} side={side} />;
    default: {
      // Text kinds always arrive as a word diff (handled above); this is reached only without one.
      const source = side === "a" ? block.a : (block.b ?? block.a);
      return <p className="rv-text">{source?.text}</p>;
    }
  }
}

function SideContent({ block, side }: { block: BlockChange; side: Side }) {
  if (block.change === "modified") return <ModifiedContent block={block} side={side} />;
  const source = side === "a" ? block.a : block.b ?? block.a;
  if (!source) return <p className="muted rv-empty">Not in this revision.</p>;
  const mark = block.change === "removed" ? "del" : block.change === "added" ? "ins" : null;
  return <PlainContent kind={block.kind} text={source.text} content={source.content} mark={mark} />;
}

export function BlockDiff({ block, layout }: { block: BlockChange; layout: "side" | "inline" }) {
  return (
    <article className={`rv-block rv-${block.change}`} aria-label={`${BLOCK_LABEL[block.kind]} ${block.block_id}, ${CHANGE_LABEL[block.change].toLowerCase()}`}>
      <header className="rv-block-head">
        <span className="rv-block-kind">{BLOCK_LABEL[block.kind]}</span>
        <span className="chip">{CHANGE_LABEL[block.change]}</span>
        <span className="mono muted">{block.block_id}</span>
      </header>
      {layout === "side" ? (
        <div className="rv-sides">
          <div>
            <p className="rv-side-label">Before</p>
            <SideContent block={block} side="a" />
          </div>
          <div>
            <p className="rv-side-label">After</p>
            {block.change === "removed" ? <p className="muted rv-empty">Removed in this revision.</p> : <SideContent block={block} side="b" />}
          </div>
        </div>
      ) : (
        <SideContent block={block} side="inline" />
      )}
      {block.change === "modified" && !showsAChange(block) && (
        <p className="muted">
          The wording is the same in both revisions. What changed is structure the text does not show: a cross-reference
          that now points to another topic, or a table row that became or stopped being a header row.
        </p>
      )}
    </article>
  );
}
