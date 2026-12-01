/** Shapes of the WS1 API (/api/ingest/). */
import type { Revision } from "../../app/types";

/** POST /api/ingest/check/: would this XML file be accepted? */
export interface CheckResult {
  file: string;
  ok: boolean;
  errors: string[];
  warnings: string[];
  meta: Record<string, string>;
  counts: Record<string, number>;
  document: { doc_id: string; exists: boolean; title: string } | null;
  /** `label`: the name it will have, its effective date (15 JUL 2026); null when the file has no valid date. */
  revision: { number: number; exists: boolean; label: string | null } | null;
}

/** POST /api/ingest/upload/: one result per file, in the order sent. */
export interface UploadResult {
  file: string;
  kind: "xml" | "pdf" | "other";
  ok: boolean;
  message: string;
  errors: string[];
  /** The checks' warnings: the file is stored all the same. */
  warnings: string[];
  revision: { id: number; doc_id: string; number: number; label: string; state: string } | null;
  /** A lone PDF that matches no revision: ask for a PDF-only document's details. */
  needs_details?: boolean;
  required?: string[];
  /** A draft that already has a PDF: this file may replace it through T5. */
  replace?: { revision: number; name: string };
}

/** GET /api/ingest/uploads/ */
export interface Uploads {
  can_upload: { ok: boolean; why: string };
  uploads: Revision[];
}
