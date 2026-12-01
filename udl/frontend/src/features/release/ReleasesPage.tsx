/** /releases: publish approved revisions, the releases with their packages, the effective-date tool. */
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type RefObject } from "react";

import { api } from "../../app/api";
import { Dialog } from "../../app/Dialog";
import { formatDay, formatMoment, revisionName } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { SOURCE_LABEL, type Revision } from "../../app/types";
import { Loaded } from "../../app/Loaded";
import { fieldError, isDay, isoDay, nextProblem, releaseKeys, useRefresh, type Problem } from "./queries";
import type { Approved, ApprovedList, Effective, Release, ReleaseRef } from "./types";

function dayBefore(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return isoDay(new Date(y, m - 1, d - 1));
}

/** The release in force on `day`: the latest effective date on or before it, as the server decides. */
export function inForceOn(releases: ReleaseRef[], day: string): ReleaseRef | null {
  let best: ReleaseRef | null = null;
  for (const r of releases) {
    if (r.effective_date > day) continue;
    if (!best || r.effective_date > best.effective_date || (r.effective_date === best.effective_date && r.number > best.number)) best = r;
  }
  return best;
}

/** What publishing `rev` with effective date `day` does, in one or two sentences. `today` is the
 * server's date: it decides whether the revision is scheduled or in force at once. A revision is
 * named by its effective date, so the sentence says the name it will have (`format`, the server's). */
export function consequence(rev: Approved, day: string, today: string, format?: string): string {
  if (!isDay(day)) return "Choose the date the revision takes effect.";
  const previous = rev.previous_effective_date;
  if (previous && day <= previous) {
    return `It cannot take effect on or before ${revisionName(previous, format)}, the effective date of the revision before it. Choose a later date.`;
  }
  const name = revisionName(day, format);
  if (day > today) {
    const stays = inForceOn(rev.releases, dayBefore(day));
    return stays
      ? `It will be the ${name} revision, scheduled. The ${stays.label} revision stays in force until then.`
      : `It will be the ${name} revision, scheduled. No revision is in force until then.`;
  }
  const live = inForceOn(rev.releases, today);
  const when = day === today ? "from today" : "at once";
  return `It will be the ${name} revision, in force ${when}.${live ? ` The ${live.label} revision becomes superseded.` : ""}`;
}

function useApproved() {
  return useQuery({ queryKey: releaseKeys.approved, queryFn: ({ signal }) => api<ApprovedList>("/api/release/approved/", { signal }) });
}

