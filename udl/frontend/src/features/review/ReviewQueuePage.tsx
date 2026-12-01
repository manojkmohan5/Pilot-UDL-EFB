/** /review: what is waiting for review, the signed-in person's drafts, and what is approved and
 * waiting to be published. */
import { Link } from "react-router-dom";

import { formatMoment } from "../../app/format";
import { authorName, STATE_WORDS } from "./labels";
import { usePageTitle } from "../../app/pageTitle";
import { useQueue } from "./queries";
import type { QueueItem } from "./types";

function QueueTable({ id, title, empty, items }: { id: string; title: string; empty: string; items: QueueItem[] }) {
  return (
    <section className="panel" aria-labelledby={id}>
      <div className="panel-head">
        <h2 id={id} className="panel-title">
          {title}
        </h2>
        <span className="chip">{items.length}</span>
      </div>
      {items.length === 0 ? (
        <p className="panel-body muted">{empty}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Revision</th>
                <th scope="col">Document</th>
                <th scope="col">Author</th>
                <th scope="col">Submitted</th>
                <th scope="col">Baseline</th>
                <th scope="col">Comments</th>
                <th scope="col">
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <th scope="row">
                    {item.doc_id} {item.label}
                    <span className="block muted">Proposed date · {item.state_label}</span>
                  </th>
                  <td>{item.document_title}</td>
                  <td>{authorName(item)}</td>
                  <td>{item.submitted_at ? formatMoment(item.submitted_at) : "—"}</td>
                  <td>{item.baseline ? `${item.baseline.label}, ${STATE_WORDS[item.baseline.state] ?? item.baseline.state}` : "None"}</td>
                  <td>{item.comment_count}</td>
                  <td>
                    <Link to={`/review/${item.id}`} aria-label={`Open ${item.doc_id} ${item.label}`}>
                      Open
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function ReviewQueuePage() {
  usePageTitle("Review queue");
  const queue = useQueue();

  if (queue.isPending) return <p className="page-status" role="status">Loading the review queue…</p>;
  // A failed refresh keeps the lists on screen; only a first load that failed replaces the page.
  if (!queue.data) return <p className="page-status" role="alert">Could not load the review queue: {queue.error?.message}</p>;

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Compare and review</p>
        <h1>Review queue</h1>
        <p className="lede">
          Every revision is reviewed by someone other than its author. Approval does not release anything: an approved
          revision waits for an approver to publish it with an effective date.
        </p>
      </header>
      {queue.isError && (
        <p className="banner" role="alert">
          Could not refresh the review queue: {queue.error.message} The lists show what was loaded before.
        </p>
      )}
      <QueueTable id="rv-in-review" title="In review" empty="Nothing is waiting for review." items={queue.data.in_review} />
      <QueueTable id="rv-my-drafts" title="My drafts" empty="You have no drafts of documents you own." items={queue.data.my_drafts} />
      <QueueTable
        id="rv-approved"
        title="Approved and waiting to publish"
        empty="No approved revisions are waiting to be published."
        items={queue.data.approved}
      />
    </div>
  );
}
