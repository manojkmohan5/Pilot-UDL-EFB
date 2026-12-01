import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { User } from "../../app/types";
import { downloadRefusal, editRefusal, issuesOf, OrganizePage } from "./OrganizePage";
import { alex, dana, fm, fom, renderAt, stubFetch, wom } from "./testing";

describe("issuesOf and editRefusal", () => {
  it("lists what is missing or overdue, as words", () => {
    expect(issuesOf(fm, "2026-10-13")).toEqual([]);
    expect(issuesOf(fom, "2026-10-13")).toEqual(["No tags", "No review cycle", "No review date"]);
    expect(issuesOf(wom, "2026-10-13")).toEqual(["Review overdue since Jul 15, 2026"]);
  });
  it("lets the owner contact and administrators edit, and gives everyone else the reason", () => {
    expect(editRefusal(alex, fm)).toBeNull();
    expect(editRefusal({ ...dana, role: "admin" }, fm)).toBeNull();
    expect(editRefusal(alex, wom)).toBe("Only the owner contact for Sample Technical Publications or an administrator can change these details.");
  });
  it("lets only administrators choose how pilot apps download, in the server's words", () => {
    expect(downloadRefusal({ ...dana, role: "admin" })).toBeNull();
    expect(downloadRefusal({ ...dana, role: "superadmin" })).toBeNull();
    expect(downloadRefusal(alex)).toBe("Only administrators can choose how pilot apps download a document.");
    expect(downloadRefusal(null)).toBe("Only administrators can choose how pilot apps download a document.");
  });
});

describe("OrganizePage", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows the reason and disabled fields to someone who is not the owner contact", async () => {
    stubFetch({ "/api/documents/": [fm, fom, wom], "/api/auth/me/": { user: alex }, "/api/users/": [alex, dana] });
    renderAt("/organize", <OrganizePage />);
    const row = within((await screen.findByText("Sample Worldwide Operations Manual")).closest("tr")!);
    expect(row.getByText("Review overdue since Jul 15, 2026")).toBeTruthy();
    fireEvent.click(await row.findByRole("button", { name: "View details of WOM" }));
    expect(screen.getByText(/Only the owner contact for Sample Technical Publications or an administrator can change these details\./)).toBeTruthy();
    expect((screen.getByLabelText("Review cycle") as HTMLSelectElement).closest("fieldset")!.disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Save details" }) as HTMLButtonElement).matches(":disabled")).toBe(true);

    fireEvent.click(screen.getByLabelText("With issues only"));
    expect(screen.queryByText("Sample Flight Manual - SAMPLE-100")).toBeNull();
  });

  it("saves as the owner contact and repeats the audited change list", async () => {
    const calls = stubFetch({
      "/api/documents/": [fm, fom, wom], "/api/auth/me/": { user: alex }, "/api/users/": [alex, dana],
      "/api/library/documents/FM-S100/details/": { changed: true, changes: ["Review cycle: 12 months → 24 months", "Tags added: Weather"], document: { ...fm, review_cycle: "24 months", tags: ["Limitations", "Weather"] } },
    });
    renderAt("/organize", <OrganizePage />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit details of FM-S100" }));
    expect((screen.getByLabelText("Review cycle") as HTMLSelectElement).closest("fieldset")!.disabled).toBe(false);
    fireEvent.change(screen.getByLabelText("Review cycle"), { target: { value: "24 months" } });
    fireEvent.change(screen.getByLabelText("Add tags"), { target: { value: " Weather ,, " } });
    fireEvent.click(screen.getByRole("button", { name: "Save details" }));
    expect(await screen.findByText("Saved. Review cycle: 12 months → 24 months; Tags added: Weather.")).toBeTruthy();
    const patch = calls.find((c) => c.init?.method === "PATCH")!;
    // Only what changed is sent: a form opened earlier cannot undo another person's save.
    expect(JSON.parse(String(patch.init!.body))).toEqual({ tags: ["Limitations", "Weather"], review_cycle: "24 months" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove tag Weather" })).toBeTruthy());
  });

  it("lets an administrator choose user download, and sends only that change", async () => {
    const priya: User = { id: 5, username: "priya.nair", name: "Priya Nair", role: "admin", department: "Content systems" };
    const calls = stubFetch({
      "/api/documents/": [fm, fom, wom], "/api/auth/me/": { user: priya }, "/api/users/": [alex, dana],
      "/api/library/documents/FM-S100/details/": { changed: true, changes: ["Pilot app download: Automatic → User download"], document: { ...fm, pilot_download: "user" } },
    });
    renderAt("/organize", <OrganizePage />);
    const row = within((await screen.findByText("Sample Flight Manual - SAMPLE-100")).closest("tr")!);
    expect(row.getByText("Automatic")).toBeTruthy();
    fireEvent.click(row.getByRole("button", { name: "Edit details of FM-S100" }));
    const group = within(screen.getByRole("group", { name: "Pilot app download" }));
    expect((group.getByLabelText("Automatic") as HTMLInputElement).checked).toBe(true);
    expect(group.getByText("Pilot apps list each new revision, and the pilot chooses when to download it.")).toBeTruthy();
    fireEvent.click(group.getByLabelText("User download"));
    fireEvent.click(screen.getByRole("button", { name: "Save details" }));
    expect(await screen.findByText("Saved. Pilot app download: Automatic → User download.")).toBeTruthy();
    const patch = calls.find((c) => c.init?.method === "PATCH")!;
    expect(JSON.parse(String(patch.init!.body))).toEqual({ pilot_download: "user" });
  });

  it("shows the owner contact the download setting disabled, with the reason, and keeps the other details open", async () => {
    stubFetch({ "/api/documents/": [fm, fom, wom], "/api/auth/me/": { user: alex }, "/api/users/": [alex, dana] });
    renderAt("/organize", <OrganizePage />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit details of FM-S100" }));
    const group = screen.getByRole("group", { name: "Pilot app download" }) as HTMLFieldSetElement;
    expect(group.disabled).toBe(true);
    expect(within(group).getByText("Only administrators can choose how pilot apps download a document.")).toBeTruthy();
    expect(group.getAttribute("aria-describedby")).toMatch(/download-refusal/);
    expect((screen.getByLabelText("Review cycle") as HTMLSelectElement).disabled).toBe(false);
  });
});
