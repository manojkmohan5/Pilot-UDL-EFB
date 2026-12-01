import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { bannerSentences } from "./banner";
import { BlockView } from "./Blocks";
import { DocumentPage } from "./DocumentPage";
import { fm, fom, renderAt, revision, stubFetch } from "./testing";
import type { Block, TopicResponse, TreeResponse } from "./types";

const blocks: Block[] = [
  { block_id: "x-p1", kind: "para", position: 0, text: "", compliance: [], content: { segments: [
    { text: "See " }, { xref: "x-t2", label: "01.10.2 Other Topic", resolved: { node_id: "x-t2", number: "01.10.2", title: "Other Topic", kind: "topic" } },
    { text: " and " }, { xref: "x-t9", label: "09.10.9 Gone", resolved: null }, { text: "  for  detail." },
  ] } },
  { block_id: "x-p2", kind: "note", position: 1, text: "", compliance: [], content: { segments: [{ text: "A note as written." }] } },
  { block_id: "x-p3", kind: "caution", position: 2, text: "", compliance: [], content: { segments: [{ text: "A caution as written." }] } },
  { block_id: "x-p4", kind: "warning", position: 3, text: "", compliance: [], content: { segments: [{ text: "A warning as written." }] } },
  { block_id: "x-p5", kind: "list", position: 4, text: "", compliance: [], content: { items: ["First item", "Second item"] } },
  { block_id: "x-p6", kind: "table", position: 5, text: "", compliance: [], content: { rows: [{ header: true, cells: ["Condition", "Sample value"] }, { header: false, cells: ["Probe Heat", "61 units"] }] } },
  { block_id: "x-p7", kind: "checklist", position: 6, text: "", compliance: [], content: { checks: [{ id: "x-p8", challenge: "Speedbrake Handle", response: "DOWN" }] } },
  { block_id: "x-p9", kind: "melItem", position: 7, text: "", compliance: [], content: { category: "D", installed: "2", required: "1", remarks: "Remarks as written." } },
];

function renderBlocks(showIds = false, focus: string | null = null) {
  return render(
    <MemoryRouter>
      {blocks.map((block) => (
        <BlockView key={block.block_id} block={block} showIds={showIds} focus={focus} />
      ))}
    </MemoryRouter>,
  );
}

describe("bannerSentences", () => {
  it("names the revision in force and the scheduled one", () => {
    expect(bannerSentences(fm).join(" ")).toBe("The 15 JUL 2026 revision is in force. The 01 DEC 2026 revision is scheduled and takes effect that day.");
  });
  it("names a revision in review, who uploaded it, and what stays in force", () => {
    expect(bannerSentences(fom).join(" ")).toBe(
      "The revision proposed for 20 NOV 2026 is in review, uploaded by Alex Rivera on Oct 1, 2026. The 15 MAY 2026 revision stays in force.",
    );
  });
  it("still names the scheduled revision while another is in progress", () => {
    const both = { ...fm, revisions: [...fom.revisions.slice(0, 1).map((r) => ({ ...r, doc_id: "FM-S100", label: "01 MAR 2027", number: 4 })), ...fm.revisions] };
    expect(bannerSentences(both).join(" ")).toBe(
      "The revision proposed for 01 MAR 2027 is in review, uploaded by Alex Rivera on Oct 1, 2026. The 15 JUL 2026 revision stays in force until the 01 DEC 2026 revision takes effect.",
    );
  });
  it("says when nothing is in force", () => {
    expect(bannerSentences({ ...fm, in_force: null, upcoming: [] })).toEqual(["No revision is in force yet."]);
  });
});

