/** /accounts, for the super admin only: every account (create one, change its name, role and department,
 * set its password, disable or enable it) and how the sign-in page offers the demo accounts. Anyone
 * else gets a page that says so, and the server refuses them too. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type InputHTMLAttributes, type MouseEvent, type ReactNode, type SelectHTMLAttributes } from "react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../../app/api";
import { DEMO_KEY, useMe } from "../../app/auth";
import { Dialog } from "../../app/Dialog";
import { formatMoment } from "../../app/format";
import { Loaded } from "../../app/Loaded";
import { usePageTitle } from "../../app/pageTitle";
import type { Role } from "../../app/types";
import type { Account, AccountList, DemoMode, DemoSetting } from "./types";
import "./accounts.css";

const ACCOUNTS_KEY = ["accounts"] as const;
const DEMO_SETTING_KEY = ["accounts", "demo"] as const;

/** One message per field, as the server or the form found them. */
type Errors = Partial<Record<string, string>>;

/** The field messages of a 400 ({"field": ["..."]}); null when the error is about something else. */
function fieldErrors(error: Error): Errors | null {
  if (!(error instanceof ApiError) || error.status !== 400 || !error.body || typeof error.body !== "object") return null;
  const out: Errors = {};
  for (const [field, messages] of Object.entries(error.body as Record<string, unknown>)) {
    if (Array.isArray(messages) && typeof messages[0] === "string") out[field] = messages[0];
  }
  return Object.keys(out).length ? out : null;
}

function Field({ id, label, hint, error, children }: { id: string; label: string; hint?: string; error?: string; children: (describedBy: string | undefined) => ReactNode }) {
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children(describedBy)}
      {hint && (
        <p id={`${id}-hint`} className="hint">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="form-error">
          {error}
        </p>
      )}
    </div>
  );
}

function TextField({ id, label, hint, error, ...input }: { id: string; label: string; hint?: string; error?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <Field id={id} label={label} hint={hint} error={error}>
      {(describedBy) => <input id={id} aria-invalid={error ? true : undefined} aria-describedby={describedBy} {...input} />}
    </Field>
  );
}

function SelectField({ id, label, hint, error, children, ...select }: { id: string; label: string; hint?: string; error?: string; children: ReactNode } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <Field id={id} label={label} hint={hint} error={error}>
      {(describedBy) => (
        <select id={id} aria-invalid={error ? true : undefined} aria-describedby={describedBy} {...select}>
          {children}
        </select>
      )}
    </Field>
  );
}

/** Errors, a summary that names the fields for a screen reader, and focus on the first field to fix. */
function useFieldProblems(order: string[], names: Record<string, string>, ids: Record<string, string>) {
  const [errors, setErrors] = useState<Errors>({});
  const [summary, setSummary] = useState<{ text: string; n: number } | null>(null);
  const show = (next: Errors) => {
    setErrors(next);
    const fields = order.filter((field) => next[field]);
    setSummary((s) => ({ text: fields.length ? `Check ${fields.map((f) => names[f]).join(", ")}.` : "", n: (s?.n ?? 0) + 1 }));
    if (fields.length) document.getElementById(ids[fields[0]])?.focus();
  };
  const fail = (text: string) => {
    setErrors({});
    setSummary((s) => ({ text, n: (s?.n ?? 0) + 1 }));
  };
  const clear = (field: string) => setErrors((e) => (e[field] ? { ...e, [field]: undefined } : e));
  const banner = summary?.text ? (
    <p key={summary.n} role="alert" className="form-error">
      {summary.text}
    </p>
  ) : null;
  return { errors, show, fail, clear, banner };
}

const USERNAME_HINT = "People sign in with it. Lowercase letters, digits, dots, hyphens or underscores, for example jordan.chen.";
const PASSWORD_HINT = "At least 12 characters, not a common password and not like the person's name or user ID.";
const DEPARTMENT_HINT = "A document owner can upload and change the documents of their department.";

