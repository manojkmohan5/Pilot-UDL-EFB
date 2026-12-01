import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LibraryPage } from "./LibraryPage";
import { fm, fom, renderAt, stubFetch, wom } from "./testing";

describe("LibraryPage", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lists every document and filters by type", async () => {
    stubFetch({ "/api/documents/": [fm, fom, wom] });
    renderAt("/library", <LibraryPage />);
    const title = await screen.findByRole("link", { name: "Sample Flight Manual - SAMPLE-100" });
    expect(title.getAttribute("href")).toBe("/library/FM-S100");
    expect(screen.getAllByRole("row")).toHaveLength(4);
    const row = within(title.closest("tr")!);
    expect(row.getByText("SSI")).toBeTruthy();
    expect(row.getByText("15 JUL 2026")).toBeTruthy(); // in force: named by its effective date
    expect(row.getByText("01 DEC 2026")).toBeTruthy(); // the scheduled one
    expect(within(screen.getByRole("link", { name: "Sample Flight Operations Manual" }).closest("tr")!).getByText("In review")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "WOM" } });
    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Sample Worldwide Operations Manual" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Sample Flight Manual - SAMPLE-100" })).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("Showing 1 of 3 documents");
  });

  it("names the page in the title", async () => {
    stubFetch({ "/api/documents/": [fm] });
    renderAt("/library", <LibraryPage />);
    await screen.findByRole("heading", { level: 1, name: "Library" });
    expect(document.title).toBe("Library · United Document Library");
  });

  it("says so when the filters match nothing, and can clear them", async () => {
    stubFetch({ "/api/documents/": [fm, fom, wom] });
    renderAt("/library", <LibraryPage />);
    fireEvent.change(await screen.findByLabelText("Title or document ID"), { target: { value: "no such manual" } });
    expect(screen.getByText(/No documents match these filters/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(document.activeElement?.id).toBe("f-text"); // focus is not lost with the button
    expect(screen.getAllByRole("row")).toHaveLength(4);
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "review" } });
    expect(screen.getAllByRole("row")).toHaveLength(2);
  });
});