describe("BlockView", () => {
  it("renders every block kind with its text exactly as stored", () => {
    const { container } = renderBlocks();
    expect(container.querySelector("#block-x-p1 p")!.textContent).toBe("See 01.10.2 Other Topic and 09.10.9 Gone (this reference is not in this revision)  for  detail.");
    expect(screen.getByRole("link", { name: "01.10.2 Other Topic" }).getAttribute("href")).toBe("/?node=x-t2");
    expect(screen.queryByRole("link", { name: /Gone/ })).toBeNull();
    for (const [id, word, text] of [["x-p2", "Note", "A note as written."], ["x-p3", "Caution", "A caution as written."], ["x-p4", "Warning", "A warning as written."]]) {
      const callout = container.querySelector(`#block-${id} .callout`)!;
      expect(callout.querySelector("strong")!.textContent).toBe(word);
      expect(callout.textContent).toBe(`${word} ${text}`);
    }
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["First item", "Second item"]);
    expect(screen.getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["Condition", "Sample value", "Challenge", "Response"]);
    expect(screen.getByRole("cell", { name: "61 units" })).toBeTruthy();
    for (const name of ["Table x-p6", "Checklist x-p7"]) expect(screen.getByRole("region", { name }).tabIndex).toBe(0);
    expect(within(container.querySelector("#block-x-p8")!).getByText("DOWN")).toBeTruthy();
    const mel = container.querySelector("#block-x-p9 dl")!;
    expect([...mel.querySelectorAll("dt")].map((dt) => dt.textContent)).toEqual(["Category", "Installed", "Required", "Remarks"]);
    expect([...mel.querySelectorAll("dd")].map((dd) => dd.textContent)).toEqual(["D", "2", "1", "Remarks as written."]);
    expect(screen.queryByText("x-p5")).toBeNull();
  });

  it("keeps a header row that is not at the top of a table where it is", () => {
    const table: Block = { block_id: "x-t", kind: "table", position: 0, text: "", compliance: [], content: { rows: [
      { header: true, cells: ["Item", "Limit"] }, { header: false, cells: ["Flaps 5", "250 kt"] },
      { header: true, cells: ["Gear", "Speed"] }, { header: false, cells: ["Extended", "270 kt"] },
    ] } };
    const { container } = render(<MemoryRouter><BlockView block={table} showIds={false} focus={null} /></MemoryRouter>);
    const rows = [...container.querySelectorAll("tr")].map((tr) => tr.textContent);
    expect(rows).toEqual(["ItemLimit", "Flaps 5250 kt", "GearSpeed", "Extended270 kt"]);
    expect(container.querySelectorAll("thead tr")).toHaveLength(1);
  });

  it("shows node ids on request and outlines the focused block or checklist item", () => {
    const { container } = renderBlocks(true, "x-p8");
    expect(screen.getByText("x-p5")).toBeTruthy();
    expect(container.querySelector("#block-x-p8")!.className).toBe("focused");
    expect(container.querySelectorAll(".focused")).toHaveLength(1);
  });
});