/** Whether the account may open manuals marked SSI. Nobody changes their own. */
function SsiCheck({ checked, onChange, self = false }: { checked: boolean; onChange: (value: boolean) => void; self?: boolean }) {
  const hint = useId();
  return (
    <div className="field">
      <label className="check">
        <input type="checkbox" checked={checked} disabled={self} aria-describedby={hint} onChange={(e) => onChange(e.target.checked)} />
        Cleared for SSI
      </label>
      <p id={hint} className="hint">
        {self
          ? "You cannot change your own SSI clearance. Another super admin can."
          : "May open manuals marked as sensitive security information. Each opening is recorded in the audit trail."}
      </p>
    </div>
  );
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ACCOUNTS_KEY });
}

function NewAccountForm({ list, onCancel, onDone }: { list: AccountList; onCancel: () => void; onDone: (message: string) => void }) {
  const base = useId();
  const ids = { username: `${base}-user`, first_name: `${base}-first`, last_name: `${base}-last`, role: `${base}-role`, department: `${base}-dept`, password: `${base}-pw`, confirm: `${base}-pw2`, list: `${base}-depts` };
  const names = { username: "the user ID", first_name: "the first name", last_name: "the last name", role: "the role", department: "the department", password: "the password", confirm: "the password again" };
  const order = ["username", "first_name", "last_name", "role", "department", "password", "confirm"];
  const problems = useFieldProblems(order, names, ids);
  const refresh = useRefresh();
  const [form, setForm] = useState({ username: "", first_name: "", last_name: "", role: "owner" as Role, department: "", password: "", confirm: "" });
  const [cleared, setCleared] = useState(false);
  const set = (field: keyof typeof form) => (value: string) => {
    setForm((f) => ({ ...f, [field]: value }));
    problems.clear(field);
  };
  const create = useMutation({
    mutationFn: () => {
      const { confirm: _confirm, ...body } = form;
      return api<Account>("/api/accounts/", { method: "POST", body: { ...body, ssi_cleared: cleared } });
    },
    onSuccess: (account) => {
      refresh();
      onDone(`Created ${account.username}, ${account.role_label}. They can sign in with this user ID and password now.`);
    },
    onError: (e) => {
      const errors = fieldErrors(e);
      if (errors) problems.show(errors);
      else problems.fail(`Could not create the account: ${e.message}`);
    },
  });
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (create.isPending) return;
        const errors: Errors = {};
        if (!form.username.trim()) errors.username = "Give the user ID people sign in with, for example jordan.chen.";
        if (!form.first_name.trim()) errors.first_name = "Give the person's first name.";
        if (!form.last_name.trim()) errors.last_name = "Give the person's last name.";
        if (!form.password) errors.password = "Give a password of at least 12 characters.";
        else if (form.confirm !== form.password) errors.confirm = "The two passwords are not the same. Type the password again.";
        if (Object.keys(errors).length) problems.show(errors);
        else create.mutate();
      }}
    >
      {problems.banner}
      <TextField id={ids.username} label="User ID" hint={USERNAME_HINT} error={problems.errors.username} value={form.username}
        autoComplete="off" autoCapitalize="none" spellCheck={false} onChange={(e) => set("username")(e.target.value)} />
      <div className="ac-names">
        <TextField id={ids.first_name} label="First name" error={problems.errors.first_name} value={form.first_name} autoComplete="off"
          onChange={(e) => set("first_name")(e.target.value)} />
        <TextField id={ids.last_name} label="Last name" error={problems.errors.last_name} value={form.last_name} autoComplete="off"
          onChange={(e) => set("last_name")(e.target.value)} />
      </div>
      <SelectField id={ids.role} label="Role" error={problems.errors.role} value={form.role} onChange={(e) => set("role")(e.target.value)}>
        {list.roles.map((role) => (
          <option key={role.value} value={role.value}>
            {role.label}
          </option>
        ))}
      </SelectField>
      <TextField id={ids.department} label="Department" hint={DEPARTMENT_HINT} error={problems.errors.department} value={form.department}
        list={ids.list} autoComplete="off" onChange={(e) => set("department")(e.target.value)} />
      <datalist id={ids.list}>
        {list.departments.map((d) => (
          <option key={d} value={d} />
        ))}
      </datalist>
      <SsiCheck checked={cleared} onChange={setCleared} />
      <TextField id={ids.password} label="Password" type="password" hint={PASSWORD_HINT} error={problems.errors.password} value={form.password}
        autoComplete="new-password" onChange={(e) => set("password")(e.target.value)} />
      <TextField id={ids.confirm} label="Password again" type="password" error={problems.errors.confirm} value={form.confirm}
        autoComplete="new-password" onChange={(e) => set("confirm")(e.target.value)} />
      <div className="dialog-actions">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create account"}
        </button>
      </div>
    </form>
  );
}

