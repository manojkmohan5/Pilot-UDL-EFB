import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

const cases = JSON.parse(
  readFileSync(new URL("../../sample-data/revision-keys/annotation_test_cases_Rev1_to_Rev2.json", import.meta.url), "utf8"),
) as { cases: { case: string; anchorNodeId: string }[] };
import { API, addHighlight, apiToken, signIn } from "./helpers";

// The four supplied carry-forward cases, Rev 1 to Rev 2, in the browser.
// The administrator makes the highlights on Rev 1 (pilots cannot open a
// superseded revision), then reads Rev 2.

type Resolved = { topicId: string; topic: { number: string } };

test("annotations carry forward from Rev 1 to Rev 2: unchanged, changed, moved and removed", async ({ page, request }) => {
  test.setTimeout(240_000);
  const token = await apiToken(request, "A-001");
  const resolve = async (nodeId: string, revision: number): Promise<Resolved | undefined> => {
    const response = await request.get(`${API}/api/documents/FM-S100/resolve-node/?nodeId=${nodeId}&revision=${revision}`, {
      headers: { Authorization: `Token ${token}` },
    });
    return response.ok() ? ((await response.json()) as Resolved) : undefined;
  };
  const byCase = Object.fromEntries(cases.cases.map((entry) => [entry.case, entry.anchorNodeId]));
  const before: Record<string, Resolved> = {};
  for (const [name, nodeId] of Object.entries(byCase)) before[name] = (await resolve(nodeId, 1))!;

  await signIn(page, "A-001");
  for (const [name, nodeId] of Object.entries(byCase)) {
    await page.goto(`/reader/FM-S100/1?topicId=${before[name].topicId}&nodeId=${nodeId}`);
    await addHighlight(page, nodeId);
    await expect(page.locator(`[id="${nodeId}"] mark`).first()).toBeVisible();
  }

  // Unchanged: carries forward silently.
  const unchanged = (await resolve(byCase.unchanged, 2))!;
  await page.goto(`/reader/FM-S100/2?topicId=${unchanged.topicId}&nodeId=${byCase.unchanged}`);
  await expect(page.locator(`[id="${byCase.unchanged}"] mark`).first()).toBeVisible();

  // Changed: carries forward and is flagged for review.
  const changed = (await resolve(byCase.changed, 2))!;
  await page.goto(`/reader/FM-S100/2?topicId=${changed.topicId}&nodeId=${byCase.changed}`);
  const affected = page.getByRole("dialog", { name: "Annotations affected by this revision" });
  await expect(affected).toContainText("Text changed");
  await expect(affected).toContainText("As it read when you annotated it (Revision 1)");
  await affected.getByRole("button", { name: "Keep annotation" }).click();
  await expect(affected).toHaveCount(0);

  // Moved: follows its node to the new topic; the number changes, the ID does not.
  const moved = (await resolve(byCase.moved, 2))!;
  expect(moved.topic.number).not.toBe(before.moved.topic.number);
  await page.goto(`/reader/FM-S100/2?topicId=${moved.topicId}&nodeId=${byCase.moved}`);
  const from = before.moved.topic.number.replace(/\./g, "\\.");
  await expect(page.getByText(new RegExp(`Moved (here|in this revision) from ${from}`)).first()).toBeVisible();
  await expect(page.locator(`[id="${byCase.moved}"] mark`).first()).toBeVisible();

  // Removed: its whole topic is gone in Rev 2, so it is listed in the side
  // panel on every topic, with its original text; the pilot keeps it as a note.
  expect(await resolve(byCase.removed, 2)).toBeUndefined();
  const mine = page.getByRole("region", { name: "Your annotations" });
  const removed = mine.locator(".your-annotations__removed");
  await expect(removed).toContainText("Removed in Revision 2 (1)");
  await expect(removed.locator("del")).toContainText(/\S/);
  await removed.getByRole("button", { name: "Keep as note" }).click();
  await expect(mine.getByRole("heading", { name: "Kept notes (1)" })).toBeVisible();
  await expect(removed).toHaveCount(0);
});
