import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Revision } from "../../app/types";
import type { UploadResult, Uploads } from "./types";
import { UploadPage } from "./UploadPage";

interface Call {
  url: string;
  method: string;
  body: unknown;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const ALLOWED: Uploads["can_upload"] = { ok: true, why: "" };

function revision(over: Partial<Revision>): Revision {
  return {
    id: 12, doc_id: "WOM", number: 8, label: "Rev 8", status: "draft", state: "draft", state_label: "Draft", source: "upload",
    issue: "", revision_date: "2026-10-02", effective_date: "2026-12-15", revision_date_differs: true, change_summary: "", classification: "", counts: {}, compliance: [], pdf_pages: 0,
    has_xml: true, has_pdf: false, content_version: 1,
    author: { id: 2, username: "dana.brooks", name: "Dana Brooks", role: "owner", department: "Sample Technical Publications" },
    created_at: "2026-10-15T15:00:00Z", submitted_at: null, approved_at: null, approved_by: null, published_at: null, published_by: null,
    ...over,
  };
}

/** Stub fetch: `answer` returns the Response for a call; the uploads list answers by default. */
function stub(answer: (call: Call) => Response | Promise<Response> | undefined, can_upload = ALLOWED, uploads: Revision[] = []) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const call = { url: String(input), method: init?.method ?? "GET", body: init?.body };
      calls.push(call);
      if (call.url.startsWith("/api/ingest/uploads/")) return json({ can_upload, uploads } satisfies Uploads);
      return answer(call) ?? json({ detail: "Not found." }, 404);
    }),
  );
  return calls;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/upload"]}>
        <UploadPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function choose(...names: string[]) {
  const input = screen.getByLabelText("Manual XML files and their PDF renditions");
  fireEvent.change(input, { target: { files: names.map((name) => new File(["<manual/>"], name)) } });
}

function chosenNames(): string[] {
  const list = screen.queryByRole("list", { name: "Chosen files" });
  return list ? within(list).getAllByRole("listitem").map((li) => li.querySelector(".ig-file-name")?.textContent ?? "") : [];
}

function listFetches(calls: Call[]): number {
  return calls.filter((c) => c.url.startsWith("/api/ingest/uploads/")).length;
}

function sentFiles(call: Call): string[] {
  return (call.body as FormData).getAll("files").map((f) => (f as File).name);
}

const ACCEPTED: UploadResult = {
  file: "WOM_Rev8_team-test.xml", kind: "xml", ok: true, message: "Accepted as WOM Rev 8 (draft).", errors: [], warnings: [],
  revision: { id: 12, doc_id: "WOM", number: 8, label: "Rev 8", state: "draft" },
};
const REFUSED: UploadResult = {
  file: "broken_wrong-namespace.xml", kind: "xml", ok: false, message: "Refused.", revision: null, warnings: [],
  errors: ['The elements are not in the urn:sample:fltpub:1.0 namespace. Add xmlns="urn:sample:fltpub:1.0" to the <manual> element.'],
};
const NO_MATCH =
  "No XML revision matches this PDF. Upload it with its XML file, name it after its revision (for example FM-S100_Rev4.pdf), or give the details of a PDF-only document.";

afterEach(() => vi.unstubAllGlobals());

/** What a screen reader reads as the element's description. */
function description(element: Element): string {
  const ids = (element.getAttribute("aria-describedby") ?? "").split(" ").filter(Boolean);
  return ids.map((id) => document.getElementById(id)?.textContent ?? "").join(" ");
}

