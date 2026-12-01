import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Document, Revision } from "../../app/types";
import ReviewRoutes from ".";
import type { CompareResult, TopicDetail } from "./types";

function revision(id: number, number: number, state: Revision["state"], state_label: string): Revision {
  return {
    id, doc_id: "FOM", number, label: `Rev ${number}`, status: state === "review" ? "review" : "released", state, state_label,
    issue: "", source: "client", revision_date: null, effective_date: null, revision_date_differs: false, change_summary: "", classification: "", counts: {}, compliance: [],
    pdf_pages: 0, has_xml: true, has_pdf: false, content_version: 1, author: null, created_at: "2026-10-01T00:00:00Z",
    submitted_at: null, approved_at: null, approved_by: null, published_at: null, published_by: null,
  };
}

const rev12 = revision(6, 12, "in_force", "In force");
const rev13 = revision(11, 13, "review", "In review");

const fom: Document = {
  id: 3, doc_id: "FOM", title: "Sample Flight Operations Manual", doc_type: "FOM", applicability: "", owner_department: "",
  format: "xml", owner_contact: null, tags: [], review_cycle: "", next_review: null, ssi: true, downloads_allowed: false, pilot_download: "automatic",
  in_force: rev12, upcoming: [], revisions: [rev12, rev13],
};

const result: CompareResult = {
  from: { id: 6, doc_id: "FOM", number: 12, label: "Rev 12", content_version: 1 },
  to: { id: 11, doc_id: "FOM", number: 13, label: "Rev 13", content_version: 1 },
  topics: {
    added: [{ id: "fom-t0901", number: "09.10.1", title: "Reserve Fuel Reference" }],
    removed: [],
    modified: [{ id: "fom-t0025", number: "01.30.4", title: "Fuel Check" }],
    moved: [{ id: "fom-t0005", from: "01.10.5", to: "02.10.1", title: "Crew Briefing" }],
    renumbered: [],
  },
  blocks: { added: ["fom-p09001"], removed: ["fom-p01510"], modified: ["fom-p00120"] },
  label_only: 2,
  changed: 3,
  possible_moves: [],
  possible_moves_checked: { removed: 0, added: 1, complete: true },
  rows: [
    { node_id: "fom-t0005", kinds: ["moved"], a: { number: "01.10.5", title: "Crew Briefing", section: "01.10 General", chapter: "01 Sample Chapter" }, b: { number: "02.10.1", title: "Crew Briefing", section: "02.10 Planning", chapter: "02 Sample Chapter" } },
    { node_id: "fom-t0025", kinds: ["modified"], a: { number: "01.30.4", title: "Fuel Check", section: "01.30 Fuel", chapter: "01 Sample Chapter" }, b: { number: "01.30.4", title: "Fuel Check", section: "01.30 Fuel", chapter: "01 Sample Chapter" } },
    { node_id: "fom-t0901", kinds: ["added"], a: null, b: { number: "09.10.1", title: "Reserve Fuel Reference", section: "09.10 Fuel", chapter: "09 Sample Chapter" } },
  ],
};

const detail: TopicDetail = {
  topic: { a: result.rows[1].a, b: result.rows[1].b, kinds: ["modified"] },
  blocks: [
    {
      block_id: "fom-p00120", kind: "para", change: "modified",
      a: { text: "The crew should check the fuel.", content: {} }, b: { text: "The crew must check the fuel.", content: {} },
      diff: [{ op: "eq", text: "The crew " }, { op: "del", text: "should " }, { op: "ins", text: "must " }, { op: "eq", text: "check the fuel." }],
    },
    {
      block_id: "fom-p00121", kind: "list", change: "modified",
      a: { text: "", content: { items: ["Alpha", "Bravo"] } }, b: { text: "", content: { items: ["Alpha", "Charlie"] } },
      diff: [{ op: "eq", a: "Alpha", b: "Alpha" }, { op: "mod", a: "Bravo", b: "Charlie", diff: [{ op: "del", text: "Bravo" }, { op: "ins", text: "Charlie" }] }],
    },
    { block_id: "fom-p01510", kind: "caution", change: "removed", a: { text: "Do not cross-feed.", content: {} }, b: null },
  ],
};

