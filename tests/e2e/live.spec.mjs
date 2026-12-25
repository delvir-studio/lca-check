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

// A PDF with n one-line pages, built by hand.
function manyPages(n) {
  const objs = ["<< /Type /Catalog /Pages 2 0 R >>", `<< /Type /Pages /Count ${n} /Kids [${Array.from({ length: n }, (_, i) => `${4 + i * 2} 0 R`).join(" ")}] >>`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"];
  for (let i = 0; i < n; i++) {
    const s = `BT /F1 24 Tf 72 700 Td (Page ${i + 1}) Tj ET`;
    objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${5 + i * 2} 0 R /Resources << /Font << /F1 3 0 R >> >> >>`, `<< /Length ${s.length} >>\nstream\n${s}\nendstream`);
  }
  let out = "%PDF-1.4\n"; const at = [];
  objs.forEach((o, i) => { at.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${at.map((a) => `${String(a).padStart(10, "0")} 00000 n \n`).join("")}trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

test("9-page upload: 6 pages sent, and every step says so", async ({ page }) => {
  const sent = {};
  page.on("request", (r) => { const m = r.url().match(/\/api\/(extract|check|packet)$/); if (m) sent[m[1]] = r.postDataJSON(); });
  await ready(page);
  await page.locator("#file").setInputFiles({ name: "long.pdf", mimeType: "application/pdf", buffer: manyPages(9) });
  await expect(page.locator("#notice")).toHaveText("We read the first 6 of 9 pages. Please compare the details below with the rest of your file.");
  expect(sent.extract.pages.length).toBe(6);
  expect(sent.extract.pages_total).toBe(9);
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#flags")).toContainText("Some pages were not read");
  await expect(page.locator("#flags")).toContainText("We read the first 6 of 9 pages.");
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /Download the packet/ }).click()]);
  const pdf = await (await import("node:fs/promises")).readFile(await dl.path());
  expect(pdf.toString("latin1")).toContain("We read the first 6 of 9 pages.");
  await page.locator("#restart").click();
  await page.locator('[data-sample="lca-01"]').click(); // the count does not carry over to the next filing
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#no-flags")).toBeVisible();
});

test("a failed read shows its own plain message in the page", async ({ page, request }) => {
  await ready(page);
  await request.get("http://127.0.0.1:8817/mode/null:1");
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#file-error")).toHaveText("We found nothing to read in that file. Try a clearer scan.");
});

test("rate limit answers 429 after 20 reads from one address", async ({ page: tab, request }) => {
  const shot = await pngBuffer(tab);
  const page = { mime: "image/png", data: shot.toString("base64") };
  const codes = [];
  for (let i = 0; i < 22; i++) codes.push((await request.post("/api/extract", { data: { pages: [page] }, headers: { "x-forwarded-for": "203.0.113.9" } })).status());
  expect(codes.slice(0, 20).every((c) => c === 200)).toBe(true);
  expect(codes.slice(20)).toEqual([429, 429]);
});

// The page shown to the user when the reader returns lca-like fields with these changes.
async function openRead(page, changes) {
  await ready(page);
  await page.route("**/api/extract", (r) => r.fulfill({ json: { mode: "live", fields: { ...fields, worksite_address: null, ...changes.fields }, low: changes.low, county_choices: changes.choices || [], pages: { read: 1, total: 1 } } }));
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#f-employer")).toHaveValue(fields.employer);
}

test("a bare county that is also the city needs its full name, then shows it", async ({ page }) => {
  await openRead(page, { fields: { worksite_state: "GA", worksite_county: "Decatur", worksite_address: "12 Main St, Decatur, GA 00000", offered_wage: 50 }, low: ["worksite_county"], choices: ["Decatur County"] });
  const county = page.locator('.field[data-k="worksite_county"]');
  await expect(county).toHaveClass(/unsure/);
  await expect(page.locator("#unsure-text")).toContainText("If the county is Decatur County, enter that full name.");
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await expect(page.locator("#wage-panel")).toBeHidden();
  await expect(county).toHaveClass(/unsure/);
  await page.fill("#f-worksite_county", "Decatur County");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
});

test("a typed bare county is replaced by its full name after the check", async ({ page }) => {
  await openRead(page, { fields: { worksite_state: "GA", worksite_county: "Decatur" }, low: [] });
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toBeVisible();
  await expect(page.locator("#f-worksite_county")).toHaveValue("Decatur County");
});

test("untouched unusual pay from a scan gets no verdict until the unit is picked", async ({ page }) => {
  await openRead(page, { fields: { offered_wage: 9000, wage_unit: "week" }, low: [] });
  await page.getByRole("button", { name: "Run the check" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/bad/);
  await expect(page.locator("#flags")).toContainText("This pay is far above the usual range for this job and place. This amount would be typical as monthly pay. Check the pay period.");
  await expect(page.locator("#f-wage_unit")).toHaveValue("");
  await expect(page.locator('.field[data-k="wage_unit"]')).toHaveClass(/unsure/);
  await page.selectOption("#f-wage_unit", "week");
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(page.locator("#verdict")).toHaveClass(/ok/);
  await expect(page.locator("#flags .chip")).toHaveText("Review");
  await expect(page.locator("#flags")).toContainText("Check the amount and the pay period.");
});

test("paused for today: a plain message, and the samples still work", async ({ page }) => {
  await ready(page);
  const message = "Reading is paused for today. You can still open a sample filing, or come back tomorrow.";
  await page.route("**/api/extract", (r) => r.fulfill({ status: 503, json: { error: "paused_today", message } }));
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#file-error")).toHaveText(message);
  await page.click('[data-sample="lca-06"]');
  await expect(page.locator("#f-employer")).not.toHaveValue("");
});

test("a limit set by the host, with no message of its own, is explained", async ({ page }) => {
  await ready(page);
  await page.route("**/api/sample", (r) => r.fulfill({ status: 429, contentType: "text/plain", body: "Too Many Requests" }));
  await page.click('[data-sample="lca-06"]');
  await expect(page.locator("#file-error")).toHaveText("Too many requests in a short time. Please wait a few minutes.");
});

test("out of credit: the paused message, not an error, and the samples still work", async ({ page, request }) => {
  await request.get("http://127.0.0.1:8817/mode/no_credit:1");
  await ready(page);
  await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
  await expect(page.locator("#file-error")).toHaveText("Reading is paused right now. You can still open a sample filing.");
  await page.click('[data-sample="lca-06"]');
  await expect(page.locator("#f-employer")).not.toHaveValue("");
});

for (const width of [1440, 950, 390, 320]) {
  test(`pay figures keep amount and unit on one line at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const [county, floor] of [["Richmond city", "$116,646.40/yr"], ["Richmond County", "$100,838.40/yr"]]) {
      await openRead(page, { fields: { job_title: "Software Developer", soc_code: "15-1252", worksite_state: "VA", worksite_county: county, wage_level: "II", offered_wage: 110000, wage_unit: "year" }, low: [] });
      await page.getByRole("button", { name: "Run the check" }).click();
      await expect(page.locator("#pw-year")).toHaveText(floor);
      for (const id of ["#offered-year", "#pw-year"]) {
        const m = await page.locator(id).evaluate((n) => { const r = document.createRange(); r.selectNodeContents(n); return { lines: new Set([...r.getClientRects()].map((c) => Math.round(c.top))).size, over: n.scrollWidth - n.clientWidth, h: n.offsetHeight, line: parseFloat(getComputedStyle(n).lineHeight) }; });
        expect(m.lines).toBe(1); expect(m.over).toBeLessThanOrEqual(0); expect(m.h).toBeLessThan(m.line * 1.5);
      }
    }
  });
}

for (const [width, height] of [[1440, 900], [1280, 720], [390, 844]]) {
  for (const [state, status, message] of [
    ["paused", 503, "Reading is paused right now. You can still open a sample filing."],
    ["daily limit", 429, "That is all the files we can read for you today. You can still open a sample filing, or come back tomorrow."],
    ["too fast", 429, "Too many files in a short time. Please wait a few minutes."]]) {
    test(`${state} message is in view and has the focus at ${width}x${height}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await ready(page);
      await page.route("**/api/extract", (r) => r.fulfill({ status, json: { error: "x", message } }));
      await page.locator("#file").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: await pngBuffer(page) });
      const box = page.locator("#file-error");
      await expect(box).toHaveText(message);
      await expect(box).toBeInViewport({ ratio: 1 });
      await expect(box).toBeFocused();
    });
  }
}
