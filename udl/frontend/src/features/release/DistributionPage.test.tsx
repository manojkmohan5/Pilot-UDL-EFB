import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeQueryClient } from "../../app/App";
import { DistributionPage } from "./DistributionPage";
import { json, renderAt, revision, stubApi } from "./testing";
import type { Consumer, Distribution, Events, Release } from "./types";

const demo: Consumer = {
  id: 7, name: "Pilot EFB demo", is_active: true, created_at: "2026-10-10T15:00:00Z", created_by: "Priya Nair",
  last_used_at: null, fingerprint: "3F9A 12C0", handoff: null, deliveries: 1,
  packages: [{ revision: 12, doc_id: "FM-S100", label: "Rev 3", released_at: "2026-10-12T10:00:00Z", delivered_at: "2026-10-15T12:00:00Z", download: "automatic" }],
};

const release = (over: Parameters<typeof revision>[0]): Release => ({
  ...revision(over), title: "Sample Flight Manual - SAMPLE-100", delivery: { delivered: 0, consumers: 0 }, package_url: "", downloads_allowed: true,
});

const releases: Release[] = [
  release({ id: 12, number: 3, label: "Rev 3", state: "scheduled", state_label: "Scheduled", effective_date: "2026-12-01" }),
  release({ id: 11, number: 2, label: "Rev 2" }),
  { ...release({ id: 20, doc_id: "WOM", number: 8, label: "Rev 8" }), title: "Sample Weight Manual" },
];

const matrix: Distribution = {
  consumers: [
    { id: 7, name: "Pilot EFB demo", is_active: true },
    { id: 8, name: "Old tablet", is_active: false },
  ],
  releases: [
    {
      ...revision({ id: 12, number: 3, label: "Rev 3", state: "scheduled", state_label: "Scheduled", effective_date: "2026-12-01" }),
      title: "Sample Flight Manual - SAMPLE-100",
      download: "automatic",
      deliveries: [
        { consumer: 7, released: true, delivered_at: "2026-10-15T12:00:00Z", ahead: true },
        { consumer: 8, released: false, delivered_at: null, ahead: false },
      ],
    },
  ],
};

const events: Events = {
  events: [
    {
      id: "15:scheduled", at: "2026-10-15T19:14:03Z", type: "scheduled", docId: "FOM", revision: 13, label: "15 NOV 2026",
      effectiveDate: "2026-11-15", manifest: "/api/public/documents/FOM/manifest/", package: "/api/public/revisions/15/package.zip",
    },
  ],
  next: "2026-10-15T19:14:03Z",
};

