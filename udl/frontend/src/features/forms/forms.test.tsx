import { fireEvent, screen, within } from "@testing-library/react";
import { Route } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, renderAt, stubApi } from "../release/testing";
import { EditorPage } from "./EditorPage";
import { FillPage } from "./FillPage";
import { FormsPage } from "./FormsPage";
import { ManualForms } from "./ManualForms";
import { SubmissionPage } from "./SubmissionPage";
import type { FormDef, Submission } from "./types";

const yes = { ok: true, why: "" };
const form: FormDef = {
  id: 7, title: "Station irregularity report", description: "Report a problem at a station.",
  document: { doc_id: "WOM", title: "Sample Worldwide Operations Manual" },
  fields: [
    { id: "f1", label: "Station", kind: "text", required: true, help: "For example Sample Station S01.", choices: [] },
    { id: "f2", label: "Date of the event", kind: "date", required: true, help: "", choices: [] },
    { id: "f3", label: "Affects safety", kind: "yes_no", required: false, help: "", choices: [] },
  ],
  recipients: [{ id: 1, name: "Alex Rivera" }, { id: 5, name: "Priya Nair" }],
  is_open: true, created_by: "Dana Brooks", created_at: "2026-11-16T10:00:00Z", updated_at: "2026-11-16T10:00:00Z",
  can: { edit: yes, fill: yes },
};
const sent: Submission = {
  id: 3, form: 7, form_title: form.title, submitted_by: "Sam Okafor", via: null, submitted_at: "2026-11-16T11:00:00Z",
  recipients: [{ id: 1, name: "Alex Rivera", read_at: null }, { id: 5, name: "Priya Nair", read_at: null }],
  read: false, handled: null, can: { handle: yes }, fields: form.fields, answers: { f1: "Sample Station S01", f2: "2026-11-16", f3: true },
};

afterEach(() => vi.unstubAllGlobals());

