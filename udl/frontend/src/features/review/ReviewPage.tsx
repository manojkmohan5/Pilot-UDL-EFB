/** /review/:revId: review one revision against its baseline. The changed topics come from the
 * compare engine; per topic, comments and an Add comment form; actions in the header with the
 * reason shown next to any that are not allowed. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../../app/api";
import { useMe } from "../../app/auth";
import { formatMoment } from "../../app/format";
import { isAdmin, type Revision } from "../../app/types";
import { ChangeRows, ChangeSummary, focusRow, TopicPanel } from "./Changes";
import { Dialog } from "../../app/Dialog";
import { authorName, STATE_WORDS } from "./labels";
import { usePageTitle } from "../../app/pageTitle";
import { reviewKeys, useComments, useCompare, useDecisions, useReviewRevision } from "./queries";
import type { Can, Comment, CompareRow, QueueItem } from "./types";

const MAX_TEXT = 4000;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong. Try again.";
}

function ActionButton({
  label,
  can,
  onClick,
  buttonRef,
  primary = false,
  busy = false,
}: {
  label: string;
  can: Can;
  onClick: () => void;
  buttonRef?: RefObject<HTMLButtonElement | null>;
  primary?: boolean;
  busy?: boolean;
}) {
  const whyId = useId();
  return (
    <div className="rv-action">
      <button
        ref={buttonRef}
        type="button"
        className={primary ? "btn btn-primary" : "btn"}
        disabled={!can.ok || busy}
        aria-describedby={can.ok ? undefined : whyId}
        onClick={onClick}
      >
        {label}
      </button>
      {!can.ok && (
        <span id={whyId} className="rv-why">
          {can.why}
        </span>
      )}
    </div>
  );
}

/** The note dialog behind Approve (note optional) and Request changes (note required). */
function DecisionDialog({
  open,
  title,
  submitLabel,
  noteRequired,
  hint,
  pending,
  serverError,
  onSubmit,
  onClose,
  returnFocus,
}: {
  open: boolean;
  title: string;
  submitLabel: string;
  noteRequired: boolean;
  hint: string;
  pending: boolean;
  serverError: string | null;
  onSubmit: (note: string) => void;
  onClose: () => void;
  returnFocus: RefObject<HTMLButtonElement | null>;
}) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const noteId = useId();
  const hintId = useId();
  const errorId = useId();
  const textarea = useRef<HTMLTextAreaElement>(null);

  // Every time the dialog opens it starts empty, also after a note was sent.
  useEffect(() => {
    if (open) {
      setNote("");
      setError(null);
    }
  }, [open]);

  const close = () => {
    setNote("");
    setError(null);
    onClose();
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (noteRequired && !note.trim()) {
      setError("Note is required: write what has to change before this revision can be approved.");
      textarea.current?.focus();
      return;
    }
    setError(null);
    onSubmit(note.trim());
  };

  const describedBy = [hintId, error ? errorId : null].filter(Boolean).join(" ");

  return (
    <Dialog open={open} title={title} onClose={close} returnFocus={returnFocus}>
      <form onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor={noteId}>Note{noteRequired ? " (required)" : " (optional)"}</label>
          <textarea
            id={noteId}
            ref={textarea}
            value={note}
            maxLength={MAX_TEXT}
            aria-required={noteRequired}
            aria-invalid={error ? true : undefined}
            aria-describedby={describedBy}
            onChange={(e) => setNote(e.target.value)}
          />
          <span id={hintId} className="hint">
            {hint}
          </span>
          {error && (
            <span id={errorId} className="error" role="alert">
              {error}
            </span>
          )}
        </div>
        {serverError && (
          <p className="form-error" role="alert">
            {serverError}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={close}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? "Saving…" : submitLabel}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function CommentList({ comments }: { comments: Comment[] }) {
  if (comments.length === 0) return <p className="muted">No comments on this topic yet.</p>;
  return (
    <ul className="rv-comment-list" aria-label="Comments on this topic">
      {comments.map((c) => (
        <li key={c.id} className="rv-comment">
          <span className="rv-comment-meta">
            <strong>{c.author?.name ?? "Unknown"}</strong>, {formatMoment(c.created_at)}
          </span>
          <p className="rv-comment-body">{c.body}</p>
        </li>
      ))}
    </ul>
  );
}

function CommentForm({ revId, nodeId, topicName, can, onAdded }: { revId: number; nodeId: string; topicName: string; can: Can; onAdded: (text: string) => void }) {
  const queryClient = useQueryClient();
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);
  const fieldId = useId();
  const errorId = useId();
  const textarea = useRef<HTMLTextAreaElement>(null);

  const add = useMutation({
    mutationFn: (text: string) => api<Comment>(`/api/review/revisions/${revId}/comments/`, { method: "POST", body: { node_id: nodeId, body: text } }),
    onSuccess: () => {
      setBody("");
      queryClient.invalidateQueries({ queryKey: reviewKeys.all });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      onAdded(`Comment added on ${topicName}.`);
    },
    onError: (err) => setError(errorText(err)),
  });

  if (!can.ok) return <p className="rv-why">{can.why}</p>;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!body.trim()) {
      setError("Comment is required: write the comment before adding it.");
      textarea.current?.focus();
      return;
    }
    setError(null);
    add.mutate(body.trim());
  };

  return (
    <form className="rv-comment-form" onSubmit={submit} noValidate>
      <div className="field">
        <label htmlFor={fieldId}>Add comment on {topicName}</label>
        <textarea
          id={fieldId}
          ref={textarea}
          value={body}
          maxLength={MAX_TEXT}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          onChange={(e) => setBody(e.target.value)}
        />
        {error && (
          <span id={errorId} className="error" role="alert">
            {error}
          </span>
        )}
      </div>
      <div>
        <button type="submit" className="btn" disabled={add.isPending}>
          {add.isPending ? "Adding…" : "Add comment"}
        </button>
      </div>
    </form>
  );
}

