import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "../../app/api";
import type { FormDef, FormsResponse, Inbox, Submission } from "./types";

export const formsKeys = {
  all: ["forms"] as const,
  list: (doc = "") => ["forms", "list", doc] as const,
  one: (id: string) => ["forms", "one", id] as const,
  inbox: ["forms", "inbox"] as const,
  unread: ["forms", "unread"] as const,
  submission: (id: string) => ["forms", "submission", id] as const,
};

export function useForms(doc = "") {
  return useQuery({
    queryKey: formsKeys.list(doc),
    queryFn: ({ signal }) => api<FormsResponse>(`/api/forms/${doc ? `?${new URLSearchParams({ doc })}` : ""}`, { signal }),
  });
}

export function useForm(id: string | undefined) {
  return useQuery({
    queryKey: formsKeys.one(id ?? ""),
    queryFn: ({ signal }) => api<FormDef>(`/api/forms/${id}/`, { signal }),
    enabled: Boolean(id),
  });
}

export function useInbox() {
  return useQuery({ queryKey: formsKeys.inbox, queryFn: ({ signal }) => api<Inbox>("/api/forms/inbox/", { signal }) });
}

/** How many forms sent to you are not opened yet: the menu shows it. */
export function useUnread() {
  return useQuery({ queryKey: formsKeys.unread, queryFn: ({ signal }) => api<{ unread: number }>("/api/forms/unread/", { signal }) });
}

export function useSubmission(id: string | undefined) {
  return useQuery({
    queryKey: formsKeys.submission(id ?? ""),
    queryFn: ({ signal }) => api<Submission>(`/api/forms/submissions/${id}/`, { signal }),
    enabled: Boolean(id),
    refetchInterval: false, // opening it marks it read; once is enough
  });
}

/** A 400's messages by field ("f2", "title", "fields", ...), every message of each. */
export function errorsOf(error: Error): Record<string, string[]> {
  if (!(error instanceof ApiError) || error.status !== 400 || !error.body || typeof error.body !== "object") return {};
  const out: Record<string, string[]> = {};
  for (const [key, value] of Object.entries(error.body as Record<string, unknown>)) {
    if (Array.isArray(value)) out[key] = value.filter((m): m is string => typeof m === "string");
  }
  return out;
}

/** Alex Rivera; Alex Rivera and Dana Brooks; Alex Rivera, Dana Brooks and Priya Nair (as the server writes it). */
export function names(people: { name: string }[]): string {
  const all = people.map((p) => p.name);
  return all.length <= 1 ? (all[0] ?? "nobody") : `${all.slice(0, -1).join(", ")} and ${all[all.length - 1]}`;
}
