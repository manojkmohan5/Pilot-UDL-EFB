/** /forms/:id: fill in a form and send it to its recipients. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { api } from "../../app/api";
import { usePageTitle } from "../../app/pageTitle";
import { errorsOf, formsKeys, names, useForm } from "./queries";
import type { Answer, FormField, Submission } from "./types";

type Values = Record<string, string | boolean | undefined>;

function FieldInput({ field, value, error, onChange, base }: {
  field: FormField; value: string | boolean | undefined; error?: string; onChange: (v: string | boolean) => void; base: string;
}) {
  const id = `${base}-${field.id}`;
  const described = [field.help ? `${id}-help` : "", error ? `${id}-error` : ""].filter(Boolean).join(" ") || undefined;
  const label = `${field.label}${field.required ? " (required)" : ""}`;
  const common = { id, "aria-invalid": error ? true : undefined, "aria-describedby": described, "aria-required": field.required || undefined };
  const help = field.help && <span className="hint" id={`${id}-help`}>{field.help}</span>;
  const problem = error && <p className="form-error" id={`${id}-error`}>{error}</p>;
  if (field.kind === "yes_no") {
    return (
      <fieldset className="plain field" aria-describedby={described} aria-invalid={error ? true : undefined}>
        <legend>{label}</legend>
        {(["Yes", "No"] as const).map((word) => (
          <label key={word} className="check" htmlFor={`${id}-${word}`}>
            <input id={`${id}-${word}`} type="radio" name={id} checked={value === (word === "Yes")} onChange={() => onChange(word === "Yes")} /> {word}
          </label>
        ))}
        {help}
        {problem}
      </fieldset>
    );
  }
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {field.kind === "long_text" ? (
        <textarea {...common} rows={5} maxLength={4000} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />
      ) : field.kind === "choice" ? (
        <select {...common} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose…</option>
          {field.choices.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      ) : (
        <input
          {...common}
          type={field.kind === "date" ? "date" : "text"}
          inputMode={field.kind === "number" ? "decimal" : undefined}
          maxLength={field.kind === "text" ? 500 : undefined}
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {help}
      {problem}
    </div>
  );
}

export function FillPage() {
  const { id } = useParams();
  const form = useForm(id);
  usePageTitle(form.data?.title ?? "Form");
  const queryClient = useQueryClient();
  const base = useId();
  const [values, setValues] = useState<Values>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [summary, setSummary] = useState({ text: "", n: 0 });
  const [sent, setSent] = useState<Submission | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  // a yes-or-no field is a pair of radio buttons named after it; any other field has its own id
  const focusField = (fieldId: string | undefined) => {
    if (!fieldId) return;
    window.requestAnimationFrame(() => {
      const target = document.getElementById(`${base}-${fieldId}`) ?? formRef.current?.querySelector<HTMLElement>(`[name="${base}-${fieldId}"]`);
      target?.focus();
    });
  };

  const send = useMutation({
    mutationFn: () => {
      const answers: Record<string, Answer> = {};
      for (const f of form.data!.fields) {
        const v = values[f.id];
        if (v === undefined || v === "") continue;
        answers[f.id] = typeof v === "string" ? v.trim() : v;
      }
      return api<Submission>(`/api/forms/${id}/submit/`, { method: "POST", body: { answers } });
    },
    onSuccess: (data) => {
      setSent(data);
      setErrors({});
      void queryClient.invalidateQueries({ queryKey: formsKeys.all });
    },
    onError: (e) => {
      const byField = errorsOf(e);
      const own = Object.fromEntries(Object.entries(byField).filter(([k]) => /^f\d+$/.test(k)).map(([k, v]) => [k, v[0]]));
      setErrors(own);
      const other = Object.entries(byField).filter(([k]) => !/^f\d+$/.test(k)).flatMap(([, v]) => v);
      const text = Object.keys(own).length ? "Not sent. Fix the fields marked below." : `Not sent. ${other[0] ?? e.message}`;
      setSummary((s) => ({ text, n: s.n + 1 }));
      focusField(form.data?.fields.find((f) => own[f.id])?.id);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!send.isPending) send.mutate();
  };

  if (form.isPending) return <p className="page-status" role="status">Loading the form…</p>;
  if (!form.data) return <p className="page-status" role="alert">{form.error?.message ?? "This form could not be loaded."} <Link to="/forms">Back to the forms</Link></p>;
  const f = form.data;
  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">
          <Link to="/forms">Forms</Link>
        </p>
        <h1>{f.title}</h1>
        {f.description && <p className="lede">{f.description}</p>}
        <p className="muted">
          Sent to {names(f.recipients)}
          {f.document ? (
            <>
              {" "}· for <Link to={`/library/${encodeURIComponent(f.document.doc_id)}`}>{f.document.doc_id}</Link>
            </>
          ) : null}
          .
        </p>
      </header>
      {sent ? (
        <section className="panel panel-body stack" aria-labelledby="sent-heading">
          <h2 id="sent-heading" tabIndex={-1} ref={(el) => el?.focus()}>
            Sent to {names(sent.recipients)}.
          </h2>
          <p>
            It is in their inbox now. <Link to={`/forms/submissions/${sent.id}`}>Open what you sent</Link> or{" "}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setSent(null);
                setValues({});
                setErrors({});
                setSummary((s) => ({ text: "", n: s.n + 1 }));
                focusField(f.fields[0]?.id);
              }}
            >
              Fill it in again
            </button>
          </p>
        </section>
      ) : !f.can.fill.ok ? (
        <p className="banner" role="status">{f.can.fill.why}</p>
      ) : (
        <form ref={formRef} className="panel panel-body stack" onSubmit={submit} noValidate>
          {summary.text && (
            <p key={summary.n} role="alert" className="form-error">
              {summary.text}
            </p>
          )}
          {f.fields.map((field) => (
            <FieldInput
              key={field.id}
              base={base}
              field={field}
              value={values[field.id]}
              error={errors[field.id]}
              onChange={(v) => {
                setValues((was) => ({ ...was, [field.id]: v }));
                setErrors((was) => ({ ...was, [field.id]: "" }));
              }}
            />
          ))}
          <div className="actions">
            <button type="submit" className="btn btn-primary" aria-disabled={send.isPending}>
              {send.isPending ? "Sending…" : `Send to ${names(f.recipients)}`}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
