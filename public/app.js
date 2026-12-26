// LCA Check front end. Every value from a file or the server is written with textContent, never as HTML.
const MAX_FILE = 10 * 1024 * 1024;
const MAX_PAGES = 6;
const PAGE_BUDGET = 1_400_000; // bytes per page image
const PAGE_AREA = 1240 * 1600; // pixels per PDF page: a Letter page at 1600 high
const BODY_BUDGET = 4_000_000; // base64 bytes for the whole request
const TYPES = { "application/pdf": "pdf", "image/jpeg": "image", "image/png": "image" };
const FIELDS = ["employer", "employer_type", "job_title", "soc_code", "worksite_state", "worksite_county", "wage_level",
  "offered_wage", "wage_unit", "begin_date", "end_date", "filing_date", "notice_start", "notice_end"];
const LABELS = { employer: "Employer", employer_type: "Employer type", job_title: "Job title", soc_code: "Job code",
  worksite_state: "State", worksite_county: "County", wage_level: "Wage level", offered_wage: "Offered wage",
  wage_unit: "Wage unit", begin_date: "Job begins", end_date: "Job ends", filing_date: "Filing date",
  notice_start: "Notice posted", notice_end: "Notice taken down" };
const UNIT_WORD = { hour: "hour", week: "week", biweekly: "two weeks", month: "month", year: "year" };

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = String(text); return n; };
const state = { fields: null, result: null, pages: null, address: null, payTouched: false, sent: null, countyState: "" };

const usd = (v) => {
  const n = Number(v);
  if (!Number.isFinite(n)) return "";
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 });
};
const longDate = (iso) => {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
};

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  } catch {
    throw new Error("We could not reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let msg = "Something went wrong. Please try again.";
    try { msg = (await res.json()).message || msg; } catch { /* keep default */ }
    if (res.status === 429 && msg.startsWith("Something")) msg = "Too many requests in a short time. Please wait a few minutes."; // the host's own limit sends no message
    if (res.status === 413) msg = "That file is too large. Try a smaller scan or fewer pages.";
    const err = new Error(msg); err.status = res.status; throw err;
  }
  return res;
}

