import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AdminPortalReleases } from "./AdminPortalReleases";

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

describe("admin portal releases", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("lists alerts and lets the pilot download a user package", async () => {
    const fetch = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/integration/packages/")) {
        return json({ packages: [{ revisionId: 15, docId: "FOM", revision: 13, title: "Sample FOM", label: "15 DEC 2026", effectiveDate: "2026-12-15", download: "user", status: "offered", error: null }] });
      }
      if (url.endsWith("/api/integration/events/")) {
        return json({ events: [{ localId: 1, type: "scheduled", docId: "FOM", revision: 13, label: "15 DEC 2026", effectiveDate: "2026-12-15", at: "2026-11-24T20:14:03Z" }] });
      }
      expect(init?.method).toBe("POST");
      return json({ package: {}, errors: [] });
    });
    vi.stubGlobal("fetch", fetch);
    const installed = vi.fn();
    render(<AdminPortalReleases onInstalled={installed} />);
    expect(await screen.findByText(/Scheduled/)).toBeTruthy();
    (await screen.findByRole("button", { name: "Download" })).click();
    await waitFor(() => expect(installed).toHaveBeenCalled());
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/api/integration/packages/15/download/"))).toBe(true);
  });

  it("shows nothing when the integration is off or unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(() => json({ error: { code: "FEATURE_DISABLED" } }, 403)));
    const { container } = render(<AdminPortalReleases />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });
  const event = (localId: number, label: string) => ({ localId, type: "scheduled", docId: "WOM", revision: localId, label, effectiveDate: "2026-12-15", at: "2026-12-01T22:35:10Z" });

  it("reloads in an already-open window when refreshKey changes, listing each alert once", async () => {
    let events = [event(1, "15 MAR 2026")];
    vi.stubGlobal("fetch", vi.fn((url: string) => (String(url).endsWith("/events/") ? json({ events }) : json({ packages: [] }))));
    const { rerender } = render(<AdminPortalReleases refreshKey={0} />);
    expect(await screen.findByText(/15 MAR 2026/)).toBeTruthy();
    expect(screen.queryByText(/15 DEC 2026/)).toBeNull();

    events = [event(2, "15 DEC 2026"), event(1, "15 MAR 2026")];
    rerender(<AdminPortalReleases refreshKey={1} />);
    expect(await screen.findByText(/15 DEC 2026/)).toBeTruthy();
    expect(screen.getAllByText(/15 MAR 2026/)).toHaveLength(1);
    expect(screen.getAllByText(/15 DEC 2026/)).toHaveLength(1);
  });

  it("keeps what is shown when a later reload fails, for example offline", async () => {
    let offline = false;
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      if (offline) return Promise.reject(new TypeError("Failed to fetch"));
      return String(url).endsWith("/events/") ? json({ events: [event(1, "15 MAR 2026")] }) : json({ packages: [] });
    }));
    const { rerender } = render(<AdminPortalReleases refreshKey={0} />);
    expect(await screen.findByText(/15 MAR 2026/)).toBeTruthy();
    offline = true;
    rerender(<AdminPortalReleases refreshKey={1} />);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByText(/15 MAR 2026/)).toBeTruthy();
  });
});
