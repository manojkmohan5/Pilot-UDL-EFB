/**
 * Forms from the admin portal (Team A spec section 13), through the pilot
 * app's own server (/api/integration/forms/). The server sets who submitted
 * a form from the sign-in token, validates the answers, and never retries a
 * submission; this client never retries one either.
 */
import { API_BASE_URL } from "../config/dataSource";
import { authHeaders } from "../auth/runtime";

export type FieldKind = "text" | "long_text" | "number" | "date" | "choice" | "yes_no";

export interface FormField {
  id: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  help: string;
  choices: string[];
}

export interface PortalForm {
  id: number;
  title: string;
  description: string;
  docId: string | null;
  fields: FormField[];
}

export interface Receipt {
  formId: number;
  id: number;
  submittedAt: string;
  submittedBy: string;
}

export type Answer = string | number | boolean;

export type FormsError =
  | { kind: "offline" }
  | { kind: "signed-out" }
  | { kind: "disabled" }
  | { kind: "not-found" }
  | { kind: "invalid"; fields: Record<string, string[]>; message: string }
  | { kind: "uncertain"; message: string }
  | { kind: "unavailable"; message: string };

export type FormsResult<T> = { ok: true; data: T } | { ok: false; error: FormsError };

async function call<T>(path: string, init?: RequestInit): Promise<FormsResult<T>> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}), ...authHeaders() },
    });
  } catch {
    return { ok: false, error: { kind: "offline" } };
  }
  let body: unknown = undefined;
  try {
    body = await response.json();
  } catch {
    // Non-JSON (for example a proxy error page): handled by status below.
  }
  if (response.ok) return { ok: true, data: body as T };
  const error = (body as { error?: { code?: string; message?: string; details?: { fields?: Record<string, string[]> } } } | undefined)?.error;
  const message = error?.message ?? "The admin portal could not be reached.";
  if (response.status === 401) return { ok: false, error: { kind: "signed-out" } };
  if (response.status === 403 && error?.code === "FEATURE_DISABLED") return { ok: false, error: { kind: "disabled" } };
  if (response.status === 404) return { ok: false, error: { kind: "not-found" } };
  if (response.status === 400) return { ok: false, error: { kind: "invalid", fields: error?.details?.fields ?? {}, message } };
  if (response.status === 503 && error?.code === "submission_outcome_unknown") return { ok: false, error: { kind: "uncertain", message } };
  return { ok: false, error: { kind: "unavailable", message } };
}

export const listForms = () => call<{ forms: PortalForm[] }>("/api/integration/forms/");

export const getForm = (id: number) => call<{ form: PortalForm; submittedBy: string }>(`/api/integration/forms/${id}/`);

export const submitForm = (id: number, answers: Record<string, Answer>) =>
  call<Receipt>(`/api/integration/forms/${id}/submissions/`, {
    method: "POST",
    body: JSON.stringify({ answers }),
  });

/** Turns what the pilot typed into the values the server expects, with field errors. */
export function buildAnswers(
  form: PortalForm,
  values: Record<string, string>,
): { answers: Record<string, Answer>; errors: Record<string, string[]> } {
  const answers: Record<string, Answer> = {};
  const errors: Record<string, string[]> = {};
  for (const field of form.fields) {
    const raw = (values[field.id] ?? "").trim();
    if (!raw) {
      if (field.required) errors[field.id] = [field.kind === "yes_no" ? "Choose yes or no." : field.kind === "choice" ? "Choose one." : "This field is required."];
      continue;
    }
    switch (field.kind) {
      case "number": {
        const number = Number(raw);
        if (!Number.isFinite(number)) errors[field.id] = ["Enter a number."];
        else answers[field.id] = number;
        break;
      }
      case "date":
        if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) errors[field.id] = ["Enter a date."];
        else answers[field.id] = raw;
        break;
      case "yes_no":
        answers[field.id] = raw === "yes";
        break;
      case "choice":
        if (!field.choices.includes(raw)) errors[field.id] = ["Choose one."];
        else answers[field.id] = raw;
        break;
      default:
        answers[field.id] = field.kind === "long_text" ? (values[field.id] ?? "") : raw;
    }
  }
  return { answers, errors };
}
