import { describe, expect, it } from "vitest";
import { findInPdf, nextZoom, snippetAround } from "./pdfControls";

function fakePdf(pages: string[]) {
  let reads = 0;
  return {
    get reads() {
      return reads;
    },
    numPages: pages.length,
    getPage: async (page: number) => ({
      getTextContent: async () => {
        reads += 1;
        return { items: pages[page - 1].split(" ").map((str) => ({ str })) };
      },
    }),
  };
}

describe("PDF controls", () => {
  it("steps zoom through fixed levels and stops at the limits", () => {
    expect(nextZoom(1, 1)).toBe(1.25);
    expect(nextZoom(1, -1)).toBe(0.75);
    expect(nextZoom(1.1, 1)).toBe(1.25);
    expect(nextZoom(1.1, -1)).toBe(1);
    expect(nextZoom(3, 1)).toBe(3);
    expect(nextZoom(0.5, -1)).toBe(0.5);
  });

  it("finds every page containing the words, ignoring case and spacing", async () => {
    const pdf = fakePdf(["Engine fire checklist", "Nothing here", "If ENGINE   FIRE persists"]);
    const hits = await findInPdf(pdf, "engine fire");
    expect(hits.map((hit) => hit.page)).toEqual([1, 3]);
    expect(hits[1].snippet).toContain("ENGINE FIRE");
  });

  it("reads each page's text once per PDF", async () => {
    const pdf = fakePdf(["a b", "c d"]);
    await findInPdf(pdf, "a");
    await findInPdf(pdf, "d");
    expect(pdf.reads).toBe(2);
  });

  it("ignores an empty search", async () => {
    expect(await findInPdf(fakePdf(["a"]), "  ")).toEqual([]);
  });

  it("trims long snippets", () => {
    const text = "x".repeat(100) + "needle" + "y".repeat(100);
    const snippet = snippetAround(text, 100, 6, 10);
    expect(snippet).toBe(`…${"x".repeat(10)}needle${"y".repeat(10)}…`);
  });
});