describe("UploadPage", () => {
  it("uploads the chosen files and shows each result: a refused file's message, an accepted file's link", async () => {
    const calls = stub((call) => (call.url === "/api/ingest/upload/" ? json([ACCEPTED, REFUSED]) : undefined));
    renderPage();
    expect(document.title).toBe("Upload · United Document Library");
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8_team-test.xml", "broken_wrong-namespace.xml");
    expect(within(screen.getByRole("list", { name: "Chosen files" })).getAllByRole("listitem")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByText("Uploaded 2 files: 1 accepted, 1 refused.")).toBeTruthy();
    const accepted = screen.getByRole("rowheader", { name: "WOM_Rev8_team-test.xml" }).closest("tr")!;
    expect(within(accepted).getByText("Accepted as WOM Rev 8 (draft).")).toBeTruthy();
    expect(within(accepted).getByRole("link", { name: "Open WOM Rev 8" }).getAttribute("href")).toBe("/library/WOM/rev/12");
    const refused = screen.getByRole("rowheader", { name: "broken_wrong-namespace.xml" }).closest("tr")!;
    expect(within(refused).getByText("Refused")).toBeTruthy();
    expect(within(refused).getByText(REFUSED.errors[0])).toBeTruthy(); // exactly as the server sent it
    expect(sentFiles(calls.find((c) => c.method === "POST")!)).toEqual(["WOM_Rev8_team-test.xml", "broken_wrong-namespace.xml"]);
    expect(document.activeElement?.textContent).toBe("Upload results");
    expect(description(document.activeElement!)).toBe("Uploaded 2 files: 1 accepted, 1 refused."); // read with the focus move
    expect(chosenNames()).toEqual([]);
    await waitFor(() => expect(listFetches(calls)).toBe(2)); // Recent uploads, refreshed
  });

  it("shows an accepted file's warnings, marked as warnings", async () => {
    const KEPT = "The file says owner Sample Flight Standards; the library has Sample Technical Publications. The library record is kept.";
    stub((call) => (call.url === "/api/ingest/upload/" ? json([{ ...ACCEPTED, warnings: [KEPT] }]) : undefined));
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8_team-test.xml");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const row = (await screen.findByRole("rowheader", { name: "WOM_Rev8_team-test.xml" })).closest("tr")!;
    expect(within(row).getByRole("listitem").textContent).toBe(`Warning ${KEPT}`);
    expect(within(row).getByRole("link", { name: "Open WOM Rev 8" })).toBeTruthy();
  });

  it("checks XML files without storing them", async () => {
    stub((call) =>
      call.url === "/api/ingest/check/"
        ? json({
            file: "WOM_Rev8_team-test.xml", ok: true, errors: [], warnings: ["WOM already has Rev 9. Rev 8 is lower; check that this is the file you meant."],
            meta: {}, counts: {}, document: { doc_id: "WOM", exists: true, title: "Sample Worldwide Operations Manual" },
            revision: { number: 8, exists: false, label: "15 DEC 2026" },
          })
        : undefined,
    );
    renderPage();
    await screen.findByRole("button", { name: "Check files" });
    choose("WOM_Rev8_team-test.xml");
    fireEvent.click(screen.getByRole("button", { name: "Check files" }));
    expect(await screen.findByText("Checked 1 XML file: 1 would be accepted, 0 would be refused. Nothing was stored.")).toBeTruthy();
    const row = screen.getByRole("rowheader", { name: "WOM_Rev8_team-test.xml" }).closest("tr")!;
    expect(within(row).getByText("Would be accepted as WOM 15 DEC 2026 (draft)")).toBeTruthy();
    expect(within(row).getByText("Warning")).toBeTruthy();
  });

  it("asks for a PDF-only document's details, checks them and uploads the PDF with them", async () => {
    const calls = stub((call) => {
      if (call.url !== "/api/ingest/upload/") return undefined;
      const body = call.body as FormData;
      return body.has("doc_id")
        ? json([{
            file: "Bulletin_26-02.pdf", kind: "pdf", ok: true, message: "Accepted as BUL-TEST-1 Issue 1 (draft).", errors: [], warnings: [],
            revision: { id: 40, doc_id: "BUL-TEST-1", number: 1, label: "Issue 1", state: "draft" },
          }])
        : json([{
            file: "Bulletin_26-02.pdf", kind: "pdf", ok: false, message: "Refused.", errors: [NO_MATCH], warnings: [], revision: null,
            needs_details: true, required: ["doc_id", "title", "effective_date"],
          }]);
    });
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("Bulletin_26-02.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const form = await screen.findByRole("region", { name: "Details for Bulletin_26-02.pdf" });
    expect(screen.getByRole("status").textContent).toBe(
      "Uploaded 1 file: 0 accepted, 1 refused. 1 PDF can be filed as a PDF-only document: give its details below.",
    );

    fireEvent.click(within(form).getByRole("button", { name: "Upload with details" }));
    const problems = within(form).getByRole("alert");
    expect(within(problems).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Document ID: give the document's ID, for example BUL-26-03.",
      "Title: give the document's title.",
      "Effective date: enter the whole date, month, day and year.",
    ]);
    expect(document.activeElement).toBe(within(form).getByLabelText("Document ID (required)"));
    expect(description(within(form).getByLabelText("Document ID (required)"))).toBe(
      "Capital letters, digits and hyphens, for example BUL-26-03. Document ID: give the document's ID, for example BUL-26-03.",
    );
    expect(description(within(form).getByLabelText("Title (required)"))).toBe("Title: give the document's title.");
    expect(description(within(form).getByLabelText("Label"))).toBe("How the issue is named, for example Issue 1.");
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1); // nothing sent

    fireEvent.change(within(form).getByLabelText("Document ID (required)"), { target: { value: "BUL-TEST-1" } });
    fireEvent.change(within(form).getByLabelText("Title (required)"), { target: { value: "Test bulletin" } });
    fireEvent.change(within(form).getByLabelText("Effective date (required)"), { target: { value: "2026-11-01" } });
    fireEvent.click(within(form).getByRole("button", { name: "Upload with details" }));

    expect(await screen.findByRole("link", { name: "Open BUL-TEST-1 Issue 1" })).toBeTruthy();
    const sent = calls.filter((c) => c.method === "POST").at(-1)!.body as FormData;
    expect([sent.get("doc_id"), sent.get("title"), sent.get("effective_date"), sent.get("doc_type"), sent.get("label")]).toEqual([
      "BUL-TEST-1", "Test bulletin", "2026-11-01", "BUL", "Issue 1",
    ]);
    expect(sentFiles(calls.filter((c) => c.method === "POST").at(-1)!)).toEqual(["Bulletin_26-02.pdf"]);
    expect(screen.queryByRole("region", { name: "Details for Bulletin_26-02.pdf" })).toBeNull();
  });

  it("keeps the details form, and what was typed, when the server refuses the details", async () => {
    const TAKEN = "BUL-26-01 is already in United Document Library. A PDF-only document is created once: choose a new document ID.";
    const calls = stub((call) => {
      if (call.url !== "/api/ingest/upload/") return undefined;
      const withDetails = (call.body as FormData).has("doc_id");
      const bulletin = {
        file: "Bulletin_26-01.pdf", kind: "pdf" as const, ok: false, message: "Refused.", revision: null, errors: [withDetails ? TAKEN : NO_MATCH], warnings: [],
        ...(withDetails ? {} : { needs_details: true, required: ["doc_id", "title", "effective_date"] }),
      };
      return json(withDetails ? [bulletin] : [ACCEPTED, bulletin]);
    });
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8_team-test.xml", "Bulletin_26-01.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const form = await screen.findByRole("region", { name: "Details for Bulletin_26-01.pdf" });
    fireEvent.change(within(form).getByLabelText("Document ID (required)"), { target: { value: "BUL-26-01" } });
    fireEvent.change(within(form).getByLabelText("Title (required)"), { target: { value: "Crew bulletin" } });
    fireEvent.change(within(form).getByLabelText("Effective date (required)"), { target: { value: "2026-11-01" } });
    const send = within(form).getByRole("button", { name: "Upload with details" });
    send.focus();
    fireEvent.click(send);

    expect((await within(form).findByRole("alert")).textContent).toBe(TAKEN);
    expect(screen.getByRole("region", { name: "Details for Bulletin_26-01.pdf" })).toBe(form);
    expect((within(form).getByLabelText("Document ID (required)") as HTMLInputElement).value).toBe("BUL-26-01");
    expect(document.activeElement).toBe(send); // not lost to the page
    expect(sentFiles(calls.filter((c) => c.method === "POST").at(-1)!)).toEqual(["Bulletin_26-01.pdf"]);
  });

  it.each([
    ["the server fails", () => json({ detail: "Service unavailable." }, 503),
      "The server could not finish the request. Try again, and if it fails again, tell an administrator."],
    ["the request is too large", () => new Response("<h1>Request Entity Too Large</h1>", { status: 413 }),
      "The files are too large to send together. Upload fewer at a time."],
    ["the session has ended", () => json({ detail: "Authentication credentials were not provided." }, 403),
      "You are signed out. Sign in again, then try again."],
    ["the server cannot be reached", (): Response => { throw new TypeError("Failed to fetch"); },
      "United Document Library could not be reached. Check the connection and try again."],
  ])("says what to do when %s, and lists what was stored before", async (_, answer, text) => {
    const calls = stub((call) => (call.url === "/api/ingest/upload/" ? answer() : undefined));
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8_team-test.xml");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect((await screen.findByRole("alert")).textContent).toBe(`Could not upload the files: ${text}`);
    expect(screen.getByRole("status").textContent).toBe("");
    await waitFor(() => expect(listFetches(calls)).toBe(2));
  });

  it("says when a file could not be checked, apart from the verdicts", async () => {
    stub((call) => (call.url === "/api/ingest/check/" ? json({ detail: "The check is not available." }, 404) : undefined));
    renderPage();
    await screen.findByRole("button", { name: "Check files" });
    choose("WOM_Rev8_team-test.xml");
    fireEvent.click(screen.getByRole("button", { name: "Check files" }));
    expect(await screen.findByText(
      "Checked 1 XML file: 0 would be accepted, 0 would be refused, 1 could not be checked. Nothing was stored.",
    )).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("1 file could not be checked. Its row says why.");
    const row = screen.getByRole("rowheader", { name: "WOM_Rev8_team-test.xml" }).closest("tr")!;
    expect(within(row).getByText("The check is not available.")).toBeTruthy();
  });

  it("holds every action while a request is on its way", async () => {
    let finish!: (response: Response) => void;
    const calls = stub((call) => {
      if (call.url !== "/api/ingest/upload/") return undefined;
      if ((call.body as FormData).has("doc_id")) return new Promise<Response>((resolve) => { finish = resolve; });
      return json([{ file: "Bulletin_26-02.pdf", kind: "pdf", ok: false, message: "Refused.", errors: [NO_MATCH], warnings: [], revision: null, needs_details: true, required: ["doc_id", "title", "effective_date"] }]);
    });
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("Bulletin_26-02.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const form = await screen.findByRole("region", { name: "Details for Bulletin_26-02.pdf" });
    fireEvent.change(within(form).getByLabelText("Document ID (required)"), { target: { value: "BUL-TEST-1" } });
    fireEvent.change(within(form).getByLabelText("Title (required)"), { target: { value: "Test bulletin" } });
    fireEvent.change(within(form).getByLabelText("Effective date (required)"), { target: { value: "2026-11-01" } });
    fireEvent.click(within(form).getByRole("button", { name: "Upload with details" }));
    expect(await screen.findByText("Uploading Bulletin_26-02.pdf with its details…")).toBeTruthy();

    choose("WOM_Rev8_team-test.xml");
    for (const name of ["Upload", "Check files"]) expect(screen.getByRole("button", { name }).getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(2); // the upload and the details, nothing more

    finish(json([{
      file: "Bulletin_26-02.pdf", kind: "pdf", ok: true, message: "Accepted as BUL-TEST-1 Issue 1 (draft).", errors: [], warnings: [],
      revision: { id: 40, doc_id: "BUL-TEST-1", number: 1, label: "Issue 1", state: "draft" },
    }]));
    expect(await screen.findByRole("link", { name: "Open BUL-TEST-1 Issue 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Upload" }).getAttribute("aria-disabled")).toBe("false");
  });

  it("clears the progress message when the details or a replacement cannot be sent", async () => {
    stub((call) => {
      if (call.url === "/api/ingest/revisions/12/pdf/") return json({ file: ["WOM_Rev8.pdf could not be read as a PDF."] }, 400);
      if (call.url !== "/api/ingest/upload/") return undefined;
      if ((call.body as FormData).has("doc_id")) throw new TypeError("Failed to fetch");
      return json([
        { file: "Bulletin_26-02.pdf", kind: "pdf", ok: false, message: "Refused.", errors: [NO_MATCH], warnings: [], revision: null,
          needs_details: true, required: ["doc_id", "title", "effective_date"] },
        { file: "WOM_Rev8.pdf", kind: "pdf", ok: false, message: "Refused.", revision: null, warnings: [], replace: { revision: 12, name: "WOM Rev 8" },
          errors: ["WOM Rev 8 already has a PDF rendition, so this upload did not change it. Choose Replace PDF to swap it."] },
      ]);
    });
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("Bulletin_26-02.pdf", "WOM_Rev8.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const form = await screen.findByRole("region", { name: "Details for Bulletin_26-02.pdf" });
    fireEvent.change(within(form).getByLabelText("Document ID (required)"), { target: { value: "BUL-TEST-1" } });
    fireEvent.change(within(form).getByLabelText("Title (required)"), { target: { value: "Test bulletin" } });
    fireEvent.change(within(form).getByLabelText("Effective date (required)"), { target: { value: "2026-11-01" } });
    fireEvent.click(within(form).getByRole("button", { name: "Upload with details" }));
    expect((await within(form).findByRole("alert")).textContent).toBe("United Document Library could not be reached. Check the connection and try again.");
    expect(screen.getByRole("status").textContent).toBe("");

    fireEvent.click(screen.getByRole("button", { name: "Replace the PDF of WOM Rev 8" }));
    expect(await screen.findByText("Could not replace the PDF of WOM Rev 8: WOM_Rev8.pdf could not be read as a PDF.")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("");
  });

  it("keeps the files chosen while an upload is on its way", async () => {
    let finish!: (response: Response) => void;
    stub((call) => (call.url === "/api/ingest/upload/" ? new Promise<Response>((resolve) => { finish = resolve; }) : undefined));
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8_team-test.xml");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    choose("B.xml");
    finish(json([ACCEPTED]));
    expect(await screen.findByRole("link", { name: "Open WOM Rev 8" })).toBeTruthy();
    expect(chosenNames()).toEqual(["B.xml"]);
  });

  it("lists a file chosen twice once, and an empty file as empty", async () => {
    stub(() => undefined);
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    const input = screen.getByLabelText("Manual XML files and their PDF renditions");
    const same = () => new File(["<manual/>"], "A.xml", { lastModified: 1 });
    fireEvent.change(input, { target: { files: [same()] } });
    fireEvent.change(input, { target: { files: [same()] } });
    expect(chosenNames()).toEqual(["A.xml"]);
    expect(screen.getByRole("status").textContent).toBe("A.xml is already in the list.");
    fireEvent.change(input, { target: { files: [new File([], "E.xml")] } });
    expect(within(screen.getByRole("list", { name: "Chosen files" })).getByText("empty · XML")).toBeTruthy();
  });

  it("offers to replace a draft's PDF and replaces it", async () => {
    const calls = stub((call) => {
      if (call.url === "/api/ingest/upload/") {
        return json([{
          file: "WOM_Rev8.pdf", kind: "pdf", ok: false, message: "Refused.", revision: null, warnings: [], replace: { revision: 12, name: "WOM Rev 8" },
          errors: ["WOM Rev 8 already has a PDF rendition, so this upload did not change it. Choose Replace PDF to swap it."],
        }]);
      }
      if (call.url === "/api/ingest/revisions/12/pdf/") return json(revision({ has_pdf: true }));
      return undefined;
    });
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("WOM_Rev8.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    const replace = await screen.findByRole("button", { name: "Replace the PDF of WOM Rev 8" });
    expect(screen.getByRole("status").textContent).toBe(
      "Uploaded 1 file: 0 accepted, 1 refused. 1 PDF can replace a draft's PDF: use the Replace button in its row.",
    );
    fireEvent.click(replace);
    expect(await screen.findByRole("link", { name: "Open WOM Rev 8" })).toBeTruthy();
    expect(screen.getAllByText("Replaced the PDF rendition of WOM Rev 8.").length).toBeGreaterThan(0);
    expect(calls.some((c) => c.url === "/api/ingest/revisions/12/pdf/" && c.method === "POST")).toBe(true);
  });

  it("removes a chosen file and keeps the keyboard on the file control", async () => {
    stub(() => undefined);
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose("A.xml", "B.pdf");
    fireEvent.click(screen.getByRole("button", { name: "Remove A.xml" }));
    expect(within(screen.getByRole("list", { name: "Chosen files" })).getAllByRole("listitem").map((li) => li.querySelector(".ig-file-name")?.textContent)).toEqual(["B.pdf"]);
    expect(document.activeElement).toBe(screen.getByLabelText("Manual XML files and their PDF renditions"));
  });

  it("asks for at most 100 files in one upload, before sending any", async () => {
    const calls = stub(() => undefined);
    renderPage();
    await screen.findByRole("button", { name: "Upload" });
    choose(...Array.from({ length: 101 }, (_, i) => `F${i}_Rev1.xml`));
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(screen.getByRole("alert").textContent).toBe(
      "Upload at most 100 files at a time. You chose 101: remove 1 file and upload it afterwards.",
    );
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("says to choose files first", async () => {
    stub(() => undefined);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Upload" }));
    expect(screen.getByRole("alert").textContent).toBe("Choose one or more XML or PDF files to upload.");
  });

  it("shows the reason instead of the controls to someone who may not upload", async () => {
    const jordan = { id: 3, username: "jordan.chen", name: "Jordan Chen", role: "reviewer", department: "Sample Flight Standards" };
    stub((call) => (call.url === "/api/auth/me/" ? json({ user: jordan }) : undefined), {
      ok: false, why: "Only document owners and administrators can upload revisions.",
    });
    renderPage();
    expect(await screen.findByText("Only document owners and administrators can upload revisions.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Upload" })).toBeNull();
    expect(screen.queryByLabelText("Manual XML files and their PDF renditions")).toBeNull();
    expect(await screen.findByText("Nothing has been uploaded for Sample Flight Standards yet.")).toBeTruthy(); // the list is the department's
  });

  it("lists recent uploads, naming Oxygen XML Editor for a machine push", async () => {
    stub(() => undefined, ALLOWED, [revision({ id: 13, number: 9, label: "Rev 9", source: "oxygen", author: null }), revision({})]);
    renderPage();
    const pushed = (await screen.findByRole("link", { name: "WOM Rev 9" })).closest("tr")!;
    expect(within(pushed).getByText("Oxygen XML Editor")).toBeTruthy();
    const uploaded = screen.getByRole("link", { name: "WOM Rev 8" }).closest("tr")!;
    expect(within(uploaded).getByText("Dana Brooks")).toBeTruthy();
    expect(screen.getByRole("region", { name: "Recent uploads table" }).tagName).toBe("DIV"); // not a second "Recent uploads"
    expect(screen.getByText('python manage.py create_token --name "Oxygen XML Editor" --kind oxygen')).toBeTruthy();
    expect(screen.getByRole("link", { name: "The API documentation" }).getAttribute("href")).toBe("/api/docs/");
  });
});
