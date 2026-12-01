import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { User } from "../../app/types";
import { PickupPage } from "./PickupPage";
import { json, renderAt, sam, stubApi } from "./testing";
import type { Pickup } from "./types";

const priya: User = { id: 5, username: "priya.nair", name: "Priya Nair", role: "admin", department: "Content systems" };

const FOLDER = "/srv/udl/media/outbox/team-2-7";
const KEY = "tok-123_ABC";

const waiting: Pickup = {
  consumer: { id: 7, name: "Team 2" },
  folder: FOLDER,
  packages: [
    {
      revision: 20, doc_id: "WOM", title: "Sample Weight Manual", number: 8, label: "Rev 8", effective_date: "2026-11-15",
      released_at: "2026-10-30T12:00:00Z", delivered_at: null, file: null, size: null,
      package_url: "/api/public/revisions/20/package.zip", downloads_allowed: true, download: "automatic", problem: "",
    },
  ],
  waiting: 0,
};

const picked: Pickup = {
  ...waiting,
  delivered: 1,
  packages: [{ ...waiting.packages[0], delivered_at: "2026-10-30T12:05:00Z", file: `${FOLDER}/WOM_Rev8.package.zip`, size: 68_608 }],
};

const forThePilot: Pickup = { ...waiting, packages: [{ ...waiting.packages[0], download: "user" }], waiting: 1, delivered: 0 };
const chosen: Pickup = { ...picked, packages: [{ ...picked.packages[0], download: "user" }], waiting: 0 };

/** Signed in as `user` (an administrator unless said otherwise); `answer` answers the pickup route. */
function stub(answer: (body: { key: string; pick_up: boolean }) => Response, user: User = priya) {
  return stubApi((call) => {
    if (call.url === "/api/auth/me/") return json({ user });
    return call.url === "/api/release/pickup/" ? answer(call.body as { key: string; pick_up: boolean }) : undefined;
  });
}

/** The key field, once the page knows who is signed in. */
const ready = () => screen.findByLabelText("Consumer key");

const keyField = () => screen.getByLabelText("Consumer key");
const type = (value: string) => fireEvent.change(keyField(), { target: { value } });

afterEach(() => vi.unstubAllGlobals());

