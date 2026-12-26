import { test, expect } from "@playwright/test";
import { ready, pngBuffer, fields } from "./helpers.mjs";

test("home loads with samples, facts and no console errors", async ({ page }) => {
  const errors = await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Check the wage");
  await expect(page.locator(".sample-btn")).toHaveCount(5);
  await expect(page.locator("#fact-tables")).toContainText("July 1, 2026 to June 30, 2027");
  expect(errors).toEqual([]);
});

test("clean sample passes and shows sourced numbers", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-01"]').click();
  await expect(page.locator("#notice")).toContainText("sample filing");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
  await expect(page.locator("#pw-year")).toHaveText("$127,462.40/yr");
  await expect(page.locator("#pw-src")).toContainText("OFLC All Industries table, wage year 2026-27");
  await expect(page.locator("#pw-src a")).toHaveAttribute("href", "https://flag.dol.gov/wage-data/wage-data-downloads");
  await expect(page.locator("#no-flags")).toBeVisible();
  await expect(page.locator(".steps li[aria-current='step']")).toContainText("Results");
});

test("below-floor sample ranks the error first with a fix", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await expect(page.locator("#verdict-head")).toHaveText("The offered wage is below the floor");
  const first = page.locator("#flags li").first();
  await expect(first.locator(".chip")).toHaveText("Fix");
  await expect(first).toContainText("Pay is below the floor");
  await expect(first).toContainText("20 CFR 655.731(a)");
  await expect(page.locator("#offered-year")).toHaveText("$42/hr");
});

test("edit a field and re-run: raising pay clears the error", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await page.fill("#f-offered_wage", "45");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
});

test("an old start date with no filing date asks to check the wage year", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  await page.fill("#f-filing_date", "");
  await page.fill("#f-begin_date", "2020-10-05");
  await page.fill("#f-end_date", "2023-10-04");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await expect(page.locator("#verdict-head")).toHaveText("Check the wage year before you rely on this result");
  await expect(page.locator("#verdict-detail")).toContainText("may be different");
  await expect(page.locator("#flags")).toContainText("Start date is outside this wage year");
});

test("unsure fields are marked for the user to confirm", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-03"]').click();
  await expect(page.locator(".field.unsure")).toHaveCount(2);
  await expect(page.locator("#unsure-text")).toContainText("Offered wage, Wage unit");
  await page.fill("#f-offered_wage", "11950");
  await expect(page.locator('.field[data-k="offered_wage"]')).toHaveClass(/confirmed/);
});

test("missing county sample: field flagged and county list loads", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-07"]').click();
  await expect(page.locator('.field[data-k="worksite_county"]')).toHaveClass(/unsure/);
  await expect(page.locator("#county-list option").first()).toHaveAttribute("value", /County|Area/);
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#flags")).toContainText("Worksite is missing");
});

test("a county name with two matches asks for a pick, then checks", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-01"]').click();
  await page.fill("#f-worksite_county", "Baltimore");
  await page.getByRole("button", { name: "Run the check" }).click();
  const first = page.locator("#flags li").first();
  await expect(first).toContainText("Pick one place");
  await expect(first).toContainText("Baltimore County or Baltimore city");
  await expect(page.locator('.field[data-k="worksite_county"]')).toHaveClass(/unsure/);
  await page.fill("#f-worksite_county", "Baltimore city");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
});

test("a yearly wage marked as hourly gets no verdict until it is fixed", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-01"]').click();
  await page.selectOption("#f-wage_unit", "hour");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await expect(page.locator("#flags li").first()).toContainText("Check the wage and its unit");
  await expect(page.locator('.field[data-k="wage_unit"]')).toHaveClass(/unsure/);
  await page.selectOption("#f-wage_unit", "year");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
});

test("packet downloads as a PDF", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#paf li")).toHaveCount(8);
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /Download the packet/ }).click()]);
  expect(dl.suggestedFilename()).toBe("public-access-file-packet.pdf");
  const buf = await (await import("node:fs/promises")).readFile(await dl.path());
  expect(buf.subarray(0, 5).toString()).toBe("%PDF-");
  await expect(page.locator(".steps li[aria-current='step']")).toContainText("Public file");
});

test("upload validation: wrong type, fake type, empty and too large", async ({ page }) => {
  await ready(page);
  const input = page.locator("#file");
  await input.setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.locator("#file-error")).toHaveText("Use a PDF, JPG or PNG file.");
  await input.setInputFiles({ name: "fake.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf at all") });
  await expect(page.locator("#file-error")).toHaveText("Use a PDF, JPG or PNG file.");
  await input.setInputFiles({ name: "empty.png", mimeType: "image/png", buffer: Buffer.alloc(0) });
  await expect(page.locator("#file-error")).toHaveText("That file is empty.");
  const big = Buffer.alloc(10 * 1024 * 1024 + 10); big.set([0x25, 0x50, 0x44, 0x46], 0);
  await input.setInputFiles({ name: "big.pdf", mimeType: "application/pdf", buffer: big });
  await expect(page.locator("#file-error")).toHaveText("That file is over 10 MB. Try a smaller scan.");
});

