import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { consequence, ReleasesPage } from "./ReleasesPage";
import { json, renderAt, revision, sam, stubApi, type Call } from "./testing";
import type { Approved, Effective, Release } from "./types";

function approved(publish = { ok: true, why: "" }): Approved {
  return {
    ...revision({
      id: 15, doc_id: "FOM", number: 13, label: "01 MAR 2027", status: "approved", state: "approved", state_label: "Approved", source: "team",
      revision_date: "2027-02-15", effective_date: "2027-03-01",
    }),
    author: { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "" },
    approved_by: sam,
    approved_at: "2026-10-14T15:00:00Z",
    title: "Sample Flight Operations Manual",
    publish,
    previous_effective_date: "2026-05-15",
    earliest_effective_date: "2026-05-16",
    releases: [{ id: 6, number: 12, label: "15 MAY 2026", effective_date: "2026-05-15" }],
  };
}

const rev3: Release = {
  ...revision({ id: 12, number: 3, label: "01 DEC 2026", state: "scheduled", state_label: "Scheduled", revision_date: "2026-11-02", effective_date: "2026-12-01" }),
  title: "Sample Flight Manual - SAMPLE-100",
  delivery: { delivered: 1, consumers: 2 },
  package_url: "/api/public/revisions/12/package.zip",
  downloads_allowed: true,
};

/** The effective-date answer for FM-S100 on `on`: 01 DEC 2026 from Dec 1, 15 JUL 2026 before. */
function effectiveOn(on: string): Effective[] {
  const rev2 = revision({ id: 11, label: "15 JUL 2026" });
  const third = revision({ id: 12, number: 3, label: "01 DEC 2026", effective_date: "2026-12-01" });
  return [
    {
      document: { id: 1, doc_id: "FM-S100", title: "Sample Flight Manual - SAMPLE-100", doc_type: "FM", format: "xml" },
      on,
      in_force: on >= "2026-12-01" ? third : rev2,
      upcoming: on >= "2026-12-01" ? [] : [third],
    },
  ];
}

interface Stub {
  item?: Approved;
  onPublish?: (call: Call) => Response | Promise<Response>;
  releases?: () => Response;
  today?: string;
}

function stub({ item = approved(), onPublish, releases = () => json([rev3]), today = "2026-10-15" }: Stub = {}) {
  return stubApi((call) => {
    const url = new URL(call.url, "http://localhost");
    if (url.pathname === "/api/release/approved/") return json({ today, revisions: [item], label_format: "%d %b %Y" });
    if (url.pathname === "/api/release/releases/") return releases();
    if (url.pathname === "/api/release/effective/") return json(effectiveOn(url.searchParams.get("on") ?? today));
    if (url.pathname.endsWith("/publish/") && call.method === "POST") return onPublish?.(call);
    return undefined;
  });
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 15, 9, 0)); // 15 Oct 2026, local time
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("consequence", () => {
  const rev = approved();
  it("names the revision by the date chosen, and says which one stays in force", () => {
    expect(consequence(rev, "2026-11-15", "2026-10-15")).toBe(
      "It will be the 15 NOV 2026 revision, scheduled. The 15 MAY 2026 revision stays in force until then.",
    );
  });
  it("says today's date puts it in force and supersedes the one before", () => {
    expect(consequence(rev, "2026-10-15", "2026-10-15")).toBe(
      "It will be the 15 OCT 2026 revision, in force from today. The 15 MAY 2026 revision becomes superseded.",
    );
  });
  it("says a past date puts it in force at once", () => {
    expect(consequence(rev, "2026-10-01", "2026-10-15")).toBe(
      "It will be the 01 OCT 2026 revision, in force at once. The 15 MAY 2026 revision becomes superseded.",
    );
  });
  it("refuses the date of the revision before it, or an earlier one, and asks for a whole date", () => {
    const refusal = "It cannot take effect on or before 15 MAY 2026, the effective date of the revision before it. Choose a later date.";
    expect(consequence(rev, "2026-05-01", "2026-10-15")).toBe(refusal);
    expect(consequence(rev, "2026-05-15", "2026-10-15")).toBe(refusal); // two revisions may not share a name
    expect(consequence(rev, "", "2026-10-15")).toBe("Choose the date the revision takes effect.");
    expect(consequence(rev, "0202-11-15", "2026-10-15")).toBe("Choose the date the revision takes effect."); // a year half typed
  });
  it("names no revision in force for a first release", () => {
    const first = { ...rev, previous_effective_date: null, earliest_effective_date: null, releases: [] };
    expect(consequence(first, "2026-11-15", "2026-10-15")).toBe("It will be the 15 NOV 2026 revision, scheduled. No revision is in force until then.");
  });
  it("names the new revision in the server's format; the others keep the names the server gave them", () => {
    expect(consequence(approved(), "2026-11-15", "2026-10-15", "%d%b%y")).toBe(
      "It will be the 15NOV26 revision, scheduled. The 15 MAY 2026 revision stays in force until then.",
    );
  });
});

