import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API = "http://127.0.0.1:8102";
export const PASSWORD = process.env.E2E_PASSWORD ?? "e2e-only-not-a-secret";
export const SESSION_KEY = "efb.auth.session.v1";

export const heading = (page: Page) => page.locator("h1").first();
export const savedPanel = (page: Page) => page.getByRole("region", { name: "Saved on this iPad" });

/** Sign in through the sign-in page, as a pilot would. */
export async function signIn(page: Page, employeeId: string) {
  await page.goto("/sign-in");
  await page.getByLabel("Employee ID").fill(employeeId);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).not.toHaveURL(/\/sign-in/);
  await expect(page.getByRole("heading", { name: "Document library", exact: true })).toBeVisible();
}

/** Sign out from the sign-in page's dialog (works offline too). */
export async function signOut(page: Page) {
  await page.goto("/sign-in");
  await page.locator(".auth-signout").click();
  await page.locator(".auth-signout-dialog").getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Employee ID")).toBeVisible();
}

/** A token straight from the API, for checks that bypass the browser. */
export async function apiToken(request: APIRequestContext, employeeId: string): Promise<string> {
  const response = await request.post(`${API}/api/auth/login/`, { data: { username: employeeId, password: PASSWORD } });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).token as string;
}

/** The document IDs listed in the library. */
export async function libraryIds(page: Page): Promise<string[]> {
  await page.goto("/");
  await expect(page.locator(".document-id").first()).toBeVisible();
  return (await page.locator(".document-id").allTextContents()).map((text) => text.trim()).sort();
}

/** Wait until every revision this account sees is saved on the device. */
export async function saveEverything(page: Page) {
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await expect(savedPanel(page)).toContainText(/\d+ revisions saved/, { timeout: 180_000 });
  await expect(savedPanel(page)).toContainText("checked for updates", { timeout: 180_000 });
  await expect(savedPanel(page)).not.toContainText("Saving");
}

/** Keys of the revisions saved in IndexedDB, e.g. "FM-S100@2". */
export async function savedPackageKeys(page: Page): Promise<string[]> {
  return page.evaluate(
    () =>
      new Promise<string[]>((resolve) => {
        const open = indexedDB.open("pilot-efb");
        open.onsuccess = () => {
          const db = open.result;
          if (!db.objectStoreNames.contains("offline-packages")) return resolve([]);
          const keys = db.transaction("offline-packages").objectStore("offline-packages").getAllKeys();
          keys.onsuccess = () => resolve((keys.result as string[]).sort());
        };
        open.onerror = () => resolve([]);
      }),
  );
}

/** Selects some words of a paragraph by dragging, as a pilot would. */
export async function selectWords(page: Page, blockId: string) {
  const paragraph = page.locator(`[id="${blockId}"] p`).first();
  await paragraph.waitFor({ state: "visible" });
  // A deep link scrolls smoothly to its paragraph: wait until it stops moving.
  let box = await paragraph.boundingBox();
  for (let i = 0; i < 20; i += 1) {
    await page.waitForTimeout(150);
    const next = await paragraph.boundingBox();
    if (box && next && Math.abs(next.y - box.y) < 1) break;
    box = next;
  }
  box = (await paragraph.boundingBox())!;
  await page.mouse.move(box.x + 5, box.y + 10);
  await page.mouse.down();
  await page.mouse.move(box.x + 200, box.y + 10, { steps: 8 });
  await page.mouse.up();
}

export async function addNote(page: Page, blockId: string, text: string) {
  await selectWords(page, blockId);
  await page.getByRole("toolbar", { name: "Annotate selection" }).getByRole("button", { name: "Note" }).click();
  await page.getByRole("textbox", { name: "Your note" }).fill(text);
  await page.getByRole("button", { name: "Save note" }).click();
}

export async function addHighlight(page: Page, blockId: string) {
  await selectWords(page, blockId);
  await page.getByRole("toolbar", { name: "Annotate selection" }).getByRole("button", { name: "Highlight" }).click();
}

/** The account's annotations as the server holds them. */
export async function serverAnnotations(request: APIRequestContext, employeeId: string) {
  const token = await apiToken(request, employeeId);
  const response = await request.post(`${API}/api/annotations/sync/`, {
    data: { changes: [] },
    headers: { Authorization: `Token ${token}` },
  });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).annotations as { note: string; nodeId: string; deleted: boolean }[];
}