function PublishForm({
  target,
  today,
  format,
  busy,
  onCancel,
  onPublished,
}: {
  target: Approved;
  today: string;
  /** The server's revision name format; the default when the list did not say. */
  format?: string;
  busy: RefObject<boolean>;
  onCancel: () => void;
  onPublished: (message: string) => void;
}) {
  const [day, setDay] = useState(today);
  const [problem, setProblem] = useState<Problem | null>(null);
  const refresh = useRefresh();
  const ids = { day: useId(), sentence: useId(), error: useId() };
  const publish = useMutation({
    mutationFn: () => api<Revision>(`/api/release/revisions/${target.id}/publish/`, { method: "POST", body: { effective_date: day } }),
    onSuccess: (rev) => {
      refresh();
      onPublished(
        rev.state === "scheduled"
          ? `Published ${rev.doc_id} ${rev.label}. It is scheduled and takes effect that day.`
          : `Published ${rev.doc_id} ${rev.label}. It is in force.`,
      );
    },
    onError: (e) => {
      const text = fieldError(e, "effective_date");
      setProblem((p) => nextProblem(p, text ?? `Could not publish: ${e.message}`, text !== null));
    },
  });
  useEffect(() => {
    busy.current = publish.isPending; // the dialog stays open until the answer is in
  }, [busy, publish.isPending]);

  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (publish.isPending) return;
        if (!isDay(day)) {
          setProblem((p) => nextProblem(p, "Effective date: enter the whole date, month, day and year.", true));
          document.getElementById(ids.day)?.focus();
          return;
        }
        publish.mutate();
      }}
    >
      <div className="field">
        <label htmlFor={ids.day}>Effective date</label>
        <input
          id={ids.day}
          type="date"
          value={day}
          min={target.earliest_effective_date ?? undefined}
          readOnly={publish.isPending}
          aria-describedby={problem?.field ? `${ids.sentence} ${ids.error}` : ids.sentence}
          aria-invalid={problem?.field ? true : undefined}
          onChange={(event) => {
            setDay(event.target.value);
            setProblem(null);
          }}
        />
      </div>
      <p id={ids.sentence} aria-live="polite">
        {consequence(target, day, today, format)}
      </p>
      {problem && (
        <p key={problem.n} id={ids.error} role="alert" className="form-error">
          {problem.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn" aria-disabled={publish.isPending} onClick={() => !publish.isPending && onCancel()}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={publish.isPending}>
          {publish.isPending ? "Publishing…" : isDay(day) ? `Publish as ${revisionName(day, format)}` : "Publish"}
        </button>
      </div>
    </form>
  );
}

function ApprovedPanel() {
  const approved = useApproved();
  const [target, setTarget] = useState<Approved | null>(null);
  const [message, setMessage] = useState("");
  const returnFocus = useRef<HTMLElement | null>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const busy = useRef(false);
  const close = () => {
    if (!busy.current) setTarget(null);
  };

  return (
    <section className="panel" aria-labelledby="approved-heading">
      <div className="panel-head">
        <h2 id="approved-heading">Approved, ready to publish</h2>
      </div>
      <p ref={status} role="status" tabIndex={-1} className="rl-status ok">
        {message}
      </p>
      <Loaded query={approved} what="the approved revisions">
        {({ revisions }) =>
          revisions.length === 0 ? (
            <p className="panel-body muted">No revision is approved and waiting to be published.</p>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Approved revisions">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Document</th>
                    <th scope="col">Revision</th>
                    <th scope="col">Author</th>
                    <th scope="col">Approved by</th>
                    <th scope="col">Publish</th>
                  </tr>
                </thead>
                <tbody>
                  {revisions.map((rev) => (
                    <tr key={rev.id}>
                      <th scope="row">
                        {rev.doc_id} <span className="block muted">{rev.title}</span>
                      </th>
                      <td>
                        {rev.label}
                        <span className="block muted">proposed date</span>
                      </td>
                      <td>{rev.author?.name ?? "—"}</td>
                      <td>
                        {rev.approved_by?.name ?? "—"}
                        {rev.approved_at && <span className="block muted">{formatMoment(rev.approved_at)}</span>}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={!rev.publish.ok}
                          aria-describedby={rev.publish.ok ? undefined : `publish-why-${rev.id}`}
                          onClick={(event) => {
                            returnFocus.current = event.currentTarget;
                            setMessage("");
                            setTarget(rev);
                          }}
                        >
                          Publish <span className="sr-only">{rev.doc_id} {rev.label}</span>
                        </button>
                        {!rev.publish.ok && (
                          <p id={`publish-why-${rev.id}`} className="rl-why">
                            {rev.publish.why}
                          </p>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
      <Dialog open={target !== null} title={target ? `Publish ${target.doc_id} (proposed ${target.label})` : ""} onClose={close} returnFocus={returnFocus}>
        {target && (
          <PublishForm
            key={target.id}
            target={target}
            today={approved.data?.today ?? isoDay()}
            format={approved.data?.label_format}
            busy={busy}
            onCancel={close}
            onPublished={(text) => {
              busy.current = false;
              setMessage(text);
              returnFocus.current = status.current; // the Publish button leaves with its row
              setTarget(null);
            }}
          />
        )}
      </Dialog>
    </section>
  );
}

function ReleasesPanel() {
  const releases = useQuery({ queryKey: releaseKeys.releases, queryFn: ({ signal }) => api<Release[]>("/api/release/releases/", { signal }) });
  return (
    <section className="panel" aria-labelledby="releases-heading">
      <div className="panel-head">
        <h2 id="releases-heading">Releases</h2>
      </div>
      <Loaded query={releases} what="the releases">
        {(rows) => (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Released revisions">
            <table>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Revision</th>
                  <th scope="col">State</th>
                  <th scope="col">Revision date</th>
                  <th scope="col">Published</th>
                  <th scope="col">Delivered</th>
                  <th scope="col">Package</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((rev) => (
                  <tr key={rev.id}>
                    <th scope="row">
                      {rev.doc_id} <span className="block muted">{rev.title}</span>
                    </th>
                    <td>
                      {rev.label}
                      {rev.issue && <span className="block muted">{rev.issue}</span>}
                    </td>
                    <td>
                      <span className="state" data-state={rev.state}>{rev.state_label}</span>
                    </td>
                    <td>{rev.revision_date_differs ? formatDay(rev.revision_date) : <span className="muted">Same as effective</span>}</td>
                    <td>
                      {rev.published_by ? (
                        <>
                          {rev.published_by.name}
                          <span className="block muted">{formatMoment(rev.published_at)}</span>
                        </>
                      ) : (
                        <span className="muted">Loaded released ({SOURCE_LABEL[rev.source]})</span>
                      )}
                    </td>
                    <td>{rev.delivery.consumers ? `${rev.delivery.delivered} of ${rev.delivery.consumers}` : "Not released to a consumer"}</td>
                    <td>
                      {rev.downloads_allowed ? (
                        <a href={rev.package_url} download>
                          Download package <span className="sr-only">of {rev.doc_id} {rev.label}</span>
                        </a>
                      ) : (
                        <span className="muted">Downloads are off for SSI manuals.</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
    </section>
  );
}

function EffectivePanel({ today }: { today: string }) {
  const [typed, setTyped] = useState(today); // what the date field holds
  const [day, setDay] = useState(today); // the last whole date, the one the table answers for
  const [problem, setProblem] = useState(false);
  const [changed, setChanged] = useState(false);
  const effective = useQuery({
    queryKey: releaseKeys.effective(day),
    queryFn: ({ signal }) => api<Effective[]>(`/api/release/effective/?on=${day}`, { signal }),
    placeholderData: (previous) => previous, // keep the table while the next date loads
  });

  return (
    <section className="panel" aria-labelledby="effective-heading">
      <div className="panel-head">
        <h2 id="effective-heading">Effective-date tool</h2>
      </div>
      <div className="panel-body">
        <div className="field rl-date">
          <label htmlFor="effective-on">Date</label>
          <input
            id="effective-on"
            type="date"
            value={typed}
            aria-describedby={problem ? "effective-hint effective-problem" : "effective-hint"}
            aria-invalid={problem ? true : undefined}
            onChange={(event) => {
              const value = event.target.value;
              setTyped(value);
              if (isDay(value)) {
                setDay(value);
                setChanged(true);
                setProblem(false);
              }
            }}
            // Checked when the field is left, not on every keystroke: a date is typed in parts.
            onBlur={() => setProblem(!isDay(typed))}
          />
          <p id="effective-hint" className="hint">
            Which revision of each document is in force on this date, and which are scheduled after it.
          </p>
          {problem && (
            <p id="effective-problem" role="alert" className="form-error">
              Date: enter the whole date, month, day and year. The table shows {formatDay(day)}.
            </p>
          )}
        </div>
        <p role="status" className="sr-only">
          {changed && effective.data && !effective.isPlaceholderData ? `Showing the revisions in force on ${formatDay(day)}.` : ""}
        </p>
      </div>
      <Loaded query={effective} what="the revisions in force">
        {(items) => (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Revisions in force on the date" aria-busy={effective.isPlaceholderData}>
            <table>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">In force on {formatDay(items[0]?.on ?? day)}</th>
                  <th scope="col">Scheduled after it</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.document.id}>
                    <th scope="row">
                      {item.document.doc_id} <span className="block muted">{item.document.title}</span>
                    </th>
                    <td>
                      {item.in_force ? (
                        <>
                          {item.in_force.label}
                          {item.in_force.issue && <span className="block muted">{item.in_force.issue}</span>}
                        </>
                      ) : (
                        "None"
                      )}
                    </td>
                    <td>
                      {item.upcoming.length ? item.upcoming.map((r) => r.label).join("; ") : "None"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
    </section>
  );
}

export function ReleasesPage() {
  usePageTitle("Releases");
  // The server's date decides scheduled or in force; the browser's may be another day. Without it
  // (the list did not load) the browser's date is the best there is.
  const approved = useApproved();
  const today = approved.data?.today ?? (approved.isError ? isoDay() : undefined);
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Release</p>
        <h1>Releases</h1>
        <p className="lede">
          Publish an approved revision with an effective date. Until that date it is scheduled and the revision in force
          stays; from that date it is in force. Pilot apps receive released revisions only.
        </p>
      </header>
      <ApprovedPanel />
      <ReleasesPanel />
      {today ? <EffectivePanel key={today} today={today} /> : null}
    </div>
  );
}
