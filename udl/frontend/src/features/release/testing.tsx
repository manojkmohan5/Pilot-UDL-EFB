/** Fixtures and helpers shared by the WS4 tests. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";

import type { Revision, User } from "../../app/types";

export const alex: User = { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "Sample Flight Standards" };
export const sam: User = { id: 4, username: "sam.okafor", name: "Sam Okafor", role: "approver", department: "Chief pilot's office" };

export function revision(over: Partial<Revision>): Revision {
  return {
    id: 1, doc_id: "FM-S100", number: 2, label: "Rev 2", status: "released", state: "in_force", state_label: "In force",
    issue: "", source: "client", revision_date: "2026-07-01", effective_date: "2026-07-15", revision_date_differs: true,
    change_summary: "", classification: "",
    counts: {}, compliance: [], pdf_pages: 0, has_xml: true, has_pdf: true, content_version: 1, author: null, created_at: "2026-07-01T10:00:00Z",
    submitted_at: null, approved_at: null, approved_by: null, published_at: null, published_by: null, ...over,
  };
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export interface Call {
  url: string;
  method: string;
  body: unknown;
}

/** Stub `fetch`: `answer` gets each request and returns its Response (or a promise of one, to hold
 * a request open); undefined is a 404. */
export function stubApi(answer: (call: Call) => Response | Promise<Response> | undefined): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const call = { url: String(input), method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
      calls.push(call);
      return answer(call) ?? json({ detail: "Not found." }, 404);
    }),
  );
  return calls;
}

/** Render `element` at `path`. The client is returned too, so a test can refetch as the 30-second
 * poll would; pass the app's own client (makeQueryClient) to test retries. */
export function renderAt(
  path: string,
  element: ReactElement,
  route = "*",
  extra?: ReactElement,
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  const result = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={element} />
          {extra}
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, client };
}