test("no key: an uploaded photo falls back to the sample and says so", async ({ page }) => {
  await ready(page);
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#notice")).toContainText("Reading your own file is switched off");
  await expect(page.locator("#f-employer")).toHaveValue("Harbor Lane Software Inc.");
});

test("server rejects bad uploads and oversize bodies", async ({ request }) => {
  let r = await request.post("/api/extract", { data: { pages: [{ mime: "image/gif", data: "R0lGOD" }] } });
  expect(r.status()).toBe(415);
  r = await request.post("/api/extract", { data: { pages: [{ mime: "image/png", data: Buffer.from("plain text").toString("base64") }] } });
  expect(r.status()).toBe(415);
  r = await request.post("/api/extract", { data: { pages: Array(7).fill({ mime: "image/png", data: "" }) } });
  expect(r.status()).toBe(413);
  r = await request.post("/api/extract", { data: "x".repeat(4_300_000), headers: { "Content-Type": "application/json" } });
  expect(r.status()).toBe(413);
  r = await request.post("/api/extract", { data: { sample: "../../etc/passwd" } });
  expect(r.status()).toBe(400);
  r = await request.get("/api/extract");
  expect(r.status()).toBe(405);
  expect((await r.json()).message).toBe("Use POST.");
});

test("check route validates and normalizes fields", async ({ request }) => {
  const r = await request.post("/api/check", { data: { fields: { ...fields, soc_code: "132011", wage_level: "Level III" } } });
  const j = await r.json();
  expect(j.fields.soc_code).toBe("13-2011");
  expect(j.prevailing.yearly).toBe("91166.40");
  expect(j.flags[0].code).toBe("BELOW_FLOOR");
});

test("security headers on pages and routes", async ({ request }) => {
  for (const path of ["/", "/api/meta", "/terms"]) {
    const h = (await request.get(path)).headers();
    expect(h["content-security-policy"]).toContain("script-src 'self' 'wasm-unsafe-eval'");
    expect(h["content-security-policy"]).not.toContain("unsafe-inline");
    expect(h["x-frame-options"]).toBe("DENY");
    expect(h["x-content-type-options"]).toBe("nosniff");
  }
});

for (const path of ["/terms", "/privacy", "/does-not-exist"]) {
  test(`styled page ${path}`, async ({ page }) => {
    const res = await page.goto(path);
    expect(res.status()).toBe(path === "/does-not-exist" ? 404 : 200);
    await expect(page.locator(".mark")).toBeVisible();
    await expect(page.locator(".foot")).toContainText("Delvir Limited Liability Co.");
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(bg).toBe("rgb(245, 242, 234)");
  });
}

test("mobile: no sideways scroll on home and results", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await ready(page);
  const wide = () => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(await wide()).toBe(false);
  await page.locator('[data-sample="lca-06"]').click();
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toBeVisible();
  expect(await wide()).toBe(false);
});

test("an old filing date asks to check the wage year and names no wage source", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  await page.fill("#f-filing_date", "2020-09-01");
  await page.fill("#f-begin_date", "2020-10-05");
  await page.fill("#f-end_date", "2023-10-04");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict-head")).toHaveText("Check the wage year before you rely on this result");
  await expect(page.locator("#verdict-detail")).toContainText("The filing date is outside");
  await expect(page.locator("#flags li").first()).toContainText("Review");
  await expect(page.locator("#flags li").first()).toContainText("Pay is below the 2026-27 floor");
  const source = page.locator("#paf li").filter({ hasText: "The source of the prevailing wage you used" });
  await expect(source.locator(".paf-filled")).toHaveCount(0);
});

test("the floor label names the wage year only for another year, and goes back", async ({ page }) => {
  await ready(page);
  await page.locator('[data-sample="lca-06"]').click();
  const dates = ["#f-filing_date", "#f-begin_date", "#f-end_date"];
  const current = [];
  for (const id of dates) current.push(await page.inputValue(id));
  const hint = page.locator("#pw-hint");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(hint).toHaveText("The least you may pay");
  for (const [i, value] of ["2020-09-01", "2020-10-05", "2023-10-04"].entries()) await page.fill(dates[i], value);
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(hint).toHaveText("The 2026-27 floor");
  await page.fill(dates[0], "");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#flags")).toContainText("Start date is outside this wage year");
  await expect(hint).toHaveText("The 2026-27 floor");
  for (const [i, value] of current.entries()) await page.fill(dates[i], value);
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict-head")).toHaveText("The offered wage is below the floor");
  await expect(hint).toHaveText("The least you may pay");
});
