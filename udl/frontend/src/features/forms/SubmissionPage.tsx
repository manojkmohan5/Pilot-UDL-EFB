/** /forms/submissions/:id: one form that was sent, as its sender or a recipient sees it. A recipient
 * opening it marks it read; a recipient can mark it handled, once, with a note. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { api } from "../../app/api";
import { formatDay, formatMoment } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { errorsOf, formsKeys, names, useSubmission } from "./queries";
import type { Answer, FormField, Submission } from "./types";

function shown(field: FormField, value: Answer | undefined): string {
  if (value === undefined || value === "") return "Not answered";
  if (field.kind === "yes_no") return value ? "Yes" : "No";
  if (field.kind === "date" && typeof value === "string") return formatDay(value);
  return String(value);
}

export function SubmissionPage() {
  const { id } = useParams();
  const sub = useSubmission(id);
  usePageTitle(sub.data?.form_title ?? "Form");
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const [message, setMessage] = useState({ text: "", ok: true, n: 0 });
  const statusHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    // opening it marked it read: the menu's count and the inbox change
    if (sub.data) void queryClient.invalidateQueries({ queryKey: formsKeys.unread });
  }, [sub.data, queryClient]);

  const handle = useMutation({
    mutationFn: () => api<Submission>(`/api/forms/submissions/${id}/handle/`, { method: "POST", body: { note: note.trim() } }),
    onSuccess: (data) => {
      queryClient.setQueryData(formsKeys.submission(id ?? ""), data);
      void queryClient.invalidateQueries({ queryKey: formsKeys.inbox });
      setMessage((m) => ({ text: "Marked handled. The sender and the other recipients see it.", ok: true, n: m.n + 1 }));
      window.requestAnimationFrame(() => statusHeading.current?.focus()); // the button that had focus is gone
    },
    onError: (e) => setMessage((m) => ({ text: `Not marked handled. ${errorsOf(e).note?.[0] ?? e.message}`, ok: false, n: m.n + 1 })),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!handle.isPending) handle.mutate();
  };

  if (sub.isPending) return <p className="page-status" role="status">Loading the form…</p>;
  if (!sub.data) return <p className="page-status" role="alert">{sub.error?.message} <Link to="/forms/inbox">Back to the inbox</Link></p>;
  const s = sub.data;
  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">
          <Link to="/forms/inbox">Forms inbox</Link>
        </p>
        <h1>{s.form_title}</h1>
        <p className="lede">
          From {s.submitted_by}
          {s.via ? `, sent by the pilot app ${s.via}` : ""} on {formatMoment(s.submitted_at)} to {names(s.recipients)}.
        </p>
      </header>
      <section className="panel" aria-labelledby="answers-heading">
        <div className="panel-head">
          <h2 id="answers-heading" className="panel-title">
            Answers
          </h2>
        </div>
        <dl className="panel-body fm-answers">
          {(s.fields ?? []).map((field) => (
            <div key={field.id}>
              <dt>{field.label}</dt>
              <dd className="fm-answer">{shown(field, s.answers?.[field.id])}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section className="panel panel-body stack" aria-labelledby="status-heading">
        <h2 id="status-heading" className="panel-title" tabIndex={-1} ref={statusHeading}>
          Status
        </h2>
        {s.handled ? (
          <p>
            Handled by {s.handled.by ?? "someone"} on {formatMoment(s.handled.at)}.{s.handled.note && <> Note: {s.handled.note}</>}
          </p>
        ) : (
          <p>Not handled yet.</p>
        )}
        <p role="status" className={message.ok ? "ok" : undefined}>
          {message.ok && message.text && <span key={message.n}>{message.text}</span>}
        </p>
        {!message.ok && (
          <p key={message.n} role="alert" className="form-error">
            {message.text}
          </p>
        )}
        {s.can.handle.ok && (
          <form className="stack" onSubmit={submit} noValidate>
            <div className="field">
              <label htmlFor="fm-note">Note (optional)</label>
              <textarea id="fm-note" rows={3} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} aria-describedby="fm-note-hint" />
              <span className="hint" id="fm-note-hint">
                What was done. The sender and the other recipients see it.
              </span>
            </div>
            <div className="actions">
              <button type="submit" className="btn btn-primary" aria-disabled={handle.isPending}>
                {handle.isPending ? "Saving…" : "Mark handled"}
              </button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
}
