import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { User } from "../../app/types";
import ReviewRoutes from ".";
import type { CompareResult, Queue, QueueItem } from "./types";

const alex: User = { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "Sample Flight Standards" };
const jordan: User = { id: 3, username: "jordan.chen", name: "Jordan Chen", role: "reviewer", department: "Sample Flight Standards" };

const WHY = "You uploaded this revision, so a different person has to review it.";

function item(canReview: boolean): QueueItem {
  return {
    id: 11, doc_id: "FOM", number: 13, label: "Rev 13", status: "review", state: "review", state_label: "In review", source: "team",
    issue: "", revision_date: null, effective_date: null, revision_date_differs: false, change_summary: "", classification: "",
    counts: {}, compliance: [], pdf_pages: 0, has_xml: true,
    has_pdf: false, content_version: 1, author: alex, created_at: "2026-10-01T00:00:00Z", submitted_at: "2026-10-01T15:20:00Z",
    approved_at: null, approved_by: null, published_at: null, published_by: null,
    document_title: "Sample Flight Operations Manual",
    baseline: { id: 6, label: "Rev 12", state: "in_force" },
    comment_count: 1,
    can: {
      submit: { ok: false, why: "Only drafts can be submitted for review." },
      withdraw: canReview ? { ok: false, why: "Only the author or the document's owner contact can withdraw this revision." } : { ok: true, why: "" },
      review: canReview ? { ok: true, why: "" } : { ok: false, why: WHY },
      comment: { ok: true, why: "" },
    },
  };
}

const compare: CompareResult = {
  from: { id: 6, doc_id: "FOM", number: 12, label: "Rev 12", content_version: 1 },
  to: { id: 11, doc_id: "FOM", number: 13, label: "Rev 13", content_version: 1 },
  topics: {
    added: [],
    removed: [],
    modified: [
      { id: "fom-t0025", number: "02.10.1", title: "Crew Responsibilities Policy 1" },
      { id: "fom-t0073", number: "04.10.1", title: "Flight Planning Policy 1" },
    ],
    moved: [],
    renumbered: [],
  },
  blocks: { added: [], removed: [], modified: ["fom-p00120"] },
  label_only: 0,
  changed: 2,
  possible_moves: [],
  possible_moves_checked: { removed: 0, added: 1, complete: true },
  rows: [
    { node_id: "fom-t0025", kinds: ["modified"], a: { number: "02.10.1", title: "Crew Responsibilities Policy 1", section: "02.10 Crew", chapter: "02 Sample Chapter" }, b: { number: "02.10.1", title: "Crew Responsibilities Policy 1", section: "02.10 Crew", chapter: "02 Sample Chapter" } },
    { node_id: "fom-t0073", kinds: ["modified"], a: { number: "04.10.1", title: "Flight Planning Policy 1", section: "04.10 Flight Planning", chapter: "04 Sample Chapter" }, b: { number: "04.10.1", title: "Flight Planning Policy 1", section: "04.10 Flight Planning", chapter: "04 Sample Chapter" } },
    { node_id: "fom-t0030", kinds: ["removed"], a: { number: "02.20.3", title: "Retired Crew Policy", section: "02.20 Crew", chapter: "02 Sample Chapter" }, b: null },
    { node_id: "fom-t0006", kinds: ["renumbered"], a: { number: "01.10.6", title: "General Policy 6", section: "01.10 General", chapter: "01 Sample Chapter" }, b: { number: "01.10.5", title: "General Policy 6", section: "01.10 General", chapter: "01 Sample Chapter" } },
  ],
};

const comments = [
  { id: 1, node_id: "fom-t0025", author: jordan, body: 'Changing "should" to "must" makes this step mandatory on every flight.', created_at: "2026-10-02T10:00:00Z" },
];

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function stub(user: User, canReview: boolean, { commentsFail = false } = {}) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.startsWith("/api/auth/me/")) return json({ user });
    if (url.startsWith("/api/review/queue/")) return json({ in_review: [item(canReview)], my_drafts: [], approved: [] } satisfies Queue);
    if (url.includes("/comments/")) return commentsFail ? json({ detail: "Server error." }, 500) : json(comments);
    if (url.includes("/decisions/")) return json([]);
    if (url.includes("/request-changes/") && init?.method === "POST") return json({ ...item(canReview), status: "draft", state: "draft", state_label: "Draft" });
    if (url.includes("/approve/") && init?.method === "POST") return json({ detail: "This revision is not waiting for review." }, 403);
    if (url.startsWith("/api/review/revisions/11/")) return json(item(canReview));
    if (url.includes("/topics/")) return json({ topic: { a: compare.rows[0].a, b: compare.rows[0].b, kinds: ["modified"] }, blocks: [] });
    if (url.startsWith("/api/review/compare/")) return json(compare);
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="review/*" element={<ReviewRoutes />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, client };
}

