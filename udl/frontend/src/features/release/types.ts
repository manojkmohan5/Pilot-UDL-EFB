/** Shapes of the WS4 API. /api/release/ (our screens) uses snake_case; /api/public/ (pilot apps)
 * uses camelCase exactly as docs/shared-content-format.md fixes it. */
import type { PilotDownload, Revision, RevisionState, Role } from "../../app/types";

export interface Decision {
  ok: boolean;
  why: string;
}

export interface ReleaseRef {
  id: number;
  number: number;
  label: string;
  effective_date: string;
}

/** GET /api/release/approved/: `today` is the server's date, which decides scheduled or in force. */
export interface ApprovedList {
  today: string;
  revisions: Approved[];
  /** How the server names a revision from its effective date (settings.REVISION_LABEL_FORMAT). */
  label_format: string;
}

export interface Approved extends Revision {
  title: string;
  publish: Decision;
  /** The latest effective date of the document's earlier releases. A revision is named by its
   * effective date, so the new one must come after it. */
  previous_effective_date: string | null;
  /** The day after previous_effective_date: the earliest date accepted. */
  earliest_effective_date: string | null;
  releases: ReleaseRef[];
}

/** GET /api/release/releases/ */
export interface Release extends Revision {
  title: string;
  delivery: { delivered: number; consumers: number };
  package_url: string;
  /** False for a manual marked SSI while downloads of SSI manuals are off. */
  downloads_allowed: boolean;
}

/** GET /api/release/effective/ */
export interface Effective {
  document: { id: number; doc_id: string; title: string; doc_type: string; format: "xml" | "pdf" };
  on: string;
  in_force: Revision | null;
  upcoming: Revision[];
}

/** A package released to a consumer: one released revision. */
export interface ConsumerPackage {
  revision: number;
  doc_id: string;
  label: string;
  released_at: string;
  delivered_at: string | null;
  /** automatic: the app downloads it by itself; user: it waits for the pilot to choose it. */
  download: PilotDownload;
}

export interface Consumer {
  id: number;
  name: string;
  is_active: boolean;
  created_at: string;
  created_by: string | null;
  last_used_at: string | null;
  /** The first 8 hex digits of its key's SHA-256 ("3F9A 12C0"), never the key. Pilot EFB shows the same. */
  fingerprint: string;
  /** Its key was sent to the Pilot EFB paired with this server: still waiting there, or collected. */
  handoff: { state: "waiting" | "collected"; at: string } | null;
  deliveries: number;
  packages: ConsumerPackage[];
}

/** GET /api/release/consumers/ */
export interface Consumers {
  consumers: Consumer[];
  manage: Decision;
  /** This server is paired with a Pilot EFB, so a new consumer's key can be sent to it. */
  handoff_available?: boolean;
}

/** POST /api/release/consumers/: the token is in this response only. */
export interface NewConsumer extends Consumer {
  token: string;
}

export interface Cell {
  consumer: number;
  /** Released to this consumer by an administrator; only then can it be delivered. */
  released: boolean;
  delivered_at: string | null;
  ahead: boolean;
}

/** GET /api/release/distribution/ */
export interface Distribution {
  consumers: { id: number; name: string; is_active: boolean }[];
  releases: (Revision & { title: string; download: PilotDownload; deliveries: Cell[] })[];
}

/** GET /api/public/events/ */
export interface PublishEvent {
  id: string;
  at: string;
  type: "published" | "scheduled" | "in_force";
  docId: string;
  revision: number;
  label: string;
  effectiveDate: string;
  manifest: string;
  package: string;
}

export interface Events {
  events: PublishEvent[];
  next: string;
}

/** One package on the EFB pickup page (POST /api/release/pickup/). */
export interface PickupPackage {
  revision: number;
  doc_id: string;
  title: string;
  number: number;
  label: string;
  effective_date: string;
  released_at: string;
  delivered_at: string | null;
  /** Where its package is in the consumer's outbox on the server; null until it is picked up. */
  file: string | null;
  size: number | null;
  package_url: string;
  downloads_allowed: boolean;
  /** automatic: Pick up packages takes it; user: it waits until it is picked up as the pilot's choice. */
  download: PilotDownload;
  /** Why it could not be picked up; empty when nothing is wrong. */
  problem: string;
}

/** POST /api/release/pickup/. With `pick_up`, `delivered` counts the new deliveries. */
export interface Pickup {
  consumer: { id: number; name: string };
  folder: string;
  packages: PickupPackage[];
  /** User-download packages not picked up yet. */
  waiting: number;
  delivered?: number;
}

/** GET /api/public/resolve/ */
export interface Resolution {
  revision: { id: number; number: number; label: string; state: RevisionState; effectiveDate: string };
  node: {
    kind: string;
    nodeId: string;
    number: string;
    title: string;
    topic: { nodeId: string; number: string; title: string } | null;
    pdfPage: number | null;
    block: { kind: string; text: string } | null;
  };
  url: string;
}

/** GET /api/public/annotations/classify/ */
export interface Classification {
  case: string;
  guidance: string;
}

/** GET /api/release/samples/: the client's files, as they wrote them. */
export interface Samples {
  deep_links: { links: { docId: string; nodeId: string; expectedNumber: string; expectedTitle: string }[] };
  annotation_cases: { docId: string; from: string; to: string; cases: { case: string; anchorNodeId: string; expected: string }[] };
}

export interface AuditRow {
  id: number;
  at: string;
  actor: { id: number; name: string; role: Role } | null;
  action: string;
  doc_id: string;
  revision_number: number | null;
  /** The revision's current name (its effective date), or "Rev n" if it no longer exists. */
  revision_label: string | null;
  node_id: string;
  detail: string;
}

/** GET /api/release/audit/ */
export interface AuditPage {
  count: number;
  next: string | null;
  previous: string | null;
  results: AuditRow[];
}