function EditAccountForm({ account, list, onCancel, onDone }: { account: Account; list: AccountList; onCancel: () => void; onDone: (message: string) => void }) {
  const base = useId();
  const ids = { first_name: `${base}-first`, last_name: `${base}-last`, role: `${base}-role`, department: `${base}-dept`, list: `${base}-depts` };
  const names = { first_name: "the first name", last_name: "the last name", role: "the role", department: "the department" };
  const problems = useFieldProblems(["first_name", "last_name", "role", "department"], names, ids);
  const refresh = useRefresh();
  const [form, setForm] = useState({ first_name: account.first_name, last_name: account.last_name, role: account.role, department: account.department });
  const [cleared, setCleared] = useState(account.ssi_cleared);
  const set = (field: keyof typeof form) => (value: string) => {
    setForm((f) => ({ ...f, [field]: value }));
    problems.clear(field);
  };
  const changed: Record<string, unknown> = Object.fromEntries(Object.entries(form).filter(([field, value]) => value !== account[field as keyof typeof form]));
  if (cleared !== account.ssi_cleared) changed.ssi_cleared = cleared;
  const save = useMutation({
    mutationFn: () => api<Account>(`/api/accounts/${account.id}/`, { method: "PATCH", body: changed }),
    onSuccess: (saved) => {
      refresh();
      onDone(`Saved ${saved.username}: ${saved.name}, ${saved.role_label}.`);
    },
    onError: (e) => {
      const errors = fieldErrors(e);
      if (errors) problems.show(errors);
      else problems.fail(`Could not save ${account.username}: ${e.message}`);
    },
  });
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (save.isPending) return;
        const errors: Errors = {};
        if (!form.first_name.trim()) errors.first_name = "Give the person's first name.";
        if (!form.last_name.trim()) errors.last_name = "Give the person's last name.";
        if (Object.keys(errors).length) problems.show(errors);
        else if (!Object.keys(changed).length) onDone(`Nothing to save for ${account.username}.`);
        else save.mutate();
      }}
    >
      {problems.banner}
      <div className="ac-names">
        <TextField id={ids.first_name} label="First name" error={problems.errors.first_name} value={form.first_name} autoComplete="off"
          onChange={(e) => set("first_name")(e.target.value)} />
        <TextField id={ids.last_name} label="Last name" error={problems.errors.last_name} value={form.last_name} autoComplete="off"
          onChange={(e) => set("last_name")(e.target.value)} />
      </div>
      <SelectField id={ids.role} label="Role" error={problems.errors.role} value={form.role} disabled={account.is_you}
        hint={account.is_you ? "You cannot change your own role. Another super admin can." : undefined}
        onChange={(e) => set("role")(e.target.value)}>
        {list.roles.map((role) => (
          <option key={role.value} value={role.value}>
            {role.label}
          </option>
        ))}
      </SelectField>
      <TextField id={ids.department} label="Department" hint={DEPARTMENT_HINT} error={problems.errors.department} value={form.department}
        list={ids.list} autoComplete="off" onChange={(e) => set("department")(e.target.value)} />
      <datalist id={ids.list}>
        {list.departments.map((d) => (
          <option key={d} value={d} />
        ))}
      </datalist>
      <SsiCheck checked={cleared} onChange={setCleared} self={account.is_you} />
      <div className="dialog-actions">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save changes"}
        </button>
      </div>
    </form>
  );
}

