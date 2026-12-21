// Copy the PDF reader from node_modules into public/vendor (served from our own origin; no CDN).
import { cpSync, mkdirSync, rmSync } from "node:fs";
const src = "node_modules/pdfjs-dist", out = "public/vendor/pdfjs";
rmSync(out, { recursive: true, force: true });
mkdirSync(`${out}/wasm`, { recursive: true });
for (const f of ["pdf.min.mjs", "pdf.worker.min.mjs"]) cpSync(`${src}/build/${f}`, `${out}/${f}`);
for (const f of ["jbig2.wasm", "jbig2_nowasm_fallback.js", "openjpeg.wasm", "openjpeg_nowasm_fallback.js", "qcms_bg.wasm",
  "LICENSE_JBIG2", "LICENSE_OPENJPEG", "LICENSE_PDFJS_JBIG2", "LICENSE_PDFJS_OPENJPEG", "LICENSE_PDFJS_QCMS", "LICENSE_QCMS"])
  cpSync(`${src}/wasm/${f}`, `${out}/wasm/${f}`);
cpSync(`${src}/LICENSE`, `${out}/LICENSE`);
console.log("vendored pdfjs", JSON.parse(await (await import("node:fs/promises")).readFile(`${src}/package.json`, "utf8")).version);
