/** Query keys of the release screens (all start with "release") and the refresh after a change. */
import { useQueryClient } from "@tanstack/react-query";

import { ApiError } from "../../app/api";

export const releaseKeys = {
  approved: ["release", "approved"] as const,
  releases: ["release", "releases"] as const,
  effective: (on: string) => ["release", "effective", on] as const,
  consumers: ["release", "consumers"] as const,
  distribution: ["release", "distribution"] as const,
  events: ["release", "events"] as const,
  samples: ["release", "samples"] as const,
  resolve: (doc: string, node: string, on: string) => ["release", "resolve", doc, node, on] as const,
  open: (doc: string, node: string, on: string) => ["release", "open", doc, node, on] as const,
  classify: (doc: string, from: number, to: number, node: string) => ["release", "classify", doc, from, to, node] as const,
  audit: (doc: string, action: string, actor: string, page: number) => ["release", "audit", doc, action, actor, page] as const,
  actions: ["release", "actions"] as const,
  users: ["release", "users"] as const,
};

/** After a publish, a pull or a consumer change: every release screen, the documents (dashboard,
 * library) and the review queue, which lists approved revisions. */
export function useRefresh() {
  const queryClient = useQueryClient();
  return () => {
    for (const key of ["release", "documents", "review"]) queryClient.invalidateQueries({ queryKey: [key] });
  };
}

/** The message a 400 gives for `field` ({"field": ["..."]}); null when the error is about
 * something else (a refusal, a server or network failure), which is not the field's fault. */
export function fieldError(error: Error, field: string): string | null {
  if (!(error instanceof ApiError) || error.status !== 400) return null;
  const messages = (error.body as Record<string, unknown> | null)?.[field];
  return Array.isArray(messages) && typeof messages[0] === "string" ? messages[0] : null;
}

/** A message to show. `field` marks it as that input's error; `n` makes a repeat a new node,
 * so a screen reader announces the same text again. */
export interface Problem {
  text: string;
  field: boolean;
  n: number;
}

export function nextProblem(previous: Problem | null, text: string, field: boolean): Problem {
  return { text, field, n: (previous?.n ?? 0) + 1 };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** A date as YYYY-MM-DD in the browser's calendar; today by default. */
export function isoDay(date: Date = new Date()): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** A whole date. A date field reports year 0002, 0020, 0202 while the year is typed: not a date
 * anyone means here, so those are not whole yet. */
export function isDay(value: string): boolean {
  return DAY.test(value) && value >= "1900-01-01";
}
