/** Shapes returned by /api/review/ (backend/review). Keep in step with review/views.py. */
import type { Revision, User } from "../../app/types";

export type ChangeKind = "added" | "removed" | "moved" | "modified" | "renumbered" | "unchanged";
export type RowFilter = "all" | Exclude<ChangeKind, "unchanged">;

export const ROW_FILTERS: { value: RowFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "added", label: "Added" },
  { value: "removed", label: "Removed" },
  { value: "moved", label: "Moved" },
  { value: "modified", label: "Modified" },
  { value: "renumbered", label: "Renumbered" },
];

export const KIND_LABEL: Record<ChangeKind, string> = {
  added: "Added",
  removed: "Removed",
  moved: "Moved",
  modified: "Modified",
  renumbered: "Renumbered",
  unchanged: "Unchanged",
};

export interface RevisionRef {
  id: number;
  doc_id: string;
  number: number;
  label: string;
  content_version: number;
}

export interface TopicRef {
  id: string;
  number: string;
  title: string;
}

export interface TopicMove {
  id: string;
  from: string;
  to: string;
  title: string;
}

export interface RowSide {
  number: string;
  title: string;
  section: string;
  /** "04 Supplementary Procedures": the chapter the topic is in. */
  chapter: string;
}

/** A removed and an added topic that share most of their text: possibly text re-created under a
 * new id. A hint for the reviewer; the ids still count one removed and one added topic. */
export interface PossibleMove {
  removed: string;
  added: string;
  similarity: number;
  a: RowSide;
  b: RowSide;
}

export interface CompareRow {
  node_id: string;
  kinds: ChangeKind[];
  a: RowSide | null;
  b: RowSide | null;
}

export interface CompareResult {
  from: RevisionRef;
  to: RevisionRef;
  topics: {
    added: TopicRef[];
    removed: TopicRef[];
    modified: TopicRef[];
    moved: TopicMove[];
    renumbered: TopicMove[];
  };
  blocks: { added: string[]; removed: string[]; modified: string[] };
  label_only: number;
  rows: CompareRow[];
  changed: number;
  possible_moves: PossibleMove[];
  /** What the hidden-move check compared; `complete` false when there were too many pairs. */
  possible_moves_checked: { removed: number; added: number; complete: boolean };
}

export interface WordPiece {
  op: "eq" | "del" | "ins";
  text: string;
}

export interface TableRow {
  header: boolean;
  cells: string[];
}

export interface Check {
  id: string;
  challenge: string;
  response: string;
}

export interface RowOp<T, D> {
  op: "eq" | "del" | "ins" | "mod";
  a: T | null;
  b: T | null;
  diff?: D;
}

export interface MelField {
  field: string;
  a: string;
  b: string;
}

export type BlockKind = "para" | "note" | "caution" | "warning" | "list" | "table" | "checklist" | "melItem";

export interface BlockSide {
  text: string;
  content: Record<string, unknown>;
}

export interface BlockChange {
  block_id: string;
  kind: BlockKind;
  change: "added" | "removed" | "modified" | "unchanged";
  a: BlockSide | null;
  b: BlockSide | null;
  /** Present on modified blocks; its shape depends on `kind` (see review/diff.py). */
  diff?: WordPiece[] | RowOp<string, WordPiece[]>[] | RowOp<TableRow, WordPiece[][]>[] | RowOp<Check, Record<"challenge" | "response", WordPiece[]>>[] | MelField[];
  // A block whose kind changed comes with a WordPiece[] diff whatever `kind` says.
}

export interface TopicDetail {
  topic: { a: RowSide | null; b: RowSide | null; kinds: ChangeKind[] };
  blocks: BlockChange[];
}

export interface KeyRow {
  name: string;
  ours: number;
  theirs: number;
  ok: boolean;
  only_ours: string[];
  only_theirs: string[];
}

export interface KeyCheck {
  available: boolean;
  rows: KeyRow[];
}

export interface Can {
  ok: boolean;
  why: string;
}

export interface QueueItem extends Revision {
  document_title: string;
  baseline: { id: number; label: string; state: string } | null;
  comment_count: number;
  can: { submit: Can; withdraw: Can; review: Can; comment: Can };
}

export interface Queue {
  in_review: QueueItem[];
  my_drafts: QueueItem[];
  approved: QueueItem[];
}

export interface Comment {
  id: number;
  node_id: string;
  author: User | null;
  body: string;
  created_at: string;
}

export interface Decision {
  id: number;
  decision: "approved" | "changes";
  decision_label: string;
  note: string;
  by: User | null;
  at: string;
}