describe("ReleasesPage", () => {
  it("publishes with the chosen date, says what happened and refreshes the releases", async () => {
    const calls = stub({
      onPublish: (call) =>
        json({
          ...approved(), label: "15 NOV 2026", status: "released", state: "scheduled", state_label: "Scheduled",
          effective_date: (call.body as { effective_date: string }).effective_date,
        }),
    });
    renderAt("/releases", <ReleasesPage />);
    expect(document.title).toBe("Releases · United Document Library");
    const row = (await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" })).closest("tr")!;
    expect(within(row).getByText("proposed date")).toBeTruthy();
    fireEvent.click(within(row).getByRole("button", { name: "Publish FOM 01 MAR 2027" }));

    const dialog = screen.getByRole("dialog", { name: "Publish FOM (proposed 01 MAR 2027)" });
    const date = within(dialog).getByLabelText("Effective date");
    expect(date).toHaveProperty("value", "2026-10-15");
    expect(date.getAttribute("min")).toBe("2026-05-16");
    expect(within(dialog).getByText("It will be the 15 OCT 2026 revision, in force from today. The 15 MAY 2026 revision becomes superseded.")).toBeTruthy();
    fireEvent.change(date, { target: { value: "2026-11-15" } });
    expect(within(dialog).getByText("It will be the 15 NOV 2026 revision, scheduled. The 15 MAY 2026 revision stays in force until then.")).toBeTruthy();

    const before = calls.filter((c) => c.url.startsWith("/api/release/releases/")).length;
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish as 15 NOV 2026" }));
    expect(await screen.findByText("Published FOM 15 NOV 2026. It is scheduled and takes effect that day.")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")).toEqual({ url: "/api/release/revisions/15/publish/", method: "POST", body: { effective_date: "2026-11-15" } });
    await waitFor(() => expect(calls.filter((c) => c.url.startsWith("/api/release/releases/")).length).toBeGreaterThan(before));
  });

  it("takes today from the server, which decides scheduled or in force", async () => {
    vi.setSystemTime(new Date(2026, 9, 16, 5, 30)); // the browser is a day ahead of Chicago
    stub({ today: "2026-10-15" });
    renderAt("/releases", <ReleasesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" }));
    expect(screen.getByLabelText("Effective date")).toHaveProperty("value", "2026-10-15");
    expect(screen.getByText("It will be the 15 OCT 2026 revision, in force from today. The 15 MAY 2026 revision becomes superseded.")).toBeTruthy();
    expect(await screen.findByRole("columnheader", { name: "In force on Oct 15, 2026" })).toBeTruthy();
  });

  it("shows the server's reason in the dialog when the date is refused", async () => {
    const refusal = "This revision cannot take effect on or before 15 MAY 2026, the effective date of the revision before it. Choose 2026-05-16 or a later date.";
    stub({ onPublish: () => json({ effective_date: [refusal] }, 400) });
    renderAt("/releases", <ReleasesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" }));
    fireEvent.click(screen.getByRole("button", { name: "Publish as 15 OCT 2026" }));
    expect((await screen.findByRole("alert")).textContent).toBe(refusal);
    expect(screen.getByLabelText("Effective date").getAttribute("aria-invalid")).toBe("true");
  });

  it("asks for the whole date before sending, and names no field for a refusal", async () => {
    const calls = stub({ onPublish: () => json({ detail: "Only approvers can publish." }, 403) });
    renderAt("/releases", <ReleasesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" }));
    const date = screen.getByLabelText("Effective date");
    fireEvent.change(date, { target: { value: "" } }); // what a half-typed date input reports
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(screen.getByRole("alert").textContent).toBe("Effective date: enter the whole date, month, day and year.");
    expect(date.getAttribute("aria-invalid")).toBe("true");
    expect(calls.some((c) => c.method === "POST")).toBe(false);

    fireEvent.change(date, { target: { value: "2026-11-15" } });
    fireEvent.click(screen.getByRole("button", { name: "Publish as 15 NOV 2026" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Could not publish: Only approvers can publish.");
    expect(date.getAttribute("aria-invalid")).toBeNull(); // a refusal is not the date's fault
  });

  it("keeps the dialog open while the publish is under way", async () => {
    stub({ onPublish: () => new Promise<Response>(() => {}) }); // never answers
    renderAt("/releases", <ReleasesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" }));
    fireEvent.click(screen.getByRole("button", { name: "Publish as 15 OCT 2026" }));
    await screen.findByRole("button", { name: "Publishing…" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Publish FOM (proposed 01 MAR 2027)" })).toBeTruthy();
  });

  it("disables Publish with the reason for someone who may not publish", async () => {
    stub({ item: approved({ ok: false, why: "Only approvers can publish." }) });
    renderAt("/releases", <ReleasesPage />);
    const button = await screen.findByRole("button", { name: "Publish FOM 01 MAR 2027" });
    expect(button).toHaveProperty("disabled", true);
    const reason = document.getElementById(button.getAttribute("aria-describedby")!);
    expect(reason?.textContent).toBe("Only approvers can publish.");
  });

  it("lists releases with their state, deliveries and package", async () => {
    stub();
    renderAt("/releases", <ReleasesPage />);
    const link = await screen.findByRole("link", { name: "Download package of FM-S100 01 DEC 2026" });
    expect(link.getAttribute("href")).toBe("/api/public/revisions/12/package.zip");
    const row = link.closest("tr")!;
    expect(within(row).getByText("01 DEC 2026")).toBeTruthy();
    expect(within(row).getByText("Nov 2, 2026")).toBeTruthy(); // the revision date, shown because it differs
    expect(within(row).getByText("Scheduled")).toBeTruthy();
    expect(within(row).getByText("1 of 2")).toBeTruthy();
    expect(within(row).getByText("Loaded released (Client sample set)")).toBeTruthy();
  });

  it("offers no package download of a manual marked SSI while downloads are off", async () => {
    stub({ releases: () => json([{ ...rev3, downloads_allowed: false }]) });
    renderAt("/releases", <ReleasesPage />);
    expect(await screen.findByText("Downloads are off for SSI manuals.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Download package/ })).toBeNull();
  });

  it("keeps the releases on screen when a refresh fails", async () => {
    let fail = false;
    stub({ releases: () => (fail ? json({ detail: "Server error." }, 500) : json([rev3])) });
    const { client } = renderAt("/releases", <ReleasesPage />);
    await screen.findByRole("link", { name: "Download package of FM-S100 01 DEC 2026" });
    fail = true;
    await client.refetchQueries({ queryKey: ["release", "releases"] });
    expect(await screen.findByText(/^Could not refresh the releases: Server error\./)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Download package of FM-S100 01 DEC 2026" })).toBeTruthy();
  });

  it("answers the effective-date tool for the date chosen, and names an incomplete date", async () => {
    const calls = stub();
    renderAt("/releases", <ReleasesPage />);
    const date = await screen.findByLabelText("Date");
    expect(await screen.findByText("01 DEC 2026")).toBeTruthy();
    fireEvent.change(date, { target: { value: "2026-12-01" } });
    expect(await screen.findByRole("columnheader", { name: "In force on Dec 1, 2026" })).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/release/effective/?on=2026-12-01")).toBe(true);

    fireEvent.change(date, { target: { value: "" } });
    expect(screen.queryByRole("alert")).toBeNull(); // not while typing
    fireEvent.blur(date);
    expect(screen.getByRole("alert").textContent).toBe("Date: enter the whole date, month, day and year. The table shows Dec 1, 2026.");
  });
});
