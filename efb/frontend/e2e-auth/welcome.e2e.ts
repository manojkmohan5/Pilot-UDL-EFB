import { expect, test, type Page } from "@playwright/test";
import { signIn, signOut } from "./helpers";

const ACCOUNTS = [
  { id: "P-100", name: "Pilot 100", role: "Pilot" },
  { id: "P-200", name: "Pilot 200", role: "Pilot" },
  { id: "M-001", name: "Management", role: "Management" },
  { id: "A-001", name: "Administrator", role: "Administrator" },
];

// The personalized greeting replaces the time-of-day greeting in the library banner.
const welcome = (page: Page) => page.locator(".library-hero__greeting");

test("each account is welcomed by name on the library, also after a refresh", async ({ page }) => {
  for (const account of ACCOUNTS) {
    await signIn(page, account.id);
    await expect(welcome(page)).toHaveText(`Welcome, ${account.name}`);

    await page.reload();
    await expect(page.getByRole("heading", { name: "Document library", exact: true })).toBeVisible();
    await expect(welcome(page)).toHaveText(`Welcome, ${account.name}`);

    // The account menu shows the name and the role.
    await page.getByRole("button", { name: account.name, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Your account" });
    await expect(dialog).toContainText(account.name);
    await expect(dialog).toContainText(`${account.id} · ${account.role}`);
    await dialog.getByRole("button", { name: "Cancel" }).click();

    await expect(page.getByText(/^Good (morning|afternoon|evening)$/)).toHaveCount(0);
    await expect(page.getByText("Choose a manual revision to read.")).toBeVisible();

    await signOut(page);
    await page.goto("/");
    await expect(page.getByText(/^Welcome,/)).toHaveCount(0);
  }
});

test("switching accounts replaces the welcome without showing the previous name", async ({ page }) => {
  await signIn(page, "P-100");
  await expect(welcome(page)).toHaveText("Welcome, Pilot 100");
  await signOut(page);
  await page.getByLabel("Employee ID").fill("A-001");
  await page.getByLabel("Password", { exact: true }).fill(process.env.E2E_PASSWORD ?? "e2e-only-not-a-secret");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(welcome(page)).toHaveText("Welcome, Administrator");
  await expect(page.getByText("Pilot 100")).toHaveCount(0);
});

test("the welcome stays when the device is offline", async ({ context, page }) => {
  await signIn(page, "P-200");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload(); // the service worker now controls the page and keeps the app shell
  await expect(welcome(page)).toHaveText("Welcome, Pilot 200");
  await context.setOffline(true);
  await page.reload();
  await expect(welcome(page)).toHaveText("Welcome, Pilot 200");
  await context.setOffline(false);
});

for (const [label, viewport] of [
  ["desktop", { width: 1440, height: 900 }],
  ["iPad portrait", { width: 820, height: 1180 }],
  ["iPad landscape", { width: 1180, height: 820 }],
] as const) {
  test(`the welcome fits the ${label} layout`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await signIn(page, "M-001");
    const box = await welcome(page).boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(viewport.width);
    await expect(welcome(page)).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
