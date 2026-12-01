import type { ReactNode } from "react";
import type { RevisionStatus } from "../types/api";
import { RevisionStatusChip } from "./RevisionSelector";
import { formatDate } from "../utils/formatDate";

/** Topic number and title, with the revision details underneath. */
export function TopicHeader({
  number,
  title,
  id,
  targeted = false,
  revisionDate,
  effectiveDate,
  revisionSelector,
  status,
  ssi = false,
  children,
}: {
  number?: string;
  title: string;
  id?: string;
  targeted?: boolean;
  revisionDate: string;
  effectiveDate: string;
  revisionSelector: ReactNode;
  /** Status of the revision on screen, shown once beside the revision number. */
  status?: RevisionStatus;
  /** The admin portal marked this topic Sensitive Security Information. */
  ssi?: boolean;
  children?: ReactNode;
}) {
  return (
    <div className="document-heading">
      <h1 className={targeted ? "content-block--targeted" : undefined} id={id}>
        {number && <span className="topic-number">{number}</span>}{" "}
        {title}
      </h1>
      {ssi && (
        <p className="ssi-marking" role="note">
          <strong>SSI</strong> Sensitive security information. Handle and share only as your procedures allow.
        </p>
      )}
      <div className="revision-details">
        {revisionSelector}
        {status && <RevisionStatusChip status={status} />}
        <span>
          <span className="meta-label">Revision date</span>{" "}
          <time dateTime={revisionDate}>{formatDate(revisionDate)}</time>
        </span>
        <span>
          <span className="meta-label">Effective date</span>{" "}
          <time dateTime={effectiveDate}>{formatDate(effectiveDate)}</time>
        </span>
      </div>
      {children}
    </div>
  );
}
