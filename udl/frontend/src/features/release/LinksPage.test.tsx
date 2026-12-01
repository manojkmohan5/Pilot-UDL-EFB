import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LinksPage } from "./LinksPage";
import { json, renderAt, stubApi } from "./testing";
import type { Resolution, Samples } from "./types";

const samples: Samples = {
  deep_links: {
    links: [
      { docId: "FM-S100", nodeId: "fm100-t0098", expectedNumber: "03.10.2", expectedTitle: "Flow: Wing Anti-Ice" },
      { docId: "FM-S100", nodeId: "fm100-p00673", expectedNumber: "03.10.1", expectedTitle: "Paragraph-level target inside a topic" },
      { docId: "FM-S100", nodeId: "fm100-t0196", expectedNumber: "03.50.5", expectedTitle: "Checklist: Speedbrake Handle" },
      { docId: "FM-S100", nodeId: "fm100-t0391", expectedNumber: "05.40.7", expectedTitle: "Hydraulic System B Overview" },
      { docId: "FM-S100", nodeId: "fm100-t0488", expectedNumber: "06.10.5", expectedTitle: "Landing Gear Indication Overview" },
    ],
  },
  annotation_cases: {
    docId: "FM-S100",
    from: "Rev1",
    to: "Rev2",
    cases: [
      { case: "unchanged", anchorNodeId: "fm100-p10029", expected: "Annotation carries forward silently." },
      { case: "removed", anchorNodeId: "fm100-p00060", expected: "Annotation moves to an orphaned list showing the original text; pilot chooses keep as note or discard." },
    ],
  },
};

function found(nodeId: string, kind: string, number: string, title: string): Resolution {
  return {
    revision: { id: 11, number: 2, label: "Rev 2", state: "in_force", effectiveDate: "2026-07-15" },
    node: { kind, nodeId, number, title, topic: { nodeId: "fm100-t0097", number, title }, pdfPage: 84, block: null },
    url: `/library/FM-S100/rev/11?node=${nodeId}`,
  };
}

const ANSWERS: Record<string, Resolution> = {
  "fm100-t0098": found("fm100-t0098", "topic", "03.10.2", "Flow: Wing Anti-Ice"),
  "fm100-p00673": found("fm100-p00673", "para", "03.10.1", "Briefing: Fuel Crossfeed"), // a block: its title is not compared
  "fm100-t0391": found("fm100-t0391", "topic", "05.40.7", "Hydraulic System A Overview"), // the number matches, the title not
  "fm100-t0488": found("fm100-t0488", "topic", "06.10.6", "Landing Gear Indication Overview"), // the number differs
  "fm100-t0097": found("fm100-t0097", "topic", "03.10.1", "Briefing: Fuel Crossfeed"), // not a sample link
};

function stub(documents: unknown[] = []) {
  return stubApi((call) => {
    const url = new URL(call.url, "http://localhost");
    const node = url.searchParams.get("node") ?? "";
    if (url.pathname === "/api/release/samples/") return json(samples);
    if (url.pathname === "/api/documents/") return json(documents);
    if (url.pathname === "/api/public/resolve/") {
      return ANSWERS[node]
        ? json(ANSWERS[node])
        : json({ detail: `Node ${node} is not in FM-S100 Rev 2. It may be new in a later revision or removed.` }, 404);
    }
    if (url.pathname === "/api/public/annotations/classify/") {
      if (url.searchParams.get("from") !== "1" || url.searchParams.get("to") !== "2") return undefined;
      return node === "fm100-p10029"
        ? json({ case: "unchanged", guidance: "Annotation carries forward silently." })
        : json({ case: "changed", guidance: "Annotation carries forward and is flagged for the pilot to review." });
    }
    return undefined;
  });
}

function row(name: string) {
  return screen.getByRole("rowheader", { name }).closest("tr")!;
}

afterEach(() => vi.unstubAllGlobals());

describe("LinksPage", () => {
  it("runs the client's sample links: the number must match, and the title too for a topic", async () => {
    stub();
    renderAt("/links", <LinksPage />);
    expect(document.title).toBe("Deep links · United Document Library");
    expect(await screen.findByText("2 of 5 pass.")).toBeTruthy();
    expect(within(row("FM-S100 fm100-t0098")).getByText("Pass")).toBeTruthy();
    const paragraph = row("FM-S100 fm100-p00673");
    expect(within(paragraph).getByText("03.10.1 Briefing: Fuel Crossfeed (para, Rev 2)")).toBeTruthy();
    expect(within(paragraph).getByText("Pass")).toBeTruthy();
    expect(within(row("FM-S100 fm100-t0391")).getByText("Fail")).toBeTruthy(); // same number, other title
    expect(within(row("FM-S100 fm100-t0488")).getByText("Fail")).toBeTruthy(); // other number
    const missing = row("FM-S100 fm100-t0196");
    expect(within(missing).getByText("Fail")).toBeTruthy();
    expect(within(missing).getByText(/Node fm100-t0196 is not in FM-S100 Rev 2/)).toBeTruthy();
  });

  it("checks the sample links on a day FM-S100 Rev 2, the revision they were written for, is in force", async () => {
    const calls = stub([{ doc_id: "FM-S100", revisions: [
      { number: 3, label: "Rev 3", effective_date: "2026-12-01" }, { number: 2, label: "Rev 2", effective_date: "2026-07-15" },
    ] }]);
    renderAt("/links", <LinksPage />);
    expect(await screen.findByText("2 of 5 pass.")).toBeTruthy();
    const resolves = calls.filter((c) => c.url.startsWith("/api/public/resolve/"));
    expect(resolves).toHaveLength(5);
    expect(resolves.map((c) => new URL(c.url, "http://localhost").searchParams.get("on"))).toEqual(Array(5).fill("2026-07-15"));
    expect(screen.getByText(/resolved against FM-S100 Rev 2, the revision they were written for/)).toBeTruthy();
  });

  it("runs the annotation cases, Pass or Fail in words", async () => {
    stub();
    renderAt("/links", <LinksPage />);
    expect(await screen.findByText("1 of 2 pass.")).toBeTruthy();
    expect(within(row("unchanged")).getByText("Pass")).toBeTruthy();
    expect(within(row("removed")).getByText("Fail")).toBeTruthy();
  });

  it("resolves a link typed in, and names a missing node id", async () => {
    const calls = stub();
    renderAt("/links", <LinksPage />);
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Node id: enter a permanent node id, for example fm100-p00673.");
    expect(document.activeElement).toBe(screen.getByLabelText("Node id"));

    fireEvent.change(screen.getByLabelText("Node id"), { target: { value: " fm100-t0097 " } });
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    const answer = await screen.findByText("Found 03.10.1 Briefing: Fuel Crossfeed in FM-S100 Rev 2.");
    expect(calls.some((c) => c.url === "/api/public/resolve/?doc=FM-S100&node=fm100-t0097")).toBe(true);
    expect(screen.getByRole("link", { name: "Open fm100-t0097 in the reader" }).getAttribute("href")).toBe("/library/FM-S100/rev/11?node=fm100-t0097");
    expect(screen.getByText("Today")).toBeTruthy(); // the card says which day it answered for
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    const again = await screen.findByText("Found 03.10.1 Briefing: Fuel Crossfeed in FM-S100 Rev 2.");
    expect(again).not.toBe(answer); // the same answer twice is announced twice
  });
});
