/**
 * Revision status worked out on the device, for when the library comes from
 * the saved copy and the server cannot be asked.
 *
 * Same rule and clock as the server (backend/documents/revision_status.py):
 * effective dates change at midnight America/Chicago (Team A integration
 * specification v1.0, sections 5.2 and 6). A revision whose effective date is
 * after today (Chicago) is upcoming; of the rest, the one with the latest effective date (then the
 * highest number) is current, and the others are superseded. So a saved
 * revision that reaches its effective date while the iPad is offline becomes
 * current, and the one it replaces is marked superseded.
 */
import type { DocumentLibraryResponse, DocumentRevision, RevisionStatus } from "../types/api";

export const REVISION_TIME_ZONE = "America/Chicago";

/** Today's date (YYYY-MM-DD) where effective dates change. */
export function revisionToday(now: Date = new Date()): string {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: REVISION_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

export function deriveStatuses(
  revisions: Pick<DocumentRevision, "revision" | "effectiveDate">[],
  today: string,
): Map<number, RevisionStatus> {
  const effective = revisions.filter((entry) => entry.effectiveDate <= today);
  const current = effective.reduce<(typeof revisions)[number] | undefined>(
    (best, entry) =>
      !best ||
      entry.effectiveDate > best.effectiveDate ||
      (entry.effectiveDate === best.effectiveDate && entry.revision > best.revision)
        ? entry
        : best,
    undefined,
  );
  return new Map(
    revisions.map((entry) => [
      entry.revision,
      entry.effectiveDate > today ? "upcoming" : entry === current ? "current" : "superseded",
    ]),
  );
}

/** The saved library with every status recomputed for today. */
export function withStatusesFor(
  library: DocumentLibraryResponse,
  today: string = revisionToday(),
): DocumentLibraryResponse {
  return {
    ...library,
    documents: library.documents.map((document) => {
      const statuses = deriveStatuses(document.availableRevisions, today);
      return {
        ...document,
        availableRevisions: document.availableRevisions.map((entry) => ({
          ...entry,
          status: statuses.get(entry.revision) ?? entry.status,
        })),
      };
    }),
  };
}

/** The revisions a pilot keeps on the iPad: the one in force and the upcoming ones. */
export function revisionsToKeep(library: DocumentLibraryResponse): { docId: string; revision: DocumentRevision }[] {
  return library.documents.flatMap((document) =>
    document.availableRevisions
      .filter((entry) => entry.status === "current" || entry.status === "upcoming")
      .map((revision) => ({ docId: document.id, revision })),
  );
}
