// Render public/og.png (1200x630) from the site's own type and colors.
import { chromium } from "@playwright/test";
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
const cache = `${homedir()}/Library/Caches/ms-playwright`;
const shell = readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()
  .map((d) => `${cache}/${d}/chrome-headless-shell-mac-arm64/chrome-headless-shell`).find(existsSync);
const b = await chromium.launch({ executablePath: shell });
const p = await b.newPage({ viewport: { width: 1200, height: 630 } });
await p.setContent(`<body style="margin:0;background:#f5f2ea;color:#17212b;font-family:-apple-system,Helvetica,Arial,sans-serif">
<div style="padding:72px 80px;height:630px;box-sizing:border-box;display:flex;flex-direction:column;justify-content:space-between">
<div style="display:flex;align-items:center;gap:16px;font:600 34px 'Iowan Old Style',Palatino,Georgia,serif">
<span style="width:34px;height:34px;border-radius:50%;background:#2c5d4c;box-shadow:inset 0 0 0 5px #f5f2ea,0 0 0 2px #2c5d4c"></span>LCA Check</div>
<div><div style="font:600 70px/1.08 'Iowan Old Style',Palatino,Georgia,serif;max-width:1040px">Check the wage on your H-1B filing before you file it.</div>
<div style="margin-top:28px;font-size:28px;color:#33404d">Prevailing wage check · what to fix · public access file packet</div></div>
<div style="display:flex;gap:40px;font:600 30px ui-monospace,Menlo,monospace">
<span>$127,462.40/yr <span style="color:#5b6470;font-weight:400">floor</span></span>
<span style="color:#2c5d4c">$130,000/yr <span style="color:#5b6470;font-weight:400">offered</span></span></div></div></body>`);
await p.screenshot({ path: "public/og.png" });
await b.close();
