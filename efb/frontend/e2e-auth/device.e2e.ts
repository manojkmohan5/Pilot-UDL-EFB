import { expect, test } from "@playwright/test";
import {
  addNote,
  heading,
  saveEverything,
  savedPackageKeys,
  serverAnnotations,
  signIn,
  signOut,
} from "./helpers";

test("switching accounts clears restricted saved manuals and keeps each pilot's notes private", async ({
  context,
  page,
  request,
}) => {
  test.setTimeout(360_000);
  await signIn(page, "P-100");
  await saveEverything(page);
  expect((await savedPackageKeys(page)).some((key) => key.startsWith("FM-S100@"))).toBe(true);

  // Pilot A writes a note offline: it waits on the device, unsynced.
  await page.goto("/reader/FM-S100/2");
  await expect(heading(page)).toBeVisible();
  await context.setOffline(true);
  await addNote(page, "fm100-p10029", "Pilot A offline note");
  await expect(page.getByRole("complementary", { name: "Your note" })).toContainText("Pilot A offline note");
  await signOut(page);
  await context.setOffline(false);

  // Pilot B on the same iPad.
  await signIn(page, "P-200");
  await expect.poll(() => savedPackageKeys(page)).not.toContainEqual(expect.stringMatching(/^FM-S100@/));
  await page.goto("/reader/FM-S100/2");
  await expect(heading(page)).toHaveText("Document unavailable");
  await page.goto("/reader/WOM/7");
  await expect(heading(page)).toBeVisible();
  await expect(page.getByText("Pilot A offline note")).toHaveCount(0);
  // A's pending note was not sent under B's name.
  await page.waitForTimeout(2_000);
  expect((await serverAnnotations(request, "P-200")).map((a) => a.note)).not.toContain("Pilot A offline note");
  expect((await serverAnnotations(request, "P-100")).map((a) => a.note)).not.toContain("Pilot A offline note");
  await signOut(page);

  // Pilot A returns: the note is there and now syncs under A's name.
  await signIn(page, "P-100");
  await page.goto("/reader/FM-S100/2");
  await expect(page.getByRole("complementary", { name: "Your note" })).toContainText("Pilot A offline note");
  await expect
    .poll(async () => (await serverAnnotations(request, "P-100")).map((a) => a.note), { timeout: 30_000 })
    .toContain("Pilot A offline note");
});

test("notes sync between two iPads, including a note written offline", async ({ browser, request }) => {
  test.setTimeout(180_000);
  const ipadA = await browser.newContext();
  const ipadB = await browser.newContext();
  const a = await ipadA.newPage();
  const b = await ipadB.newPage();
  await signIn(a, "M-001");
  await signIn(b, "M-001");

  await a.goto("/reader/FM-S100/2");
  await addNote(a, "fm100-p10029", "Written on iPad A");
  await expect
    .poll(async () => (await serverAnnotations(request, "M-001")).map((x) => x.note), { timeout: 30_000 })
    .toContain("Written on iPad A");
  await b.goto("/reader/FM-S100/2");
  await expect(b.getByRole("complementary", { name: "Your note" }).filter({ hasText: "Written on iPad A" })).toBeVisible();

  // Offline on iPad B, then reconnect.
  await ipadB.setOffline(true);
  await addNote(b, "fm100-p10029", "Written offline on iPad B");
  await expect(b.getByText("Written offline on iPad B").first()).toBeVisible();
  await ipadB.setOffline(false);
  await b.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect
    .poll(async () => (await serverAnnotations(request, "M-001")).map((x) => x.note), { timeout: 15_000 })
    .toContain("Written offline on iPad B");
  await a.reload();
  await expect(a.getByText("Written offline on iPad B").first()).toBeVisible();
  await ipadA.close();
  await ipadB.close();
});
