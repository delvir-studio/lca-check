// Screenshots for design review: node tools/shot.mjs [baseURL]  (server must be running)
import { chromium } from "@playwright/test";
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
const cache = `${homedir()}/Library/Caches/ms-playwright`;
const shell = readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()
  .map((d) => `${cache}/${d}/chrome-headless-shell-mac-arm64/chrome-headless-shell`).find(existsSync);
const base = process.argv[2] || "http://127.0.0.1:8816";
const out = "docs/design/shots";
const b = await chromium.launch({ executablePath: shell });
for (const [w, h, tag] of [[390, 844, "390"], [1440, 900, "1440"]]) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  const shot = (name) => p.screenshot({ path: `${out}/${name}-${tag}.png`, fullPage: true });
  await p.goto(base); await p.waitForSelector("html[data-ready='1']"); await shot("1-home");
  await p.click('[data-sample="lca-03"]'); await p.waitForSelector("#stage-work:not([hidden])"); await shot("2-confirm");
  await p.click("#restart"); await p.click('[data-sample="lca-06"]'); await p.click("#run");
  await p.waitForSelector("#results:not([hidden])"); await p.waitForTimeout(400); await shot("3-results-below");
  await p.click("#restart"); await p.click('[data-sample="lca-01"]'); await p.click("#run");
  await p.waitForSelector("#results:not([hidden])"); await p.waitForTimeout(400); await shot("4-results-ok");
  await p.goto(`${base}/terms`); await shot("5-terms");
  await p.goto(`${base}/nope`); await shot("6-404");
  await p.close();
}
await b.close();
console.log("shots in", out);
