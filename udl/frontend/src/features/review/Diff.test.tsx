import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BlockDiff } from "./Diff";
import type { BlockChange } from "./types";

describe("Block diffs", () => {
  it("shows a table cell that only the older row has", () => {
    const block: BlockChange = {
      block_id: "fm100-p00004",
      kind: "table",
      change: "modified",
      a: { text: "", content: {} },
      b: { text: "", content: {} },
      diff: [
        {
          op: "mod",
          a: { header: false, cells: ["Probe Heat", "61 units", "Advisory only"] },
          b: { header: false, cells: ["Probe Heat", "61 units"] },
          diff: [[{ op: "eq", text: "Probe Heat" }], [{ op: "eq", text: "61 units" }], [{ op: "del", text: "Advisory only" }]],
        },
      ],
    };
    render(<BlockDiff block={block} layout="side" />);
    const table = screen.getByRole("article", { name: "Table fm100-p00004, modified" });
    expect(table.textContent).toContain("Removed: Advisory only");
    for (const name of ["Table, before", "Table, after"]) expect(screen.getByRole("region", { name }).tabIndex).toBe(0); // scrolls at 320 px
  });

  it("draws a block whose kind changed as its old and new text", () => {
    const block: BlockChange = {
      block_id: "fm100-p00020",
      kind: "list",
      change: "modified",
      a: { text: "Set the brakes.", content: {} },
      b: { text: "Brakes\nLights", content: { items: ["Brakes", "Lights"] } },
      diff: [{ op: "del", text: "Set the brakes." }, { op: "ins", text: "Brakes\nLights" }],
    };
    render(<BlockDiff block={block} layout="inline" />);
    const article = screen.getByRole("article", { name: "List fm100-p00020, modified" });
    expect(article.textContent).toContain("Removed: Set the brakes.");
    expect(article.textContent).toContain("Added: Brakes");
  });

  it("says so when a modified block shows no marked difference", () => {
    const block: BlockChange = {
      block_id: "fm100-p00090",
      kind: "para",
      change: "modified",
      a: { text: "See 02.10.1.", content: {} },
      b: { text: "See 02.10.1.", content: {} },
      diff: [{ op: "eq", text: "See 02.10.1." }],
    };
    render(<BlockDiff block={block} layout="side" />);
    expect(screen.getByText(/The wording is the same in both revisions/)).toBeTruthy();
  });
});
