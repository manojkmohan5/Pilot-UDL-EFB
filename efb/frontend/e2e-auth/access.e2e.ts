import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

const deepLinks = JSON.parse(readFileSync(new URL("../../sample-data/deep_link_samples.json", import.meta.url), "utf8")) as {
  links: { docId: string; nodeId: string; expectedNumber: string }[];
};
import { API, apiToken, heading, libraryIds, signIn } from "./helpers";

// The server's day is fixed at 2026-11-29 (config/settings_e2e.py):
// FM-S100 Rev 0 and 1 are superseded, Rev 2 current, Rev 3 upcoming.

test("signed out, the app sends the reader to sign in and the API refuses to serve manuals", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/sign-in/);
  expect((await request.get(`${API}/api/documents/`)).status()).toBe(401);
  expect((await request.get(`${API}/api/documents/FM-S100/revisions/2/pdf/`)).status()).toBe(401);
});

test("each account sees only its fleet's manuals, and revisions by role", async ({ browser }) => {
  const expected: Record<string, string[]> = {
    "P-100": ["BUL-26-01", "BUL-26-02", "FM-S100", "FOM", "MEL-S100", "WOM"],
    "P-200": ["BUL-26-01", "BUL-26-02", "FM-S200", "FOM", "WOM"],
    "M-001": ["BUL-26-01", "BUL-26-02", "FM-S100", "FM-S200", "FOM", "MEL-S100", "WOM"],
    "A-001": ["BUL-26-01", "BUL-26-02", "FM-S100", "FM-S200", "FOM", "MEL-S100", "WOM"],
  };
  for (const [account, ids] of Object.entries(expected)) {
    const context = await browser.newContext();
    const page = await context.newPage();
    await signIn(page, account);
    expect(await libraryIds(page)).toEqual(ids);
    await context.close();
  }

  // A fleet 1 pilot: another fleet's manual and superseded revisions do not open.
  const context = await browser.newContext();
  const page = await context.newPage();
  await signIn(page, "P-100");
  await page.goto("/reader/FM-S200/4");
  await expect(heading(page)).toHaveText("Document unavailable");
  await page.goto("/reader/FM-S100/1");
  await expect(page.locator("main")).toContainText(/not available/i);
  // Current and upcoming open. The pilot still sees what changed since the
  // superseded Rev 1 (change bars), though Rev 1 itself does not open.
  await page.goto("/reader/FM-S100/2?topicId=fm100-t1193");
  await expect(page.locator(".topic-number").first()).toBeVisible();
  await expect(page.locator("p:visible", { hasText: /in this topic since Revision 1/ }).first()).toBeVisible();
  await page.goto("/reader/FM-S100/3");
  await expect(page.locator("main")).toContainText(/Upcoming/);
  await context.close();

  // The administrator opens the oldest revision.
  const admin = await browser.newContext();
  const adminPage = await admin.newPage();
  await signIn(adminPage, "A-001");
  await adminPage.goto("/reader/FM-S100/0");
  await expect(adminPage.locator(".topic-number").first()).toBeVisible();
  await expect(adminPage.locator("main")).toContainText(/Superseded/);
  await admin.close();
});

test("the server refuses another fleet's content even with a valid token", async ({ request }) => {
  const token = await apiToken(request, "P-100");
  const headers = { Authorization: `Token ${token}` };
  expect((await request.get(`${API}/api/documents/FM-S200/revisions/4/navigation/`, { headers })).status()).toBe(404);
  expect((await request.get(`${API}/api/documents/FM-S200/revisions/4/pdf/`, { headers })).status()).toBe(404);
  expect((await request.get(`${API}/api/documents/FM-S200/revisions/4/offline-package/`, { headers })).status()).toBe(404);
  expect((await request.get(`${API}/api/documents/FM-S100/revisions/0/navigation/`, { headers })).status()).toBe(404);
  expect((await request.get(`${API}/api/documents/FM-S100/revisions/2/navigation/`, { headers })).status()).toBe(200);
});

test("the seven supplied deep links open their topics for a fleet 1 pilot", async ({ page }) => {
  await signIn(page, "P-100");
  for (const link of deepLinks.links) {
    await page.goto(`/open?doc=${encodeURIComponent(link.docId)}&node=${encodeURIComponent(link.nodeId)}`);
    await expect(page).toHaveURL(/\/reader\/FM-S100\/2/);
    await expect(page.locator(`[id="${link.nodeId}"], .topic-number`).first()).toBeVisible();
    await expect(page.locator(".topic-number").first()).toHaveText(link.expectedNumber);
  }
});
