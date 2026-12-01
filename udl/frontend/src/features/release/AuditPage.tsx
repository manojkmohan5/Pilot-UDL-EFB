/** /audit: the append-only audit trail, filtered by document, action and person, 50 to a page. */
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "../../app/api";
import { useDocuments } from "../../app/Dashboard";
import { formatMoment } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { ROLE_LABEL, type User } from "../../app/types";
import { releaseKeys } from "./queries";
import type { AuditPage as AuditPageData, AuditRow } from "./types";

const PAGE_SIZE = 50;

/** Who did it: the person, else the machine core.audit.record() names in the detail ("... (via X)"
 * or "via X"), else the system (an import). */
export function who(row: AuditRow): string {
  if (row.actor) return `${row.actor.name} (${ROLE_LABEL[row.actor.role]})`;
  return /\(via (.+)\)$/.exec(row.detail)?.[1] ?? /^via (.+)$/.exec(row.detail)?.[1] ?? "System";
}

export function AuditPage() {
  usePageTitle("Audit trail");
  const [params, setParams] = useSearchParams();
  const doc = params.get("doc") ?? "";
  const action = params.get("action") ?? "";
  const actor = params.get("actor") ?? "";
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1); // "abc", "0" or "2.5" in the address

  const documents = useDocuments();
  const fixed = { staleTime: Infinity, refetchInterval: false as const }; // lists that do not change while a page is open
  const actions = useQuery({ queryKey: releaseKeys.actions, queryFn: ({ signal }) => api<string[]>("/api/release/audit/actions/", { signal }), ...fixed });
  const users = useQuery({ queryKey: releaseKeys.users, queryFn: ({ signal }) => api<User[]>("/api/users/", { signal }), ...fixed });
  const audit = useQuery({
    queryKey: releaseKeys.audit(doc, action, actor, page),
    queryFn: ({ signal }) => {
      const query = new URLSearchParams({ page: String(page) });
      if (doc) query.set("doc", doc);
      if (action) query.set("action", action);
      if (actor) query.set("actor", actor);
      return api<AuditPageData>(`/api/release/audit/?${query}`, { signal });
    },
    // Rows do not move under a reader: no polling here; the list refreshes when it is shown again.
    refetchInterval: false,
    // Keep the table while the next page of the same filters loads; never show old filters' rows.
    placeholderData: (previous, previousQuery) =>
      previousQuery && [2, 3, 4].every((i) => previousQuery.queryKey[i] === [doc, action, actor][i - 2]) ? previous : undefined,
  });
  const heading = useRef<HTMLHeadingElement>(null);
  const failed = audit.isError && !audit.data;
  useEffect(() => {
    // The table and its pager went with the failed load: continue from the entries heading.
    if (failed && document.activeElement === document.body) heading.current?.focus();
  }, [failed]);

  /** Change one filter (back to page 1) or the page, keeping the rest of the address. */
  const update = (changes: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        if (!("page" in changes)) next.delete("page");
        return next;
      },
      { replace: !("page" in changes) }, // Back steps through pages; filter changes do not pile up
    );

  const filtered = Boolean(doc || action || actor);
  const pages = audit.data ? Math.max(1, Math.ceil(audit.data.count / PAGE_SIZE)) : 1;

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Release</p>
        <h1>Audit trail</h1>
        <p className="lede">The audit trail is append-only. Entries can be filtered but never changed or removed.</p>
      </header>

      <section className="panel" aria-labelledby="audit-filters-heading">
        <div className="panel-head">
          <h2 id="audit-filters-heading">Filters</h2>
        </div>
        <p className="panel-body muted rl-hint">The entries below change as soon as you choose a filter.</p>
        <div className="panel-body rl-filters">
          <div className="field">
            <label htmlFor="audit-doc">Document</label>
            <select id="audit-doc" value={doc} onChange={(event) => update({ doc: event.target.value })}>
              <option value="">All documents</option>
              {documents.data?.map((d) => (
                <option key={d.doc_id} value={d.doc_id}>
                  {d.doc_id}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="audit-action">Action</label>
            <select id="audit-action" value={action} onChange={(event) => update({ action: event.target.value })}>
              <option value="">All actions</option>
              {actions.data?.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="audit-actor">Person</label>
            <select id="audit-actor" value={actor} onChange={(event) => update({ actor: event.target.value })}>
              <option value="">Everyone</option>
              {users.data?.map((u) => (
                <option key={u.id} value={String(u.id)}>
                  {u.name}
                </option>
              ))}
            </select>
          </div>
          {filtered && (
            <div className="rl-form-submit">
              <button
                type="button"
                className="btn"
                onClick={() => {
                  update({ doc: "", action: "", actor: "" });
                  document.getElementById("audit-doc")?.focus(); // this button is about to go
                }}
              >
                Clear filters
              </button>
            </div>
          )}
        </div>
      </section>

      <section className="panel" aria-labelledby="audit-heading">
        <div className="panel-head">
          <h2 id="audit-heading" tabIndex={-1} ref={heading}>
            Entries
          </h2>
        </div>
        <p role="status" className="panel-body rl-count">
          {audit.isPending
            ? "Loading the audit trail…"
            : audit.isPlaceholderData
              ? `Loading page ${page}…`
              : audit.data
              ? audit.data.count === 0
                ? "No entries match these filters."
                : `Page ${page} of ${pages} · ${audit.data.count.toLocaleString("en-US")} ${audit.data.count === 1 ? "entry" : "entries"}`
              : ""}
        </p>
        {audit.isError && (
          <div className="panel-body rl-stack">
            <p role="alert" className="form-error">
              {audit.data ? `Could not refresh the audit trail: ${audit.error.message}` : `Could not load the audit trail: ${audit.error.message}`}
            </p>
            {!audit.data && page > 1 && (
              <p>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    update({ page: "" });
                    heading.current?.focus(); // this button is about to go
                  }}
                >
                  Go to the first page
                </button>
              </p>
            )}
          </div>
        )}
        {audit.data && audit.data.count > 0 && (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Audit entries" aria-busy={audit.isPlaceholderData}>
            <table>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Who</th>
                  <th scope="col">Action</th>
                  <th scope="col">Document</th>
                  <th scope="col">Revision</th>
                  <th scope="col">Node</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {audit.data.results.map((row) => (
                  <tr key={row.id}>
                    <td className="rl-nowrap">{formatMoment(row.at)}</td>
                    <td>{who(row)}</td>
                    <td>{row.action}</td>
                    <td>{row.doc_id || "—"}</td>
                    <td>{row.revision_label ?? "—"}</td>
                    <td className="mono">{row.node_id || "—"}</td>
                    <td>{row.detail || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {audit.data && pages > 1 && (
          <nav className="panel-body rl-pager" aria-label="Audit trail pages">
            {/* aria-disabled, not disabled: the button keeps keyboard focus on the first or last page */}
            <button type="button" className="btn btn-sm" aria-disabled={page <= 1} onClick={() => page > 1 && update({ page: String(page - 1) })}>
              Previous page
            </button>
            <button type="button" className="btn btn-sm" aria-disabled={page >= pages} onClick={() => page < pages && update({ page: String(page + 1) })}>
              Next page
            </button>
          </nav>
        )}
      </section>
    </div>
  );
}
