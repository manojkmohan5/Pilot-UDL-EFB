/** Fixtures and a render helper shared by the WS2 tests. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";

import type { Document, Revision, User } from "../../app/types";

export const alex: User = { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "Sample Flight Standards" };
export const dana: User = { id: 2, username: "dana.brooks", name: "Dana Brooks", role: "owner", department: "Sample Technical Publications" };

export function revision(over: Partial<Revision>): Revision {
  return {
    id: 1, doc_id: "FM-S100", number: 2, label: "15 JUL 2026", status: "released", state: "in_force", state_label: "In force",
    issue: "", source: "client", revision_date: "2026-07-01", effective_date: "2026-07-15", revision_date_differs: true,
    change_summary: "", classification: "",
    counts: {}, compliance: [], pdf_pages: 0, has_xml: true, has_pdf: true, content_version: 1, author: null, created_at: "2026-07-01T10:00:00Z",
    submitted_at: null, approved_at: null, approved_by: null, published_at: null, published_by: null, ...over,
  };
}

export function doc(over: Partial<Document>): Document {
  return {
    id: 1, doc_id: "FM-S100", title: "Sample Flight Manual - SAMPLE-100", doc_type: "FM", applicability: "SAMPLE-100",
    owner_department: "Sample Flight Standards", format: "xml", owner_contact: alex, tags: ["Limitations"], review_cycle: "12 months",
    next_review: "2027-07-15", ssi: true, downloads_allowed: true, pilot_download: "automatic", in_force: null, upcoming: [], revisions: [], ...over,
  };
}

const rev2 = revision({});
const rev3 = revision({
  id: 2, number: 3, label: "01 DEC 2026", state: "scheduled", state_label: "Scheduled", revision_date: "2026-11-02", effective_date: "2026-12-01",
});
const fom12 = revision({ id: 3, doc_id: "FOM", number: 12, label: "15 MAY 2026", revision_date: "2026-05-01", effective_date: "2026-05-15" });
const fom13 = revision({
  id: 4, doc_id: "FOM", number: 13, label: "20 NOV 2026", status: "review", state: "review", state_label: "In review", source: "team",
  author: alex, created_at: "2026-10-01T15:00:00Z", revision_date: "2026-10-01", effective_date: "2026-11-20",
});

export const fm = doc({ in_force: rev2, upcoming: [rev3], revisions: [rev3, rev2] });
export const fom = doc({
  id: 2, doc_id: "FOM", title: "Sample Flight Operations Manual", doc_type: "FOM", applicability: "ALL", ssi: false,
  tags: [], review_cycle: "", next_review: null, in_force: fom12, revisions: [fom13, fom12],
});
export const wom = doc({
  id: 3, doc_id: "WOM", title: "Sample Worldwide Operations Manual", doc_type: "WOM", applicability: "ALL", ssi: false,
  owner_department: "Sample Technical Publications", owner_contact: dana, tags: ["Stations"], next_review: "2026-07-15",
});

/** Stub `fetch`: `routes` maps a URL prefix to the JSON body it answers with. */
export function stubFetch(routes: Record<string, unknown>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, init });
      const key = Object.keys(routes).find((prefix) => url.startsWith(prefix));
      const body = key ? JSON.stringify(routes[key]) : "{}";
      return Promise.resolve(new Response(body, { status: key ? 200 : 404, headers: { "Content-Type": "application/json" } }));
    }),
  );
  return calls;
}

export function renderAt(path: string, element: ReactElement, route = "*") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
