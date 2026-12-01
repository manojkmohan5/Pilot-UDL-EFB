/** Shapes returned by the shared API (backend/core). Keep in step with core/serializers.py. */

export type Role = "owner" | "reviewer" | "approver" | "admin" | "superadmin";

/** An administrator, or the super admin, who can do everything an administrator can (and manage accounts). */
export const isAdmin = (role: Role | undefined) => role === "admin" || role === "superadmin";

export interface User {
  id: number;
  username: string;
  name: string;
  role: Role;
  department: string;
  /** Only on the signed-in person (/api/auth/me/): may open manuals marked SSI. */
  ssi_cleared?: boolean;
}

export type RevisionStatus = "draft" | "review" | "approved" | "released";
export type RevisionSource = "client" | "team" | "upload" | "oxygen";
export const SOURCE_LABEL: Record<RevisionSource, string> = {
  client: "Client sample set",
  team: "Team test file",
  upload: "Uploaded in the browser",
  oxygen: "Received from Oxygen XML Editor",
};
export type RevisionState = "draft" | "review" | "approved" | "scheduled" | "in_force" | "superseded";

export interface Revision {
  id: number;
  doc_id: string;
  number: number;
  /** The revision's name: its effective date, for example 15 JUL 2026 (the airline's convention). */
  label: string;
  /** A bulletin's own label ("Issue 1"), shown beside the date; empty for manuals. */
  issue: string;
  status: RevisionStatus;
  state: RevisionState;
  state_label: string;
  source: RevisionSource;
  revision_date: string | null;
  effective_date: string | null;
  /** True when the file's revision date is not its effective date; only then is it shown. */
  revision_date_differs: boolean;
  change_summary: string;
  classification: string;
  counts: { chapters?: number; sections?: number; topics?: number; blocks?: number; xrefs?: number };
  /** Every compliance tag used in this revision, sorted (filterable compliance). */
  compliance: string[];
  pdf_pages: number;
  has_xml: boolean;
  has_pdf: boolean;
  content_version: number;
  author: User | null;
  created_at: string;
  submitted_at: string | null;
  approved_at: string | null;
  approved_by: User | null;
  published_at: string | null;
  published_by: User | null;
}

export type DocType = "FM" | "FOM" | "WOM" | "MEL" | "BUL";

export interface Document {
  id: number;
  doc_id: string;
  title: string;
  doc_type: DocType;
  applicability: string;
  owner_department: string;
  format: "xml" | "pdf";
  owner_contact: User | null;
  tags: string[];
  review_cycle: string;
  next_review: string | null;
  ssi: boolean;
  /** False for a manual marked SSI while downloads of SSI manuals are off. */
  downloads_allowed: boolean;
  /** How pilot apps take a new revision (the publish priority); administrators set it. */
  pilot_download: PilotDownload;
  in_force: Revision | null;
  upcoming: Revision[];
  revisions: Revision[];
}

/** automatic: pilot apps download each new revision as soon as it is released to them. user: they list
 * it, and the pilot chooses when to download it. */
export type PilotDownload = "automatic" | "user";

export const PILOT_DOWNLOAD_LABEL: Record<PilotDownload, string> = { automatic: "Automatic", user: "User download" };

/** What each setting means for a pilot app, in one sentence. */
export const PILOT_DOWNLOAD_MEANING: Record<PilotDownload, string> = {
  automatic: "Pilot apps download each new revision as soon as it is released to them.",
  user: "Pilot apps list each new revision, and the pilot chooses when to download it.",
};

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  FM: "Flight manual",
  FOM: "Flight operations manual",
  WOM: "Worldwide operations manual",
  MEL: "Minimum equipment list",
  BUL: "Crew bulletin",
};

export const ROLE_LABEL: Record<Role, string> = {
  owner: "Document owner",
  reviewer: "Reviewer",
  approver: "Approver",
  admin: "Administrator",
  superadmin: "Super admin",
};
