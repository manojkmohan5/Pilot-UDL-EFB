/** Shapes returned by the WS2 API (backend/library). Keep in step with library/views.py. */
import type { Document, Revision, RevisionState } from "../../app/types";

export interface NodeBrief {
  node_id: string;
  number: string;
  title: string;
}

export interface TreeTopic extends NodeBrief {
  pdf_page: number | null;
  ssi: boolean;
  blocks: number;
  /** Compliance tags written on the topic. */
  compliance: string[];
  /** Every compliance tag that applies to some of its content: on it, its section, its chapter or a block. */
  compliance_in: string[];
}
export interface TreeSection extends NodeBrief {
  pdf_page: number | null;
  compliance: string[];
  topics: TreeTopic[];
}
export interface TreeChapter extends NodeBrief {
  pdf_page: number | null;
  compliance: string[];
  sections: TreeSection[];
}
export interface OutlineEntry {
  title: string;
  page: number;
}
export interface TreeResponse {
  revision: Revision;
  document: { doc_id: string; title: string; format: "xml" | "pdf" };
  chapters: TreeChapter[];
  outline?: OutlineEntry[];
}

export interface Resolved extends NodeBrief {
  kind: string;
}
export type Segment = { text: string } | { xref: string; label: string; resolved: Resolved | null };
export type TextKind = "para" | "note" | "caution" | "warning";

export type BlockContent =
  | { kind: TextKind; content: { segments: Segment[] } }
  | { kind: "list"; content: { items: string[] } }
  | { kind: "table"; content: { rows: { header: boolean; cells: string[] }[] } }
  | { kind: "checklist"; content: { checks: { id: string; challenge: string; response: string }[] } }
  | { kind: "melItem"; content: { category: string; installed: string; required: string; remarks: string } };

/** `compliance`: the tags written on this block. */
export type Block = BlockContent & { block_id: string; position: number; text: string; compliance: string[] };

export interface TopicResponse {
  /** `compliance`: every tag that applies to the whole topic (written on it, its section or its chapter). */
  topic: NodeBrief & { ssi: boolean; pdf_page: number | null; compliance: string[] };
  chapter: NodeBrief;
  section: NodeBrief;
  prev: NodeBrief | null;
  next: NodeBrief | null;
  focus: string | null;
  blocks: Block[];
}

export interface SearchResult {
  revision: { id: number; doc_id: string; label: string; state: RevisionState; state_label: string };
  node_id: string;
  kind: string;
  number: string;
  title: string;
  snippet: string;
  pdf_page: number | null;
  match: "id" | "title" | "text";
}
export interface SearchResponse {
  q: string;
  scope: "in_force" | "all";
  /** The compliance tag the results are limited to, or null. */
  compliance: string | null;
  total: number;
  results: SearchResult[];
}

export interface DetailsResponse {
  changed: boolean;
  changes: string[];
  document: Document;
}

/** The kind of a node or block, as a word. */
export const KIND_LABEL: Record<string, string> = {
  chapter: "Chapter", section: "Section", topic: "Topic", para: "Paragraph", note: "Note", caution: "Caution",
  warning: "Warning", list: "List", table: "Table", checklist: "Checklist", check: "Checklist item", melItem: "MEL item",
};

/** core.models.REVIEW_CYCLES */
export const REVIEW_CYCLES = ["6 months", "12 months", "24 months", "As required"] as const;

export const pdfUrl = (revisionId: number, page?: number | null) =>
  `/api/library/revisions/${revisionId}/pdf/${page ? `#page=${page}` : ""}`;
export const xmlUrl = (revisionId: number) => `/api/library/revisions/${revisionId}/xml/`;