function stub(
  manage: { ok: boolean; why: string },
  consumersStatus = 200,
  hold = false,
  {
    consumer = demo, add, release, pull, distribution = matrix, handoffAvailable, listed,
  }: {
    consumer?: Consumer; add?: () => Response; release?: () => Response; pull?: () => Response; distribution?: Distribution;
    /** The server is paired with a Pilot EFB. */
    handoffAvailable?: boolean;
    /** The consumers GET answers these instead of [consumer]. */
    listed?: () => Consumer[];
  } = {},
) {
  return stubApi((call) => {
    if (call.url.startsWith("/api/release/consumers/") && call.method === "GET") {
      return consumersStatus === 200
        ? json({ consumers: listed ? listed() : [consumer], manage, handoff_available: handoffAvailable })
        : json({ detail: "Only approvers and administrators can see EFB consumers and simulate a pull." }, consumersStatus);
    }
    if (call.url === "/api/release/consumers/" && call.method === "POST") {
      if (hold) return new Promise<Response>(() => {}); // never answers
      if (add) return add();
      const { name, revisions, send_to_efb } = call.body as { name: string; revisions: number[]; send_to_efb?: boolean };
      const packages = releases
        .filter((r) => revisions.includes(r.id))
        .map((r) => ({ revision: r.id, doc_id: r.doc_id, label: r.label, released_at: "2026-10-15T12:00:00Z", delivered_at: null }));
      const handoff = send_to_efb ? { state: "waiting", at: "2026-10-15T12:00:00Z" } : null;
      return json({ ...demo, id: 9, name, deliveries: 0, packages, handoff, token: "tok-123" }, 201);
    }
    if (call.url === "/api/release/consumers/7/release/") {
      if (release) return release();
      const revisions = (call.body as { revisions: number[] }).revisions;
      return json({ ...demo, released: revisions.length });
    }
    if (call.url.startsWith("/api/release/releases/")) return json(releases);
    if (call.url.endsWith("/simulate-pull/")) return pull ? pull() : json({ consumer: "Pilot EFB demo", delivered: 3, waiting: 0 });
    if (call.url.startsWith("/api/release/distribution/")) return json(distribution);
    if (call.url.startsWith("/api/public/events/")) return json(events);
    return undefined;
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("DistributionPage", () => {
  it("adds a consumer and shows its token once", async () => {
    const calls = stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    expect(document.title).toBe("Distribution · United Document Library");
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    const dialog = screen.getByRole("dialog", { name: "New EFB consumer" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Ops tablet" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add consumer" }));

    const token = await within(dialog).findByLabelText("Token");
    expect(token).toHaveProperty("value", "tok-123");
    expect(within(dialog).getByText("Copy it now. It is not shown again.")).toBeTruthy();
    expect(document.activeElement).toBe(token);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Ops tablet", revisions: [] }); // not paired: nothing to send
    expect(within(dialog).getByText(/No package is released to it yet/)).toBeTruthy();

    fireEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "New consumer" }));
    expect(screen.queryByLabelText("Token")).toBeNull(); // not shown again
    expect(screen.getByLabelText("Name")).toHaveProperty("value", "");
    expect(screen.queryByLabelText("Send this key to Pilot EFB")).toBeNull();
  });

  it("sends a new key to Pilot EFB and says when Pilot EFB has collected it", { timeout: 10_000 }, async () => {
    let collected = false;
    const added: Consumer = { ...demo, id: 9, name: "Pilot EFB", deliveries: 0, packages: [], fingerprint: "77AB 01CD", handoff: null };
    const calls = stub({ ok: true, why: "" }, 200, false, {
      handoffAvailable: true,
      listed: () => [demo, { ...added, handoff: { state: collected ? "collected" : "waiting", at: "2026-10-15T12:00:05Z" } }],
    });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    const dialog = screen.getByRole("dialog", { name: "New EFB consumer" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Pilot EFB" } });
    const send = within(dialog).getByLabelText("Send this key to Pilot EFB");
    expect(send).toHaveProperty("checked", true); // on by default once the server is paired
    fireEvent.click(await within(dialog).findByRole("button", { name: "Select all 3" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Add consumer" }));

    await within(dialog).findByLabelText("Token");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Pilot EFB", revisions: [12, 11, 20], send_to_efb: true });
    expect(within(dialog).getByText(/Pilot EFB collects the key by itself/)).toBeTruthy();
    expect(within(dialog).queryByText(/open EFB pickup/)).toBeNull();
    expect(within(dialog).getByText("3F9A 12C0")).toBeTruthy(); // the key's fingerprint, never more of it
    expect(within(dialog).getByText("Sent to Pilot EFB. Waiting for Pilot EFB to collect the key…")).toBeTruthy();

    collected = true; // Pilot EFB's back end collects it; the dialog asks again every 2 seconds
    expect(await within(dialog).findByText(/^Pilot EFB collected the key at Oct 15, 2026/, {}, { timeout: 4000 })).toBeTruthy();
  });

  it("selects every package at once, and clears them again", async () => {
    stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    const dialog = screen.getByRole("dialog", { name: "New EFB consumer" });
    const picker = within(dialog).getByRole("group", { name: "Packages to release" });
    fireEvent.click(await within(picker).findByRole("button", { name: "Select all 3" }));
    expect(within(picker).getAllByRole("checkbox").every((box) => (box as HTMLInputElement).checked)).toBe(true);
    fireEvent.click(within(picker).getByRole("button", { name: "Clear all" }));
    expect(within(picker).getAllByRole("checkbox").some((box) => (box as HTMLInputElement).checked)).toBe(false);
  });

  it("shows each consumer's key fingerprint and whether Pilot EFB collected its key", async () => {
    stub({ ok: true, why: "" }, 200, false, { consumer: { ...demo, handoff: { state: "collected", at: "2026-10-15T12:00:05Z" } } });
    renderAt("/distribution", <DistributionPage />);
    const row = (await screen.findByRole("rowheader", { name: "Pilot EFB demo" })).closest("tr")!;
    expect(within(row).getByText("3F9A 12C0")).toBeTruthy();
    expect(within(row).getByText(/^Collected by Pilot EFB Oct 15, 2026/)).toBeTruthy();
  });

  it("releases the chosen packages to a new consumer", async () => {
    const calls = stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    const dialog = screen.getByRole("dialog", { name: "New EFB consumer" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Team 2" } });
    const picker = within(dialog).getByRole("group", { name: "Packages to release" });
    // by document, newest revision first
    expect((await within(picker).findAllByRole("checkbox")).map((box) => box.closest("label")!.textContent)).toEqual([
      expect.stringMatching(/^FM-S100 Rev 3/),
      expect.stringMatching(/^FM-S100 Rev 2/),
      expect.stringMatching(/^WOM Rev 8Sample Weight Manual/),
    ]);
    fireEvent.click(within(picker).getByLabelText(/^WOM Rev 8/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Add consumer" }));

    await within(dialog).findByLabelText("Token");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Team 2", revisions: [20] });
    expect(within(dialog).getByText(/Released to it: WOM Rev 8\./)).toBeTruthy();
    expect(within(dialog).getByText(/open EFB pickup in the menu/)).toBeTruthy();
    expect(within(dialog).queryByRole("link")).toBeNull(); // leaving the page would take the token with it
  });

  it("ties a refused package choice to the packages and moves focus there", async () => {
    stub({ ok: true, why: "" }, 200, false, {
      add: () => json({ revisions: ["Revision 20 is not released, so it cannot be sent to a consumer. Choose a package from the list."] }, 400),
    });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    const dialog = screen.getByRole("dialog", { name: "New EFB consumer" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Team 2" } });
    fireEvent.click(await within(dialog).findByLabelText(/^WOM Rev 8/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Add consumer" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toBe("Packages to release: Revision 20 is not released, so it cannot be sent to a consumer. Choose a package from the list.");
    const picker = within(dialog).getByRole("group", { name: "Packages to release" });
    expect(picker.getAttribute("aria-describedby")).toContain(alert.id);
    expect(document.activeElement).toBe(within(picker).getAllByRole("checkbox")[0]);
    expect(within(dialog).getByLabelText("Name").getAttribute("aria-invalid")).toBeNull();
  });

  it("releases more packages to a consumer, offering only the ones it does not have", async () => {
    const calls = stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    const row = (await screen.findByRole("rowheader", { name: "Pilot EFB demo" })).closest("tr")!;
    expect(within(row).getByText("FM-S100 Rev 3")).toBeTruthy();
    expect(within(row).getByText(/^Delivered Oct 15, 2026/)).toBeTruthy();
    fireEvent.click(within(row).getByRole("button", { name: "Release packages to Pilot EFB demo" }));
    const dialog = screen.getByRole("dialog", { name: "Release packages to Pilot EFB demo" });
    await within(dialog).findByLabelText(/^WOM Rev 8/);
    expect(within(dialog).queryByLabelText(/^FM-S100 Rev 3/)).toBeNull(); // it has that one

    fireEvent.click(within(dialog).getByRole("button", { name: "Release packages" }));
    expect(within(dialog).getByRole("alert").textContent).toBe("Packages to release: choose at least one package.");
    expect(calls.some((c) => c.url.endsWith("/release/"))).toBe(false);

    fireEvent.click(within(dialog).getByLabelText(/^WOM Rev 8/));
    fireEvent.click(within(dialog).getByLabelText(/^FM-S100 Rev 2/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Release 2 packages" }));
    expect(await screen.findByText("2 packages released to Pilot EFB demo. It collects them on its next pickup.")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/release/"))?.body).toEqual({ revisions: [20, 11] });
    expect(screen.queryByRole("dialog", { name: "Release packages to Pilot EFB demo" })).toBeNull();
  });

  it("says there is nothing more to release when the consumer has every package", async () => {
    const everything = releases.map((r) => ({ revision: r.id, doc_id: r.doc_id, label: r.label, released_at: "2026-10-12T10:00:00Z", delivered_at: null, download: "automatic" as const }));
    stub({ ok: true, why: "" }, 200, false, { consumer: { ...demo, packages: everything } });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Release packages to Pilot EFB demo" }));
    const dialog = screen.getByRole("dialog", { name: "Release packages to Pilot EFB demo" });
    expect(await within(dialog).findByText("Every released revision is released to Pilot EFB demo already, so there is nothing more to release.")).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: /Release/ })).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Release packages to Pilot EFB demo" })).toBeNull();
  });

  it("keeps the release dialog open and says why when the release is refused", async () => {
    stub({ ok: true, why: "" }, 200, false, {
      release: () => json({ detail: "Pilot EFB demo is deactivated, so nothing more can be released to it. Add a new consumer instead." }, 409),
    });
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Release packages to Pilot EFB demo" }));
    const dialog = screen.getByRole("dialog", { name: "Release packages to Pilot EFB demo" });
    fireEvent.click(await within(dialog).findByLabelText(/^WOM Rev 8/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Release 1 package" }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe(
      "Could not release packages to Pilot EFB demo: Pilot EFB demo is deactivated, so nothing more can be released to it. Add a new consumer instead.",
    );
    expect(screen.getByRole("dialog", { name: "Release packages to Pilot EFB demo" })).toBeTruthy();
  });

  it("keeps the dialog open while the consumer is being added, so its token is not lost", async () => {
    stub({ ok: true, why: "" }, 200, true);
    renderAt("/distribution", <DistributionPage />);
    fireEvent.click(await screen.findByRole("button", { name: "New consumer" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ops tablet" } });
    fireEvent.click(screen.getByRole("button", { name: "Add consumer" }));
    await screen.findByRole("button", { name: "Adding…" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "New EFB consumer" })).toBeTruthy();
  });

  it("disables New consumer with the reason for an approver", async () => {
    stub({ ok: false, why: "Only administrators can add EFB consumers, release packages to them or deactivate them." });
    renderAt("/distribution", <DistributionPage />);
    const button = await screen.findByRole("button", { name: "New consumer" });
    expect(button).toHaveProperty("disabled", true);
    expect(document.getElementById(button.getAttribute("aria-describedby")!)?.textContent).toBe(
      "Only administrators can add EFB consumers, release packages to them or deactivate them.",
    );
    expect(screen.queryByRole("button", { name: /Deactivate/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Release packages/ })).toBeNull();
  });

  it("simulates a pull and says what arrived, again when it repeats", async () => {
    stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    const button = await screen.findByRole("button", { name: "Simulate pull for Pilot EFB demo" });
    fireEvent.click(button);
    const first = await screen.findByText("Pilot EFB demo received 3 released revisions.");
    fireEvent.click(button);
    // a new node, so a screen reader reads it again
    await waitFor(() => expect(screen.getByText("Pilot EFB demo received 3 released revisions.")).not.toBe(first));
  });

  it("shows the matrix in words: delivered ahead of the date, pending, or not released", async () => {
    stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    const row = (await screen.findByRole("rowheader", { name: /FM-S100 Rev 3/ })).closest("tr")!;
    expect(within(row).getByText(/^Delivered ahead of its effective date \(Oct 15, 2026/)).toBeTruthy();
    expect(within(row).getByText("Not released")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Old tablet (deactivated)" })).toBeTruthy();
  });

  it("lists the publish events a pilot app reads", async () => {
    stub({ ok: true, why: "" });
    renderAt("/distribution", <DistributionPage />);
    const item = (await screen.findByText(/FOM 15 NOV 2026/)).closest("li")!;
    expect(within(item).getByText("Scheduled")).toBeTruthy();
  });

  it("tells someone who may not see consumers why, asks once, and still shows the matrix", async () => {
    const calls = stub({ ok: false, why: "" }, 403);
    renderAt("/distribution", <DistributionPage />, "*", undefined, makeQueryClient()); // the app retries once
    expect(await screen.findByText("Only approvers and administrators can see EFB consumers and simulate a pull.")).toBeTruthy();
    expect(await screen.findByRole("rowheader", { name: /FM-S100 Rev 3/ })).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 1200)); // longer than the first retry would wait
    expect(calls.filter((c) => c.url.startsWith("/api/release/consumers/")).length).toBe(1);
  });

  it("says which packages wait for the pilot to choose them (user download)", async () => {
    const bulletin = { revision: 13, doc_id: "BUL-26-01", label: "01 SEP 2026", released_at: "2026-10-12T10:00:00Z", delivered_at: null, download: "user" as const };
    const waitingMatrix: Distribution = {
      ...matrix,
      releases: [{ ...matrix.releases[0], download: "user", deliveries: [{ consumer: 7, released: true, delivered_at: null, ahead: false }, matrix.releases[0].deliveries[1]] }],
    };
    stub({ ok: true, why: "" }, 200, false, {
      consumer: { ...demo, packages: [...demo.packages, bulletin] },
      pull: () => json({ consumer: "Pilot EFB demo", delivered: 0, waiting: 1 }),
      distribution: waitingMatrix,
    });
    renderAt("/distribution", <DistributionPage />);
    expect(await screen.findByText("Waiting for the pilot (user download)")).toBeTruthy();
    expect(await screen.findByText("Waiting for the pilot")).toBeTruthy(); // the matrix cell
    fireEvent.click(await screen.findByRole("button", { name: "Simulate pull for Pilot EFB demo" }));
    expect(
      await screen.findByText("Pilot EFB demo had every package it downloads by itself. 1 package waits for the pilot to choose it (user download)."),
    ).toBeTruthy();
  });
});
