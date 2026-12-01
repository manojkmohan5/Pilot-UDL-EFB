/**
 * Forms from the admin portal: the list of open forms, and one form to fill
 * in and send. Who sends it comes from the sign-in, never from the page.
 * A submission is sent once per tap; nothing is retried automatically.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  buildAnswers,
  getForm,
  listForms,
  submitForm,
  type FormField,
  type FormsError,
  type PortalForm,
  type Receipt,
} from "../api/forms";
import { TopBar } from "./TopBar";

function errorText(error: FormsError): string {
  switch (error.kind) {
    case "offline":
      return "You are offline. Forms need a connection. Nothing was sent.";
    case "signed-out":
      return "Sign in to use forms.";
    case "disabled":
      return "Forms are not available on this server.";
    case "not-found":
      return "This form is closed or no longer available.";
    case "invalid":
    case "uncertain":
    case "unavailable":
      return error.message;
  }
}

function FormsFrame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="forms-page">
      <TopBar title={title}>
        <Link className="button button--secondary" to="/">Back to library</Link>
      </TopBar>
      <div className="forms-body">{children}</div>
    </main>
  );
}

export function FormsListPage() {
  const [forms, setForms] = useState<PortalForm[]>();
  const [error, setError] = useState<FormsError>();
  useEffect(() => {
    void listForms().then((result) => (result.ok ? setForms(result.data.forms) : setError(result.error)));
  }, []);
  return (
    <FormsFrame title="Forms">
      <h1>Forms</h1>
      {error && <p role="alert">{errorText(error)}</p>}
      {!error && !forms && <p role="status">Loading forms…</p>}
      {forms && forms.length === 0 && <p>No forms are open.</p>}
      {forms && forms.length > 0 && (
        <ul className="forms-list">
          {forms.map((form) => (
            <li key={form.id}>
              <Link to={`/forms/${form.id}`}>{form.title}</Link>
              {form.description && <p>{form.description}</p>}
            </li>
          ))}
        </ul>
      )}
    </FormsFrame>
  );
}

function FieldInput({
  field,
  value,
  onChange,
  disabled,
}: {
  field: FormField;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  const id = `field-${field.id}`;
  const described = field.help ? `${id}-help` : undefined;
  const common = { id, disabled, "aria-describedby": described, "aria-required": field.required };
  switch (field.kind) {
    case "long_text":
      return <textarea {...common} rows={5} value={value} onChange={(e) => onChange(e.target.value)} />;
    case "number":
      return <input {...common} inputMode="decimal" type="number" step="any" value={value} onChange={(e) => onChange(e.target.value)} />;
    case "date":
      return <input {...common} type="date" value={value} onChange={(e) => onChange(e.target.value)} />;
    case "choice":
      return (
        <select {...common} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose…</option>
          {field.choices.map((choice) => (
            <option key={choice} value={choice}>{choice}</option>
          ))}
        </select>
      );
    case "yes_no":
      return (
        <div aria-labelledby={`${id}-label`} className="forms-yes-no" role="radiogroup">
          {(["yes", "no"] as const).map((option) => (
            <label key={option}>
              <input
                checked={value === option}
                disabled={disabled}
                name={id}
                onChange={() => onChange(option)}
                type="radio"
                value={option}
              />
              {option === "yes" ? "Yes" : "No"}
            </label>
          ))}
        </div>
      );
    default:
      return <input {...common} type="text" value={value} onChange={(e) => onChange(e.target.value)} />;
  }
}

type Phase = "editing" | "sending" | "sent" | "uncertain";

export function FormPage() {
  const formId = Number(useParams().formId);
  const [form, setForm] = useState<PortalForm>();
  const [submittedBy, setSubmittedBy] = useState("");
  const [loadError, setLoadError] = useState<FormsError>();
  const [values, setValues] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [message, setMessage] = useState("");
  const [formChanged, setFormChanged] = useState(false);
  const [phase, setPhase] = useState<Phase>("editing");
  const [receipt, setReceipt] = useState<Receipt>();
  const sending = useRef(false);

  const load = useCallback(() => {
    setLoadError(undefined);
    setForm(undefined);
    setFormChanged(false);
    setFieldErrors({});
    setMessage("");
    void getForm(formId).then((result) => {
      if (result.ok) {
        setForm(result.data.form);
        setSubmittedBy(result.data.submittedBy);
      } else setLoadError(result.error);
    });
  }, [formId]);
  useEffect(load, [load]);

  const send = async () => {
    if (!form || sending.current) return; // one submission per tap
    const { answers, errors } = buildAnswers(form, values);
    setFieldErrors(errors);
    if (Object.keys(errors).length) {
      setMessage("Correct the highlighted fields.");
      return;
    }
    sending.current = true;
    setPhase("sending");
    setMessage("");
    const result = await submitForm(form.id, answers);
    sending.current = false;
    if (result.ok) {
      setReceipt(result.data);
      setPhase("sent");
      return;
    }
    const error = result.error;
    if (error.kind === "uncertain") {
      setPhase("uncertain");
      setMessage(error.message);
      return;
    }
    setPhase("editing");
    if (error.kind === "invalid") {
      setFieldErrors(error.fields);
      setFormChanged(Boolean(error.fields.form));
    }
    setMessage(error.kind === "invalid" && error.fields.form ? error.fields.form.join(" ") : errorText(error));
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (phase === "editing") void send();
  };

  if (loadError) {
    return (
      <FormsFrame title="Form">
        <p role="alert">{errorText(loadError)}</p>
        <Link to="/forms">All forms</Link>
      </FormsFrame>
    );
  }
  if (!form) {
    return (
      <FormsFrame title="Form">
        <p role="status">Loading form…</p>
      </FormsFrame>
    );
  }

  if (phase === "sent" && receipt) {
    return (
      <FormsFrame title={form.title}>
        <h1>{form.title}</h1>
        <section aria-labelledby="receipt-heading" className="forms-receipt" role="status">
          <h2 id="receipt-heading">Form sent</h2>
          <p>
            Received by the admin portal as submission {receipt.id}, from {receipt.submittedBy}, at{" "}
            {new Date(receipt.submittedAt).toLocaleString()}.
          </p>
        </section>
        <div className="forms-actions">
          <Link className="button button--secondary" to="/forms">All forms</Link>
          <button className="button button--secondary" onClick={() => { setValues({}); setReceipt(undefined); setPhase("editing"); }} type="button">
            Fill in a new one
          </button>
        </div>
      </FormsFrame>
    );
  }

  const locked = phase !== "editing";
  return (
    <FormsFrame title={form.title}>
      <h1>{form.title}</h1>
      {form.description && <p>{form.description}</p>}
      <p className="forms-submitted-as">
        Submitted as <strong>{submittedBy}</strong>
      </p>
      <form className="forms-form" noValidate onSubmit={onSubmit}>
        {form.fields.map((field) => {
          const errors = fieldErrors[field.id];
          return (
            <div className={`forms-field${errors ? " forms-field--error" : ""}`} key={field.id}>
              <label htmlFor={`field-${field.id}`} id={`field-${field.id}-label`}>
                {field.label}
                {field.required ? <span aria-hidden="true"> *</span> : <span className="forms-optional"> (optional)</span>}
              </label>
              {field.help && <p className="forms-help" id={`field-${field.id}-help`}>{field.help}</p>}
              <FieldInput
                disabled={locked}
                field={field}
                onChange={(value) => setValues((previous) => ({ ...previous, [field.id]: value }))}
                value={values[field.id] ?? ""}
              />
              {errors && <p className="forms-error">{errors.join(" ")}</p>}
            </div>
          );
        })}
        {(fieldErrors.answers || fieldErrors.submittedBy) && (
          <p className="forms-error">{[...(fieldErrors.answers ?? []), ...(fieldErrors.submittedBy ?? [])].join(" ")}</p>
        )}
        {message && <p className={phase === "uncertain" ? "forms-warning" : "forms-error"} role="alert">{message}</p>}
        {formChanged && (
          <button className="button button--secondary" onClick={load} type="button">Open the form again</button>
        )}
        {phase === "uncertain" ? (
          <div className="forms-actions">
            <p>Check with the form's recipients before sending it again. It is not sent again automatically.</p>
            <button className="button button--secondary" onClick={() => { setPhase("editing"); setMessage(""); }} type="button">
              I have checked: let me send it again
            </button>
          </div>
        ) : (
          <div className="forms-actions">
            <button className="button button--primary" disabled={locked} type="submit">
              {phase === "sending" ? "Sending…" : "Send form"}
            </button>
          </div>
        )}
      </form>
    </FormsFrame>
  );
}
