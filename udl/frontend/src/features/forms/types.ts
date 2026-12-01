/** Fillable forms: what /api/forms/ answers. */

export interface Decision {
  ok: boolean;
  why: string;
}

export type FieldKind = "text" | "long_text" | "number" | "date" | "choice" | "yes_no";

export const KIND_LABEL: Record<FieldKind, string> = {
  text: "Short text",
  long_text: "Long text",
  number: "Number",
  date: "Date",
  choice: "One of a list",
  yes_no: "Yes or no",
};

export interface FormField {
  id: string;
  label: string;
  kind: FieldKind;
  required: boolean;
  help: string;
  choices: string[];
}

export interface Person {
  id: number;
  name: string;
}

export interface FormDef {
  id: number;
  title: string;
  description: string;
  document: { doc_id: string; title: string } | null;
  fields: FormField[];
  recipients: Person[];
  is_open: boolean;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  can: { edit: Decision; fill: Decision };
}

export interface FormsResponse {
  forms: FormDef[];
  can_create: Decision;
}

export type Answer = string | number | boolean;

/** A form that was sent. `read` is null for its sender; `fields` and `answers` only when opened. */
export interface Submission {
  id: number;
  form: number;
  form_title: string;
  submitted_by: string;
  via: string | null;
  submitted_at: string;
  recipients: (Person & { read_at: string | null })[];
  read: boolean | null;
  handled: { at: string; by: string | null; note: string } | null;
  can: { handle: Decision };
  fields?: FormField[];
  answers?: Record<string, Answer>;
}

export interface Inbox {
  unread: number;
  received: Submission[];
  sent: Submission[];
}
