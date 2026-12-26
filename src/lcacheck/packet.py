"""The public access file packet: a two-page PDF (wage memo + checklist), built with the standard library."""
from __future__ import annotations

from datetime import date

from . import advice

W, H, M = 612, 792, 56  # Letter, points; margin
INK, MUTED, RULE, ACCENT = (0.11, 0.16, 0.23), (0.38, 0.42, 0.47), (0.80, 0.78, 0.73), (0.18, 0.37, 0.31)
RED, PAPER = (0.63, 0.23, 0.16), (0.98, 0.97, 0.94)

_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + \
    [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
     667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556,
     278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334,
     260, 334, 584]


def _safe(text) -> str:
    """Latin-1 only; smart quotes and dashes mapped; other characters dropped."""
    t = str(text if text is not None else "")
    for a, b in {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "..."}.items():
        t = t.replace(a, b)
    t = "".join(ch for ch in t if 32 <= ord(ch) < 127 or 160 <= ord(ch) < 256)
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def width(text: str, size: float, bold: bool = False) -> float:
    w = sum(_HELV[ord(c) - 32] if 32 <= ord(c) < 127 else 556 for c in str(text))
    return w * size / 1000 * (1.04 if bold else 1)


def wrap(text: str, size: float, maxw: float, bold: bool = False) -> list[str]:
    lines, cur = [], ""
    for word in str(text).split():
        trial = f"{cur} {word}".strip()
        if width(trial, size, bold) <= maxw or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    return lines + ([cur] if cur else [])


class Page:
    def __init__(self):
        self.ops: list[str] = []

    def rect(self, x, y, w, h, rgb):
        self.ops.append(f"{rgb[0]} {rgb[1]} {rgb[2]} rg {x} {y} {w} {h} re f")

    def line(self, x1, y1, x2, y2, rgb=RULE, lw=0.6):
        self.ops.append(f"{rgb[0]} {rgb[1]} {rgb[2]} RG {lw} w {x1} {y1} m {x2} {y2} l S")

    def box(self, x, y, s, rgb=INK):
        self.ops.append(f"{rgb[0]} {rgb[1]} {rgb[2]} RG 0.8 w {x} {y} {s} {s} re S")

    def text(self, x, y, s, size=10, bold=False, rgb=INK):
        font = "F2" if bold else "F1"
        self.ops.append(f"BT {rgb[0]} {rgb[1]} {rgb[2]} rg /{font} {size} Tf {x} {y} Td ({_safe(s)}) Tj ET")

    def para(self, x, y, s, size=10, maxw=W - 2 * M, bold=False, rgb=INK, lead=1.4) -> float:
        for ln in wrap(s, size, maxw, bold):
            self.text(x, y, ln, size, bold, rgb); y -= size * lead
        return y


def _frame(pg: Page, title: str, n: int, total: int):
    pg.rect(0, 0, W, H, PAPER)
    pg.rect(M, H - M + 6, 14, 14, ACCENT)
    pg.text(M + 22, H - M + 9, "LCA Check", 12, True)
    pg.text(W - M - width("Public access file packet", 9), H - M + 10, "Public access file packet", 9, rgb=MUTED)
    pg.line(M, H - M, W - M, H - M, INK, 1)
    pg.text(M, H - M - 34, title, 20, True)
    pg.line(M, 64, W - M, 64)
    pg.para(M, 50, "Not legal advice. This packet helps you organize your file; you and your counsel decide what to file. "
                   "Delvir Limited Liability Co.", 7.5, rgb=MUTED)
    pg.text(W - M - width(f"Page {n} of {total}", 7.5), 50, f"Page {n} of {total}", 7.5, rgb=MUTED)


def _row(pg: Page, y: float, label: str, value: str, note: str = "") -> float:
    pg.text(M, y, label, 9, rgb=MUTED)
    yy = pg.para(M + 150, y, value or "Not given", 10.5, W - 2 * M - 150, True)
    if note:
        yy = pg.para(M + 150, yy + 2, note, 8.5, W - 2 * M - 150, rgb=MUTED)
    pg.line(M, yy + 4, W - M, yy + 4)
    return yy - 10


