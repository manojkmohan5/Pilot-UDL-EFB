/** /forms/new and /forms/:id/edit: build a form, choose who it is sent to, and (when editing) close or
 * reopen it. The server checks everything and its messages are shown beside the part they are about. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../../app/api";
import { useDocuments } from "../../app/Dashboard";
import { usePageTitle } from "../../app/pageTitle";
import type { User } from "../../app/types";
import { errorsOf, formsKeys, names, useForm, useForms } from "./queries";
import { KIND_LABEL, type FieldKind, type FormDef } from "./types";

interface Draft {
  key: number; // this page's own key, so a moved field keeps its inputs
  id?: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  help: string;
  choices: string; // one per line
}

/** Where each part's message is shown, in page order: a failed save moves focus to the first one. */
const PLACES = {
  title: "#fm-title",
  description: "#fm-description",
  document: "#fm-doc",
  recipients: "#fm-recipients input",
  fields: "#fm-fields-error",
};
const placed = (key: string) => Object.keys(PLACES).includes(key);

let nextKey = 1;
const blank = (): Draft => ({ key: nextKey++, label: "", kind: "text", required: false, help: "", choices: "" });

function draftsOf(form: FormDef): Draft[] {
  return form.fields.map((f) => ({ key: nextKey++, id: f.id, label: f.label, kind: f.kind, required: f.required, help: f.help, choices: f.choices.join("\n") }));
}

