/** /distribution: EFB consumers (pilot apps), the packages released to each, which released
 * revision each has, and the publish events a pilot app reads. */
import { useMutation, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type MouseEvent, type RefObject } from "react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../../app/api";
import { useMe } from "../../app/auth";
import { Dialog } from "../../app/Dialog";
import { formatMoment } from "../../app/format";
import { usePageTitle } from "../../app/pageTitle";
import { Loaded } from "../../app/Loaded";
import { isAdmin, type PilotDownload } from "../../app/types";
import { fieldError, nextProblem, releaseKeys, useRefresh, type Problem } from "./queries";
import type { Cell, Consumer, ConsumerPackage, Consumers, Distribution, Events, NewConsumer, PublishEvent, Release } from "./types";

const refused = (error: unknown) => error instanceof ApiError && error.status === 403;

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The packages (released revisions) an administrator can release to a consumer: by document,
 * newest revision first, without the ones in `have`. `options` is undefined until the list loads. */
function usePackageOptions(have: number[] = []) {
  const releases = useQuery({ queryKey: releaseKeys.releases, queryFn: ({ signal }) => api<Release[]>("/api/release/releases/", { signal }) });
  const options = releases.data
    ?.filter((rev) => !have.includes(rev.id))
    .sort((a, b) => a.doc_id.localeCompare(b.doc_id) || b.number - a.number);
  return { releases, options };
}

