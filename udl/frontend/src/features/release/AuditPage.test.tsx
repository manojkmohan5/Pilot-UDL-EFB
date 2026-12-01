import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuditPage, who } from "./AuditPage";
import { alex, json, renderAt, stubApi } from "./testing";
import type { AuditRow } from "./types";

function row(over: Partial<AuditRow>): AuditRow {
  return {
    id: 1, at: "2026-10-01T20:20:00Z", actor: null, action: "Imported", doc_id: "FOM", revision_number: 12, revision_label: "15 MAY 2026",
    node_id: "", detail: "", ...over,
  };
}

const rows = [
  row({ id: 3, actor: { id: 1, name: "Alex Rivera", role: "owner" }, action: "Submitted for review", revision_number: 13, revision_label: "20 NOV 2026" }),
  row({ id: 2, action: "Delivered to EFB", detail: "Delivered to Pilot EFB (via Pilot EFB, pilot app)" }),
  row({ id: 1, detail: "XML and PDF rendition. Effective 2026-05-15." }),
];

/** count entries in all; each page has its own rows ("entry on page N"), so paging is visible. */
function stub(count = 3) {
  return stubApi((call) => {
    const url = new URL(call.url, "http://localhost");
    if (url.pathname === "/api/release/audit/actions/") return json(["Imported", "Submitted for review", "Delivered to EFB"]);
    if (url.pathname === "/api/release/audit/") {
      const page = Number(url.searchParams.get("page") ?? 1);
      const results = count <= 3 ? rows.slice(0, count) : [row({ id: 1000 + page, detail: `entry on page ${page}` })];
      return json({ count, next: null, previous: null, results });
    }
    if (url.pathname === "/api/documents/") return json([]);
    if (url.pathname === "/api/users/") return json([alex]);
    return undefined;
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("who", () => {
  it("names the person, the machine in the detail, or the system", () => {
    expect(who(rows[0])).toBe("Alex Rivera (Document owner)");
    expect(who(rows[1])).toBe("Pilot EFB, pilot app");
    expect(who(row({ detail: "via Oxygen, authoring tool" }))).toBe("Oxygen, authoring tool");
    expect(who(rows[2])).toBe("System");
  });
});

describe("AuditPage", () => {
  it("says the trail is append-only and lists the entries", async () => {
    stub();
    renderAt("/audit", <AuditPage />);
    expect(document.title).toBe("Audit trail · United Document Library");
    expect(screen.getByText("The audit trail is append-only. Entries can be filtered but never changed or removed.")).toBeTruthy();
    expect(await screen.findByText("Page 1 of 1 · 3 entries")).toBeTruthy();
    expect(screen.getByText("Alex Rivera (Document owner)")).toBeTruthy();
    expect(screen.getByText("System")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /edit|delete|remove/i })).toBeNull();
  });

  it("pages through the entries, and a new filter starts again at page 1", async () => {
    const calls = stub(120);
    renderAt("/audit", <AuditPage />);
    expect(await screen.findByText("entry on page 1")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("entry on page 2")).toBeTruthy();
    expect(screen.getByText("Page 2 of 3 · 120 entries")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Previous page" }).getAttribute("aria-disabled")).toBe("false");

    fireEvent.change(await screen.findByLabelText("Action"), { target: { value: "Submitted for review" } });
    await waitFor(() => expect(calls.at(-1)?.url).toBe("/api/release/audit/?page=1&action=Submitted+for+review"));
    expect(await screen.findByText("entry on page 1")).toBeTruthy();
  });

  it("clears the filters and continues from the first filter", async () => {
    stub();
    renderAt("/audit?doc=FOM&action=Imported", <AuditPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Clear filters" }));
    expect(document.activeElement).toBe(screen.getByLabelText("Document"));
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("reads a page number that is not a whole number as the page below it", async () => {
    const calls = stub(120);
    renderAt("/audit?page=2.5", <AuditPage />);
    await screen.findByText("Page 2 of 3 · 120 entries");
    expect(calls.find((c) => c.url.startsWith("/api/release/audit/?"))?.url).toBe("/api/release/audit/?page=2");
  });

  it("says when nothing matches", async () => {
    stub(0);
    renderAt("/audit?doc=WOM", <AuditPage />);
    expect(await screen.findByText("No entries match these filters.")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
