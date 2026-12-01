/** What a panel shows for a query: loading, a first load that failed, or the data. A refresh that
 * fails (every query refetches every 30 seconds) keeps the data on screen with a note above it, so
 * a table never turns into an error and the control someone is on stays where it is. */
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

export function Loaded<T>({ query, what, children }: { query: UseQueryResult<T>; what: string; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) {
    return (
      <>
        {query.isError && (
          <p role="alert" className="panel-body form-error">
            Could not refresh {what}: {query.error?.message} This shows what was loaded before.
          </p>
        )}
        {children(query.data)}
      </>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" className="panel-body form-error">
        Could not load {what}: {query.error?.message}
      </p>
    );
  }
  return <p className="panel-body muted">Loading {what}…</p>;
}