describe("Forms", () => {
  it("lists the forms with who they are sent to, and the inbox count", async () => {
    stubApi((call) => {
      if (call.url === "/api/forms/") return json({ forms: [form], can_create: yes });
      if (call.url === "/api/forms/inbox/") return json({ unread: 2, received: [], sent: [] });
      return undefined;
    });
    renderAt("/forms", <FormsPage />);
    const row = within((await screen.findByText("Report a problem at a station.")).closest("tr")!);
    expect(row.getByText("Alex Rivera and Priya Nair")).toBeTruthy();
    expect(row.getByRole("link", { name: "Fill in Station irregularity report" }).getAttribute("href")).toBe("/forms/7");
    expect(screen.getByRole("link", { name: "New form" })).toBeTruthy();
    expect(await screen.findByRole("link", { name: "Inbox (2 new)" })).toBeTruthy();
  });

  it("shows each field's problem beside it, then says who the form was sent to", async () => {
    let tries = 0;
    const calls = stubApi((call) => {
      if (call.url === "/api/forms/7/") return json(form);
      if (call.url === "/api/forms/7/submit/") {
        tries += 1;
        return tries === 1 ? json({ f2: ["Date of the event: required. Fill it in."] }, 400) : json(sent, 201);
      }
      return undefined;
    });
    renderAt("/forms/7", <FillPage />, "/forms/:id");
    fireEvent.change(await screen.findByLabelText("Station (required)"), { target: { value: " Sample Station S01 " } });
    fireEvent.click(screen.getByRole("button", { name: "Send to Alex Rivera and Priya Nair" }));
    expect(await screen.findByText("Not sent. Fix the fields marked below.")).toBeTruthy();
    const date = screen.getByLabelText("Date of the event (required)");
    expect(date.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByText("Date of the event: required. Fill it in.").id).toBe(date.getAttribute("aria-describedby"));

    fireEvent.change(date, { target: { value: "2026-11-16" } });
    fireEvent.click(within(screen.getByRole("group", { name: "Affects safety" })).getByLabelText("Yes"));
    fireEvent.click(screen.getByRole("button", { name: "Send to Alex Rivera and Priya Nair" }));
    expect(await screen.findByRole("heading", { name: "Sent to Alex Rivera and Priya Nair." })).toBeTruthy();
    expect(screen.queryByText("Not sent. Fix the fields marked below.")).toBeNull();
    expect(calls.filter((c) => c.url === "/api/forms/7/submit/").at(-1)!.body).toEqual({
      answers: { f1: "Sample Station S01", f2: "2026-11-16", f3: true },
    });

    // filling it in again starts empty, with no old message, and focus on the first field
    fireEvent.click(screen.getByRole("button", { name: "Fill it in again" }));
    const station = screen.getByLabelText("Station (required)") as HTMLInputElement;
    expect(station.value).toBe("");
    expect(screen.queryByRole("alert")).toBeNull();
    await vi.waitFor(() => expect(document.activeElement).toBe(station));
  });

  it("builds a form and sends exactly what the editor shows", async () => {
    const calls = stubApi((call) => {
      if (call.url === "/api/forms/" && call.method === "GET") return json({ forms: [], can_create: yes });
      if (call.url === "/api/forms/" && call.method === "POST") {
        return json({
          title: ["Shorten the title to 200 characters or fewer."],
          document: ["Choose a document from the library, or none."],
          fields: ["Field 2 (Kind): give at least 2 choices, one on each line."],
        }, 400);
      }
      if (call.url === "/api/users/") return json([{ id: 5, username: "priya.nair", name: "Priya Nair", role: "admin", department: "Content systems" }]);
      if (call.url.startsWith("/api/documents/")) return json([]);
      return undefined;
    });
    renderAt("/forms/new", <EditorPage />);
    fireEvent.change(await screen.findByLabelText("Title"), { target: { value: "Manual feedback" } });
    fireEvent.click(await screen.findByLabelText(/Priya Nair/));
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: "Where in the manual" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a field" }));
    const second = within(screen.getByRole("group", { name: "Field 2" }));
    fireEvent.change(second.getByLabelText("Label"), { target: { value: "Kind" } });
    fireEvent.change(second.getByLabelText("Takes"), { target: { value: "choice" } });
    fireEvent.change(second.getByLabelText("Choices, one on each line"), { target: { value: "Error\n\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Create form" }));
    expect(await screen.findByText("Field 2 (Kind): give at least 2 choices, one on each line.")).toBeTruthy();
    // every problem at once, each beside its part, and focus on the first of them
    expect(screen.getByRole("alert").textContent).toBe("Not saved. Fix what is marked below.");
    const manual = screen.getByLabelText("Manual (optional)");
    expect(manual.getAttribute("aria-invalid")).toBe("true");
    expect(manual.getAttribute("aria-describedby")).toBe("fm-doc-hint fm-doc-error");
    expect(document.getElementById("fm-doc-error")!.textContent).toBe("Choose a document from the library, or none.");
    const title = screen.getByLabelText("Title");
    await vi.waitFor(() => expect(document.activeElement).toBe(title));
    // fixing a part clears its message; the others stay until the next save
    fireEvent.change(title, { target: { value: "Manual feedback form" } });
    expect(screen.queryByText("Shorten the title to 200 characters or fewer.")).toBeNull();
    expect(title.getAttribute("aria-invalid")).toBeNull();
    expect(document.getElementById("fm-doc-error")).not.toBeNull();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      title: "Manual feedback", description: "", document: null, recipients: [5],
      fields: [
        { label: "Where in the manual", kind: "text", required: false, help: "", choices: [] },
        { label: "Kind", kind: "choice", required: false, help: "", choices: ["Error"] },
      ],
    });
  });

  it("closes a form from the editor, keeping its field ids, and says it is closed", async () => {
    const calls = stubApi((call) => {
      if (call.url === "/api/forms/7/" && call.method === "GET") return json(form);
      if (call.url === "/api/forms/7/" && call.method === "PATCH") return json({ ...form, is_open: false });
      if (call.url === "/api/forms/") return json({ forms: [{ ...form, is_open: false }], can_create: yes });
      if (call.url === "/api/forms/inbox/") return json({ unread: 0, received: [], sent: [] });
      if (call.url === "/api/users/") return json([]);
      if (call.url.startsWith("/api/documents/")) return json([]);
      return undefined;
    });
    renderAt("/forms/7/edit", <EditorPage />, "/forms/:id/edit", <Route path="/forms" element={<FormsPage />} />);
    fireEvent.click(await screen.findByLabelText("Open: people can fill it in"));
    fireEvent.click(screen.getByRole("button", { name: "Save form" }));
    expect(await screen.findByText("Saved Station irregularity report. It is closed: nobody can fill it in until it is opened again.")).toBeTruthy();
    const body = calls.find((c) => c.method === "PATCH")!.body as { is_open: boolean; fields: { id?: string }[] };
    expect(body.is_open).toBe(false);
    expect(body.fields.map((f) => f.id)).toEqual(["f1", "f2", "f3"]);
  });

  it("lists a manual's open forms on its page, and nothing when it has none", async () => {
    const closed = { ...form, id: 8, title: "Old report", is_open: false, can: { edit: yes, fill: { ok: false, why: "This form is closed, so it takes no more submissions." } } };
    stubApi((call) => {
      if (call.url === "/api/forms/?doc=WOM") return json({ forms: [form, closed], can_create: yes });
      if (call.url === "/api/forms/?doc=FOM") return json({ forms: [closed], can_create: yes });
      return undefined;
    });
    renderAt("/library/WOM", <ManualForms docId="WOM" />);
    const panel = within(await screen.findByRole("region", { name: "Forms for this manual" }));
    expect(panel.getByRole("link", { name: "Fill in Station irregularity report" }).getAttribute("href")).toBe("/forms/7");
    expect(panel.getByText(/sent to Alex Rivera and Priya Nair/)).toBeTruthy();
    expect(panel.queryByText(/Old report/)).toBeNull();

    // only a closed form: once the list has loaded, the panel is not there at all
    const { container, client } = renderAt("/library/FOM", <ManualForms docId="FOM" />);
    await vi.waitFor(() => expect(client.getQueryState(["forms", "list", "FOM"])?.status).toBe("success"));
    expect(container.innerHTML).toBe("");
  });

  it("shows the answers as sent and lets a recipient mark it handled with a note", async () => {
    const calls = stubApi((call) => {
      if (call.url === "/api/forms/submissions/3/") return json(sent);
      if (call.url === "/api/forms/submissions/3/handle/") {
        return json({ ...sent, handled: { at: "2026-11-16T12:00:00Z", by: "Priya Nair", note: "Called the station." }, can: { handle: { ok: false, why: "This form is already marked handled." } } });
      }
      return undefined;
    });
    renderAt("/forms/submissions/3", <SubmissionPage />, "/forms/submissions/:id");
    expect(await screen.findByRole("heading", { name: "Station irregularity report", level: 1 })).toBeTruthy();
    expect(screen.getByText("Sample Station S01")).toBeTruthy();
    expect(screen.getByText("Yes")).toBeTruthy();
    expect(screen.getByText("Not handled yet.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: "Called the station." } });
    fireEvent.click(screen.getByRole("button", { name: "Mark handled" }));
    expect(await screen.findByText(/Handled by Priya Nair/)).toBeTruthy();
    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Status" })));
    expect(calls.find((c) => c.url.endsWith("/handle/"))!.body).toEqual({ note: "Called the station." });
    expect(screen.queryByRole("button", { name: "Mark handled" })).toBeNull();
  });
});
