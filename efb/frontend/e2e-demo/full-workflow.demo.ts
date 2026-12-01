import { existsSync, readFileSync } from "node:fs";
import { expect, test, type Browser, type Page } from "@playwright/test";

// One walkthrough of everything built so far, as a pilot and an admin would
// use it. Run it with: npm run demo (see playwright.demo.config.ts).

const passwordFile = new URL("../../backend/auth_data/demo_password.txt", import.meta.url);
const PASSWORD =
  process.env.EFB_DEMO_PASSWORD ?? (existsSync(passwordFile) ? readFileSync(passwordFile, "utf-8").trim() : "");
// A label per run, so notes left by an earlier run are not mistaken for these.
const RUN = new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const ONLINE_NOTE = `Online note (${RUN}): check with dispatch first.`;
const OFFLINE_NOTE = `Offline note (${RUN}): written with the network off.`;

/** A caption at the top of the window, so viewers know what is being shown. */
async function say(page: Page, text: string) {
  await page.evaluate((caption) => {
    let box = document.getElementById("demo-caption");
    if (!box) {
      box = document.createElement("div");
      box.id = "demo-caption";
      box.setAttribute(
        "style",
        "position:fixed;left:50%;top:70px;transform:translateX(-50%);z-index:99999;max-width:80%;" +
          "padding:10px 18px;border-radius:999px;background:#163e74;color:#fff;font:600 16px system-ui;" +
          "box-shadow:0 6px 24px rgb(0 0 0 / 30%);pointer-events:none;text-align:center",
      );
      document.body.appendChild(box);
    }
    box.textContent = caption;
  }, text);
  await page.waitForTimeout(1200);
}

async function signIn(page: Page, id: string) {
  await page.goto("/sign-in");
  await say(page, `Signing in as ${id} (real sign-in against the server)`);
  await page.getByPlaceholder("Employee ID").fill(id);
  await page.getByPlaceholder("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).not.toHaveURL(/sign-in/);
}

async function newIpad(browser: Browser) {
  const context = await browser.newContext({ viewport: { width: 1180, height: 820 }, hasTouch: true });
  return { context, page: await context.newPage() };
}

/** Selects some words of a paragraph by dragging, as a pilot would. */
async function selectWords(page: Page, blockId: string) {
  const paragraph = page.locator(`[id="${blockId}"] p`).first();
  await paragraph.scrollIntoViewIfNeeded();
  const box = (await paragraph.boundingBox())!;
  await page.mouse.move(box.x + 5, box.y + 10);
  await page.mouse.down();
  await page.mouse.move(box.x + 240, box.y + 10, { steps: 8 });
  await page.mouse.up();
}

async function addNote(page: Page, text: string) {
  await page.goto("/open?doc=FM-S100&node=fm100-p10029&rev=2");
  await expect(page.locator('[id="fm100-p10029"]')).toBeVisible();
  await selectWords(page, "fm100-p10029");
  await page.getByRole("toolbar", { name: "Annotate selection" }).getByRole("button", { name: "Note" }).click();
  await page.getByRole("textbox", { name: "Your note" }).fill(text);
  await page.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByRole("complementary", { name: "Your note" }).filter({ hasText: text }).first()).toBeVisible();
}

const syncedWith = (page: Page, text: string) =>
  page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/annotations/sync/") &&
      response.request().method() === "POST" &&
      (response.request().postData() ?? "").includes(text),
    { timeout: 90_000 },
  );