export function EditorPage() {
  const { id } = useParams();
  const editing = useForm(id);
  const list = useForms();
  usePageTitle(id ? `Edit ${editing.data?.title ?? "form"}` : "New form");
  const documents = useDocuments();
  const users = useQuery({ queryKey: ["forms", "people"], queryFn: ({ signal }) => api<User[]>("/api/users/", { signal }), refetchInterval: false });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [doc, setDoc] = useState("");
  const [recipients, setRecipients] = useState<number[]>([]);
  const [fields, setFields] = useState<Draft[]>(() => [blank()]);
  const [open, setOpen] = useState(true);
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [summary, setSummary] = useState({ text: "", n: 0 });
  const loaded = useRef(false);
  const focusKey = useRef<number | null>(null);

  useEffect(() => {
    const f = editing.data;
    if (!f || loaded.current) return;
    loaded.current = true;
    setTitle(f.title);
    setDescription(f.description);
    setDoc(f.document?.doc_id ?? "");
    setRecipients(f.recipients.map((r) => r.id));
    setFields(draftsOf(f));
    setOpen(f.is_open);
  }, [editing.data]);

  useEffect(() => {
    if (focusKey.current !== null) {
      document.getElementById(`fm-label-${focusKey.current}`)?.focus();
      focusKey.current = null;
    }
  }, [fields]);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        title, description, document: doc || null, recipients, ...(id ? { is_open: open } : {}),
        fields: fields.map((f) => ({
          ...(f.id ? { id: f.id } : {}), label: f.label, kind: f.kind, required: f.required, help: f.help,
          choices: f.kind === "choice" ? f.choices.split("\n").map((c) => c.trim()).filter(Boolean) : [],
        })),
      };
      return api<FormDef>(id ? `/api/forms/${id}/` : "/api/forms/", { method: id ? "PATCH" : "POST", body });
    },
    onSuccess: (form) => {
      void queryClient.invalidateQueries({ queryKey: formsKeys.all });
      const now = form.is_open ? `It is sent to ${names(form.recipients)}.` : "It is closed: nobody can fill it in until it is opened again.";
      navigate("/forms", { state: { message: `${id ? "Saved" : "Created"} ${form.title}. ${now}` } });
    },
    onError: (e) => {
      const byField = errorsOf(e);
      setErrors(byField);
      // the server reports every problem at once; a message with no place on this page goes in the summary
      const elsewhere = Object.entries(byField).filter(([key]) => !placed(key)).flatMap(([, messages]) => messages);
      const marked = Object.keys(byField).filter(placed);
      const text = ["Not saved.", ...elsewhere, marked.length ? "Fix what is marked below." : "", Object.keys(byField).length ? "" : e.message];
      setSummary((s) => ({ text: text.filter(Boolean).join(" "), n: s.n + 1 }));
      const first = (Object.keys(PLACES) as (keyof typeof PLACES)[]).find((key) => byField[key]);
      if (first) window.requestAnimationFrame(() => document.querySelector<HTMLElement>(PLACES[first])?.focus());
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!save.isPending) save.mutate();
  };
  // fixing a part clears its message; the list of field problems stays until the next save
  const clear = (key: string) => setErrors((was) => (was[key]?.length ? { ...was, [key]: [] } : was));
  const change = (key: number, part: Partial<Draft>) => setFields((all) => all.map((f) => (f.key === key ? { ...f, ...part } : f)));
  const move = (index: number, by: -1 | 1) =>
    setFields((all) => {
      const next = [...all];
      [next[index], next[index + by]] = [next[index + by], next[index]];
      return next;
    });

  if (id && editing.isPending) return <p className="page-status" role="status">Loading the form…</p>;
  const refusal = id ? (editing.data && !editing.data.can.edit.ok ? editing.data.can.edit.why : editing.data ? null : editing.error?.message) : list.data && !list.data.can_create.ok ? list.data.can_create.why : null;
  const error = (key: string) => errors[key]?.[0];

  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">
          <Link to="/forms">Forms</Link>
        </p>
        <h1>{id ? `Edit ${editing.data?.title ?? "form"}` : "New form"}</h1>
        <p className="lede">Name the form, choose who it is sent to, and add the fields people fill in.</p>
      </header>
      {refusal ? (
        <p className="banner" role="alert">
          {refusal} <Link to="/forms">Back to the forms</Link>
        </p>
      ) : (
        <form className="panel panel-body stack" onSubmit={submit} noValidate>
          {summary.text && (
            <p key={summary.n} role="alert" className="form-error">
              {summary.text}
            </p>
          )}
          <div className="field">
            <label htmlFor="fm-title">Title</label>
            <input id="fm-title" value={title} maxLength={200} onChange={(e) => { setTitle(e.target.value); clear("title"); }}
              aria-invalid={error("title") ? true : undefined} aria-describedby={error("title") ? "fm-title-error" : undefined} />
            {error("title") && <p className="form-error" id="fm-title-error">{error("title")}</p>}
          </div>
          <div className="field">
            <label htmlFor="fm-description">Description (optional)</label>
            <textarea id="fm-description" rows={2} maxLength={2000} value={description} onChange={(e) => { setDescription(e.target.value); clear("description"); }}
              aria-invalid={error("description") ? true : undefined} aria-describedby={error("description") ? "fm-description-error" : undefined} />
            {error("description") && <p className="form-error" id="fm-description-error">{error("description")}</p>}
          </div>
          <div className="field">
            <label htmlFor="fm-doc">Manual (optional)</label>
            <select id="fm-doc" value={doc} onChange={(e) => { setDoc(e.target.value); clear("document"); }}
              aria-invalid={error("document") ? true : undefined} aria-describedby={error("document") ? "fm-doc-hint fm-doc-error" : "fm-doc-hint"}>
              <option value="">None</option>
              {(documents.data ?? []).map((d) => (
                <option key={d.doc_id} value={d.doc_id}>
                  {d.doc_id} · {d.title}
                </option>
              ))}
            </select>
            <span className="hint" id="fm-doc-hint">The form is then listed on that manual&apos;s page.</span>
            {error("document") && <p className="form-error" id="fm-doc-error">{error("document")}</p>}
          </div>
          <fieldset id="fm-recipients" className="plain field" aria-describedby={error("recipients") ? "fm-recipients-error" : undefined}>
            <legend>Send to</legend>
            {(users.data ?? []).map((u) => (
              <label key={u.id} className="check" htmlFor={`fm-to-${u.id}`}>
                <input id={`fm-to-${u.id}`} type="checkbox" checked={recipients.includes(u.id)}
                  onChange={(e) => {
                    setRecipients((was) => (e.target.checked ? [...was, u.id] : was.filter((x) => x !== u.id)));
                    clear("recipients");
                  }} />
                {u.name} <span className="muted">· {u.department || u.role}</span>
              </label>
            ))}
            {error("recipients") && <p className="form-error" id="fm-recipients-error">{error("recipients")}</p>}
          </fieldset>
          <fieldset className="plain field" aria-describedby={errors.fields ? "fm-fields-error" : undefined}>
            <legend>Fields</legend>
            {errors.fields && (
              <ul className="form-error" id="fm-fields-error" tabIndex={-1}>
                {errors.fields.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            )}
            <ol className="fm-fields">
              {fields.map((f, i) => (
                <li key={f.key} className="fm-field">
                  <fieldset className="plain stack">
                    <legend>Field {i + 1}</legend>
                    <div className="field">
                      <label htmlFor={`fm-label-${f.key}`}>Label</label>
                      <input id={`fm-label-${f.key}`} value={f.label} maxLength={120} onChange={(e) => change(f.key, { label: e.target.value })} />
                    </div>
                    <div className="field">
                      <label htmlFor={`fm-kind-${f.key}`}>Takes</label>
                      <select id={`fm-kind-${f.key}`} value={f.kind} onChange={(e) => change(f.key, { kind: e.target.value as FieldKind })}>
                        {(Object.keys(KIND_LABEL) as FieldKind[]).map((k) => (
                          <option key={k} value={k}>
                            {KIND_LABEL[k]}
                          </option>
                        ))}
                      </select>
                    </div>
                    {f.kind === "choice" && (
                      <div className="field">
                        <label htmlFor={`fm-choices-${f.key}`}>Choices, one on each line</label>
                        <textarea id={`fm-choices-${f.key}`} rows={3} value={f.choices} onChange={(e) => change(f.key, { choices: e.target.value })} />
                      </div>
                    )}
                    <div className="field">
                      <label htmlFor={`fm-help-${f.key}`}>Help text (optional)</label>
                      <input id={`fm-help-${f.key}`} value={f.help} maxLength={300} onChange={(e) => change(f.key, { help: e.target.value })} />
                    </div>
                    <label className="check" htmlFor={`fm-required-${f.key}`}>
                      <input id={`fm-required-${f.key}`} type="checkbox" checked={f.required} onChange={(e) => change(f.key, { required: e.target.checked })} />
                      Required
                    </label>
                    <div className="actions">
                      <button type="button" className="btn btn-sm" disabled={i === 0} onClick={() => move(i, -1)}>
                        Move up <span className="sr-only">field {i + 1}</span>
                      </button>
                      <button type="button" className="btn btn-sm" disabled={i === fields.length - 1} onClick={() => move(i, 1)}>
                        Move down <span className="sr-only">field {i + 1}</span>
                      </button>
                      <button type="button" className="btn btn-sm" disabled={fields.length === 1} onClick={() => setFields((all) => all.filter((x) => x.key !== f.key))}>
                        Remove <span className="sr-only">field {i + 1}</span>
                      </button>
                    </div>
                  </fieldset>
                </li>
              ))}
            </ol>
            <button
              type="button"
              className="btn"
              onClick={() => {
                const added = blank();
                focusKey.current = added.key;
                setFields((all) => [...all, added]);
              }}
            >
              Add a field
            </button>
          </fieldset>
          {id && (
            <label className="check" htmlFor="fm-open">
              <input id="fm-open" type="checkbox" checked={open} onChange={(e) => setOpen(e.target.checked)} />
              Open: people can fill it in
            </label>
          )}
          <div className="actions">
            <button type="submit" className="btn btn-primary" aria-disabled={save.isPending}>
              {save.isPending ? "Saving…" : id ? "Save form" : "Create form"}
            </button>
            <Link className="btn" to="/forms">
              Cancel
            </Link>
          </div>
        </form>
      )}
    </div>
  );
}
