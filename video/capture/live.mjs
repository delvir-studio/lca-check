// Records the site in use, at real speed, for the demo film.
//   node video/capture/live.mjs <take: county|stamp> [base URL]        default base: https://lcacheck.delvir.co
// Each run on the live site uploads one sample filing: one paid read, about a third of a cent.
// Writes video/raw/<take>/ : frames, frames.txt (frame times), marks.json (when each step happened), and the packet.
// The mouse pointer is drawn into the page (a headless browser has none) and the page is enlarged 1.5 times. Nothing else is changed.
import { chromium } from "@playwright/test";
import { appendFileSync, existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";

const take = process.argv[2], base = process.argv[3] || "https://lcacheck.delvir.co";
const FILE = { county: "fixtures/demo/demo-county.png", stamp: "fixtures/scans/scan-14.png" }[take];
if (!FILE) throw new Error("take: county or stamp");
const out = `video/raw/${take}${base.includes("127.0.0.1") ? "-local" : ""}`;
rmSync(out, { recursive: true, force: true }); mkdirSync(`${out}/f`, { recursive: true });
const cache = `${homedir()}/Library/Caches/ms-playwright`;
const shell = readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()
  .map((d) => `${cache}/${d}/chrome-headless-shell-mac-arm64/chrome-headless-shell`).find(existsSync);
const browser = await chromium.launch({ executablePath: process.env.CHROME_SHELL || shell });
const page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 }, acceptDownloads: true })).newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
const note = (t) => appendFileSync(`${out}/log.txt`, `${new Date().toISOString()} ${t}\n`); // a failed take still says why
page.on("crash", () => note("the page crashed")); browser.on("disconnected", () => note("the browser closed"));
process.on("uncaughtException", (e) => { note(e.stack); console.error(e); process.exit(1); });
await page.goto(base); await page.waitForSelector("html[data-ready='1']");
await page.evaluate(() => {
  document.documentElement.style.zoom = 1.5; // larger text for the film, like Cmd-plus in a browser
  const c = document.createElement("div"); c.id = "film-pointer";
  Object.assign(c.style, { position: "fixed", left: "0", top: "0", width: "20px", height: "28px", zIndex: 99, pointerEvents: "none", background: "#17212b",
    clipPath: "polygon(0 0,0 80%,28% 62%,46% 100%,62% 92%,45% 56%,80% 54%)", transform: "translate(640px,560px)", transition: "transform .55s cubic-bezier(.4,0,.2,1)" });
  document.body.append(c);
});
const wait = (ms) => page.waitForTimeout(ms);
const point = async (sel) => {
  const b = await page.locator(sel).boundingBox();
  await page.evaluate(([x, y]) => { document.getElementById("film-pointer").style.transform = `translate(${x / 1.5}px,${y / 1.5}px)`; }, [b.x + Math.min(b.width * 0.5, 390), b.y + b.height * 0.55]);
  await wait(700);
};
const scrollTo = async (sel, block = "center") => { await page.evaluate(([s, b]) => document.querySelector(s).scrollIntoView({ behavior: "smooth", block: b }), [sel, block]); await wait(900); };

const cdp = await page.context().newCDPSession(page);
const frames = []; const saves = [];
cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
  const name = `f/${String(frames.length).padStart(5, "0")}.png`;
  frames.push([name, metadata.timestamp]); writeFileSync(`${out}/${name}`, Buffer.from(data, "base64"));
  saves.push(cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {}));
});
await cdp.send("Page.startScreencast", { format: "png", maxWidth: 1920, maxHeight: 1080 });
const marks = {}; const mark = (k) => { marks[k] = Date.now() / 1000; };
mark("start"); await wait(1200);

async function upload() {
  await point("#drop .drop-title"); mark("drop");
  await page.locator("#file").setInputFiles(FILE);
  await page.waitForSelector("#stage-loading:not([hidden])"); mark("reading");
  await page.waitForSelector("#stage-work:not([hidden]), #file-error:not([hidden])", { timeout: 70000 }); mark("read");
  if (await page.locator("#file-error").isVisible()) throw new Error(await page.locator("#file-error").textContent());
}
async function county(name, tag) {
  await point("#f-worksite_county"); await page.click("#f-worksite_county"); await page.fill("#f-worksite_county", "");
  await page.locator("#f-worksite_county").pressSequentially(name, { delay: 55 }); await page.keyboard.press("Escape"); mark(`${tag}_typed`); await wait(500);
}
async function check(tag) {
  await scrollTo("#run"); await point("#run"); mark(`${tag}_click`); await page.click("#run");
  await page.waitForFunction(() => !document.getElementById("run").disabled && !document.getElementById("results").hidden); mark(`${tag}_result`);
}
await upload();
if (take === "county") {
  await wait(4500);
  await scrollTo('.field[data-k="worksite_county"]'); mark("county_view"); await wait(1500);
  await county("Richmond city", "city"); await check("city"); await wait(5000);
  await scrollTo("#flags"); mark("city_flags"); await wait(5000);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" })); await wait(700);
  if (await page.locator("#unfold").isVisible()) { await point("#unfold"); await page.click("#unfold"); await wait(300); }
  await scrollTo('.field[data-k="worksite_county"]'); await county("Richmond County", "rural"); await check("rural"); await wait(5000);
} else {
  await wait(4000); await scrollTo('.field[data-k="offered_wage"]'); mark("wage_view"); await wait(2500);
  await check("stamp"); await wait(5000);
  await scrollTo("#paf-panel", "start"); mark("paf"); await wait(3500);
  await scrollTo("#download"); await point("#download");
  const [d] = await Promise.all([page.waitForEvent("download"), page.click("#download")]); mark("download");
  await d.saveAs(`${out}/packet.pdf`); await wait(2000);
}
mark("end");
await wait(200); await cdp.send("Page.stopScreencast"); await Promise.all(saves);
const t0 = marks.start;
for (const k in marks) marks[k] = +(marks[k] - t0).toFixed(2);
writeFileSync(`${out}/marks.json`, JSON.stringify({ base, file: FILE, recorded: new Date().toISOString(), marks, fields: await page.evaluate(() => Object.fromEntries([...document.querySelectorAll("#fields [name]")].map((i) => [i.name, i.value]))), verdict: await page.locator("#verdict").innerText() }, null, 1));
// ffmpeg concat list: each frame holds until the next one, so the clip runs at the speed it happened
const lines = ["ffconcat version 1.0"]; const end = t0 + marks.end;
frames.forEach(([f, t], i) => { const next = i + 1 < frames.length ? frames[i + 1][1] : end; const from = Math.max(t, t0), to = Math.min(Math.max(next, from), end); if (to > from) lines.push(`file ${f}`, `duration ${(to - from).toFixed(4)}`); });
if (frames.length) lines.push(`file ${frames.at(-1)[0]}`);
writeFileSync(`${out}/frames.txt`, lines.join("\n") + "\n");
await browser.close();
console.log(JSON.stringify({ take, frames: frames.length, marks, errors }));
