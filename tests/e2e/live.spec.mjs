import { test, expect } from "@playwright/test";
import { ready, pngBuffer, fields } from "./helpers.mjs";

test("mocked reader: fields filled, unsure marked, hostile text shown as text", async ({ page }) => {
  await ready(page);
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#f-employer")).toHaveValue('<img src=x onerror="window.__xss=1">Northwind <b>Labs</b>');
  await expect(page.locator("#notice")).toBeHidden();
  for (const k of ["worksite_county", "offered_wage", "notice_end"]) await expect(page.locator(`.field[data-k="${k}"]`)).toHaveClass(/unsure/);
  await expect(page.locator("#f-offered_wage")).toHaveValue("130000");
  await expect(page.locator("#f-wage_level")).toHaveValue("II");
  await expect(page.locator("#f-soc_code")).toHaveValue("15-1252");
  await expect(page.locator("#f-notice_end")).toHaveValue("");
  await page.fill("#f-notice_end", "2026-09-16");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
  await expect(page.locator("#paf")).toContainText("$130,000 per year");
  expect(await page.evaluate(() => window.__xss)).toBeUndefined();
  expect(await page.locator("main img, main script, main b").count()).toBe(0);
});

test("mocked reader: a real PDF is turned into pages in the browser", async ({ page, request }) => {
  const pdf = await (await request.post("/api/packet", { data: { fields } })).body();
  const sent = [];
  page.on("request", (r) => { if (r.url().endsWith("/api/extract")) sent.push(r.postDataJSON()); });
  const errors = await ready(page);
  await page.locator("#file").setInputFiles({ name: "filing.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.locator("#f-employer")).toHaveValue(/Northwind/);
  expect(sent[0].pages.length).toBe(2);
  expect(sent[0].pages.every((p) => p.mime === "image/jpeg" && p.data.length > 1000)).toBe(true);
  expect(errors).toEqual([]);
});

test("packet escapes hostile text and stays a valid PDF", async ({ request }) => {
  const r = await request.post("/api/packet", { data: { fields: { ...fields, employer: "A (B) \\ C ) Tj ET <script>" } } });
  expect(r.headers()["content-type"]).toBe("application/pdf");
  const text = (await r.body()).toString("latin1");
  expect(text).toContain("A \\(B\\) \\\\ C \\) Tj ET <script>");
  expect(text.trimEnd().endsWith("%%EOF")).toBe(true);
});

test("rate limit answers 429 after 8 reads from one address", async ({ request }) => {
  const page = { mime: "image/png", data: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0]).toString("base64") };
  const codes = [];
  for (let i = 0; i < 10; i++) codes.push((await request.post("/api/extract", { data: { pages: [page] }, headers: { "x-forwarded-for": "203.0.113.9" } })).status());
  expect(codes.slice(0, 8).every((c) => c === 200)).toBe(true);
  expect(codes.slice(8)).toEqual([429, 429]);
});
