import { expect, test, type APIRequestContext } from "@playwright/test";
import { API, apiToken, signIn } from "./helpers";

// Forms through the pilot app's server, against the stand-in portal
// (e2e-auth/fake_portal.py). Synthetic forms only.

const PORTAL = "http://127.0.0.1:8199";

async function received(request: APIRequestContext) {
  return (await (await request.get(`${PORTAL}/_test/submissions`)).json()) as { formId: number; submittedBy: string; answers: Record<string, unknown> }[];
}

test.beforeEach(async ({ request }) => {
  await request.delete(`${PORTAL}/_test/submissions`);
});

test("forms need sign-in, and a form tied to another fleet's manual is not listed", async ({ page, request }) => {
  expect((await request.get(`${API}/api/integration/forms/`)).status()).toBe(401);
  await page.goto("/forms");
  await expect(page).toHaveURL(/\/sign-in/);

  await signIn(page, "P-100");
  await page.getByRole("link", { name: "Forms" }).click();
  await expect(page.getByRole("link", { name: "Station irregularity report" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Fleet 2 manual feedback" })).toHaveCount(0);
  const token = await apiToken(request, "P-200");
  const forms = await (await request.get(`${API}/api/integration/forms/`, { headers: { Authorization: `Token ${token}` } })).json();
  expect(forms.forms.map((form: { id: number }) => form.id)).toContain(5);
});

test("a pilot fills in every field type and sends the form once", async ({ page, request }) => {
  await signIn(page, "P-100");
  await page.goto("/forms/2");
  await expect(page.getByText("Submitted as")).toContainText("P-100");

  // Required fields are checked before anything is sent.
  await page.getByRole("button", { name: "Send form" }).click();
  await expect(page.getByText("This field is required.").first()).toBeVisible();
  await expect(page.getByText("Choose yes or no.")).toBeVisible();
  expect(await received(request)).toHaveLength(0);

  await page.getByLabel(/Flight number/).fill("XY123");
  await page.getByLabel(/Date of event/).fill("2026-12-02");
  await page.getByRole("radio", { name: "Yes" }).check();
  await page.getByLabel(/Fuel on board/).fill("1200.5");
  await page.getByLabel(/Severity/).selectOption("High");
  await page.getByLabel(/What happened/).fill("Synthetic test entry.");
  const send = page.getByRole("button", { name: "Send form" });
  await send.dblclick();
  await expect(page.getByRole("heading", { name: "Form sent" })).toBeVisible();
  await expect(page.getByText(/from P-100/)).toBeVisible();

  const sent = await received(request);
  expect(sent).toHaveLength(1);
  expect(sent[0].submittedBy).toBe("P-100");
  expect(sent[0].answers).toEqual({ f1: "XY123", f2: "2026-12-02", f3: true, f4: 1200.5, f5: "High", f6: "Synthetic test entry." });
});

test("the server refuses invalid answers and a body that names the submitter", async ({ request }) => {
  const headers = { Authorization: `Token ${await apiToken(request, "P-100")}` };
  const invalid = await request.post(`${API}/api/integration/forms/2/submissions/`, {
    headers,
    data: { answers: { f1: "XY123", f2: "not a date", f3: "yes", f5: "Medium" } },
  });
  expect(invalid.status()).toBe(400);
  const fields = (await invalid.json()).error.details.fields;
  expect(Object.keys(fields).sort()).toEqual(["f2", "f3", "f5"]);
  const spoofed = await request.post(`${API}/api/integration/forms/2/submissions/`, {
    headers,
    data: { answers: { f1: "XY123" }, submittedBy: "Someone else" },
  });
  expect(spoofed.status()).toBe(400);
  expect(await received(request)).toHaveLength(0);
});

test("when the portal does not confirm, the pilot is told and nothing is resent", async ({ page, request }) => {
  await signIn(page, "P-100");
  await page.goto("/forms/3");
  await page.getByLabel(/Flight number/).fill("XY999");
  await page.getByRole("button", { name: "Send form" }).click();
  await expect(page.getByRole("alert")).toContainText("did not confirm");
  await expect(page.getByRole("button", { name: "Send form" })).toHaveCount(0);
  await page.waitForTimeout(3_000);
  expect((await received(request)).filter((entry) => entry.formId === 3)).toHaveLength(1);
  await page.getByRole("button", { name: /I have checked/ }).click();
  await expect(page.getByRole("button", { name: "Send form" })).toBeEnabled();
});

test("a form closed while open says so", async ({ page }) => {
  await signIn(page, "P-100");
  await page.goto("/forms/4");
  await page.getByLabel(/Flight number/).fill("XY100");
  await page.getByRole("button", { name: "Send form" }).click();
  await expect(page.getByRole("alert")).toContainText("This form is closed or no longer available.");
  await page.goto("/forms/99");
  await expect(page.getByRole("alert")).toContainText("This form is closed or no longer available.");
});
