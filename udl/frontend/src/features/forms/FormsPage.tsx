/** /forms: the forms to fill in, and /forms/inbox: what was sent to you and what you sent. */
import { Link, useLocation } from "react-router-dom";

import { formatMoment } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { names, useForms, useInbox } from "./queries";
import type { Submission } from "./types";

export function FormsPage() {
  usePageTitle("Forms");
  const list = useForms();
  const inbox = useInbox();
  const saved = (useLocation().state as { message?: string } | null)?.message;
  const unread = inbox.data?.unread ?? 0;
  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">Work</p>
        <h1>Forms</h1>
        <p className="lede">Fill in a form and send it to the people it names. Forms sent to you arrive in your inbox.</p>
      </header>
      {saved && (
        <p role="status" className="ok">
          {saved}
        </p>
      )}
      <div className="actions">
        <Link className="btn" to="/forms/inbox">
          Inbox{unread ? ` (${unread} new)` : ""}
        </Link>
        {list.data?.can_create.ok && (
          <Link className="btn btn-primary" to="/forms/new">
            New form
          </Link>
        )}
      </div>
      <section className="panel" aria-labelledby="forms-heading">
        <div className="panel-head">
          <h2 id="forms-heading" className="panel-title">
            Forms to fill in
          </h2>
        </div>
        {list.isPending && <p className="panel-body">Loading the forms…</p>}
        {list.isError && !list.data && (
          <p role="alert" className="panel-body form-error">
            Could not load the forms: {list.error.message}
          </p>
        )}
        {list.data && list.data.forms.length === 0 && (
          <p className="panel-body muted">
            No forms yet.{list.data.can_create.ok ? " Create one with New form." : " Document owners and administrators create forms."}
          </p>
        )}
        {list.data && list.data.forms.length > 0 && (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Forms">
            <table>
              <thead>
                <tr>
                  <th scope="col">Form</th>
                  <th scope="col">Manual</th>
                  <th scope="col">Sent to</th>
                  <th scope="col">State</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {list.data.forms.map((form) => (
                  <tr key={form.id}>
                    <th scope="row">
                      {form.title}
                      {form.description && <span className="block muted">{form.description}</span>}
                    </th>
                    <td>{form.document ? <Link to={`/library/${encodeURIComponent(form.document.doc_id)}`}>{form.document.doc_id}</Link> : "—"}</td>
                    <td>{names(form.recipients)}</td>
                    <td>{form.is_open ? "Open" : "Closed"}</td>
                    <td>
                      {form.can.fill.ok && (
                        <Link className="btn btn-sm" to={`/forms/${form.id}`}>
                          Fill in <span className="sr-only">{form.title}</span>
                        </Link>
                      )}{" "}
                      {form.can.edit.ok && (
                        <Link className="btn btn-sm" to={`/forms/${form.id}/edit`}>
                          Edit <span className="sr-only">{form.title}</span>
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function status(s: Submission): string {
  if (s.handled) return `Handled by ${s.handled.by ?? "someone"}`;
  return s.read === false ? "New" : s.read === null ? "Not handled yet" : "Read";
}

function SubmissionTable({ rows, label, who }: { rows: Submission[]; label: string; who: "from" | "to" }) {
  if (rows.length === 0) return <p className="panel-body muted">None yet.</p>;
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={label}>
      <table>
        <thead>
          <tr>
            <th scope="col">Form</th>
            <th scope="col">{who === "from" ? "From" : "To"}</th>
            <th scope="col">Sent</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id}>
              <th scope="row">
                <Link to={`/forms/submissions/${s.id}`}>{s.form_title}</Link>
              </th>
              <td>{who === "from" ? `${s.submitted_by}${s.via ? `, via ${s.via}` : ""}` : names(s.recipients)}</td>
              <td>{formatMoment(s.submitted_at)}</td>
              <td className={s.read === false ? "fm-new" : undefined}>{status(s)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function InboxPage() {
  usePageTitle("Forms inbox");
  const inbox = useInbox();
  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">
          <Link to="/forms">Forms</Link>
        </p>
        <h1>Inbox</h1>
        <p className="lede" role="status">
          {inbox.data ? (inbox.data.unread ? `${inbox.data.unread} new ${inbox.data.unread === 1 ? "form" : "forms"} sent to you.` : "Nothing new.") : ""}
        </p>
      </header>
      {inbox.isError && !inbox.data && (
        <p role="alert" className="form-error">
          Could not load your inbox: {inbox.error.message}
        </p>
      )}
      {inbox.isPending && <p>Loading your inbox…</p>}
      {inbox.data && (
        <>
          <section className="panel" aria-labelledby="received-heading">
            <div className="panel-head">
              <h2 id="received-heading" className="panel-title">
                Sent to you
              </h2>
            </div>
            <SubmissionTable rows={inbox.data.received} label="Forms sent to you" who="from" />
          </section>
          <section className="panel" aria-labelledby="sent-heading">
            <div className="panel-head">
              <h2 id="sent-heading" className="panel-title">
                Sent by you
              </h2>
            </div>
            <SubmissionTable rows={inbox.data.sent} label="Forms sent by you" who="to" />
          </section>
        </>
      )}
    </div>
  );
}