describe("PickupPage", () => {
  it("is for administrators only: anyone else is told so, without the form, and nothing is asked", async () => {
    const calls = stub(() => json(waiting), sam); // an approver
    renderAt("/pickup", <PickupPage />);
    expect(await screen.findByRole("heading", { name: "Only administrators can use EFB pickup", level: 1 })).toBeTruthy();
    expect(document.title).toBe("Not available · United Document Library");
    expect(screen.queryByLabelText("Consumer key")).toBeNull();
    expect(screen.queryByRole("button", { name: "Pick up packages" })).toBeNull();
    expect(screen.getByRole("link", { name: "Go to the dashboard" }).getAttribute("href")).toBe("/");
    expect(calls.filter((c) => c.url === "/api/release/pickup/")).toEqual([]);
  });

  it("shows the packages on Enter, picks them up on the button, and shows where they are", async () => {
    const calls = stub(({ pick_up }) => json(pick_up ? picked : waiting));
    renderAt("/pickup", <PickupPage />);
    await ready();
    expect(document.title).toBe("EFB pickup · United Document Library");
    type(`  ${KEY}  `);

    fireEvent.submit(keyField().closest("form")!); // Enter in the key field
    expect(await screen.findByText("Team 2 has 1 package released to it. Pick up packages writes them into its folder.")).toBeTruthy();
    expect(screen.getByText("Not picked up yet")).toBeTruthy();
    expect(screen.getByText("Written when picked up")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect(await screen.findByText("Picked up 1 new package for Team 2. Its folder has the latest copy of each.")).toBeTruthy();
    expect(calls.filter((c) => c.url === "/api/release/pickup/").map((c) => [c.method, c.body])).toEqual([
      ["POST", { key: KEY, pick_up: false }],
      ["POST", { key: KEY, pick_up: true }],
    ]);
    expect(calls.every((c) => !c.url.includes(KEY))).toBe(true); // the key never goes in an address
    expect(screen.getByText(FOLDER)).toBeTruthy();
    const row = screen.getByRole("rowheader", { name: /WOM Rev 8/ }).closest("tr")!;
    expect(within(row).getByText(`${FOLDER}/WOM_Rev8.package.zip`)).toBeTruthy();
    expect(within(row).getByText("67 KB")).toBeTruthy();
    expect(within(row).getByRole("link", { name: "Download WOM Rev 8 package" }).getAttribute("href")).toBe("/api/public/revisions/20/package.zip");
  });

  it("says nothing new when every package was picked up before", async () => {
    stub(() => json({ ...picked, delivered: 0 }));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect(await screen.findByText("Nothing new for Team 2: it had every package already. Its folder has the latest copy of each.")).toBeTruthy();
  });

  it("says which package could not be picked up, as an alert", async () => {
    const problem = "A stored file of WOM Rev 8 is missing on the server. It was not picked up. Restore the file on the server, then pick up again.";
    stub(() => json({ ...waiting, delivered: 0, packages: [{ ...waiting.packages[0], problem }] }));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "Nothing new for Team 2: it had every package already. Its folder has the latest copy of each. 1 package could not be picked up; the table says why.",
    );
    expect(within(screen.getByRole("rowheader", { name: /WOM Rev 8/ }).closest("tr")!).getByText(problem)).toBeTruthy();
  });

  it("names the key field when it is empty or has a character a key never has, and asks nothing", async () => {
    const calls = stub(() => json(waiting));
    renderAt("/pickup", <PickupPage />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect(screen.getByRole("alert").textContent).toBe("Consumer key: paste the key shown once when the consumer was added on the Distribution page.");
    expect(keyField().getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(keyField());

    type("tok​-123"); // a zero-width space came in with the copy
    fireEvent.click(screen.getByRole("button", { name: "Show packages" }));
    expect(screen.getByRole("alert").textContent).toMatch(/^Consumer key: it has a space or a character a key never has\./);
    expect(calls.filter((c) => c.url === "/api/release/pickup/")).toEqual([]);
  });

  it("says how to fix a key United Document Library does not know", async () => {
    stub(() => json({ key: ["United Document Library does not know this key, or its consumer is deactivated."] }, 400));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type("old-key");
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Consumer key: United Document Library does not know this key, or its consumer is deactivated.");
    expect(document.activeElement).toBe(keyField());
    expect(keyField().getAttribute("aria-invalid")).toBe("true");
  });

  it.each([
    [403, { detail: "Only administrators can pick up packages for a pilot app." }, "Only administrators can pick up packages for a pilot app."],
    [409, { detail: "A pickup for Team 2 is already running. Wait a moment, then pick up again." }, "A pickup for Team 2 is already running. Wait a moment, then pick up again."],
    [500, { detail: "Server error." }, "United Document Library had a problem (error 500). Try again; if it happens again, tell an administrator."],
  ])("says what to do after a %i, without blaming the key", async (status, body, text) => {
    stub(() => json(body, status));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect((await screen.findByRole("alert")).textContent).toBe(text);
    expect(keyField().getAttribute("aria-invalid")).toBeNull();
  });

  it("never echoes the browser's own message, which could quote the key", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input) === "/api/auth/me/") return json({ user: priya });
        throw new TypeError(`Failed to send "${KEY}"`);
      }),
    );
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Could not reach United Document Library. Check that you are online and that the server is running, then try again.",
    );
    expect(document.body.textContent).not.toContain(`"${KEY}"`);
  });

  it("clears what one key showed as soon as the key changes", async () => {
    stub(() => json(waiting));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Show packages" }));
    expect(await screen.findByText(FOLDER)).toBeTruthy();
    type("");
    expect(screen.queryByText(FOLDER)).toBeNull();
    expect(screen.queryByRole("region", { name: "Packages for Team 2" })).toBeNull();
    expect(screen.getByText("Paste a consumer key above, then Show packages or Pick up packages.")).toBeTruthy();
  });

  it("says when nothing is released to the consumer yet", async () => {
    stub(() => json({ ...waiting, packages: [] }));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Show packages" }));
    expect(await screen.findByText("No package has been released to Team 2 yet.")).toBeTruthy();
    const panel = screen.getByRole("region", { name: "Packages for Team 2" });
    expect(within(panel).getByRole("link", { name: "Distribution" }).getAttribute("href")).toBe("/distribution");
  });

  it("leaves a user-download package for the pilot, and picks it up when chosen in its row", async () => {
    const calls = stub((body) => json("revisions" in body ? chosen : forThePilot));
    renderAt("/pickup", <PickupPage />);
    await ready();
    type(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Pick up packages" }));
    expect(
      await screen.findByText("Nothing new for Team 2 to download by itself. 1 package waits for the pilot to choose it: use Pick up in its row."),
    ).toBeTruthy();
    const row = within(screen.getByText("Sample Weight Manual").closest("tr")!);
    expect(row.getByText("User download")).toBeTruthy();
    expect(row.getByText("Waiting for the pilot")).toBeTruthy();

    fireEvent.click(row.getByRole("button", { name: "Pick up WOM Rev 8" }));
    expect(await screen.findByText("Picked up WOM Rev 8 for Team 2, as the pilot chose. Its folder has the latest copy.")).toBeTruthy();
    expect(calls.filter((c) => c.url === "/api/release/pickup/").map((c) => c.body)).toEqual([
      { key: KEY, pick_up: true },
      { key: KEY, pick_up: true, revisions: [20] },
    ]);
  });
});