/** Checkboxes for `options`, with Select all. `errorId` names the message about this choice, when there is one. */
function PackagePicker({
  releases,
  options,
  empty,
  chosen,
  onToggle,
  onAll,
  locked,
  errorId,
}: {
  releases: UseQueryResult<Release[]>;
  options: Release[] | undefined;
  empty: string;
  chosen: number[];
  onToggle: (id: number) => void;
  /** Replace the choice with these ids: every option, or none. */
  onAll: (ids: number[]) => void;
  locked: boolean;
  errorId?: string;
}) {
  const hint = useId();
  const all = !!options?.length && options.every((rev) => chosen.includes(rev.id));
  return (
    <fieldset className="plain rl-picker" aria-describedby={errorId ? `${hint} ${errorId}` : hint}>
      <legend>Packages to release</legend>
      <p id={hint} className="hint">
        Each package is one released revision. The consumer picks up only the packages released to it.
      </p>
      <Loaded query={releases} what="the released revisions">
        {() =>
          !options?.length ? (
            <p className="muted">{empty}</p>
          ) : (
            <>
            <div className="rl-picker-actions">
              <button
                type="button"
                className="btn btn-sm"
                aria-disabled={locked || undefined}
                onClick={() => !locked && onAll(all ? [] : options.map((rev) => rev.id))}
              >
                {all ? "Clear all" : `Select all ${options.length}`}
              </button>
            </div>
            <ul className="rl-picker-list">
              {options.map((rev) => (
                <li key={rev.id}>
                  <label className="rl-check">
                    <input
                      type="checkbox"
                      checked={chosen.includes(rev.id)}
                      onChange={() => !locked && onToggle(rev.id)}
                      aria-disabled={locked || undefined}
                    />
                    <span>
                      {rev.doc_id} {rev.label}
                      <span className="block muted">
                        {rev.title}. {rev.state_label}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            </>
          )
        }
      </Loaded>
    </fieldset>
  );
}

/** Whether Pilot EFB has collected a key sent to it. Asks every 2 seconds until it has. */
function HandoffStatus({ consumer }: { consumer: NewConsumer }) {
  const consumers = useQuery({
    queryKey: releaseKeys.consumers,
    queryFn: ({ signal }) => api<Consumers>("/api/release/consumers/", { signal }),
    refetchInterval: (query) =>
      query.state.data?.consumers.find((c) => c.id === consumer.id)?.handoff?.state === "collected" ? false : 2000,
  });
  const handoff = consumers.data?.consumers.find((c) => c.id === consumer.id)?.handoff ?? consumer.handoff;
  return (
    <div className="field">
      <p>
        Key fingerprint <span className="mono">{consumer.fingerprint}</span>. Pilot EFB shows the same fingerprint for the key
        it uses.
      </p>
      <p role="status" className={handoff?.state === "collected" ? "ok" : undefined}>
        {handoff?.state === "collected"
          ? `Pilot EFB collected the key at ${formatMoment(handoff.at)}. It now picks up its packages by itself.`
          : "Sent to Pilot EFB. Waiting for Pilot EFB to collect the key…"}
      </p>
    </div>
  );
}

const toggle =(list: number[], id: number) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

const firstCheckbox = (form: HTMLFormElement | null) => form?.querySelector<HTMLInputElement>('input[type="checkbox"]')?.focus();

function packageNames(packages: ConsumerPackage[]): string {
  return packages.map((p) => `${p.doc_id} ${p.label}`).join(", ");
}

/** A message, and which input it is about (null: neither). */
type FormProblem = Problem & { on: "name" | "revisions" | null };

function NewConsumerForm({
  busy,
  onDone,
  handoffAvailable,
}: {
  busy: RefObject<boolean>;
  onDone: () => void;
  /** This server is paired with a Pilot EFB: offer to send the new key to it. */
  handoffAvailable: boolean;
}) {
  const [name, setName] = useState("");
  const [chosen, setChosen] = useState<number[]>([]);
  const [send, setSend] = useState(true);
  const [problem, setProblem] = useState<FormProblem | null>(null);
  const fail = (text: string, on: FormProblem["on"]) => setProblem((p) => ({ ...nextProblem(p, text, on !== null), on }));
  const [copied, setCopied] = useState({ text: "", ok: true, n: 0 });
  const refresh = useRefresh();
  const { releases, options } = usePackageOptions();
  const ids = { name: useId(), hint: useId(), error: useId(), token: useId(), note: useId(), send: useId() };
  const tokenField = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const create = useMutation({
    mutationFn: () =>
      api<NewConsumer>("/api/release/consumers/", {
        method: "POST",
        body: { name, revisions: chosen, ...(handoffAvailable ? { send_to_efb: send } : {}) },
      }),
    gcTime: 0, // the token leaves memory with this dialog: it is shown once
    onSuccess: () => refresh(),
    onError: (e) => {
      const nameError = fieldError(e, "name");
      const packagesError = fieldError(e, "revisions");
      if (nameError) {
        fail(nameError, "name");
        document.getElementById(ids.name)?.focus();
      } else if (packagesError) {
        fail(`Packages to release: ${packagesError}`, "revisions");
        firstCheckbox(form.current);
      } else {
        fail(`Could not add the consumer: ${e.message}`, null);
      }
    },
  });
  const created = create.data;
  useEffect(() => {
    busy.current = create.isPending; // closing now would lose a token that was just issued
  }, [busy, create.isPending]);
  useEffect(() => {
    if (created) tokenField.current?.focus(); // the name field is gone; continue at the token
  }, [created]);

  if (created) {
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(created.token);
        setCopied((c) => ({ text: "Copied the token.", ok: true, n: c.n + 1 }));
      } catch {
        setCopied((c) => ({ text: "Could not copy. Select the token and copy it yourself.", ok: false, n: c.n + 1 }));
      }
    };
    // No link out of this dialog: leaving the page would take the token with it, and it is shown once.
    return (
      <div className="dialog-body">
        <p>
          {created.name} is added. Give this token to the pilot app; it sends it as <span className="mono">Authorization: Bearer</span>.
        </p>
        <p>
          {created.packages.length
            ? `Released to it: ${packageNames(created.packages)}.`
            : "No package is released to it yet. Use Release packages in its row to send some."}{" "}
          {created.handoff
            ? "Pilot EFB collects the key by itself, then picks up its packages; nobody has to copy the key."
            : "After you copy the token and select Done, open EFB pickup in the menu to pick them up for it."}
        </p>
        {created.handoff && <HandoffStatus consumer={created} />}
        <div className="field">
          <label htmlFor={ids.token}>Token</label>
          <input
            id={ids.token}
            ref={tokenField}
            className="mono"
            readOnly
            value={created.token}
            aria-describedby={ids.note}
            onFocus={(event) => event.currentTarget.select()}
          />
          <p id={ids.note} className="banner banner-warn">
            Copy it now. It is not shown again.
          </p>
        </div>
        <p role="status" className={copied.ok ? "ok" : "form-error"}>
          {copied.text && <span key={copied.n}>{copied.text}</span>}
        </p>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={copy}>
            Copy token
          </button>
          <button type="button" className="btn btn-primary" onClick={onDone}>
            Done
          </button>
        </div>
      </div>
    );
  }

  return (
    <form
      ref={form}
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (create.isPending) return;
        if (!name.trim()) {
          fail("Name: give the consumer a name, for example Pilot EFB demo.", "name");
          document.getElementById(ids.name)?.focus();
          return;
        }
        create.mutate();
      }}
    >
      <div className="field">
        <label htmlFor={ids.name}>Name</label>
        <input
          id={ids.name}
          value={name}
          maxLength={120}
          autoComplete="off"
          readOnly={create.isPending}
          aria-describedby={problem?.on === "name" ? `${ids.hint} ${ids.error}` : ids.hint}
          aria-invalid={problem?.on === "name" ? true : undefined}
          onChange={(event) => {
            setName(event.target.value);
            setProblem(null);
          }}
        />
        <p id={ids.hint} className="hint">
          The pilot app or device this token is for, for example Pilot EFB demo.
        </p>
      </div>
      <PackagePicker
        releases={releases}
        options={options}
        empty="Nothing is released yet. Add the consumer now and release packages to it later."
        chosen={chosen}
        onToggle={(id) => {
          setChosen((list) => toggle(list, id));
          setProblem((p) => (p?.on === "revisions" ? null : p));
        }}
        onAll={(all) => {
          setChosen(all);
          setProblem((p) => (p?.on === "revisions" ? null : p));
        }}
        locked={create.isPending}
        errorId={problem?.on === "revisions" ? ids.error : undefined}
      />
      {handoffAvailable && (
        <div className="field">
          <label className="rl-check rl-send">
            <input
              type="checkbox"
              checked={send}
              aria-describedby={ids.send}
              aria-disabled={create.isPending || undefined}
              onChange={() => !create.isPending && setSend((on) => !on)}
            />
            <span>Send this key to Pilot EFB</span>
          </label>
          <p id={ids.send} className="hint">
            Pilot EFB, which runs with this server, collects the key by itself, so nobody has to copy or paste it. Until it
            does, the key is held in this server&apos;s memory only, never stored.
          </p>
        </div>
      )}
      {problem && (
        <p key={problem.n} id={ids.error} role="alert" className="form-error">
          {problem.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn" aria-disabled={create.isPending} onClick={() => !create.isPending && onDone()}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={create.isPending}>
          {create.isPending ? "Adding…" : "Add consumer"}
        </button>
      </div>
    </form>
  );
}

function ReleaseForm({
  consumer,
  busy,
  onCancel,
  onDone,
}: {
  consumer: Consumer;
  busy: RefObject<boolean>;
  onCancel: () => void;
  onDone: (message: string) => void;
}) {
  const refresh = useRefresh();
  const [chosen, setChosen] = useState<number[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const { releases, options } = usePackageOptions(consumer.packages.map((p) => p.revision));
  const errorId = useId();
  const form = useRef<HTMLFormElement>(null);
  const release = useMutation({
    // A stalled request must not hold the dialog open for ever: give up after 30 seconds.
    mutationFn: () =>
      api<Consumer & { released: number }>(`/api/release/consumers/${consumer.id}/release/`, {
        method: "POST",
        body: { revisions: chosen },
        signal: AbortSignal.timeout(30_000),
      }),
    onSuccess: ({ released }) => {
      refresh();
      onDone(
        released
          ? `${plural(released, "package", "packages")} released to ${consumer.name}. It collects them on its next pickup.`
          : `${consumer.name} had those packages already.`,
      );
    },
    onError: (e) => {
      const text = fieldError(e, "revisions");
      setProblem((p) => nextProblem(p, text ? `Packages to release: ${text}` : `Could not release packages to ${consumer.name}: ${e.message}`, text !== null));
      if (text) firstCheckbox(form.current);
    },
  });
  useEffect(() => {
    busy.current = release.isPending;
  }, [busy, release.isPending]);

  if (options?.length === 0) {
    return (
      <div className="dialog-body">
        <p>Every released revision is released to {consumer.name} already, so there is nothing more to release.</p>
        <div className="dialog-actions">
          <button type="button" className="btn btn-primary" onClick={onCancel}>
            Close
          </button>
        </div>
      </div>
    );
  }

  return (
    <form
      ref={form}
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (release.isPending || !options) return; // nothing to choose from until the list is loaded
        if (chosen.length === 0) {
          setProblem((p) => nextProblem(p, "Packages to release: choose at least one package.", true));
          firstCheckbox(form.current);
          return;
        }
        release.mutate();
      }}
    >
      <PackagePicker
        releases={releases}
        options={options}
        empty=""
        chosen={chosen}
        onToggle={(id) => {
          setChosen((list) => toggle(list, id));
          setProblem(null);
        }}
        onAll={(all) => {
          setChosen(all);
          setProblem(null);
        }}
        locked={release.isPending}
        errorId={problem?.field ? errorId : undefined}
      />
      {problem && (
        <p key={problem.n} id={errorId} role="alert" className="form-error">
          {problem.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn" aria-disabled={release.isPending} onClick={() => !release.isPending && onCancel()}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={release.isPending}>
          {release.isPending ? "Releasing…" : chosen.length ? `Release ${plural(chosen.length, "package", "packages")}` : "Release packages"}
        </button>
      </div>
    </form>
  );
}

function DeactivateForm({
  consumer,
  busy,
  onCancel,
  onDone,
}: {
  consumer: Consumer;
  busy: RefObject<boolean>;
  onCancel: () => void;
  onDone: (message: string) => void;
}) {
  const refresh = useRefresh();
  const [problem, setProblem] = useState<Problem | null>(null);
  const deactivate = useMutation({
    mutationFn: () => api<Consumer>(`/api/release/consumers/${consumer.id}/deactivate/`, { method: "POST" }),
    onSuccess: () => {
      refresh();
      onDone(`${consumer.name} is deactivated. Its token no longer works.`);
    },
    onError: (e) => setProblem((p) => nextProblem(p, `Could not deactivate ${consumer.name}: ${e.message}`, false)),
  });
  useEffect(() => {
    busy.current = deactivate.isPending;
  }, [busy, deactivate.isPending]);
  return (
    <div className="dialog-body">
      <p>Its token stops working at once, and a deactivated consumer cannot be turned back on. The deliveries already recorded stay.</p>
      {problem && (
        <p key={problem.n} role="alert" className="form-error">
          {problem.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn" aria-disabled={deactivate.isPending} onClick={() => !deactivate.isPending && onCancel()}>
          Cancel
        </button>
        <button type="button" className="btn btn-primary" aria-disabled={deactivate.isPending} onClick={() => !deactivate.isPending && deactivate.mutate()}>
          {deactivate.isPending ? "Deactivating…" : `Deactivate ${consumer.name}`}
        </button>
      </div>
    </div>
  );
}

type Open = { kind: "new" } | { kind: "release"; consumer: Consumer } | { kind: "deactivate"; consumer: Consumer } | null;

function ConsumersPanel() {
  const consumers = useQuery({
    queryKey: releaseKeys.consumers,
    queryFn: ({ signal }) => api<Consumers>("/api/release/consumers/", { signal }),
    // Not allowed stays not allowed: no retry and no polling after a 403.
    retry: (count, error) => !refused(error) && count < 1,
    refetchInterval: (query) => (refused(query.state.error) ? false : 30_000),
  });
  const refresh = useRefresh();
  const [open, setOpen] = useState<Open>(null);
  const [message, setMessage] = useState({ text: "", ok: true, n: 0 });
  const say = (text: string, ok = true) => setMessage((m) => ({ text, ok, n: m.n + 1 }));
  const returnFocus = useRef<HTMLElement | null>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const busy = useRef(false);
  const close = () => {
    if (!busy.current) setOpen(null);
  };
  const pull = useMutation({
    mutationFn: (consumer: Consumer) =>
      api<{ consumer: string; delivered: number; waiting: number }>(`/api/release/consumers/${consumer.id}/simulate-pull/`, { method: "POST" }),
    onMutate: (consumer) => say(`Pulling for ${consumer.name}…`),
    onSuccess: ({ consumer, delivered, waiting }) => {
      refresh();
      const wait = waiting
        ? ` ${plural(waiting, "package waits", "packages wait")} for the pilot to choose ${waiting === 1 ? "it" : "them"} (user download).`
        : "";
      say(
        delivered
          ? `${consumer} received ${delivered} released ${delivered === 1 ? "revision" : "revisions"}.${wait}`
          : waiting
            ? `${consumer} had every package it downloads by itself.${wait}`
            : `${consumer} already had every package released to it.`,
      );
    },
    onError: (e, consumer) => say(`Could not simulate a pull for ${consumer.name}: ${e.message}`, false),
  });

  const opener = (next: Open) => (event: MouseEvent<HTMLButtonElement>) => {
    returnFocus.current = event.currentTarget;
    setMessage((m) => ({ text: "", ok: true, n: m.n }));
    setOpen(next);
  };

  if (refused(consumers.error) && !consumers.data) {
    return (
      <section className="panel" aria-labelledby="consumers-heading">
        <div className="panel-head">
          <h2 id="consumers-heading">EFB consumers</h2>
        </div>
        <p className="panel-body muted">{consumers.error?.message}</p>
      </section>
    );
  }

  const manage = consumers.data?.manage;
  return (
    <section className="panel" aria-labelledby="consumers-heading">
      <div className="panel-head">
        <h2 id="consumers-heading">EFB consumers</h2>
        {manage && (
          <div className="rl-action">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!manage.ok}
              aria-describedby={manage.ok ? undefined : "consumers-why"}
              onClick={opener({ kind: "new" })}
            >
              New consumer
            </button>
            {!manage.ok && (
              <p id="consumers-why" className="rl-why">
                {manage.why}
              </p>
            )}
          </div>
        )}
      </div>
      <p ref={status} role="status" tabIndex={-1} className="rl-status ok">
        {message.ok && message.text && <span key={message.n}>{message.text}</span>}
      </p>
      {!message.ok && (
        <p key={message.n} role="alert" className="rl-status form-error">
          {message.text}
        </p>
      )}
      <Loaded query={consumers} what="the consumers">
        {(data) =>
          data.consumers.length === 0 ? (
            <p className="panel-body muted">No EFB consumer yet. An administrator adds one with New consumer.</p>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="EFB consumers">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">State</th>
                    <th scope="col">Added</th>
                    <th scope="col">Last used</th>
                    <th scope="col">Packages released</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.consumers.map((consumer) => (
                    <tr key={consumer.id}>
                      <th scope="row">{consumer.name}</th>
                      <td>
                        <span className="state" data-state={consumer.is_active ? "active" : "inactive"}>{consumer.is_active ? "Active" : "Deactivated"}</span>
                        <span className="block muted">
                          Key <span className="mono rl-nowrap">{consumer.fingerprint}</span>
                        </span>
                        {consumer.handoff && (
                          <span className="block muted">
                            {consumer.handoff.state === "collected"
                              ? `Collected by Pilot EFB ${formatMoment(consumer.handoff.at)}`
                              : "Sent to Pilot EFB, not collected yet"}
                          </span>
                        )}
                      </td>
                      <td>
                        {formatMoment(consumer.created_at)}
                        {consumer.created_by && <span className="block muted">by {consumer.created_by}</span>}
                      </td>
                      <td>{consumer.last_used_at ? formatMoment(consumer.last_used_at) : "Never"}</td>
                      <td>
                        {consumer.packages.length === 0 ? (
                          <span className="muted">{consumer.is_active ? "None yet" : "None"}</span>
                        ) : (
                          <ul className="rl-packages">
                            {consumer.packages.map((p) => (
                              <li key={p.revision}>
                                {p.doc_id} {p.label}
                                <span className="block muted">
                                  {p.delivered_at
                                    ? `Delivered ${formatMoment(p.delivered_at)}`
                                    : p.download === "user"
                                      ? "Waiting for the pilot (user download)"
                                      : "Not picked up yet"}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                      <td>
                        {consumer.is_active ? (
                          <div className="rl-buttons">
                            <button
                              type="button"
                              className="btn btn-sm"
                              aria-disabled={pull.isPending}
                              onClick={() => !pull.isPending && pull.mutate(consumer)}
                            >
                              Simulate pull <span className="sr-only">for {consumer.name}</span>
                            </button>
                            {data.manage.ok && (
                              <>
                                <button type="button" className="btn btn-sm" onClick={opener({ kind: "release", consumer })}>
                                  Release packages <span className="sr-only">to {consumer.name}</span>
                                </button>
                                <button type="button" className="btn btn-sm" onClick={opener({ kind: "deactivate", consumer })}>
                                  Deactivate <span className="sr-only">{consumer.name}</span>
                                </button>
                              </>
                            )}
                          </div>
                        ) : (
                          <span className="muted">None</span>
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
      <Dialog
        open={open !== null}
        title={
          open?.kind === "deactivate"
            ? `Deactivate ${open.consumer.name}?`
            : open?.kind === "release"
              ? `Release packages to ${open.consumer.name}`
              : "New EFB consumer"
        }
        onClose={close}
        returnFocus={returnFocus}
      >
        {open?.kind === "new" && <NewConsumerForm busy={busy} onDone={close} handoffAvailable={consumers.data?.handoff_available === true} />}
        {open?.kind === "release" && (
          <ReleaseForm
            consumer={open.consumer}
            busy={busy}
            onCancel={close}
            onDone={(text) => {
              busy.current = false;
              say(text);
              setOpen(null);
            }}
          />
        )}
        {open?.kind === "deactivate" && (
          <DeactivateForm
            consumer={open.consumer}
            busy={busy}
            onCancel={close}
            onDone={(text) => {
              busy.current = false;
              say(text);
              returnFocus.current = status.current; // its Deactivate button is gone
              setOpen(null);
            }}
          />
        )}
      </Dialog>
    </section>
  );
}

function cellText(cell: Cell, download: PilotDownload): string {
  if (!cell.delivered_at) return cell.released ? (download === "user" ? "Waiting for the pilot" : "Pending") : "Not released";
  const when = formatMoment(cell.delivered_at);
  return cell.ahead ? `Delivered ahead of its effective date (${when})` : `Delivered ${when}`;
}

function MatrixPanel() {
  const matrix = useQuery({ queryKey: releaseKeys.distribution, queryFn: ({ signal }) => api<Distribution>("/api/release/distribution/", { signal }) });
  return (
    <section className="panel" aria-labelledby="matrix-heading">
      <div className="panel-head">
        <h2 id="matrix-heading">Who has which release</h2>
      </div>
      <Loaded query={matrix} what="the deliveries">
        {(data) =>
          data.consumers.length === 0 ? (
            <p className="panel-body muted">No EFB consumer yet, so nothing has been delivered.</p>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Deliveries by consumer">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Released revision</th>
                    {data.consumers.map((c) => (
                      <th scope="col" key={c.id}>
                        {c.name} {!c.is_active && <span className="block muted">(deactivated)</span>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.releases.map((rev) => (
                    <tr key={rev.id}>
                      <th scope="row">
                        {rev.doc_id} {rev.label} <span className="state" data-state={rev.state}>{rev.state_label}</span>
                      </th>
                      {rev.deliveries.map((cell) => (
                        <td key={cell.consumer}>{cellText(cell, rev.download)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
    </section>
  );
}

const EVENT_WORDS: Record<PublishEvent["type"], string> = {
  published: "Published, in force at once",
  scheduled: "Scheduled",
  in_force: "Now in force",
};

function EventsPanel() {
  const events = useQuery({ queryKey: releaseKeys.events, queryFn: ({ signal }) => api<Events>("/api/public/events/", { signal }) });
  return (
    <section className="panel" aria-labelledby="events-heading">
      <div className="panel-head">
        <h2 id="events-heading">Recent publish events</h2>
      </div>
      <p className="panel-body muted rl-hint">
        The last 30 days, newest first, as a pilot app reads them from <span className="mono">GET /api/public/events/</span> to raise its alert.
      </p>
      <Loaded query={events} what="the events">
        {(data) =>
          data.events.length === 0 ? (
            <p className="panel-body muted">No publish events in the last 30 days.</p>
          ) : (
            <ol className="panel-body rl-events">
              {[...data.events].reverse().map((event) => (
                <li key={event.id}>
                  <span className="state" data-state={event.type}>{EVENT_WORDS[event.type]}</span> {event.docId} {event.label}
                  <span className="block muted">{formatMoment(event.at)}</span>
                </li>
              ))}
            </ol>
          )
        }
      </Loaded>
    </section>
  );
}

export function DistributionPage() {
  usePageTitle("Distribution");
  const admin = isAdmin(useMe().data?.user?.role); // EFB pickup is an administrator's page
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Release</p>
        <h1>Distribution</h1>
        <p className="lede">
          Which packages are released to which pilot app (EFB consumer), and which each has received. An administrator
          chooses the packages when adding a consumer, or later with Release packages, and hands them over with the
          consumer&apos;s key on the {admin ? <Link to="/pickup">EFB pickup</Link> : "EFB pickup"} page; the pilot app
          can also acknowledge them itself. Simulate pull records them as delivered, for testing. A package of a document set
          to user download waits until the pilot chooses it.
        </p>
      </header>
      <ConsumersPanel />
      <MatrixPanel />
      <EventsPanel />
    </div>
  );
}
