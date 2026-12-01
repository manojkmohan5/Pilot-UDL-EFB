import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { buildAnswers, type PortalForm } from "../api/forms";
import { FormPage, FormsListPage } from "./FormsPage";

const form: PortalForm = {
  id: 2,
  title: "Station irregularity report",
  description: "Synthetic test form.",
  docId: null,
  fields: [
    { id: "f1", label: "Flight number", kind: "text", required: true, help: "", choices: [] },
    { id: "f2", label: "Date", kind: "date", required: true, help: "", choices: [] },
    { id: "f3", label: "Crew notified", kind: "yes_no", required: true, help: "", choices: [] },
    { id: "f4", label: "Fuel on board", kind: "number", required: false, help: "kg", choices: [] },
    { id: "f5", label: "Severity", kind: "choice", required: true, help: "", choices: ["Low", "High"] },
    { id: "f6", label: "What happened", kind: "long_text", required: false, help: "", choices: [] },
  ],
};

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

function renderForm() {
  return render(
    <MemoryRouter initialEntries={["/forms/2"]}>
      <Routes>
        <Route path="/forms/:formId" element={<FormPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function fillValid() {
  fireEvent.change(await screen.findByLabelText(/Flight number/), { target: { value: "XY123" } });
  fireEvent.change(screen.getByLabelText(/^Date/), { target: { value: "2026-12-02" } });
  fireEvent.click(screen.getByRole("radio", { name: "Yes" }));
  fireEvent.change(screen.getByLabelText(/Fuel on board/), { target: { value: "1200.5" } });
  fireEvent.change(screen.getByLabelText(/Severity/), { target: { value: "High" } });
}

describe("building answers", () => {
  it("sends each field type as the server expects and leaves out empty optional fields", () => {
    const { answers, errors } = buildAnswers(form, { f1: " XY123 ", f2: "2026-12-02", f3: "no", f4: "1200.5", f5: "Low", f6: "" });
    expect(errors).toEqual({});
    expect(answers).toEqual({ f1: "XY123", f2: "2026-12-02", f3: false, f4: 1200.5, f5: "Low" });
  });

  it("reports every missing required field at once", () => {
    const { errors } = buildAnswers(form, {});
    expect(Object.keys(errors).sort()).toEqual(["f1", "f2", "f3", "f5"]);
    expect(errors.f3).toEqual(["Choose yes or no."]);
  });
});

describe("forms screens", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

  it("lists open forms", async () => {
    vi.stubGlobal("fetch", vi.fn(() => json({ forms: [form] })));
    render(<MemoryRouter><FormsListPage /></MemoryRouter>);
    expect((await screen.findByRole("link", { name: "Station irregularity report" })).getAttribute("href")).toBe("/forms/2");
  });

  it("sends once, shows who it was sent as, and never sends submittedBy", async () => {
    let release: (value: Response) => void = () => undefined;
    const fetch = vi.fn((_url: string, init?: RequestInit) => {
      if (init?.method === "POST") return new Promise<Response>((resolve) => { release = resolve; });
      return json({ form, submittedBy: "P-100" });
    });
    vi.stubGlobal("fetch", fetch);
    renderForm();
    expect(await screen.findByText("P-100")).toBeTruthy();
    await fillValid();
    const send = screen.getByRole("button", { name: "Send form" });
    fireEvent.click(send);
    fireEvent.click(send);
    fireEvent.submit(send.closest("form")!);
    expect(fetch.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    const body = JSON.parse(String(fetch.mock.calls.find(([, init]) => init?.method === "POST")![1]!.body));
    expect(body).toEqual({ answers: { f1: "XY123", f2: "2026-12-02", f3: true, f4: 1200.5, f5: "High" } });
    release(new Response(JSON.stringify({ formId: 2, id: 41, submittedAt: "2026-12-01T15:00:00Z", submittedBy: "P-100" }), { status: 201, headers: { "Content-Type": "application/json" } }));
    expect(await screen.findByText(/submission 41, from P-100/)).toBeTruthy();
  });

  it("shows the server's field errors and lets the pilot correct them", async () => {
    vi.stubGlobal("fetch", vi.fn((_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json({ error: { code: "invalid_form", message: "Correct the highlighted fields and send the form again.", details: { fields: { f1: ["Too long."] } } } }, 400)
        : json({ form, submittedBy: "P-100" })));
    renderForm();
    await fillValid();
    fireEvent.click(screen.getByRole("button", { name: "Send form" }));
    expect(await screen.findByText("Too long.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send form" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("does not resend when delivery is uncertain until the pilot chooses to", async () => {
    const fetch = vi.fn((_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json({ error: { code: "submission_outcome_unknown", message: "The admin portal did not confirm the submission." } }, 503)
        : json({ form, submittedBy: "P-100" }));
    vi.stubGlobal("fetch", fetch);
    renderForm();
    await fillValid();
    fireEvent.click(screen.getByRole("button", { name: "Send form" }));
    expect(await screen.findByText(/did not confirm/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send form" })).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(fetch.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /I have checked/ }));
    expect(screen.getByRole("button", { name: "Send form" })).toBeTruthy();
  });

  it("says a closed form is closed, and a signed-out pilot must sign in", async () => {
    vi.stubGlobal("fetch", vi.fn(() => json({ error: { code: "form_not_found", message: "x" } }, 404)));
    const first = renderForm();
    expect(await screen.findByText("This form is closed or no longer available.")).toBeTruthy();
    first.unmount();
    vi.stubGlobal("fetch", vi.fn(() => json({ error: { code: "AUTHENTICATION_REQUIRED", message: "x" } }, 401)));
    renderForm();
    expect(await screen.findByText("Sign in to use forms.")).toBeTruthy();
  });

  it("offers to reopen a form the portal says changed", async () => {
    vi.stubGlobal("fetch", vi.fn((_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? json({ error: { code: "invalid_form", message: "x", details: { fields: { form: ["This form changed while it was open. Open it again and fill it in again."] } } } }, 400)
        : json({ form, submittedBy: "P-100" })));
    renderForm();
    await fillValid();
    fireEvent.click(screen.getByRole("button", { name: "Send form" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Open the form again" })).toBeTruthy());
  });
});