describe("Review pages", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lists the queue in three panels with an Open link", async () => {
    stub(alex, false);
    renderAt("/review");
    const inReview = await screen.findByRole("region", { name: "In review" });
    const row = within(inReview).getByRole("row", { name: /FOM Rev 13/ });
    expect(within(row).getByText("Alex Rivera")).toBeTruthy();
    expect(within(row).getByText("Rev 12, in force")).toBeTruthy();
    expect(within(row).getByRole("link", { name: "Open FOM Rev 13" }).getAttribute("href")).toBe("/review/11");
    expect(screen.getByRole("region", { name: "Approved and waiting to publish" })).toBeTruthy();
  });

  it("shows Approve disabled with the reason as text for the author", async () => {
    stub(alex, false);
    renderAt("/review/11");
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect((approve as HTMLButtonElement).disabled).toBe(true);
    const reasonId = approve.getAttribute("aria-describedby");
    expect(reasonId && document.getElementById(reasonId)?.textContent).toBe(WHY);
    expect(screen.getAllByText(WHY).length).toBe(2); // next to Approve and next to Request changes
    expect((screen.getByRole("button", { name: "Withdraw" }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByText("Compared with Rev 12, in force")).toBeTruthy();
    expect(screen.getByText("Author: Alex Rivera")).toBeTruthy();

    const changed = await screen.findByRole("table", { name: /Changed topics/ });
    expect(within(changed).queryByText("General Policy 6")).toBeNull(); // renumbered only: not a change
    const crew = within(changed).getByRole("row", { name: /Crew Responsibilities Policy 1/ });
    expect(within(crew).getAllByRole("cell").at(-1)?.textContent).toBe("1"); // the Comments column
    expect(screen.getByText("1 comment")).toBeTruthy();
  });

  it("requires a note to request changes and names the field", async () => {
    const fetchMock = stub(jordan, true);
    renderAt("/review/11");
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));

    const dialog = await screen.findByRole("dialog", { name: "Request changes to FOM Rev 13" });
    const note = within(dialog).getByLabelText("Note (required)");
    fireEvent.click(within(dialog).getByRole("button", { name: "Send back to the owner" }));

    const alert = within(dialog).getByRole("alert");
    expect(alert.textContent).toBe("Note is required: write what has to change before this revision can be approved.");
    expect(note.getAttribute("aria-invalid")).toBe("true");
    expect(note.getAttribute("aria-describedby")).toContain(alert.id);
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/request-changes/"))).toBe(false);

    fireEvent.change(note, { target: { value: "Restore the caution in fom-t0217." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send back to the owner" }));
    expect(await screen.findByText("FOM Rev 13 sent back to the owner with your note. Status: Draft.")).toBeTruthy();
    const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/request-changes/"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ note: "Restore the caution in fom-t0217." });
  });

  it("opens the note dialog empty again after a note was sent", async () => {
    stub(jordan, true);
    renderAt("/review/11");
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    let dialog = await screen.findByRole("dialog", { name: "Request changes to FOM Rev 13" });
    fireEvent.change(within(dialog).getByLabelText("Note (required)"), { target: { value: "First note." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send back to the owner" }));
    expect(await screen.findByText("FOM Rev 13 sent back to the owner with your note. Status: Draft.")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Request changes" }));
    dialog = await screen.findByRole("dialog", { name: "Request changes to FOM Rev 13" });
    expect((within(dialog).getByLabelText("Note (required)") as HTMLTextAreaElement).value).toBe("");
  });

  it("does not carry an earlier action's error into the next dialog", async () => {
    stub(jordan, true);
    renderAt("/review/11");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    const approve = await screen.findByRole("dialog", { name: "Approve FOM Rev 13" });
    fireEvent.click(within(approve).getByRole("button", { name: "Approve" }));
    expect((await within(approve).findByRole("alert")).textContent).toBe("This revision is not waiting for review.");
    fireEvent.click(within(approve).getByRole("button", { name: "Cancel" }));

    fireEvent.click(screen.getByRole("button", { name: "Request changes" }));
    const changes = await screen.findByRole("dialog", { name: "Request changes to FOM Rev 13" });
    expect(within(changes).queryByRole("alert")).toBeNull();
  });

  it("keeps the queue on screen when a refresh fails", async () => {
    stub(alex, false);
    const { client } = renderAt("/review");
    await screen.findByRole("region", { name: "In review" });
    expect(document.title).toBe("Review queue · United Document Library");
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{}", { status: 500 }))));
    await client.refetchQueries();
    expect(await screen.findByText(/Could not refresh the review queue/)).toBeTruthy();
    expect(screen.getByRole("region", { name: "In review" })).toBeTruthy();
  });

  it("says when the comments could not be loaded instead of showing none", async () => {
    stub(jordan, true, { commentsFail: true });
    renderAt("/review/11?topic=fom-t0025");
    const panel = await screen.findByRole("region", { name: /Crew Responsibilities Policy 1/ });
    expect((await within(panel).findByText(/Could not load the comments/)).getAttribute("role")).toBe("alert");
    expect(within(panel).queryByText("No comments on this topic yet.")).toBeNull();
  });

  it("offers no comment form on a removed topic and says why", async () => {
    stub(jordan, true);
    renderAt("/review/11?topic=fom-t0030");
    expect(await screen.findByText(/this topic is removed in Rev 13/)).toBeTruthy();
    expect(screen.queryByLabelText(/Add comment on/)).toBeNull();
  });

  it("starts a fresh comment when another topic is chosen", async () => {
    stub(jordan, true);
    renderAt("/review/11?topic=fom-t0025");
    const first = await screen.findByLabelText("Add comment on 02.10.1 Crew Responsibilities Policy 1");
    fireEvent.change(first, { target: { value: "Only about fom-t0025." } });
    fireEvent.click(screen.getByRole("button", { name: "Flight Planning Policy 1" }));
    const second = await screen.findByLabelText("Add comment on 04.10.1 Flight Planning Policy 1");
    expect((second as HTMLTextAreaElement).value).toBe("");
  });

  it("shows a topic's comments and a labelled Add comment form", async () => {
    stub(jordan, true);
    renderAt("/review/11?topic=fom-t0025");
    const panel = await screen.findByRole("region", { name: /Crew Responsibilities Policy 1/ });
    expect(await within(panel).findByText(/makes this step mandatory/)).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: "Add comment" }));
    expect(within(panel).getByRole("alert").textContent).toBe("Comment is required: write the comment before adding it.");
    expect(within(panel).getByLabelText("Add comment on 02.10.1 Crew Responsibilities Policy 1")).toBeTruthy();
  });
});
