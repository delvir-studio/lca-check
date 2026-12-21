import { expect } from "@playwright/test";

export async function ready(page, path = "/") {
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(path);
  await expect(page.locator("html[data-ready='1']")).toHaveCount(path === "/" ? 1 : 0);
  return errors;
}

export async function pngBuffer(page) {
  return page.screenshot({ clip: { x: 0, y: 0, width: 400, height: 520 } });
}

export const fields = {
  employer: "Redfern Finance Group LLC", employer_type: "company", job_title: "Accountant", soc_code: "13-2011",
  worksite_state: "TX", worksite_county: "Travis County", wage_level: "III", offered_wage: 42, wage_unit: "hour",
  begin_date: "2027-01-04", end_date: "2029-12-31", filing_date: "2026-09-16", notice_start: "2026-09-01", notice_end: "2026-09-16",
};