test("Pilot EFB: the full workflow", async ({ page, context, browser }) => {
  test.skip(!PASSWORD, "Set EFB_DEMO_PASSWORD or create backend/auth_data/demo_password.txt");

  await test.step("1. Sign in once as a pilot", async () => {
    await signIn(page, "P-100");
    await expect(page.getByRole("button", { name: "P-100" }).or(page.getByText("P-100").first())).toBeVisible();
  });

  await test.step("2. Library, checklists first, and every manual saved on the iPad", async () => {
    await page.goto("/");
    await say(page, "Library: checklists first, then the manuals");
    await expect(page.getByRole("region", { name: "Checklists" })).toBeVisible();
    const panel = page.getByRole("region", { name: "Saved on this iPad" });
    await panel.scrollIntoViewIfNeeded();
    await say(page, "Manuals and PDFs are saved on the iPad automatically");
    await expect(panel).toContainText(/\d+ revisions saved/, { timeout: 180_000 });
    await expect(panel).toContainText("checked for updates", { timeout: 180_000 });
    await expect(page.getByText("On this iPad").first()).toBeVisible();
    await page.waitForTimeout(1500);
  });

  await test.step("3. Open a checklist from the library and tick an item", async () => {
    await page.goto("/");
    const checklists = page.getByRole("region", { name: "Checklists" });
    await say(page, "Opening the Preflight checklist from the library");
    await checklists.getByRole("button", { name: /^Preflight/ }).click();
    await checklists.getByRole("list", { name: "Preflight checklists" }).getByRole("link").first().click();
    await expect(page).toHaveURL(/\/reader\/FM-S100\//);
    await page.goto("/open?doc=FM-S100&node=fm100-p00689&rev=2");
    const box = page.locator('[id="fm100-p00689"] input[type=checkbox]');
    await say(page, "Ticking a checklist item");
    await box.check();
    await expect(box).toBeChecked();
  });

  await test.step("4. A permanent-ID deep link lands on the exact paragraph", async () => {
    await page.goto("/open?doc=FM-S100&node=fm100-p00673");
    await say(page, "Deep link by permanent ID: fm100-p00673 opens 03.10.1");
    await expect(page.locator("h1").first()).toContainText("03.10.1");
    await expect(page.locator('[id="fm100-p00673"]').first()).toBeInViewport();
  });

  await test.step("5. Search online and open a result at its paragraph", async () => {
    await page.goto("/search");
    await say(page, "Keyword search with filters");
    const input = page.getByRole("searchbox", { name: "Search published documents" });
    await input.fill("Engine Anti-Ice");
    await input.press("Enter");
    await expect(page.locator("main")).toContainText(/\d+ results?/);
    await page.getByRole("button", { name: "FM", exact: true }).click();
    await page.getByRole("region", { name: "Search results" }).getByRole("button").first().click();
    await expect(page).toHaveURL(/\/reader\/FM-S100\/\d+\?topicId=/);
  });

  await test.step("6. New revision alert and acknowledgment", async () => {
    await page.goto("/reader/FM-S100/2");
    const alert = page.locator(".revision-alert");
    await say(page, "A new revision is announced with its effective date");
    await expect(alert).toBeVisible();
    const acknowledge = alert.getByRole("button", { name: "Acknowledge" });
    if (await acknowledge.count()) {
      await acknowledge.click();
      await expect(alert).toContainText("Acknowledged on");
    }
  });

  await test.step("7. Compare Revision 1 with Revision 2", async () => {
    await page.goto("/compare/FM-S100?from=1&to=2");
    await say(page, "Revision comparison: added, removed, moved and modified topics");
    await expect(page.locator("h1").first()).toHaveText("FM-S100: Revision 1 → Revision 2");
    const first = page.locator(".compare-row__toggle").first();
    await first.click();
    await expect(first).toHaveAttribute("aria-expanded", "true");
    await page.waitForTimeout(1500);
  });

  await test.step("8. Make a note; it syncs to the server under the signed-in pilot", async () => {
    const sent = syncedWith(page, ONLINE_NOTE);
    await say(page, "Highlight words and add a note");
    await addNote(page, ONLINE_NOTE);
    expect((await sent).status()).toBe(200);
    await say(page, "Note saved on the server for P-100");
  });

  await test.step("9. PDF view with the floating bar: zoom, page jump, find", async () => {
    await page.goto("/reader/FM-S100/2?topicId=fm100-t0005");
    await page.getByRole("button", { name: "Print view (PDF)" }).click();
    const bar = page.getByRole("toolbar", { name: "PDF controls" });
    await expect(page.getByLabel(/PDF page \d+/).first()).toBeVisible();
    await say(page, "PDF view, mapped to the same topic, with the floating bar");
    await bar.getByRole("button", { name: "Zoom in" }).click();
    await bar.getByRole("button", { name: "Zoom in" }).click();
    await expect(bar).toContainText("150%");
    await say(page, "Zoomed to 150%; tap the percentage to fit the width again");
    await bar.getByRole("button", { name: /Fit width/ }).click();
    await say(page, "Jumping to page 500");
    await bar.getByLabel("Go to page").fill("500");
    await bar.getByLabel("Go to page").press("Enter");
    await expect(page.getByLabel("PDF page 500")).toBeVisible();
    await bar.getByRole("button", { name: "Back to topic" }).click();
    await say(page, "Find in PDF searches every page");
    await bar.getByRole("button", { name: "Find in PDF" }).click();
    await page.getByPlaceholder("Find in PDF").fill("Fuel Crossfeed");
    await page.getByPlaceholder("Find in PDF").press("Enter");
    await expect(page.getByText(/Found on \d+ page/)).toBeVisible({ timeout: 60_000 });
    await page.getByRole("region", { name: "Find in PDF results" }).getByRole("button", { name: /^Page \d+/ }).nth(2).click();
    await page.waitForTimeout(1500);
  });

  await test.step("10. Network off: the app still starts, reads, shows the PDF and searches", async () => {
    await say(page, "Switching the network OFF");
    await context.setOffline(true);
    await page.goto("/");
    await say(page, "Offline: the app starts from the iPad and reads the saved copies");
    await expect(page.getByRole("region", { name: "Saved on this iPad" })).toContainText("offline");
    await page.goto("/open?doc=FM-S100&node=fm100-p00673");
    await say(page, "Offline deep link to the exact paragraph");
    await expect(page.locator('[id="fm100-p00673"]').first()).toBeInViewport();
    await page.getByRole("button", { name: "Print view (PDF)" }).click();
    await say(page, "Offline PDF from the saved copy");
    await expect(page.getByLabel(/PDF page \d+/).first()).toBeVisible();
    await page.goto("/search?q=engine+anti-ice");
    await say(page, "Offline search uses the index saved on the iPad");
    await expect(page.getByText(/No connection\. Results come from the index saved on this device/)).toBeVisible();
    await page.getByRole("region", { name: "Search results" }).locator("button.search-row").first().click();
    await expect(page).toHaveURL(/\/reader\//);
  });

  await test.step("11. A note made offline waits, then syncs when the network returns", async () => {
    await say(page, "Adding a note while offline");
    await addNote(page, OFFLINE_NOTE);
    const sent = syncedWith(page, OFFLINE_NOTE);
    await say(page, "Switching the network back ON: the waiting note is sent by itself");
    await context.setOffline(false);
    expect((await sent).status()).toBe(200);
  });

  await test.step("12. Same pilot on a second iPad sees both notes", async () => {
    const second = await newIpad(browser);
    await signIn(second.page, "P-100");
    await second.page.goto("/open?doc=FM-S100&node=fm100-p10029&rev=2");
    await say(second.page, "Second iPad, same pilot: notes followed the account");
    const notes = second.page.getByRole("complementary", { name: "Your note" });
    await expect(notes.filter({ hasText: ONLINE_NOTE }).first()).toBeVisible({ timeout: 90_000 });
    await expect(notes.filter({ hasText: OFFLINE_NOTE }).first()).toBeVisible();
    await second.page.waitForTimeout(2000);
    await second.context.close();
  });

  await test.step("13. Another pilot does not see P-100's notes; pilots cannot use Edit", async () => {
    const other = await newIpad(browser);
    await signIn(other.page, "P-200");
    await other.page.goto("/open?doc=FM-S100&node=fm100-p10029&rev=2");
    await say(other.page, "Pilot P-200: P-100's notes are private");
    await expect(other.page.locator('[id="fm100-p10029"]')).toBeVisible();
    await other.page.waitForTimeout(3000);
    await expect(other.page.getByRole("complementary", { name: "Your note" }).filter({ hasText: ONLINE_NOTE })).toHaveCount(0);
    await other.page.goto("/author/FM-S100");
    await say(other.page, "Edit is for administrators only");
    await expect(other.page.getByRole("heading", { name: "Access restricted" })).toBeVisible();
    await other.context.close();
  });

  await test.step("14. Admin: the activity log, with the hash chain verified", async () => {
    const admin = await newIpad(browser);
    await signIn(admin.page, "A-001");
    await admin.page.goto("/audit");
    await say(admin.page, "Admin activity log: every action, tamper-checked");
    await expect(admin.page.getByText(/Log intact/i)).toBeVisible();
    // An entry in the log itself, not the same words in the action filter.
    await expect(admin.page.getByText("Opened a document topic", { exact: true }).filter({ visible: true }).first()).toBeVisible();
    await admin.page.waitForTimeout(3000);
    await admin.context.close();
  });

  await say(page, "Walkthrough complete");
  await page.waitForTimeout(2500);
});
