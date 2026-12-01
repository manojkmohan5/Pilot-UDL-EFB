import { expect, test, type Page } from "@playwright/test";

// Offline tests: the built app (with its service worker) is served by
// `vite preview` on port 5201, against the same test API as the other
// browser tests. Each test saves the manuals, switches the network off,
// uses the app, and switches the network back on.

test.use({ baseURL: "http://127.0.0.1:5201" });

const panel = (page: Page) => page.getByRole("region", { name: "Saved on this iPad" });

/** Open the library online and wait until every revision a pilot sees is saved. */
async function saveEverything(page: Page) {
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await expect(panel(page)).toContainText(/\d+ revisions saved/, { timeout: 120_000 });
  await expect(panel(page)).toContainText("checked for updates", { timeout: 120_000 });
  await expect(panel(page)).not.toContainText("Saving");
}

/** Selects some words of a paragraph by dragging, as a pilot would. */
async function selectWords(page: Page, blockId: string) {
  const paragraph = page.locator(`[id="${blockId}"] p`).first();
  // boundingBox() does not wait; under load the topic may not have rendered yet.
  await paragraph.waitFor({ state: "visible" });
  const box = (await paragraph.boundingBox())!;
  await page.mouse.move(box.x + 5, box.y + 10);
  await page.mouse.down();
  await page.mouse.move(box.x + 240, box.y + 10, { steps: 8 });
  await page.mouse.up();
}

test("with the network off the app starts, opens a saved manual and its PDF, and searches it", async ({
  page,
  context,
}) => {
  test.setTimeout(240_000);
  await saveEverything(page);

  await context.setOffline(true);
  // A cold start with no network: the service worker serves the app.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Document library" })).toBeVisible();
  await expect(page.getByText("On this iPad").first()).toBeVisible();
  await expect(panel(page)).toContainText("offline: reading the saved copies");

  // The reader, at a deep-linked paragraph, from the saved copy.
  await page.goto("/reader/FM-S100/2?topicId=fm100-t0113&nodeId=fm100-p00857");
  await expect(page.locator('[id="fm100-p00857"]')).toBeVisible();

  // The PDF, from the saved copy, with its controls.
  await page.getByRole("button", { name: "Print view (PDF)" }).click();
  const controls = page.getByRole("toolbar", { name: "PDF controls" });
  await expect(controls).toContainText(/\/ \d{3,}/);
  await expect(page.getByLabel(/PDF page \d+/).first()).toBeVisible();
  await controls.getByRole("button", { name: "Zoom in" }).click();
  await expect(controls).toContainText("125%");
  await controls.getByLabel("Go to page").fill("500");
  await controls.getByLabel("Go to page").press("Enter");
  await expect(page.getByLabel("PDF page 500")).toBeVisible();
  await expect(controls.getByRole("button", { name: "Back to topic" })).toBeVisible();

  // Search uses the index saved with the manuals.
  await page.goto("/search?q=engine+anti-ice");
  await expect(page.getByText(/No connection\. Results come from the index saved on this device/)).toBeVisible();
  await page.getByRole("region", { name: "Search results" }).locator("button.search-row").first().click();
  await expect(page).toHaveURL(/\/reader\/FM-S100\/\d+\?topicId=/);

  await context.setOffline(false);
});

test("a note made offline is sent when the network returns", async ({ page, context }) => {
  test.setTimeout(240_000);
  await saveEverything(page);
  // The name the sign-in screen keeps on the device: notes are synced under it.
  await page.evaluate(() =>
    localStorage.setItem("pilot-efb.profile", JSON.stringify({ name: "Offline Pilot", role: "pilot" })),
  );
  await page.goto("/reader/FM-S100/2");

  await context.setOffline(true);
  await page.reload();
  await selectWords(page, "fm100-p10029");
  await page.getByRole("toolbar", { name: "Annotate selection" }).getByRole("button", { name: "Note" }).click();
  await page.getByRole("textbox", { name: "Your note" }).fill("Written with the network off.");
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByRole("complementary", { name: "Your note" })).toContainText("Written with the network off.");

  // Back online: the waiting note goes to the server without the pilot doing anything.
  const sent = page.waitForRequest(
    (request) =>
      request.url().endsWith("/api/annotations/sync/") &&
      request.method() === "POST" &&
      (request.postData() ?? "").includes("Written with the network off."),
    { timeout: 30_000 },
  );
  await context.setOffline(false);
  await sent;
});

test("on reconnect a revision missing from the iPad is downloaded", async ({ page, context }) => {
  test.setTimeout(240_000);
  await saveEverything(page);
  const before = await panel(page).innerText();
  const count = Number(/(\d+) revisions saved/.exec(before)![1]);

  // Take one saved revision off the device, as if it were published while offline.
  await page.evaluate(
    () =>
      new Promise<void>((resolve, reject) => {
        const open = indexedDB.open("pilot-efb");
        open.onsuccess = () => {
          const transaction = open.result.transaction("offline-packages", "readwrite");
          transaction.objectStore("offline-packages").delete("MEL-S100@9");
          transaction.oncomplete = () => {
            open.result.close();
            resolve();
          };
          transaction.onerror = () => reject(transaction.error);
        };
        open.onerror = () => reject(open.error);
      }),
  );
  await context.setOffline(true);
  await page.reload();
  await expect(panel(page)).toContainText(`${count - 1} revisions saved`);

  await context.setOffline(false);
  await expect(panel(page)).toContainText(`${count} revisions saved`, { timeout: 60_000 });
});