function show(stage) {
  for (const s of ["file", "loading", "work"]) $(`stage-${s}`).hidden = s !== stage;
}
function setStep(step) {
  const order = ["file", "confirm", "results", "paf"];
  const at = order.indexOf(step);
  document.querySelectorAll(".steps li").forEach((li, i) => {
    li.classList.toggle("done", i < at);
    if (i === at) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
}
function fail(box, message) { const b = $(box); b.textContent = message; b.hidden = false; }
function failFile(message) { // back at the start, with the reason in view and read out
  show("file"); fail("file-error", message);
  const b = $("file-error"); b.focus({ preventScroll: true }); b.scrollIntoView({ block: "center" });
}
function clear(box) { const b = $(box); b.textContent = ""; b.hidden = true; }

// ---------- file checks and page images
async function sniff(file) {
  const head = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  const is = (...bytes) => bytes.every((b, i) => head[i] === b);
  if (is(0x25, 0x50, 0x44, 0x46)) return "application/pdf";
  if (is(0x89, 0x50, 0x4e, 0x47)) return "image/png";
  if (is(0xff, 0xd8, 0xff)) return "image/jpeg";
  return null;
}

export async function checkFile(file) {
  if (!file) return "Pick a file first.";
  if (file.size === 0) return "That file is empty.";
  if (file.size > MAX_FILE) return "That file is over 10 MB. Try a smaller scan.";
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  const byName = { pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png" }[ext];
  const real = await sniff(file);
  if (!real || !(TYPES[file.type] || byName)) return "Use a PDF, JPG or PNG file.";
  return null;
}

function canvasToJpeg(canvas, quality) {
  return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", quality));
}
async function encode(canvas) {
  for (const q of [0.82, 0.7, 0.58, 0.45]) {
    const blob = await canvasToJpeg(canvas, q);
    if (blob && blob.size <= PAGE_BUDGET) return blob;
  }
  const small = document.createElement("canvas");
  small.width = Math.round(canvas.width * 0.7); small.height = Math.round(canvas.height * 0.7);
  small.getContext("2d").drawImage(canvas, 0, 0, small.width, small.height);
  return canvasToJpeg(small, 0.6);
}
function fit(w, h, max) { const s = Math.min(1, max / Math.max(w, h)); return [Math.round(w * s), Math.round(h * s)]; }
async function b64(blob) {
  const buf = new Uint8Array(await blob.arrayBuffer());
  let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(s);
}

async function pagesFrom(file, kind, progress) {
  const canvases = []; let count = 1;
  if (kind === "pdf") {
    const pdfjs = await import("/vendor/pdfjs/pdf.min.mjs");
    pdfjs.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs";
    const task = pdfjs.getDocument({ data: new Uint8Array(await file.arrayBuffer()), isEvalSupported: false,
      enableXfa: false, wasmUrl: "/vendor/pdfjs/wasm/", stopAtErrors: false });
    const doc = await task.promise;
    count = doc.numPages;
    const n = Math.min(count, MAX_PAGES);
    for (let i = 1; i <= n; i++) {
      progress(`Getting page ${i} of ${n} ready.`);
      const page = await doc.getPage(i);
      const base = page.getViewport({ scale: 1 });
      const scale = Math.min(2.2, 1600 / Math.max(base.width, base.height), Math.sqrt(PAGE_AREA / (base.width * base.height)));
      const vp = page.getViewport({ scale });
      const c = document.createElement("canvas");
      c.width = Math.round(vp.width); c.height = Math.round(vp.height);
      const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
      await page.render({ canvasContext: ctx, canvas: c, viewport: vp }).promise;
      canvases.push(c);
    }
    await task.destroy();
  } else {
    progress("Getting the photo ready.");
    const bmp = await createImageBitmap(file);
    const [w, h] = fit(bmp.width, bmp.height, 2000);
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h); ctx.drawImage(bmp, 0, 0, w, h);
    canvases.push(c);
  }
  const pages = []; let total = 0;
  for (const c of canvases) {
    const data = await b64(await encode(c));
    total += data.length;
    if (total > BODY_BUDGET) break;
    pages.push({ mime: "image/jpeg", data });
  }
  return { pages, count };
}

// ---------- reading
async function read(body, label) {
  clear("file-error");
  show("loading"); $("loading-msg").textContent = label;
  try {
    const data = await (await api(body.sample ? "/api/sample" : "/api/extract", body)).json();
    openWork(data);
  } catch (e) {
    failFile(e.message);
  }
}

async function onFile(file) {
  clear("file-error");
  const problem = await checkFile(file);
  if (problem) { failFile(problem); return; }
  const kind = TYPES[await sniff(file)];
  show("loading"); $("loading-msg").textContent = "Getting the pages ready.";
  let pages, count;
  try {
    ({ pages, count } = await pagesFrom(file, kind, (m) => { $("loading-msg").textContent = m; }));
  } catch (e) {
    console.warn("open failed", e?.name);
    failFile("We could not open that file. If it has a password, remove it and try again."); return;
  }
  if (!pages.length) { failFile("That file is too large to send. Try a smaller scan."); return; }
  await read({ pages, pages_total: count }, pages.length < count ? `Reading the first ${pages.length} of ${count} pages.` : pages.length > 1 ? `Reading ${pages.length} pages.` : "Reading the page.");
}

// ---------- form
function setField(k, v) {
  const input = $(`f-${k}`); if (!input) return;
  input.value = v == null ? "" : String(v);
}
async function loadCounties(st) {
  if (!st || st === state.countyState) return;
  state.countyState = st;
  const list = $("county-list"); list.replaceChildren();
  try {
    const data = await (await api(`/api/places?state=${encodeURIComponent(st)}`)).json();
    for (const p of data.places) { const o = document.createElement("option"); o.value = p; list.append(o); }
  } catch { /* typing still works */ }
}

function openWork(data) {
  state.fields = data.fields; state.result = null; state.pages = data.pages || null;
  state.address = data.fields.worksite_address ?? null; state.payTouched = false;
  for (const k of FIELDS) setField(k, data.fields[k]);
  if (data.fields.employer_type !== "higher_ed") setField("employer_type", "company");
  loadCounties(data.fields.worksite_state);
  document.querySelectorAll(".field").forEach((f) => f.classList.remove("unsure", "confirmed"));
  const low = (data.low || []).filter((k) => FIELDS.includes(k));
  for (const k of low) document.querySelector(`.field[data-k="${k}"]`)?.classList.add("unsure");
  const notice = $("notice");
  const notes = { sample: "This is a sample filing. The employer is made up. The wage tables are real.",
    fallback: data.notice,
    live: data.pages_note && `${data.pages_note} Please compare the details below with the rest of your file.` };
  notice.textContent = notes[data.mode] || ""; notice.hidden = !notice.textContent;
  const unsure = $("unsure-text");
  if (low.length) {
    unsure.textContent = `Please check ${low.length === 1 ? "this field" : `these ${low.length} fields`}: ${low.map((k) => LABELS[k]).join(", ")}. They are marked "Please check".`;
    if (data.county_choices?.length) unsure.textContent += data.county_choices.length > 1
      ? ` For County, pick one: ${data.county_choices.join(" or ")}.` : ` If the county is ${data.county_choices[0]}, enter that full name.`;
    unsure.hidden = false;
  } else unsure.hidden = true;
  $("confirm-intro").hidden = false; $("results").hidden = true; $("fields").classList.remove("folded");
  clear("check-error");
  show("work"); setStep("confirm");
  $("run").textContent = "Run the check";
  window.scrollTo({ top: 0 });
  (document.querySelector(".field.unsure input, .field.unsure select") || $("run")).focus({ preventScroll: true });
}

function readForm() {
  const out = { worksite_address: state.address }; // not on the form; the check compares its city with the county
  for (const k of FIELDS) {
    const v = $(`f-${k}`).value.trim();
    out[k] = v === "" ? null : v;
  }
  if (out.offered_wage != null) {
    const n = Number(String(out.offered_wage).replace(/[$,\s]/g, ""));
    out.offered_wage = Number.isFinite(n) ? n : out.offered_wage;
  }
  return out;
}

async function runCheck(ev) {
  ev?.preventDefault();
  clear("check-error");
  const fields = readForm();
  if (fields.offered_wage != null && !(typeof fields.offered_wage === "number" && fields.offered_wage > 0)) {
    fail("check-error", "Enter the offered wage as a number, like 85000 or 42.50."); $("f-offered_wage").focus(); return;
  }
  const btn = $("run"); btn.disabled = true; btn.textContent = "Checking…";
  try {
    const sent = { fields, pages: state.pages, pay_confirmed: state.payTouched };
    const result = await (await api("/api/check", sent)).json();
    state.fields = fields; state.result = result; state.sent = sent;
    for (const k of ["worksite_county", "wage_unit"]) setField(k, result.fields[k]); // the full county name; no unit if it needs a pick
    renderResult(result);
  } catch (e) {
    fail("check-error", e.message);
  } finally {
    btn.disabled = false; btn.textContent = "Check again";
  }
}

// ---------- results
function renderResult(r) {
  $("confirm-intro").hidden = true; $("results").hidden = false; $("fields").classList.add("folded");
  const v = $("verdict");
  v.className = `verdict ${r.verdict.ok ? "ok" : "bad"}`;
  $("verdict-head").textContent = r.verdict.headline;
  $("verdict-detail").textContent = r.verdict.detail;

  const f = r.fields, w = r.wage, pw = r.prevailing, src = r.source;
  $("wage-panel").hidden = !(w && pw);
  if (w && pw) {
    const hourly = f.wage_unit === "hour";
    $("offered-year").textContent = hourly ? `${usd(w.offered_hourly)}/hr` : `${usd(w.offered_yearly)}/yr`;
    $("offered-sub").textContent = hourly ? `${usd(w.offered_yearly)} a year` : `${usd(w.offered_hourly)} an hour`;
    $("offered-src").textContent = ` · ${usd(f.offered_wage)} per ${UNIT_WORD[f.wage_unit] || f.wage_unit}`;
    $("pw-year").textContent = hourly ? `${usd(pw.hourly)}/hr` : `${usd(pw.yearly)}/yr`;
    $("pw-hint").textContent = r.other_year ? `The ${pw.wage_year} floor` : "The least you may pay";
    $("pw-sub").textContent = hourly ? `${usd(pw.yearly)} a year` : `${usd(pw.hourly)} an hour`;
    const s = $("pw-src"); s.replaceChildren();
    s.append(`Level ${pw.level} · ${pw.area_name} · ${pw.soc}${r.soc_title ? ` ${r.soc_title}` : ""}. `);
    s.append(`OFLC ${src.table} table, wage year ${src.wageYear} (${longDate(src.effectiveFrom)} to ${longDate(src.effectiveTo)}). `);
    const a = el("a", null, "Source"); a.href = src.url; a.rel = "noopener noreferrer"; a.target = "_blank"; s.append(a);
    const off = Number(hourly ? w.offered_hourly : w.offered_yearly), floor = Number(hourly ? pw.hourly : pw.yearly);
    const max = Math.max(off, floor) * 1.08 || 1;
    $("bar-off").style.width = `${(off / max) * 100}%`;
    $("bar-off").classList.toggle("short", off < floor);
    $("bar-pw").style.width = `${(floor / max) * 100}%`;
    $("unit-note").textContent = `The black mark is the floor. Hours and years are converted at ${src.hoursPerYear.toLocaleString("en-US")} work hours a year.`;
  }

  const list = $("flags"); list.replaceChildren();
  $("no-flags").hidden = r.flags.length > 0;
  for (const flag of r.flags) {
    const li = el("li");
    li.append(el("span", `chip chip-${flag.severity}`, flag.severity === "error" ? "Fix" : "Review"));
    const body = el("div");
    body.append(el("p", "flag-title", flag.title), el("p", "flag-msg", flag.message));
    const fix = el("p", "flag-fix"); fix.append(el("b", null, "What to do: "), flag.fix); body.append(fix);
    body.append(el("p", "flag-rule", flag.rule));
    li.append(body); list.append(li);
  }

  const paf = $("paf"); paf.replaceChildren();
  for (const item of r.paf) {
    const li = el("li");
    li.append(el("span", "box"));
    const body = el("div");
    const t = el("p", "paf-item", item.item);
    if (!item.required) t.append(el("span", "paf-opt", " (only if it applies)"));
    body.append(t);
    if (item.filled) { const f = el("p", "paf-filled"); f.append(el("span", "tag", "From your filing"), ` ${item.filled}`); body.append(f); }
    body.append(el("p", "paf-rule", item.rule));
    li.append(body); paf.append(li);
  }
  const recheck = { AMBIGUOUS_AREA: ["worksite_county"], PAY_UNLIKELY: ["offered_wage", "wage_unit"] };
  for (const k of r.flags.flatMap((f) => recheck[f.code] || [])) { // leave the form open on the fields that need a pick
    $("fields").classList.remove("folded");
    const field = document.querySelector(`.field[data-k="${k}"]`);
    field.classList.remove("confirmed"); field.classList.add("unsure");
  }
  clear("download-error");
  setStep("results");
  v.focus({ preventScroll: true });
  v.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

async function download() {
  clear("download-error");
  const btn = $("download"); btn.disabled = true; const label = btn.textContent; btn.textContent = "Building the packet…";
  try {
    const blob = await (await api("/api/packet", state.sent)).blob();
    const url = URL.createObjectURL(blob);
    const a = el("a"); a.href = url; a.download = "public-access-file-packet.pdf"; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    setStep("paf");
  } catch (e) {
    fail("download-error", e.message);
  } finally {
    btn.disabled = false; btn.textContent = label;
  }
}

// ---------- boot
async function boot() {
  const input = $("file"), drop = $("drop");
  input.addEventListener("change", () => { const f = input.files[0]; input.value = ""; onFile(f); });
  for (const t of ["dragenter", "dragover"]) drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); });
  for (const t of ["dragleave", "drop"]) drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); });
  drop.addEventListener("drop", (e) => { const f = e.dataTransfer?.files?.[0]; if (f) onFile(f); });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());
  $("fields").addEventListener("submit", runCheck);
  $("fields").addEventListener("input", (e) => {
    e.target.closest(".field.unsure")?.classList.add("confirmed");
    if (["f-offered_wage", "f-wage_unit"].includes(e.target.id)) state.payTouched = true;
  });
  $("f-worksite_state").addEventListener("change", (e) => { $("f-worksite_county").value = ""; loadCounties(e.target.value); });
  $("download").addEventListener("click", download);
  $("unfold").addEventListener("click", () => { $("fields").classList.remove("folded"); $("f-employer").focus(); });
  $("restart").addEventListener("click", () => { show("file"); setStep("file"); clear("file-error"); window.scrollTo({ top: 0 }); });

  try {
    const meta = await (await api("/api/meta")).json();
    const sel = $("f-worksite_state");
    for (const [code, name] of meta.states) { const o = el("option", null, name); o.value = code; sel.append(o); }
    $("fact-tables").textContent = `U.S. Department of Labor, OFLC, ${longDate(meta.effectiveFrom)} to ${longDate(meta.effectiveTo)}`;
    const ul = $("sample-list");
    for (const s of meta.samples) {
      const li = el("li"), b = el("button", "sample-btn");
      b.type = "button"; b.dataset.sample = s.id;
      b.append(el("span", "s-name", s.label), el("span", "s-note", s.note), el("span", "s-go", "Try it →"));
      b.addEventListener("click", () => read({ sample: s.id }, "Opening the sample filing."));
      li.append(b); ul.append(li);
    }
  } catch {
    fail("file-error", "We could not load the wage tables. Refresh the page to try again.");
  }
  document.documentElement.dataset.ready = "1";
}
boot();