def build(fields: dict, result: dict, today: date | None = None) -> bytes:
    """result is web.run_check output."""
    today = today or date.today()
    pw, wage, src, flags = result.get("prevailing"), result.get("wage"), result["source"], result["flags"]
    p1 = Page(); _frame(p1, "Wage check memo", 1, 2)
    y = p1.para(M, H - M - 58, f"Prepared {today.isoformat()} for the public access file of this Labor Condition Application.", 10, rgb=MUTED)
    if result.get("pages_note"):  # said once, up here, so a long list of items below cannot push it off the page
        y = p1.para(M, y, f"{result['pages_note']} Compare the details with the pages we did not read.", 10, bold=True)
        flags = [f for f in flags if f["code"] != "PAGES_LEFT_OUT"]
    y -= 12
    y = _row(p1, y, "Employer", fields.get("employer"))
    y = _row(p1, y, "Job title", fields.get("job_title"))
    y = _row(p1, y, "Job code (SOC)", " ".join(x for x in (fields.get("soc_code"), result.get("soc_title")) if x))
    y = _row(p1, y, "Worksite", ", ".join(x for x in (fields.get("worksite_county"), fields.get("worksite_state")) if x),
             pw and f"Wage area: {pw['area_name']} (OFLC area {pw['area']})" or "")
    y = _row(p1, y, "Wage level", fields.get("wage_level") and f"Level {fields['wage_level']}")
    y = _row(p1, y, "Offered wage", fields.get("offered_wage") and f"{advice._usd(fields['offered_wage'])} per {fields.get('wage_unit')}",
             wage and f"Same as {advice._usd(wage['offered_yearly'])} a year or {advice._usd(wage['offered_hourly'])} an hour, at {src['hoursPerYear']:,} work hours a year." or "")
    y = _row(p1, y, f"Prevailing wage ({pw['wage_year']})" if pw and result.get("other_year") else "Prevailing wage", pw and f"{advice._usd(pw['yearly'])} a year ({advice._usd(pw['hourly'])} an hour)",
             f"Source: {src['publisher']}, {src['table']} table, wage year {src['wageYear']} "
             f"(in force {src['effectiveFrom']} to {src['effectiveTo']}). {src['url']}")
    verdict = result["verdict"]
    y -= 6
    color = ACCENT if verdict["ok"] else RED
    p1.rect(M, y - 30, 6, 40, color)
    p1.text(M + 16, y - 4, verdict["headline"], 13, True, color)
    y = p1.para(M + 16, y - 20, verdict["detail"], 9.5, W - 2 * M - 16) - 14
    if flags:
        p1.text(M, y, "Items to fix or review", 11, True); y -= 18
        for f in flags[:8]:
            tag = "Fix" if f["severity"] == "error" else "Review"
            p1.text(M, y, tag, 8.5, True, RED if tag == "Fix" else MUTED)
            y = p1.para(M + 44, y, f"{f['title']}. {f['fix']} ({f['rule']})", 9, W - 2 * M - 44) - 4
            if y < 110:
                break

    p2 = Page(); _frame(p2, "Public access file checklist", 2, 2)
    y = p2.para(M, H - M - 58, "Make this file ready within one working day after you file the LCA. Keep it for one year after "
                               "the last day any H-1B worker is employed under this LCA. (20 CFR 655.760)", 10, rgb=MUTED) - 14
    for item in result["paf"]:
        p2.box(M, y - 2, 10)
        y = p2.para(M + 20, y, item["item"] + ("" if item["required"] else " (only if it applies)"), 10.5, W - 2 * M - 20, True)
        y = p2.para(M + 20, y + 2, item["rule"], 8, rgb=MUTED)
        if item["filled"]:
            y = p2.para(M + 20, y, "From your filing: " + item["filled"], 9, W - 2 * M - 20, rgb=ACCENT)
        p2.line(M, y + 4, W - M, y + 4)
        y -= 12
    return _pdf([p1, p2])


def _pdf(pages: list[Page]) -> bytes:
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
            "<< /Title (LCA Check - public access file packet) /Author (Delvir Limited Liability Co.) /Producer (LCA Check) >>"]
    kids = []
    for pg in pages:
        stream = "\n".join(pg.ops).encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] /Contents {len(objs)} 0 R "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        body = o if isinstance(o, bytes) else o.encode("latin-1")
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
