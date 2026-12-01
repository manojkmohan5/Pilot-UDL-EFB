import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { highlight, SearchPage } from "./SearchPage";
import { fm, fom, renderAt, stubFetch } from "./testing";
import type { SearchResponse } from "./types";

const SNIPPET = "If the Ground Proximity Monitor is inoperative, continue approach (ground run only) after the First Officer has reviewed it.";
const rev2 = { id: 1, doc_id: "FM-S100", label: "Rev 2", state: "in_force" as const, state_label: "In force" };
const response: SearchResponse = {
  q: "Ground Proximity Monitor", scope: "in_force", compliance: null, total: 3,
  results: [
    { revision: rev2, node_id: "fm100-t0700", kind: "topic", number: "10.10.3", title: "Ground Proximity Monitor Overview", snippet: "", pdf_page: 600, match: "title" },
    { revision: rev2, node_id: "fm100-p00010", kind: "para", number: "01.10.2", title: "Organization Topic 1", snippet: SNIPPET, pdf_page: 2, match: "text" },
    { revision: { id: 3, doc_id: "FOM", label: "Rev 12", state: "in_force", state_label: "In force" }, node_id: "fom-p00020", kind: "caution", number: "02.10.1", title: "General Policy 9", snippet: "The Ground Proximity Monitor advisory.", pdf_page: null, match: "text" },
  ],
};

describe("SearchPage", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("renders grouped results with the query words marked and the text intact", async () => {
    const calls = stubFetch({ "/api/documents/": [fm, fom], "/api/library/search/": response });
    renderAt("/search?q=Ground+Proximity+Monitor", <SearchPage />);
    const snippet = await screen.findByText((_, element) => element?.className === "snippet" && element.textContent === SNIPPET);
    expect([...snippet.querySelectorAll("mark")].map((m) => m.textContent)).toEqual(["Ground", "Proximity", "Monitor", "ground"]);
    expect(screen.getByRole("status").textContent).toBe("3 results for “Ground Proximity Monitor”.");
    expect(calls.some((c) => c.url === "/api/library/search/?q=Ground+Proximity+Monitor&scope=in_force")).toBe(true);

    const groups = screen.getAllByRole("region");
    expect(groups).toHaveLength(2);
    const first = within(groups[0]);
    expect(first.getByRole("heading", { level: 2 }).textContent).toBe("Sample Flight Manual - SAMPLE-100 FM-S100 SSI · Rev 2 In force");
    expect(within(groups[1]).getByRole("heading", { level: 2 }).textContent).not.toContain("SSI"); // FOM is not marked
    expect(first.getByText(/Paragraph/)).toBeTruthy();
    expect(first.getByRole("link", { name: "Open 01.10.2 Organization Topic 1" }).getAttribute("href")).toBe("/library/FM-S100/rev/1?node=fm100-p00010");
    expect(first.getByRole("link", { name: "Open PDF page 2 (opens in a new tab)" }).getAttribute("href")).toBe("/api/library/revisions/1/pdf/#page=2");
    expect(within(groups[1]).queryByRole("link", { name: /Open PDF page/ })).toBeNull();
    expect(within(groups[1]).getByText(/Caution/)).toBeTruthy();
  });

  it("marks a word in a snippet only where it stands as a word", () => {
    const { container } = render(<p>{highlight("Set the autopilot to standby, then go to the top.", "to standby", true)}</p>);
    expect([...container.querySelectorAll("mark")].map((m) => m.textContent)).toEqual(["to", "standby", "to"]);
    expect(container.textContent).toBe("Set the autopilot to standby, then go to the top.");
  });

  it("keeps the search in the URL and refuses a query that is too short", async () => {
    const calls = stubFetch({ "/api/documents/": [fm, fom], "/api/library/search/": { ...response, total: 0, results: [] } });
    renderAt("/search", <SearchPage />);
    expect(screen.getByText(/Enter a word, a phrase or a node ID/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Search text"), { target: { value: "a" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(screen.getByRole("alert").textContent).toBe("Search text: enter at least 2 characters, then search again.");
    expect(calls.some((c) => c.url.startsWith("/api/library/search/"))).toBe(false);

    fireEvent.change(screen.getByLabelText("Search text"), { target: { value: "zebra" } });
    fireEvent.click(screen.getByLabelText("All revisions"));
    await screen.findByRole("option", { name: /^FOM ·/ });
    fireEvent.change(screen.getByLabelText("Document"), { target: { value: "FOM" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("No results for “zebra”.")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/library/search/?q=zebra&scope=all&doc=FOM")).toBe(true);
  });

  it("lists everything a compliance tag applies to, with no search words", async () => {
    const easa = { ...fm, in_force: { ...fm.in_force!, compliance: ["EASA"] } };
    const calls = stubFetch({ "/api/documents/": [easa, fom], "/api/library/search/": { ...response, q: "", compliance: "EASA" } });
    renderAt("/search", <SearchPage />);
    fireEvent.change(await screen.findByLabelText("Compliance tag"), { target: { value: "EASA" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("3 results tagged EASA.")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/library/search/?scope=in_force&compliance=EASA")).toBe(true);
  });
});
