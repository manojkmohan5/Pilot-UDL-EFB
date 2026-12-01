import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./helpers";

// iPad portrait (768–1024), iPad landscape (1180, 1194) and desktop (1366).
const WIDTHS = [768, 810, 820, 834, 1024, 1180, 1194, 1366];
const ACCOUNTS = ["P-100", "P-200", "M-001", "A-001"];
const MIN_TITLE_WIDTH = 180; // px: a readable line of several words

async function measureRows(page: Page) {
  return page.locator(".document-table__row").evaluateAll((rows) =>
    rows.map((row) => {
      const cells = [...row.children] as HTMLElement[];
      const list = row.closest(".document-list") as HTMLElement;
      const box = list.getBoundingClientRect();
      const inside = (el: Element | null) => {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.left >= box.left - 1 && r.right <= box.right + 1;
      };
      const title = row.querySelector("h2") as HTMLElement;
      return {
        id: row.querySelector(".document-id")?.textContent?.trim() ?? "",
        titleWidth: title.getBoundingClientRect().width,
        titleLines: Math.round(title.getBoundingClientRect().height / parseFloat(getComputedStyle(title).lineHeight)),
        revision: inside(cells[2]),
        effectiveDate: inside(cells[4].querySelector("time")),
        status: inside(cells[5].querySelector(".status-chip")),
        open: inside(row.querySelector(".document-table__open a")),
        listOverflow: list.scrollWidth - list.clientWidth,
      };
    }),
  );
}

for (const account of ACCOUNTS) {
  test(`library rows stay readable at iPad and desktop widths (${account})`, async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 1024 });
    await signIn(page, account);
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: width < 1100 ? 1180 : 820 });
      await expect(page.locator(".document-table__row").first()).toBeVisible();
      const rows = await measureRows(page);
      expect(rows.length).toBeGreaterThan(0);
      for (const row of rows) {
        const where = `${account} at ${width}px, ${row.id}`;
        expect(row.titleWidth, `${where}: title width`).toBeGreaterThanOrEqual(MIN_TITLE_WIDTH);
        expect(row.titleLines, `${where}: title lines`).toBeLessThanOrEqual(4);
        expect(row.revision && row.effectiveDate && row.status && row.open, `${where}: revision, effective date, status and Open visible`).toBe(true);
        expect(row.listOverflow, `${where}: no sideways scrolling`).toBeLessThanOrEqual(1);
      }
    }
  });
}

test("at iPad portrait width the revision selector, scheduled revisions and Open still work", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await signIn(page, "A-001");
  const row = page.locator(".document-table__row", { has: page.locator(".document-id", { hasText: /^FM-S100$/ }) });
  const select = row.getByRole("combobox", { name: "Revision" });
  await expect(select).toBeVisible();
  // A scheduled (upcoming) revision can be chosen, and its status and date follow.
  const upcoming = await select.locator("option").evaluateAll((options) =>
    (options as HTMLOptionElement[]).map((o) => o.value).at(-1)!,
  );
  await select.selectOption(upcoming);
  await expect(row.locator(".status-chip")).toHaveText(/Upcoming/);
  await expect(row.locator("time").nth(1)).toBeVisible();
  // PDF-only bulletins keep their long title readable.
  const bulletin = page.locator(".document-table__row", { has: page.locator(".document-id", { hasText: /^BUL-26-01$/ }) });
  await expect(bulletin.locator("h2")).toContainText("Sample Flight Crew Bulletin 26-01");
  // Open goes to the reader for the chosen revision.
  await row.getByRole("link", { name: /^Open / }).click();
  await expect(page).toHaveURL(new RegExp(`/reader/FM-S100/${upcoming}$`));
});

for (const [width, height] of [[1280, 800], [1440, 900], [1920, 1080]] as const) {
  test(`the desktop table and summary cards stay compact at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await signIn(page, "A-001");
    await expect(page.locator(".document-table__row").first()).toBeVisible();
    await expect(page.locator(".summary-card")).toHaveCount(3);
    const m = await page.evaluate(() => {
      const table = document.querySelector(".document-table") as HTMLElement;
      const rows = [...table.querySelectorAll("tbody tr")] as HTMLElement[];
      const left = (el: Element) => Math.round(el.getBoundingClientRect().left);
      const cards = [...document.querySelectorAll(".summary-card")] as HTMLElement[];
      return {
        titleShare: rows[0].children[1].getBoundingClientRect().width / table.getBoundingClientRect().width,
        // Font-independent: titles wrap to at most three lines, and no row is taller than its
        // tallest cell content plus the cells' own vertical padding (no extra spacing).
        maxTitleLines: Math.max(...rows.map((r) => {
          const h = r.querySelector("h2") as HTMLElement;
          return Math.round(h.getBoundingClientRect().height / parseFloat(getComputedStyle(h).lineHeight));
        })),
        maxExtraRowSpace: Math.max(...rows.map((r) => {
          const cells = [...r.children] as HTMLElement[];
          const content = Math.max(...cells.map((td) => {
            const range = document.createRange();
            range.selectNodeContents(td);
            return range.getBoundingClientRect().height;
          }));
          const style = getComputedStyle(cells[0]);
          const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
          return r.getBoundingClientRect().height - content - padding;
        })),
        cellPaddingY: (() => {
          const style = getComputedStyle(rows[0].children[0]);
          return parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
        })(),
        // The selected label must fit between the selector's padding (text is clipped silently otherwise).
        clippedSelects: ([...table.querySelectorAll("select")] as HTMLSelectElement[]).filter((s) => {
          const style = getComputedStyle(s);
          const context = document.createElement("canvas").getContext("2d")!;
          context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
          const text = context.measureText(s.selectedOptions[0]?.textContent ?? "").width;
          return text > s.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        }).length,
        coverOverflow: ([...table.querySelectorAll(".doc-cover")] as HTMLElement[]).filter((c) => c.scrollWidth > c.clientWidth + 1).length,
        selectLefts: new Set([...table.querySelectorAll("select, .revision-name")].map(left)).size,
        dateLefts: new Set(rows.map((r) => left(r.children[4].querySelector("time")!))).size,
        openWidths: new Set([...table.querySelectorAll(".document-table__open a")].map((a) => Math.round(a.getBoundingClientRect().width))).size,
        cardHeights: new Set(cards.map((c) => Math.round(c.getBoundingClientRect().height))).size,
        next: cards[2]?.innerText,
      };
    });
    expect(m.titleShare).toBeGreaterThanOrEqual(0.28);
    expect(m.maxTitleLines).toBeLessThanOrEqual(3);
    expect(m.maxExtraRowSpace).toBeLessThanOrEqual(2); // borders and rounding only
    expect(m.cellPaddingY).toBeLessThanOrEqual(24); // compact rows: at most 0.7rem above and below
    expect(m.clippedSelects).toBe(0);
    expect(m.coverOverflow).toBe(0);
    expect(m.selectLefts).toBe(1); // revision selectors and single revisions line up
    expect(m.dateLefts).toBe(1);
    expect(m.openWidths).toBe(1);
    expect(m.cardHeights).toBe(1);
    // "FM-S100 · Rev 3" and "Effective <date>" on separate lines, from the data.
    expect(m.next).toMatch(/Next revision\s+[A-Z0-9-]+ · Rev \d+\s+Effective \d{1,2} [A-Z][a-z]{2} \d{4}/);
  });
}