function PasswordForm({ account, onCancel, onDone }: { account: Account; onCancel: () => void; onDone: (message: string) => void }) {
  const base = useId();
  const ids = { password: `${base}-pw`, confirm: `${base}-pw2` };
  const problems = useFieldProblems(["password", "confirm"], { password: "the password", confirm: "the password again" }, ids);
  const [form, setForm] = useState({ password: "", confirm: "" });
  const set = (field: keyof typeof form) => (value: string) => {
    setForm((f) => ({ ...f, [field]: value }));
    problems.clear(field);
  };
  const save = useMutation({
    mutationFn: () => api<Account>(`/api/accounts/${account.id}/password/`, { method: "POST", body: { password: form.password } }),
    onSuccess: () =>
      onDone(account.is_you ? "Your password is changed." : `New password set for ${account.username}. Their other sessions are signed out.`),
    onError: (e) => {
      const errors = fieldErrors(e);
      if (errors) problems.show(errors);
      else problems.fail(`Could not set the password: ${e.message}`);
    },
  });
  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (save.isPending) return;
        if (!form.password) problems.show({ password: "Give a password of at least 12 characters." });
        else if (form.confirm !== form.password) problems.show({ confirm: "The two passwords are not the same. Type the password again." });
        else save.mutate();
      }}
    >
      {problems.banner}
      <TextField id={ids.password} label="New password" type="password" hint={PASSWORD_HINT} error={problems.errors.password} value={form.password}
        autoComplete="new-password" onChange={(e) => set("password")(e.target.value)} />
      <TextField id={ids.confirm} label="New password again" type="password" error={problems.errors.confirm} value={form.confirm}
        autoComplete="new-password" onChange={(e) => set("confirm")(e.target.value)} />
      <div className="dialog-actions">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" aria-disabled={save.isPending}>
          {save.isPending ? "Setting…" : "Set password"}
        </button>
      </div>
    </form>
  );
}