function json(body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
}

let marks: string[] = [];

const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
  const url = String(input);
  if (url.startsWith("/api/documents/")) return json([fom]);
  if (url.includes("/reviewed/")) {
    const nodeId = decodeURIComponent(url.split("/reviewed/")[1].replace(/\/$/, ""));
    if (init?.method === "PUT") marks = [...marks, nodeId];
    if (init?.method === "DELETE") marks = marks.filter((id) => id !== nodeId);
    return json(nodeId ? { node_id: nodeId, reviewed: init?.method === "PUT" } : { node_ids: marks });
  }
  if (url.includes("/key-check/")) return json({ available: false, rows: [] });
  if (url.includes("/topics/")) return json(detail);
  if (url.startsWith("/api/review/compare/")) return json(result);
  return Promise.resolve(new Response("{}", { status: 404 }));
});

function renderAt(path: string) {
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="compare/*" element={<ReviewRoutes />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Compare page", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockClear();
    marks = [];
  });

  it("defaults to the revision in force and the latest, and lists rows with kinds as words", async () => {
    renderAt("/compare");
    expect(await screen.findByRole("heading", { name: "Compare revisions", level: 1 })).toBeTruthy();
    expect((screen.getByLabelText("From") as HTMLSelectElement).value).toBe("6");
    expect((screen.getByLabelText("To") as HTMLSelectElement).value).toBe("11");
    expect(screen.getByRole("option", { name: "Rev 12 · In force", selected: true })).toBeTruthy();

    const table = await screen.findByRole("table", { name: /Changed topics/ });
    const moved = within(table).getByRole("row", { name: /Crew Briefing/ });
    expect(within(moved).getByText("Moved")).toBeTruthy();
    expect(moved.textContent).toContain("becomes");
    expect(within(table).getByText("Added")).toBeTruthy();

    expect(screen.getByText("1 topic added")).toBeTruthy();
    expect(screen.getByText("2 cross-reference labels changed number only and are not counted as changes.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "All changes 3" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("heading", { name: "Answer-key check" })).toBeNull();
    expect(document.title).toBe("Compare revisions · United Document Library");
  });

  it("shows the answer-key check in a region the keyboard can scroll", async () => {
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input: RequestInfo | URL) =>
      String(input).includes("/key-check/")
        ? json({ available: true, rows: [{ name: "Topics added", ours: 1, theirs: 1, ok: true, only_ours: [], only_theirs: [] }] })
        : usual(input),
    );
    try {
      renderAt("/compare");
      expect(await screen.findByRole("heading", { name: "Answer-key check" })).toBeTruthy();
      expect(screen.getByRole("region", { name: "Answer-key check table" }).tabIndex).toBe(0);
    } finally {
      fetchMock.mockImplementation(usual);
    }
  });

  it("filter buttons put the kind in the request", async () => {
    renderAt("/compare");
    fireEvent.click(await screen.findByRole("button", { name: "Moved 1" }));
    expect(screen.getByRole("button", { name: "Moved 1" }).getAttribute("aria-pressed")).toBe("true");
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("kind=moved"))).toBe(true));
  });

  it("keeps a space typed at the end of the text filter while the query catches up", async () => {
    renderAt("/compare?doc=FOM");
    const box = (await screen.findByLabelText("Filter by number, title or node id")) as HTMLInputElement;
    fireEvent.change(box, { target: { value: "fuel " } });
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("q=fuel"))).toBe(true));
    expect(box.value).toBe("fuel ");
    fireEvent.change(box, { target: { value: "fuel check" } });
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("q=fuel+check"))).toBe(true));
    expect(box.value).toBe("fuel check");
  });

  it("keeps a filter chosen while the text filter is still waiting", async () => {
    renderAt("/compare?doc=FOM");
    const moved = await screen.findByRole("button", { name: "Moved 1" });
    fireEvent.change(screen.getByLabelText("Filter by number, title or node id"), { target: { value: "fuel" } });
    fireEvent.click(moved);
    await vi.waitFor(() =>
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes("kind=moved") && String(url).endsWith("q=fuel"))).toBe(true),
    );
    expect(screen.getByRole("button", { name: "Moved 1" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("opens a topic and shows word, list and removed-block diffs with hidden prefixes", async () => {
    renderAt("/compare?doc=FOM");
    fireEvent.click(await screen.findByRole("button", { name: "Fuel Check" }));
    const panel = await screen.findByRole("region", { name: /Fuel Check/ });
    await within(panel).findByText("should", { exact: false });

    const dels = panel.querySelectorAll("del");
    const inses = panel.querySelectorAll("ins");
    expect(dels.length).toBeGreaterThan(0);
    expect(inses.length).toBeGreaterThan(0);
    dels.forEach((el) => expect(el.textContent?.startsWith("Removed: ")).toBe(true));
    inses.forEach((el) => expect(el.textContent?.startsWith("Added: ")).toBe(true));
    panel.querySelectorAll("del, ins").forEach((el) => expect(el.firstElementChild?.className).toBe("sr-only"));

    expect(within(panel).getByRole("link", { name: "Read in library" }).getAttribute("href")).toBe("/library/FOM/rev/11?node=fom-t0025");

    fireEvent.click(within(panel).getByRole("button", { name: "Inline" }));
    const inline = within(panel).getByRole("article", { name: /Paragraph fom-p00120/ });
    expect(inline.textContent).toBe("ParagraphModifiedfom-p00120The crew Removed: should Added: must check the fuel.");
    expect(within(panel).getByRole("article", { name: /Caution fom-p01510, removed/ }).textContent).toContain("Removed: Do not cross-feed.");
  });
});

describe("Compare page at the airline's size", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockClear();
    marks = [];
  });

  function withResult(over: Partial<CompareResult>) {
    const usual = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input: RequestInfo | URL, init?: RequestInit) =>
      String(input).startsWith("/api/review/compare/?") ? json({ ...result, ...over }) : usual(input, init),
    );
    return () => fetchMock.mockImplementation(usual);
  }

  it("hides renumbered topics behind a switch and counts every filter", async () => {
    const renumbered = {
      node_id: "fom-t0006", kinds: ["renumbered" as const],
      a: { number: "01.10.6", title: "Crew Rest", section: "01.10 General", chapter: "01 Sample Chapter" },
      b: { number: "01.10.5", title: "Crew Rest", section: "01.10 General", chapter: "01 Sample Chapter" },
    };
    const restore = withResult({ rows: [...result.rows, renumbered], topics: { ...result.topics, renumbered: [{ id: "fom-t0006", from: "01.10.6", to: "01.10.5", title: "Crew Rest" }] } });
    try {
      renderAt("/compare?doc=FOM");
      const table = await screen.findByRole("table", { name: /Changed topics/ });
      expect(within(table).queryByRole("button", { name: "Crew Rest" })).toBeNull();
      expect(screen.getByRole("button", { name: "Added 1" })).toBeTruthy();
      expect(screen.getByRole("button", { name: "Modified 1" })).toBeTruthy();
      fireEvent.click(screen.getByLabelText("Show renumbered topics (1)"));
      expect(await within(screen.getByRole("table", { name: /Changed topics/ })).findByRole("button", { name: "Crew Rest" })).toBeTruthy();
    } finally {
      restore();
    }
  });

  it("groups changes by chapter, lists the chapters, and says whether a moved topic's text changed", async () => {
    renderAt("/compare?doc=FOM");
    const chapters = await screen.findByRole("navigation", { name: "Chapters with changes" });
    expect(within(chapters).getAllByRole("button").map((b) => b.textContent)).toEqual(["02 Sample Chapter1", "01 Sample Chapter1", "09 Sample Chapter1"]);
    const table = screen.getByRole("table", { name: /Changed topics/ });
    const group = within(table).getByText("02 Sample Chapter").closest("th")!;
    expect(group.textContent).toBe("02 Sample Chapter · 1 change · 0 reviewed");
    const moved = within(table).getByRole("row", { name: /Crew Briefing/ });
    expect(within(moved).getByText("Text unchanged")).toBeTruthy();
    expect(moved.textContent).toContain("Chapter 01, Sample Chapter");
    expect(moved.textContent).toContain("Chapter 02, Sample Chapter");
    expect(screen.getByText("How compare works")).toBeTruthy();
  });

  it("ticks a change as reviewed, counts it, and walks the changes with Next and the N key", async () => {
    renderAt("/compare?doc=FOM");
    expect(await screen.findByText("Reviewed 0 of 3")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: "Reviewed: Fuel Check" }));
    expect(await screen.findByText("Reviewed 1 of 3")).toBeTruthy();
    await vi.waitFor(() =>
      expect(fetchMock.mock.calls.some(([url, init]) => String(url) === "/api/review/compare/6/11/reviewed/fom-t0025/" && init?.method === "PUT")).toBe(true),
    );

    const opened = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-current") === "true";
    fireEvent.click(screen.getByRole("button", { name: "Next change" }));
    await vi.waitFor(() => expect(opened("Crew Briefing")).toBe(true)); // the first row opens
    const list = screen.getByRole("table", { name: /Changed topics/ });
    fireEvent.keyDown(list, { key: "n" }); // the keys work where focus is in the list or the open topic
    await vi.waitFor(() => expect(opened("Fuel Check")).toBe(true));
    fireEvent.keyDown(screen.getByLabelText("Filter by number, title or node id"), { key: "n" }); // typing: not a shortcut
    fireEvent.keyDown(list, { key: "n", repeat: true }); // a held key does not run through the list
    expect(opened("Fuel Check")).toBe(true);
    fireEvent.keyDown(screen.getByRole("checkbox", { name: "Reviewed: Fuel Check" }), { key: "p" }); // after a tick, still a shortcut
    await vi.waitFor(() => expect(opened("Crew Briefing")).toBe(true));
    fireEvent.keyDown(document.body, { key: "n" }); // elsewhere on the page the letters are just letters
    expect(opened("Crew Briefing")).toBe(true);
  });

  it("flags a possible hidden move and opens both topics side by side", async () => {
    const a = { number: "01.20.3", title: "Old Fuel Note", section: "01.20 Fuel", chapter: "01 Sample Chapter" };
    const b = { number: "09.10.1", title: "Reserve Fuel Reference", section: "09.10 Fuel", chapter: "09 Sample Chapter" };
    const restore = withResult({
      possible_moves: [{ removed: "fom-t0099", added: "fom-t0901", similarity: 0.92, a, b }],
      possible_moves_checked: { removed: 1, added: 1, complete: true },
    });
    try {
      renderAt("/compare?doc=FOM");
      const panel = await screen.findByRole("region", { name: "Possible hidden moves" });
      expect(within(panel).getByText("Possibly moved")).toBeTruthy();
      expect(panel.textContent).toContain("92% of the text is the same.");
      fireEvent.click(within(panel).getByRole("button", { name: /Open both side by side/ }));
      expect(await screen.findByRole("heading", { name: "Possible hidden move, side by side" })).toBeTruthy();
      await vi.waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/topics/fom-t0099/"))).toBe(true));
    } finally {
      restore();
    }
  });

  it("says when no hidden move was found", async () => {
    const restore = withResult({ possible_moves: [], possible_moves_checked: { removed: 1, added: 1, complete: true } });
    try {
      renderAt("/compare?doc=FOM");
      const panel = await screen.findByRole("region", { name: "Possible hidden moves" });
      expect(panel.textContent).toContain("None found. The 1 removed topic was checked against the 1 added one, and none share their text.");
    } finally {
      restore();
    }
  });
});