function Header({ item }: { item: QueueItem }) {
  return (
    <header className="page-head">
      <p className="eyebrow">
        Review · {item.doc_id}
      </p>
      <h1>
        {item.document_title} {item.label}
      </h1>
      <p className="rv-head-meta">
        <span className="state" data-state={item.state}>{item.state_label}</span>
        <span>Author: {authorName(item)}</span>
        <span>Submitted: {item.submitted_at ? formatMoment(item.submitted_at) : "not submitted"}</span>
        <span>
          {item.baseline
            ? `Compared with ${item.baseline.label}, ${STATE_WORDS[item.baseline.state] ?? item.baseline.state}`
            : "No earlier released revision to compare with"}
        </span>
      </p>
    </header>
  );
}

export function ReviewPage() {
  const { revId } = useParams();
  const id = Number(revId);
  const me = useMe();
  const role = me.data?.user?.role;
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const topic = params.get("topic");
  // The message after an action. `n` makes a repeated message a new node, so it is announced
  // again; `focus` moves keyboard focus to it (the pressed button may be gone).
  const [message, setMessage] = useState({ text: "", n: 0, error: false, focus: false });
  const say = (text: string, { error = false, focus = false } = {}) => setMessage((m) => ({ text, n: m.n + 1, error, focus }));
  const [dialog, setDialog] = useState<"approve" | "changes" | null>(null);
  const approveRef = useRef<HTMLButtonElement>(null);
  const changesRef = useRef<HTMLButtonElement>(null);
  const statusRef = useRef<HTMLParagraphElement>(null);

  const revision = useReviewRevision(id);
  const comments = useComments(id);
  const decisions = useDecisions(id);
  const base = revision.data?.baseline ?? null;
  const compare = useCompare(base ? base.id : null, base ? id : null);
  usePageTitle(revision.data ? `Review ${revision.data.doc_id} ${revision.data.label}` : "Review");

  // Runs after the commit that shows the message. A parent's effects run after its children's,
  // so this comes after the dialog has handed focus back to its opener, which may be about to go.
  useEffect(() => {
    if (message.focus) statusRef.current?.focus();
  }, [message]);

  const act = useMutation({
    mutationFn: ({ action, note }: { action: "submit" | "withdraw" | "approve" | "request-changes"; note?: string }) =>
      api<Revision>(`/api/review/revisions/${id}/${action}/`, { method: "POST", body: note !== undefined ? { note } : {} }),
    onSuccess: (rev, { action }) => {
      const what = { submit: "submitted for review", withdraw: "withdrawn to draft", approve: "approved", "request-changes": "sent back to the owner with your note" }[action];
      say(`${rev.doc_id} ${rev.label} ${what}. Status: ${rev.state_label}.`, { focus: true });
      setDialog(null);
      // The action stays pending until the page has the new state, so no button acts on old reasons.
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: reviewKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["documents"] }),
      ]);
    },
    // Approve and Request changes show their error inside the dialog; Submit and Withdraw here.
    onError: (err, { action }) => {
      if (action === "submit" || action === "withdraw") say(`Not done: ${errorText(err)}`, { error: true });
    },
  });

  if (!Number.isInteger(id)) return <p className="page-status" role="alert">This review address is not valid. Open a revision from the review queue.</p>;
  if (revision.isPending) return <p className="page-status" role="status">Loading the revision…</p>;
  // A failed refresh keeps the page; only a first load that failed replaces it.
  if (!revision.data) {
    const missing = revision.error instanceof ApiError && revision.error.status === 404;
    return (
      <p className="page-status" role="alert">
        {missing ? "There is no revision at this address." : `Could not load the revision: ${revision.error?.message}`}{" "}
        <Link to="/review">Back to the review queue</Link>
      </p>
    );
  }

  const item = revision.data;
  const ownerish = role === "owner" || isAdmin(role);
  const rows = (compare.data?.rows ?? []).filter((row) => row.kinds[0] !== "unchanged" && row.kinds[0] !== "renumbered");
  const allComments = comments.data ?? [];
  const commentsLoaded = comments.data !== undefined;
  const countFor = (row: CompareRow) => allComments.filter((c) => c.node_id === row.node_id).length;
  const selected = rows.find((row) => row.node_id === topic);
  const selectedSide = selected ? selected.b ?? selected.a : null;
  const topicName = selectedSide ? `${selectedSide.number} ${selectedSide.title}` : topic ?? "";
  const dialogError = act.isError && dialog ? errorText(act.error) : null;

  const openDialog = (which: "approve" | "changes") => {
    act.reset(); // an error from an earlier action does not belong in this dialog
    setDialog(which);
  };

  const select = (nodeId: string | null) => {
    const next = new URLSearchParams(params);
    if (nodeId) next.set("topic", nodeId);
    else next.delete("topic");
    setParams(next, { replace: true });
  };

  return (
    <div className="page">
      <p>
        <Link to="/review">Back to the review queue</Link>
      </p>
      <Header item={item} />

      {revision.isError && (
        <p className="banner" role="alert">
          Could not refresh this revision: {revision.error.message} The page shows what was loaded before.
        </p>
      )}

      <section className="panel" aria-label="Actions">
        <div className="panel-body rv-actions">
          {item.status === "review" && (
            <>
              <ActionButton label="Approve" primary can={item.can.review} buttonRef={approveRef} onClick={() => openDialog("approve")} />
              <ActionButton label="Request changes" can={item.can.review} buttonRef={changesRef} onClick={() => openDialog("changes")} />
            </>
          )}
          {item.status === "draft" && (ownerish || item.can.submit.ok) && (
            <ActionButton label="Submit for review" primary can={item.can.submit} busy={act.isPending} onClick={() => act.mutate({ action: "submit" })} />
          )}
          {item.status === "review" && (ownerish || item.can.withdraw.ok) && (
            <ActionButton label="Withdraw" can={item.can.withdraw} busy={act.isPending} onClick={() => act.mutate({ action: "withdraw" })} />
          )}
          {item.status === "approved" && <p>Approved. It waits for an approver to publish it with an effective date; nothing has reached pilots yet.</p>}
          {item.status === "released" && <p>Released. Nothing in a released revision changes; a correction is a new revision.</p>}
        </div>
        <p className="panel-body rv-status" role="status" tabIndex={-1} ref={statusRef}>
          {!message.error && message.text && <span key={message.n}>{message.text}</span>}
        </p>
        {message.error && (
          <p key={message.n} className="panel-body form-error" role="alert">
            {message.text}
          </p>
        )}
      </section>

      <DecisionDialog
        open={dialog === "approve"}
        title={`Approve ${item.doc_id} ${item.label}`}
        submitLabel="Approve"
        noteRequired={false}
        hint="Optional. Kept with the decision and in the audit trail."
        pending={act.isPending}
        serverError={dialog === "approve" ? dialogError : null}
        onSubmit={(note) => act.mutate({ action: "approve", note })}
        onClose={() => setDialog(null)}
        returnFocus={approveRef}
      />
      <DecisionDialog
        open={dialog === "changes"}
        title={`Request changes to ${item.doc_id} ${item.label}`}
        submitLabel="Send back to the owner"
        noteRequired
        hint="Say what has to change. The revision goes back to draft."
        pending={act.isPending}
        serverError={dialog === "changes" ? dialogError : null}
        onSubmit={(note) => act.mutate({ action: "request-changes", note })}
        onClose={() => setDialog(null)}
        returnFocus={changesRef}
      />

      {!base && <p className="banner">There is no earlier released revision to compare with, so there are no changes to list.</p>}
      {compare.isError && <p className="banner" role="alert">Could not compare: {compare.error.message}</p>}
      {compare.isPending && base && <p role="status">Comparing with {base.label}…</p>}

      {compare.data && (
        <>
          <section className="panel" aria-labelledby="rv-summary-heading">
            <div className="panel-head">
              <h2 id="rv-summary-heading" className="panel-title">
                What changed since {compare.data.from.label}
              </h2>
              <Link to={`/compare?doc=${encodeURIComponent(item.doc_id)}&from=${base?.id}&to=${item.id}`}>Open in Compare</Link>
            </div>
            <div className="panel-body">
              <ChangeSummary result={compare.data} />
            </div>
          </section>

          <section className="panel" aria-labelledby="rv-changed-heading">
            <div className="panel-head">
              <h2 id="rv-changed-heading" className="panel-title">
                Changed topics
              </h2>
              {commentsLoaded && (
                <span className="chip">
                  {allComments.length} {allComments.length === 1 ? "comment" : "comments"}
                </span>
              )}
            </div>
            <ChangeRows
              rows={rows}
              selected={topic}
              onSelect={(nodeId) => select(nodeId)}
              caption={`Changed topics in ${item.label}`}
              extra={{ header: "Comments", cell: (row) => (commentsLoaded ? countFor(row) : "—") }}
              empty={`No topics changed between ${compare.data.from.label} and ${item.label}.`}
            />
          </section>

          {topic && base && (
            <TopicPanel
              docId={item.doc_id}
              from={base.id}
              to={item.id}
              nodeId={topic}
              onClose={() => {
                select(null);
                focusRow(topic);
              }}
            >
              <section className="rv-comments" aria-label="Comments">
                <h3>Comments</h3>
                {commentsLoaded ? (
                  <CommentList comments={allComments.filter((c) => c.node_id === topic)} />
                ) : comments.isError ? (
                  <p role="alert">Could not load the comments: {comments.error.message}</p>
                ) : (
                  <p role="status">Loading comments…</p>
                )}
                {selected && !selected.b ? (
                  <p className="rv-why">
                    Comments belong to a topic of this revision, and this topic is removed in {item.label}. Put the
                    concern in the note of your decision instead.
                  </p>
                ) : (
                  <CommentForm key={topic} revId={item.id} nodeId={topic} topicName={topicName} can={item.can.comment} onAdded={(text) => say(text)} />
                )}
              </section>
            </TopicPanel>
          )}
        </>
      )}

      {decisions.isError && !decisions.data && (
        <p className="banner" role="alert">
          Could not load the review decisions: {decisions.error.message}
        </p>
      )}
      {(decisions.data?.length ?? 0) > 0 && (
        <section className="panel" aria-labelledby="rv-decisions-heading">
          <div className="panel-head">
            <h2 id="rv-decisions-heading" className="panel-title">
              Decisions
            </h2>
          </div>
          <ul className="panel-body rv-comment-list">
            {decisions.data?.map((d) => (
              <li key={d.id} className="rv-comment">
                <span className="rv-comment-meta">
                  <strong>{d.decision_label}</strong> by {d.by?.name ?? "Unknown"}, {formatMoment(d.at)}
                </span>
                {d.note && <p className="rv-comment-body">{d.note}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
