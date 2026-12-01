import { screen } from "@testing-library/react";
import { Route, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DeepLinkPage } from "./DeepLinkPage";
import { json, renderAt, stubApi } from "./testing";

function Reader() {
  const location = useLocation();
  return <p>Reader at {location.pathname + location.search}</p>;
}

afterEach(() => vi.unstubAllGlobals());

describe("DeepLinkPage", () => {
  it("resolves the link and opens the reader at the node", async () => {
    const calls = stubApi((call) =>
      call.url.startsWith("/api/public/resolve/")
        ? json({
            revision: { id: 11, number: 2, label: "Rev 2", state: "in_force", effectiveDate: "2026-07-15" },
            node: { kind: "para", nodeId: "fm100-p00673", number: "03.10.1", title: "Briefing: Fuel Crossfeed", topic: null, pdfPage: 84, block: null },
            url: "/library/FM-S100/rev/11?node=fm100-p00673",
          })
        : undefined,
    );
    renderAt("/doc/FM-S100/node/fm100-p00673?on=2026-10-15", <DeepLinkPage />, "/doc/:docId/node/:nodeId", <Route path="/library/*" element={<Reader />} />);
    expect(await screen.findByText("Reader at /library/FM-S100/rev/11?node=fm100-p00673")).toBeTruthy();
    expect(calls[0].url).toBe("/api/public/resolve/?doc=FM-S100&node=fm100-p00673&on=2026-10-15");
  });

  it("says why a link does not open and where to go instead", async () => {
    stubApi(() => json({ detail: "Node fm100-t9999 is not in FM-S100 Rev 2. It may be new in a later revision or removed." }, 404));
    renderAt("/doc/FM-S100/node/fm100-t9999", <DeepLinkPage />, "/doc/:docId/node/:nodeId");
    expect((await screen.findByRole("alert")).textContent).toBe("Node fm100-t9999 is not in FM-S100 Rev 2. It may be new in a later revision or removed.");
    expect(screen.getByRole("link", { name: "FM-S100 in the library" }).getAttribute("href")).toBe("/library/FM-S100");
  });
});
