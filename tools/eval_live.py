"""Accuracy test: read every scan in fixtures/scans with the real reader and score it field by field.

    NEBIUS_API_KEY=... uv run --no-project --with pillow python3 tools/eval_live.py --price-in X --price-out Y

Pages are prepared the way the browser does it (public/app.js), then sent through
extraction.TokenFactoryExtractor.extract_pages. PDFs need pdftoppm. NEBIUS_BASE_URL may point at
tools/mock_tf.py. Exit 0 pass, 1 below the bar, 2 could not run. The key is never printed or written.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lcacheck import extraction, rules  # noqa: E402

SCANS = ROOT / "fixtures" / "scans"
# A wrong value here fails the run. "prevailing_wage" is not read off the page: it is what the wage check
# looks up from the fields the reader returned.
CRITICAL = ("offered_wage", "wage_unit", "soc_code", "wage_level", "prevailing_wage")
# The browser limits, from public/app.js.
MAX_PAGES, PAGE_BUDGET, BODY_BUDGET = 6, 1_400_000, 4_000_000

NORMALIZATIONS = (
    "Both sides go through extraction.validate first (ISO dates, unit and level words, SOC like 15-1252, wage without $ or commas).",
    "offered_wage: compared as a number rounded to cents.",
    "Text fields: Unicode NFKC, curly quotes and long dashes made plain, runs of whitespace made one space, letter case ignored, "
    "trailing periods and commas dropped.",
    "worksite_address: additionally, all commas and periods ignored.",
    'null and an empty string are the same. Nothing else is forgiven ("Montgomery" is not "Montgomery County").',
)


def normalize(key: str, value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if key == "offered_wage":
        try:
            return Decimal(str(value).replace("$", "").replace(",", "").strip()).quantize(Decimal("0.01"))
        except InvalidOperation:
            return str(value)
    text = unicodedata.normalize("NFKC", str(value))
    text = text.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"}))
    if key == "worksite_address":
        text = text.replace(",", " ").replace(".", " ")
    return " ".join(text.split()).casefold().rstrip(".,") or None


def verdict(fields: dict) -> dict:
    res = rules.check(fields).to_dict()
    return {"flags": sorted(f["code"] for f in res["flags"]), "passes": (res["wage"] or {}).get("passes"),
            "prevailing": res["prevailing"]}


def score(expected: dict, got: dict | None) -> dict:
    """Compare one document. got is None when the read failed."""
    want = extraction.validate({k: {"value": v, "confidence": 1} for k, v in expected.items()})[0]
    fields = {k: got is not None and normalize(k, want[k]) == normalize(k, got.get(k)) for k in extraction.FIELDS}
    a, b = verdict(want), verdict(got) if got is not None else None
    wrong = [k for k in CRITICAL if k in fields and not fields[k]]
    if b is None or a["prevailing"] != b["prevailing"]:
        wrong.append("prevailing_wage")
    return {"fields": fields, "verdict_agrees": a == b, "critical_wrong": wrong,
            "misses": {k: {"expected": want[k], "got": None if got is None else got.get(k)}
                       for k, ok in fields.items() if not ok}}


def _jpeg(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def encode(img: Image.Image) -> bytes:
    for quality in (82, 70, 58, 45):
        data = _jpeg(img, quality)
        if len(data) <= PAGE_BUDGET:
            return data
    return _jpeg(img.resize((round(img.width * 0.7), round(img.height * 0.7))), 60)


def pdf_images(path: Path) -> list[Image.Image]:
    with tempfile.TemporaryDirectory() as tmp:
        # Letter pages: the browser's min(2.2, 1600 / long side) scale gives a 1600 px long side.
        subprocess.run(["pdftoppm", "-png", "-scale-to", "1600", "-l", str(MAX_PAGES), str(path), f"{tmp}/p"],
                       check=True, capture_output=True)
        return [Image.open(p).convert("RGB") for p in sorted(Path(tmp).glob("p*.png"))]


def pages_for(path: Path) -> list[tuple[bytes, str]]:
    if path.suffix == ".pdf":
        images = pdf_images(path)
    else:
        img = Image.open(path).convert("RGB")
        img.thumbnail((2000, 2000))
        images = [img]
    pages, total = [], 0
    for img in images:
        data = encode(img)
        total += len(base64.b64encode(data))
        if total > BODY_BUDGET:
            break
        pages.append((data, "image/jpeg"))
    return pages


@contextmanager
def capture_usage():
    """Keep the token counts from the reply; extract_pages does not return them."""
    usage: dict = {}
    real = extraction.urllib.request.urlopen

    def tee(*args, **kwargs):
        with real(*args, **kwargs) as resp:
            raw = resp.read()
        try:
            usage.update(json.loads(raw).get("usage") or {})
        except (ValueError, AttributeError):
            pass
        return io.BytesIO(raw)

    extraction.urllib.request.urlopen = tee
    try:
        yield usage
    finally:
        extraction.urllib.request.urlopen = real


def read_one(reader, path: Path, timeout: int) -> dict:
    out = {"got": None, "confidence": None, "error": None, "tokens_in": None, "tokens_out": None, "seconds": None, "pages": 0}
    start = None
    try:
        pages = pages_for(path)
        out["pages"] = len(pages)
        with capture_usage() as usage:
            start = time.monotonic()
            try:
                out["got"], out["confidence"] = reader.extract_pages(pages, timeout=timeout)
            finally:
                out["seconds"] = round(time.monotonic() - start, 2)
                out["tokens_in"], out["tokens_out"] = usage.get("prompt_tokens"), usage.get("completion_tokens")
    except urllib.error.HTTPError as e:
        out["error"] = f"HTTP {e.code}"
    except extraction.ReadError as e:
        out["error"] = e.reason + (f" (HTTP {e.status})" if e.status else "")
    except Exception as e:  # type name only: a message could carry request details
        out["error"] = type(e).__name__
    return out


def cost(doc: dict, price_in: float | None, price_out: float | None) -> float | None:
    if None in (price_in, price_out, doc["tokens_in"], doc["tokens_out"]):
        return None
    return (doc["tokens_in"] * price_in + doc["tokens_out"] * price_out) / 1_000_000


def summarize(docs: list[dict], min_accuracy: float) -> dict:
    per_field = {k: sum(d["fields"][k] for d in docs) / len(docs) for k in extraction.FIELDS}
    overall = sum(sum(d["fields"].values()) for d in docs) / (len(docs) * len(extraction.FIELDS))
    critical = {d["id"]: d["critical_wrong"] for d in docs if d["critical_wrong"]}
    return {"documents": len(docs), "field_accuracy": overall, "per_field": per_field,
            "verdict_agreement": sum(d["verdict_agrees"] for d in docs) / len(docs),
            "critical_wrong": critical, "min_field_accuracy": min_accuracy,
            "passed": overall >= min_accuracy and not critical}


def _n(v, fmt="{}") -> str:
    return "n/a" if v is None else fmt.format(v)


def markdown(run: dict) -> str:
    s, docs = run["summary"], run["docs"]
    out = ["# Reader accuracy" + (" (MOCK RUN: says nothing about the real model)" if run["mock"] else ""), "",
           f"Run {run['date']}, model `{run['model']}`, service `{run['service']}`, {s['documents']} synthetic scans.", "",
           f"**{'PASS' if s['passed'] else 'FAIL'}**: field accuracy {s['field_accuracy']:.1%} (bar {s['min_field_accuracy']:.0%}), "
           f"wage-check verdict agreement {s['verdict_agreement']:.1%}, documents with a wrong wage-critical value: "
           f"{len(s['critical_wrong'])}.", "",
           "| Document | " + " | ".join(extraction.FIELDS) + " | verdict | tokens in | tokens out | seconds | cost USD |",
           "|---" * (len(extraction.FIELDS) + 6) + "|"]
    for d in docs:
        cells = ["pass" if d["fields"][k] else "FAIL" for k in extraction.FIELDS]
        out.append(f"| {d['id']} | " + " | ".join(cells) + f" | {'pass' if d['verdict_agrees'] else 'FAIL'} | {_n(d['tokens_in'])} "
                   f"| {_n(d['tokens_out'])} | {_n(d['seconds'])} | {_n(d['cost'], '{:.6f}')} |")
    out += ["| accuracy | " + " | ".join(f"{s['per_field'][k]:.0%}" for k in extraction.FIELDS)
            + f" | {s['verdict_agreement']:.0%} | | | | |", "", "## Misses", ""]
    misses = [f"- {d['id']}: read failed ({d['error']})" for d in docs if d["error"]]
    misses += [f"- {d['id']} {k}: expected `{m['expected']}`, got `{m['got']}`"
               for d in docs if not d["error"] for k, m in d["misses"].items()]
    misses += [f"- {i}: wage-critical wrong: {', '.join(w)}" for i, w in s["critical_wrong"].items()]
    out += misses or ["None."]
    out += ["", "## How values are compared", ""] + [f"- {line}" for line in NORMALIZATIONS]
    out += ["", "Wage-critical: " + ", ".join(CRITICAL) + " (prevailing_wage is the table look-up the wage check makes from the "
            "returned fields). Pages are re-encoded with Pillow to the browser's size limits, so they are close to, not identical "
            "to, what a browser sends.", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    today = datetime.date.today().isoformat()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scans", type=Path, default=SCANS)
    ap.add_argument("--only", action="append", help="scan id, repeatable")
    ap.add_argument("--price-in", type=float, help="USD per 1M input tokens")
    ap.add_argument("--price-out", type=float, help="USD per 1M output tokens")
    ap.add_argument("--min-field-accuracy", type=float, default=0.97)
    ap.add_argument("--timeout", type=int, default=extraction.TOTAL_SECONDS, help="seconds per document; defaults to the app's limit")
    ap.add_argument("--report", type=Path, default=ROOT / "docs" / "ACCURACY.md")
    ap.add_argument("--json", type=Path, default=ROOT / "docs" / f"accuracy-{today}.json")
    args = ap.parse_args(argv)

    answers = [json.loads(p.read_text()) for p in sorted(args.scans.glob("*.expected.json"))]
    if args.only:
        answers = [a for a in answers if a["id"] in args.only]
    if not answers:
        print("No scans to read.", file=sys.stderr)
        return 2
    try:
        reader = extraction.TokenFactoryExtractor()
    except extraction.MissingKey as e:
        print(e, file=sys.stderr)
        return 2
    url = urlsplit(reader.base_url)
    mock = url.hostname == "127.0.0.1"

    docs = []
    for a in answers:
        path = next((p for p in (args.scans / f"{a['id']}{ext}" for ext in (".png", ".pdf")) if p.exists()), None)
        if path is None:
            print(f"{a['id']}: scan file missing; run tools/make_scans.py", file=sys.stderr)
            return 2
        res = read_one(reader, path, args.timeout)
        got = res.pop("got")
        doc = {"id": a["id"], **res, **score(a["expected"], got), "read": got}
        doc["cost"] = cost(doc, args.price_in, args.price_out)
        docs.append(doc)

    run = {"date": today, "model": reader.model, "service": url.netloc, "mock": mock,
           "price_per_1m": {"in": args.price_in, "out": args.price_out},
           "summary": summarize(docs, args.min_field_accuracy), "docs": docs}
    table = markdown(run)
    # The key must not reach the console or disk, even if a reply echoed it back.
    key = os.environ.get("NEBIUS_API_KEY") or reader.api_key
    table, blob = (t.replace(key, "[redacted]") for t in (table, json.dumps(run, indent=2, default=str)))
    for path, text in ((args.report, table), (args.json, blob + "\n")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    print(table)
    return 0 if run["summary"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