describe("DocumentPage", () => {
  afterEach(() => vi.unstubAllGlobals());

  const tree: TreeResponse = {
    revision: fm.in_force!, document: { doc_id: "FM-S100", title: fm.title, format: "xml" },
    chapters: [{ node_id: "x-c1", number: "01", title: "Introduction", pdf_page: 2, compliance: [], sections: [{ node_id: "x-s1", number: "01.10", title: "Manual Organization", pdf_page: 2, compliance: [],
      topics: [
        { node_id: "x-t1", number: "01.10.1", title: "First Topic", pdf_page: 2, ssi: false, blocks: 8, compliance: [], compliance_in: [] },
        { node_id: "x-t2", number: "01.10.2", title: "Other Topic", pdf_page: 4, ssi: true, blocks: 1, compliance: [], compliance_in: [] },
      ] }] }],
  };
  const topic: TopicResponse = {
    topic: { node_id: "x-t1", number: "01.10.1", title: "First Topic", ssi: false, pdf_page: 2, compliance: [] },
    chapter: { node_id: "x-c1", number: "01", title: "Introduction" }, section: { node_id: "x-s1", number: "01.10", title: "Manual Organization" },
    prev: null, next: { node_id: "x-t2", number: "01.10.2", title: "Other Topic" }, focus: "x-p3", blocks,
  };

  it("opens the topic that holds a block, with the banner, revisions, details, tree and reader", async () => {
    const calls = stubFetch({ "/api/documents/": [fm, fom], "/api/library/revisions/1/tree/": tree, "/api/library/revisions/1/topics/x-p3/": topic });
    const { container } = renderAt("/library/FM-S100/rev/1?node=x-p3", <DocumentPage />, "/library/:docId/rev/:revId");
    expect(await screen.findByRole("heading", { level: 2, name: "01.10.1 First Topic" })).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/library/revisions/1/topics/x-p3/")).toBe(true);
    expect(screen.getByText("The 15 JUL 2026 revision is in force. The 01 DEC 2026 revision is scheduled and takes effect that day.")).toBeTruthy();

    const revisions = within(screen.getByRole("navigation", { name: "Revisions" }));
    // The revision date is shown under the name only because it differs from the effective date.
    expect(revisions.getByRole("link", { name: /^15 JUL 2026 In force,\s*Revision date Jul 1, 2026$/ }).getAttribute("aria-current")).toBe("true");
    expect(revisions.getByRole("link", { name: /01 DEC 2026 Scheduled/ }).getAttribute("href")).toBe("/library/FM-S100/rev/2");
    expect(screen.getByRole("heading", { name: "Details of the 15 JUL 2026 revision" })).toBeTruthy();
    expect(screen.getByText("· names this revision")).toBeTruthy();
    expect(screen.getByText("Sequence number")).toBeTruthy();

    expect(screen.getByRole("link", { name: "Download XML" }).getAttribute("href")).toBe("/api/library/revisions/1/xml/");
    expect(screen.getByRole("link", { name: "Open PDF page 2 (opens in a new tab)" }).getAttribute("href")).toBe("/api/library/revisions/1/pdf/#page=2");
    expect(screen.getByText("Marked as sensitive security information (SSI)")).toBeTruthy();
    expect(screen.getByText("Pilot app download")).toBeTruthy();
    expect(screen.getByText("· Pilot apps download each new revision as soon as it is released to them.")).toBeTruthy();

    const contents = within(screen.getByRole("navigation", { name: "Contents" }));
    expect(contents.getByRole("button", { name: "01 Introduction" }).getAttribute("aria-expanded")).toBe("true");
    expect(contents.getByRole("link", { name: "01.10.1 First Topic" }).getAttribute("aria-current")).toBe("true");
    expect(contents.getByRole("link", { name: "01.10.2 Other Topic SSI" }).getAttribute("href")).toBe("/library/FM-S100/rev/1?node=x-t2");

    expect(container.querySelector("#block-x-p3")!.className).toContain("focused");
    expect(document.activeElement?.id).toBe("block-x-p3"); // the deep-link target has keyboard focus
    expect(screen.getByRole("button", { name: "Copy ID" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Next: 01.10.2 Other Topic" })).toBeTruthy();
    expect((screen.getByRole("button", { name: /Previous: none/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("marks an SSI manual, turns its downloads off and watermarks its text with the reader's name", async () => {
    const ssiDoc = { ...fm, downloads_allowed: false };
    stubFetch({
      "/api/documents/": [ssiDoc, fom],
      "/api/auth/me/": { user: { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "", ssi_cleared: true } },
      "/api/library/revisions/1/tree/": tree,
      "/api/library/revisions/1/topics/x-p3/": topic,
    });
    const { container } = renderAt("/library/FM-S100/rev/1?node=x-p3", <DocumentPage />, "/library/:docId/rev/:revId");
    expect(await screen.findByRole("heading", { level: 2, name: "01.10.1 First Topic" })).toBeTruthy();
    expect(screen.getByText(/This manual contains sensitive security information\. Only people cleared for SSI can open it/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Download XML" })).toBeNull();
    expect(screen.getByText("Downloads are off for SSI manuals.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open PDF (watermarked) (opens in a new tab)" })).toBeTruthy();
    await vi.waitFor(() => expect(container.querySelector(".ssi-watermark")?.textContent).toContain("Alex Rivera · alex.rivera ·"));
    expect(container.querySelector(".ssi-watermark")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("waits for the refresh before it says a revision is not found", async () => {
    // Opened from the Upload page: the cached list is from before the upload; the refresh has the new draft.
    const draft = revision({ id: 9, number: 4, label: "01 MAR 2027", status: "draft", state: "draft", state_label: "Draft", source: "upload" });
    stubFetch({
      "/api/documents/": [{ ...fm, revisions: [draft, ...fm.revisions] }],
      "/api/library/revisions/9/tree/": { ...tree, revision: draft },
      "/api/library/revisions/9/topics/": topic,
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["documents"], [fm]); // stale at once (staleTime 0), so opening the page refreshes it
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/library/FM-S100/rev/9"]}>
          <Routes>
            <Route path="/library/:docId/rev/:revId" element={<DocumentPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.queryByText("Revision not found")).toBeNull();
    expect(await screen.findByRole("heading", { level: 2, name: "01.10.1 First Topic" })).toBeTruthy();
    expect(screen.queryByText("Revision not found")).toBeNull();
  });

  it("shows the outline of a PDF-only document instead of a tree", async () => {
    const issue1 = { ...fm.in_force!, has_xml: false, label: "Issue 1", pdf_pages: 1 };
    const bulletin = { ...fm, doc_id: "BUL-26-02", title: "Sample Flight Crew Bulletin 26-02", format: "pdf" as const, upcoming: [], revisions: [issue1], in_force: issue1 };
    stubFetch({ "/api/documents/": [bulletin], "/api/library/revisions/1/tree/": { ...tree, chapters: [], outline: [{ title: "Section 1", page: 1 }, { title: "Section 2", page: 3 }] } });
    renderAt("/library/BUL-26-02", <DocumentPage />, "/library/:docId");
    expect(await screen.findByRole("heading", { level: 2, name: "Outline" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open PDF page 3 (opens in a new tab)" }).getAttribute("href")).toBe("/api/library/revisions/1/pdf/#page=3");
    expect(screen.queryByRole("navigation", { name: "Contents" })).toBeNull();
    expect(screen.getByText("PDF only, 1 PDF page")).toBeTruthy(); // one page, not "1 PDF pages"
    expect(screen.queryByRole("link", { name: "Download XML" })).toBeNull();
  });
});

describe("DocumentPage compliance filter", () => {
  afterEach(() => vi.unstubAllGlobals());

  const easa = revision({ compliance: ["EASA"] });
  const tagged = { ...fm, in_force: easa, upcoming: [], revisions: [easa] };
  const tree: TreeResponse = {
    revision: easa, document: { doc_id: "FM-S100", title: fm.title, format: "xml" },
    chapters: [{ node_id: "x-c1", number: "01", title: "Introduction", pdf_page: 2, compliance: [], sections: [
      { node_id: "x-s1", number: "01.10", title: "Manual Organization", pdf_page: 2, compliance: [], topics: [
        { node_id: "x-t1", number: "01.10.1", title: "First Topic", pdf_page: 2, ssi: false, blocks: 8, compliance: [], compliance_in: ["EASA"] },
        { node_id: "x-t2", number: "01.10.2", title: "Other Topic", pdf_page: 4, ssi: false, blocks: 1, compliance: [], compliance_in: [] },
      ] },
    ] }],
  };
  const topic: TopicResponse = {
    topic: { node_id: "x-t1", number: "01.10.1", title: "First Topic", ssi: false, pdf_page: 2, compliance: [] },
    chapter: { node_id: "x-c1", number: "01", title: "Introduction" }, section: { node_id: "x-s1", number: "01.10", title: "Manual Organization" },
    prev: null, next: { node_id: "x-t2", number: "01.10.2", title: "Other Topic" }, focus: null,
    blocks: blocks.map((b) => (b.block_id === "x-p2" ? { ...b, compliance: ["EASA"] } : b)),
  };

  it("filters the contents and the topic by a compliance tag, and names the tags", async () => {
    stubFetch({ "/api/documents/": [tagged], "/api/library/revisions/1/tree/": tree, "/api/library/revisions/1/topics/x-t1/": topic });
    renderAt("/library/FM-S100/rev/1?node=x-t1", <DocumentPage />, "/library/:docId/rev/:revId");
    expect(await screen.findByRole("heading", { level: 2, name: "01.10.1 First Topic" })).toBeTruthy();
    expect(screen.getByText("Compliance tags")).toBeTruthy();
    expect(screen.getByText("This revision has compliance tags. Choose one to see only the content it applies to.")).toBeTruthy();
    const contents = () => within(screen.getByRole("navigation", { name: "Contents" }));
    expect(contents().getByRole("link", { name: "01.10.2 Other Topic" })).toBeTruthy();
    expect(screen.getByText("A caution as written.")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Compliance filter"), { target: { value: "EASA" } });
    expect(await screen.findByText("1 topic has content tagged EASA. The contents, Previous and Next show only those.")).toBeTruthy();
    expect(contents().queryByRole("link", { name: "01.10.2 Other Topic" })).toBeNull();
    expect(contents().getByRole("link", { name: "01.10.1 First Topic" }).getAttribute("href")).toBe("/library/FM-S100/rev/1?node=x-t1&compliance=EASA");
    expect(screen.getByText("Showing 1 of 8 blocks: the ones tagged EASA.")).toBeTruthy();
    expect(screen.getByText("A note as written.")).toBeTruthy();
    expect(screen.queryByText("A caution as written.")).toBeNull();
    expect(screen.getByText("EASA", { selector: ".chip-compliance" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Next: none, this is the last topic tagged EASA" })).toBeTruthy();
  });
});