function DisableForm({ account, onCancel, onDone }: { account: Account; onCancel: () => void; onDone: (message: string) => void }) {
  const refresh = useRefresh();
  const [problem, setProblem] = useState<{ text: string; n: number } | null>(null);
  const disable = useMutation({
    mutationFn: () => api<Account>(`/api/accounts/${account.id}/`, { method: "PATCH", body: { is_active: false } }),
    onSuccess: () => {
      refresh();
      onDone(`${account.username} is disabled. They can no longer sign in.`);
    },
    onError: (e) => setProblem((p) => ({ text: `Could not disable ${account.username}: ${e.message}`, n: (p?.n ?? 0) + 1 })),
  });
  return (
    <div className="dialog-body">
      <p>They can no longer sign in, and any session they have open ends now. Their work and its history stay. You can enable the account again at any time.</p>
      {problem && (
        <p key={problem.n} role="alert" className="form-error">
          {problem.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="btn btn-primary" aria-disabled={disable.isPending} onClick={() => !disable.isPending && disable.mutate()}>
          {disable.isPending ? "Disabling…" : `Disable ${account.username}`}
        </button>
      </div>
    </div>
  );
}

type Open = { kind: "new" } | { kind: "edit" | "password" | "disable"; account: Account } | null;

const TITLES = {
  edit: (a: Account) => `Edit ${a.username}`,
  password: (a: Account) => (a.is_you ? "Set your password" : `Set a password for ${a.username}`),
  disable: (a: Account) => `Disable ${a.username}?`,
};

function AccountsPanel() {
  const accounts = useQuery({ queryKey: ACCOUNTS_KEY, queryFn: ({ signal }) => api<AccountList>("/api/accounts/", { signal }) });
  const refresh = useRefresh();
  const [open, setOpen] = useState<Open>(null);
  const [message, setMessage] = useState({ text: "", ok: true, n: 0 });
  const say = (text: string, ok = true) => setMessage((m) => ({ text, ok, n: m.n + 1 }));
  const returnFocus = useRef<HTMLElement | null>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const enable = useMutation({
    mutationFn: (account: Account) => api<Account>(`/api/accounts/${account.id}/`, { method: "PATCH", body: { is_active: true } }),
    onSuccess: (account) => {
      refresh();
      say(`${account.username} is enabled. They can sign in again.`);
    },
    onError: (e, account) => say(`Could not enable ${account.username}: ${e.message}`, false),
  });
  const opener = (next: Open) => (event: MouseEvent<HTMLButtonElement>) => {
    returnFocus.current = event.currentTarget;
    setMessage((m) => ({ text: "", ok: true, n: m.n }));
    setOpen(next);
  };
  const close = () => setOpen(null);
  const done = (text: string) => {
    say(text);
    if (open?.kind === "disable") returnFocus.current = status.current; // its Disable button is gone
    setOpen(null);
  };

  return (
    <section className="panel" aria-labelledby="accounts-heading">
      <div className="panel-head">
        <h2 id="accounts-heading">Accounts</h2>
        {accounts.data && (
          <button type="button" className="btn btn-primary btn-sm" onClick={opener({ kind: "new" })}>
            New account
          </button>
        )}
      </div>
      <p ref={status} role="status" tabIndex={-1} className="ac-status ok">
        {message.ok && message.text && <span key={message.n}>{message.text}</span>}
      </p>
      {!message.ok && (
        <p key={message.n} role="alert" className="ac-status form-error">
          {message.text}
        </p>
      )}
      <Loaded query={accounts} what="the accounts">
        {(data) => (
          <>
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Account list">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Role</th>
                    <th scope="col">Department</th>
                    <th scope="col">SSI access</th>
                    <th scope="col">State</th>
                    <th scope="col">Last sign-in</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.accounts.map((account) => (
                    <tr key={account.id}>
                      <th scope="row">
                        {account.name}
                        {account.is_you && <span className="ac-you">(you)</span>}
                        <span className="block mono muted">{account.username}</span>
                      </th>
                      <td>{account.role_label}</td>
                      <td>{account.department || <span className="muted">None</span>}</td>
                      <td>
                        <span className="state" data-state={account.ssi_cleared ? "active" : "inactive"}>
                          {account.ssi_cleared ? "Cleared" : "Not cleared"}
                        </span>
                      </td>
                      <td>
                        <span className="state" data-state={account.is_active ? "active" : "inactive"}>
                          {account.is_active ? "Enabled" : "Disabled"}
                        </span>
                      </td>
                      <td>{account.last_login ? formatMoment(account.last_login) : "Never"}</td>
                      <td>
                        <div className="ac-buttons">
                          <button type="button" className="btn btn-sm" onClick={opener({ kind: "edit", account })}>
                            Edit <span className="sr-only">{account.username}</span>
                          </button>
                          <button type="button" className="btn btn-sm" onClick={opener({ kind: "password", account })}>
                            Set password <span className="sr-only">for {account.username}</span>
                          </button>
                          {!account.is_you &&
                            (account.is_active ? (
                              <button type="button" className="btn btn-sm" onClick={opener({ kind: "disable", account })}>
                                Disable <span className="sr-only">{account.username}</span>
                              </button>
                            ) : (
                              <button type="button" className="btn btn-sm" aria-disabled={enable.isPending}
                                onClick={() => !enable.isPending && enable.mutate(account)}>
                                Enable <span className="sr-only">{account.username}</span>
                              </button>
                            ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Dialog open={open !== null} title={open === null ? "" : open.kind === "new" ? "New account" : TITLES[open.kind](open.account)} onClose={close}
              returnFocus={returnFocus}>
              {open?.kind === "new" && <NewAccountForm list={data} onCancel={close} onDone={done} />}
              {open?.kind === "edit" && <EditAccountForm account={open.account} list={data} onCancel={close} onDone={done} />}
              {open?.kind === "password" && <PasswordForm account={open.account} onCancel={close} onDone={done} />}
              {open?.kind === "disable" && <DisableForm account={open.account} onCancel={close} onDone={done} />}
            </Dialog>
          </>
        )}
      </Loaded>
    </section>
  );
}

const CODE_HINT = "People enter it once on each device. Give a new code and every device is asked for it again.";

function DemoForm({ initial, say }: { initial: DemoSetting; say: (text: string, ok?: boolean) => void }) {
  const queryClient = useQueryClient();
  const codeId = useId();
  const legend = useId();
  const [mode, setMode] = useState<DemoMode>(initial.mode);
  const [code, setCode] = useState(initial.code);
  const [error, setError] = useState<string | undefined>();
  const save = useMutation({
    mutationFn: () => api<DemoSetting>("/api/demo-access/", { method: "PUT", body: { mode, code } }),
    onSuccess: (saved) => {
      queryClient.setQueryData(DEMO_SETTING_KEY, saved);
      queryClient.invalidateQueries({ queryKey: DEMO_KEY });
      say(saved.code !== initial.code && saved.mode === "code" ? "Saved. Every device is asked for the new invitation code." : "Saved.");
    },
    onError: (e) => {
      const errors = fieldErrors(e);
      if (errors?.code) {
        setError(errors.code);
        document.getElementById(codeId)?.focus();
      } else say(`Could not save demo access: ${errors?.mode ?? e.message}`, false);
    },
  });
  return (
    <form
      className="panel-body ac-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (save.isPending) return;
        if (mode === "code" && code.trim().length < 6) {
          setError("Give an invitation code of 6 to 200 characters, or choose another option for the demo accounts.");
          document.getElementById(codeId)?.focus();
          return;
        }
        setError(undefined);
        save.mutate();
      }}
    >
      <fieldset className="ac-fieldset">
        <legend id={legend} className="ac-legend">
          Demo accounts on the sign-in page
        </legend>
        <ul className="ac-modes">
          {initial.modes.map((choice) => (
            <li key={choice.value}>
              <label className="ac-mode">
                <input type="radio" name={`${legend}-mode`} value={choice.value} checked={mode === choice.value} onChange={() => setMode(choice.value)} />
                <span>{choice.label}</span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <TextField id={codeId} label="Invitation code" hint={CODE_HINT} error={error} value={code} className="mono"
        autoComplete="off" autoCapitalize="none" spellCheck={false}
        onChange={(e) => {
          setCode(e.target.value);
          setError(undefined);
        }} />
      <p className="ac-meta">
        {initial.updated_by && initial.updated_at
          ? `Last changed by ${initial.updated_by}, ${formatMoment(initial.updated_at)}.`
          : "Not changed here yet: the code comes from the server's settings."}
      </p>
      <div>
        <button type="submit" className="btn btn-primary" aria-disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save demo access"}
        </button>
      </div>
    </form>
  );
}

function DemoAccessPanel() {
  const setting = useQuery({ queryKey: DEMO_SETTING_KEY, queryFn: ({ signal }) => api<DemoSetting>("/api/demo-access/", { signal }) });
  const [message, setMessage] = useState({ text: "", ok: true, n: 0 });
  const say = (text: string, ok = true) => setMessage((m) => ({ text, ok, n: m.n + 1 }));
  return (
    <section className="panel" aria-labelledby="demo-access-heading">
      <div className="panel-head">
        <h2 id="demo-access-heading">Demo access</h2>
      </div>
      <p className="panel-body muted">
        Who sees the demo accounts and their shared password on the sign-in page. The accounts you create here sign in with
        their own user ID and password whatever you choose.
      </p>
      <p role="status" className="ac-status ok">
        {message.ok && message.text && <span key={message.n}>{message.text}</span>}
      </p>
      {!message.ok && (
        <p key={message.n} role="alert" className="ac-status form-error">
          {message.text}
        </p>
      )}
      <Loaded query={setting} what="demo access">
        {(data) => <DemoForm key={data.updated_at ?? "settings"} initial={data} say={say} />}
      </Loaded>
    </section>
  );
}

function SuperAdminOnly() {
  usePageTitle("Not available");
  return (
    <div className="page">
      <header className="page-head">
        <h1>Only the super admin can manage accounts</h1>
        <p className="lede">Creating accounts, changing roles and setting the invitation code is the super admin&apos;s task. If someone needs an account, ask the super admin.</p>
      </header>
      <p>
        <Link to="/">Go to the dashboard</Link>
      </p>
    </div>
  );
}

function Accounts() {
  usePageTitle("Accounts and access");
  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Administration</p>
        <h1>Accounts and access</h1>
        <p className="lede">
          Create an account for each person and give them a role; they sign in with their user ID and password. Disable an
          account to stop it signing in, and enable it again at any time.
        </p>
      </header>
      <AccountsPanel />
      <DemoAccessPanel />
    </div>
  );
}

export function AccountsPage() {
  const me = useMe();
  if (me.isPending) {
    return (
      <p className="page-status" role="status">
        Loading…
      </p>
    );
  }
  return me.data?.user?.role === "superadmin" ? <Accounts /> : <SuperAdminOnly />;
}
