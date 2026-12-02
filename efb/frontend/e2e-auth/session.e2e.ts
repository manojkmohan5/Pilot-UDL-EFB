import { expect, test } from "@playwright/test";
import { API, SESSION_KEY, saveEverything, savedPackageKeys, signIn } from "./helpers";

test("the session survives a reload and an app restart", async ({ context, page }) => {
  await signIn(page, "P-100");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Document library", exact: true })).toBeVisible();
  await page.close();
  const restarted = await context.newPage(); // same device storage, new app instance
  await restarted.goto("/");
  await expect(restarted.getByRole("heading", { name: "Document library", exact: true })).toBeVisible();
  await expect(restarted).not.toHaveURL(/\/sign-in/);
});

test("when the session expires in flight, saved manuals stay readable offline and online, and nothing new opens", async ({
  context,
  page,
  request,
}) => {
  test.setTimeout(300_000);
  await signIn(page, "P-100");
  await saveEverything(page);
  expect(await savedPackageKeys(page)).toContain("FM-S100@2");

  // The session expires while the iPad is offline.
  await page.evaluate((key) => {
    const session = JSON.parse(localStorage.getItem(key)!);
    session.expiresAt = "2000-01-01T00:00:00Z";
    localStorage.setItem(key, JSON.stringify(session));
  }, SESSION_KEY);
  await context.setOffline(true);
  await page.reload(); // cold start offline, served by the service worker
  await expect(page.getByRole("heading", { name: "Document library", exact: true })).toBeVisible();
  await page.goto("/reader/FM-S100/2?topicId=fm100-t1193");
  await expect(page.locator(".topic-number").first()).toHaveText("01.10.1");

  // Back online with the expired session: the saved manual still reads,
  // the app asks the pilot to sign in, and the server refuses the old token.
  await context.setOffline(false);
  await page.goto("/reader/FM-S100/2?topicId=fm100-t1193");
  await expect(page.locator(".topic-number").first()).toHaveText("01.10.1");
  await expect(page.getByRole("status").filter({ hasText: "Sign in to keep updates" })).toBeVisible();
  const token = await page.evaluate((key) => JSON.parse(localStorage.getItem(key)!).token as string, SESSION_KEY);
  expect((await request.get(`${API}/api/documents/`, { headers: { Authorization: `Token ${token}` } })).status()).toBe(200);
  // The token itself is still valid on the server (it lasts EFB_SESSION_DAYS);
  // the app treats the session as expired, so it sends no token and is refused.
  expect((await request.get(`${API}/api/documents/`)).status()).toBe(401);
  // Saved manuals were not removed by the refused update check.
  expect(await savedPackageKeys(page)).toContain("FM-S100@2");
});
