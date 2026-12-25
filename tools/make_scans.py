"""Render the synthetic ETA-9035-style test scans from their answer files.

    uv run --no-project --with pillow python3 tools/make_scans.py [--answers DIR] [--out DIR]

Each <id>.expected.json holds the fields the reader should return ("expected") and how to draw the page
("render"). Output is <id>.png, or <id>.pdf for three-page filings. Same answer file, same bytes (for one
Pillow version and font set). Everything drawn is fictional.
"""
from __future__ import annotations

import argparse
import io
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lcacheck import wages  # noqa: E402

SCANS = ROOT / "fixtures" / "scans"
W, H, BASE_DPI = 1275, 1650, 150  # US Letter
FONT_DIRS = ("/System/Library/Fonts/Supplemental", "/Library/Fonts", "/usr/share/fonts/truetype/dejavu")
FACES = {"regular": ("Arial.ttf", "DejaVuSans.ttf"), "bold": ("Arial Bold.ttf", "DejaVuSans-Bold.ttf"),
         "typed": ("Courier New Bold.ttf", "DejaVuSansMono-Bold.ttf"),
         "hand": ("Bradley Hand Bold.ttf", "DejaVuSerif.ttf")}
UNIT_LABELS = (("hour", "Hour"), ("week", "Week"), ("biweekly", "Bi-Weekly"), ("month", "Month"), ("year", "Year"))
FOOTER = "Synthetic test document"


def font(face: str, size: int):
    for name in FACES[face]:
        for folder in FONT_DIRS:
            path = Path(folder) / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def us_date(iso: str | None) -> str:
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return f"{m}/{d}/{y}"


def cash(v) -> str:
    return "" if v is None else f"$ {float(v):,.2f}"


class Page:
    def __init__(self, render: dict, number: int, total: int, case_number: str):
        self.img = Image.new("RGB", (W, H), "white")
        self.d = ImageDraw.Draw(self.img)
        self.hand = set(render.get("handwritten", ()))
        self.boxes: dict[str, tuple[int, int, int, int]] = {}
        self.y = 50
        self.text(60, self.y, "OMB Approval: 0000-0000 (test)", 15)
        self.text(W - 60, self.y, f"Case Number: {case_number}", 15, anchor="ra")
        self.y += 26
        self.text(W // 2, self.y, "Labor Condition Application for Nonimmigrant Workers", 30, "bold", anchor="ma")
        self.y += 38
        self.text(W // 2, self.y, "Form ETA-9035 & 9035E  -  U.S. Department of Labor  (synthetic test layout)", 19, anchor="ma")
        self.y += 34
        self.d.line((60, self.y, W - 60, self.y), fill="black", width=3)
        self.y += 10
        self.text(60, H - 55, FOOTER, 17, "bold")
        self.text(W - 60, H - 55, f"Page {number} of {total}", 17, anchor="ra")

    def text(self, x, y, s, size=19, face="regular", anchor="la", fill="black"):
        self.d.text((x, y), s, font=font(face, size), fill=fill, anchor=anchor)

    def section(self, title: str):
        self.y += 8
        self.d.rectangle((60, self.y, W - 60, self.y + 30), fill=(215, 215, 215), outline="black")
        self.text(68, self.y + 5, title, 19, "bold")
        self.y += 30

    def row(self, *cells, height=54):
        """cells: (width share, numbered label, value, field key or None)."""
        total = sum(c[0] for c in cells)
        x = 60.0
        for share, label, value, key in cells:
            width = (W - 120) * share / total
            self.d.rectangle((x, self.y, x + width, self.y + height), outline="black")
            self.text(x + 6, self.y + 3, label, 14)
            if value:
                hand = key in self.hand
                face, size = ("hand", 27) if hand else ("typed", 21)
                while size > 12 and self.d.textlength(str(value), font=font(face, size)) > width - 20:
                    size -= 1
                at = (x + 10, self.y + 23)
                fill = (25, 35, 95) if hand else "black"
                self.text(*at, str(value), size, face, fill=fill)
                if key:
                    self.boxes[key] = self.d.textbbox(at, str(value), font=font(face, size))
            x += width
        self.y += height

    def checks(self, label: str, options, chosen, key=None, height=40):
        self.d.rectangle((60, self.y, W - 60, self.y + height), outline="black")
        self.text(66, self.y + 10, label, 16)
        x = 66 + self.d.textlength(label, font=font("regular", 16)) + 25
        start = x
        for value, shown in options:
            box = (x, self.y + 10, x + 19, self.y + 29)
            self.d.rectangle(box, outline="black", width=2)
            if value == chosen:
                self.d.line((box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3), fill="black", width=3)
                self.d.line((box[0] + 3, box[3] - 3, box[2] - 3, box[1] + 3), fill="black", width=3)
            self.text(x + 25, self.y + 10, shown, 17)
            x += 25 + self.d.textlength(shown, font=font("regular", 17)) + 28
        if key:
            self.boxes[key] = (int(start), self.y + 8, int(x), self.y + 32)
        self.y += height


def section_a(p: Page):
    p.section("A. Employment-Based Nonimmigrant Visa Information")
    p.checks("1. Visa classification:", (("h1b", "H-1B"), ("h1b1c", "H-1B1 Chile"), ("h1b1s", "H-1B1 Singapore"),
                                         ("e3", "E-3 Australian")), "h1b")


def section_b(p: Page, x: dict, r: dict):
    p.section("B. Temporary Need Information")
    p.row((3, "1. Job Title", x["job_title"], "job_title"), (1, "2. SOC (ONET/OES) code", x["soc_code"], "soc_code"))
    p.checks("3. Is this a full-time position?", (("y", "Yes"), ("n", "No")), "n" if r.get("part_time") else "y")
    p.row((1, "4. Begin Date (mm/dd/yyyy)", us_date(x["begin_date"]), "begin_date"),
          (1, "5. End Date (mm/dd/yyyy)", us_date(x["end_date"]), "end_date"),
          (1, "6. Total worker positions", "1", None))


def section_c(p: Page, x: dict, r: dict):
    p.section("C. Employer Information")
    p.row((1, "1. Legal business name", x["employer"], "employer"))
    p.row((1, "2. Trade name / DBA", "", None), (1, "3. Address 1", "1 Example Plaza, Suite 000", None))
    p.row((2, "4. City", "Exampleville", None), (1, "5. State", "DE", None), (1, "6. Postal code", "00000", None),
          (2, "7. Telephone", "(202) 555-0100", None))
    p.row((1, "8. FEIN (from IRS)", "00-0000000", None), (1, "9. NAICS code", "000000", None))


def section_de(p: Page):
    p.section("D. Employer Point of Contact Information")
    p.row((2, "1. Contact's last name", "Example", None), (2, "2. First name", "Pat", None), (2, "3. Job title", "HR Manager", None))
    p.row((3, "4. E-Mail address", "pat@example.com", None), (2, "5. Telephone", "(202) 555-0101", None))
    p.section("E. Attorney or Agent Information")
    p.checks("1. Is the employer represented by an attorney or agent?", (("y", "Yes"), ("n", "No")), "n")


def full_address(street: str | None, city_zip: str | None, state: str | None) -> str | None:
    """The answer for one place of employment: "200 Example Avenue, Chicago, IL 00000" from its printed boxes."""
    if not street and not city_zip:
        return None
    city, _, zip_code = (city_zip or "").rpartition(" ")
    return ", ".join(p for p in (street, city, f"{state or ''} {zip_code}".strip()) if p)


def place_block(p: Page, x: dict, title: str, address, city_state, county, state, keys: bool):
    p.text(66, p.y + 6, title, 17, "bold")
    p.y += 30
    p.row((3, "1. Address of place of employment", address or "", "worksite_address" if keys else None),
          (1, "2. City / ZIP", city_state, None))
    p.row((3, "3. County", county or "", "worksite_county" if keys else None),
          (1, "4. State", state or "", "worksite_state" if keys else None))


def section_f(p: Page, x: dict, r: dict):
    p.section("F. Employment and Wage Information")
    extra = r.get("extra_worksites", [])
    if x["worksite_address"] != full_address(r.get("street"), r.get("city"), x["worksite_state"]):
        raise ValueError("worksite_address is not the address in the printed boxes")
    place_block(p, x, "a. Place of Employment 1", r.get("street"), r.get("city", ""),
                x["worksite_county"], x["worksite_state"], True)
    unit = x["wage_unit"]
    p.row((1, "5. Wage Rate Paid to Nonimmigrant Workers - From", cash(x["offered_wage"]), "offered_wage"),
          (1, "To (optional)", cash(r.get("wage_to")), None))
    p.checks("5a. Per:", UNIT_LABELS, unit, "wage_unit")
    prevailing, per = "", "year"
    looked_up = r.get("printed_wage_place", x["worksite_county"])  # the place whose wage the made-up employer wrote down
    if looked_up and x["wage_level"]:
        pw = wages.prevailing_wage(x["soc_code"], x["wage_level"], state=x["worksite_state"], place=looked_up,
                                   table="acwia" if x["employer_type"] == "higher_ed" else "all_industries")
        per = "hour" if unit == "hour" else "year"
        prevailing = cash(pw.hourly if per == "hour" else pw.yearly)
    p.row((1, "6. Prevailing Wage", prevailing, None), (1, "7. PW tracking number", "N/A", None))
    p.checks("6a. Per:", UNIT_LABELS, per if prevailing else None)
    p.checks("8. Wage Level:", tuple((v, v) for v in ("I", "II", "III", "IV")) + (("na", "N/A"),), x["wage_level"], "wage_level")
    p.checks("9. Prevailing wage source:", (("oflc", "OFLC online data center"), ("survey", "Survey"), ("pwd", "PWD")), "oflc")
    for n, w in enumerate(extra, start=2):
        place_block(p, x, f"a. Place of Employment {n}", w["address"], w["city"], w["county"], w["state"], False)
        p.row((1, "5. Wage Rate Paid - From", cash(w["wage"]), None), (1, "Per", w["per"], None))


def section_ghij(p: Page, x: dict):
    p.section("H. Employer Labor Condition Statements")
    p.checks("I have read and agree to Labor Condition Statements 1, 2, 3 and 4:", (("y", "Yes"), ("n", "No")), "y")
    p.section("Notice Posting Record (kept with this filing)")
    p.row((1, "Notice first posted", us_date(x["notice_start"]), "notice_start"),
          (1, "Notice taken down", us_date(x["notice_end"]), "notice_end"))
    p.section("J. Declaration of Employer")
    p.row((2, "1. Name of hiring official", "Pat Example", None), (2, "2. Job title", "HR Manager", None),
          (2, "3. Signature", "P. Example", None))
    p.section("L. U.S. Government Agency Use")
    p.row((1, "Filing date (submitted)", us_date(x["filing_date"]), "filing_date"),
          (1, "Case status", "TEST ONLY", None))


def draw_pages(answer: dict) -> list[Page]:
    x, r = answer["expected"], answer["render"]
    case = f"I-200-00000-{r['seed']:06d}"
    if not r.get("multipage"):
        p = Page(r, 1, 1, case)
        section_a(p), section_b(p, x, r), section_c(p, x, r), section_f(p, x, r), section_ghij(p, x)
        return [p]
    one, two, three = (Page(r, n, 3, case) for n in (1, 2, 3))
    section_a(one), section_b(one, x, r), section_c(one, x, r), section_de(one)
    section_f(two, x, r)
    section_ghij(three, x)
    return [one, two, three]


def stamp(page: Page, key: str) -> None:
    """A red rubber stamp laid partly over the named field's value."""
    x0, y0, x1, y1 = page.boxes[key]
    art = Image.new("RGBA", (330, 130), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    ink = (190, 30, 40, 150)
    d.rounded_rectangle((4, 4, 325, 125), radius=14, outline=ink, width=7)
    d.text((165, 45), "RECEIVED", font=font("bold", 50), fill=ink, anchor="mm")
    d.text((165, 95), "EXAMPLE HR OFFICE", font=font("bold", 22), fill=ink, anchor="mm")
    art = art.rotate(12, expand=True, resample=Image.BICUBIC)
    page.img.paste(art, (int(x1 - 50), int((y0 + y1) / 2 - art.height / 2)), art)


def degrade(img: Image.Image, r: dict, rng: random.Random) -> Image.Image:
    if not r.get("stamp"):
        img = img.convert("L")
    white = 255 if img.mode == "L" else (255, 255, 255)
    img = img.rotate(r.get("rotate", 0.0), resample=Image.BICUBIC, fillcolor=white)
    dpi = r.get("dpi", BASE_DPI)
    if dpi != BASE_DPI:
        img = img.resize((round(W * dpi / BASE_DPI), round(H * dpi / BASE_DPI)), Image.LANCZOS)
    img = img.filter(ImageFilter.GaussianBlur(r.get("blur", 0.0)))
    # Uneven contrast: the page darkens toward one side.
    depth = r.get("shade", 0)
    ramp = Image.linear_gradient("L").rotate(rng.choice((0, 90, 180, 270))).resize(img.size)
    shade = ramp.point(lambda v: 255 - v * depth // 255)
    img = ImageChops.multiply(img, shade.convert(img.mode))
    amp = r.get("noise", 0)
    if amp:
        grain = Image.frombytes("L", img.size, rng.randbytes(img.width * img.height))
        grain = grain.point(lambda v: 128 + (v - 128) * amp // 128)
        img = ImageChops.add(img, grain.convert(img.mode), 1.0, -128)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=r.get("jpeg", 80))
    out = Image.open(io.BytesIO(buf.getvalue()))
    out.load()
    return out


def pdf_bytes(images: list[Image.Image]) -> bytes:
    """A minimal image-only PDF with no dates or ids, so the bytes repeat."""
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    kids = []
    for img in images:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        data = buf.getvalue()
        base = len(objs) + 1
        space = "/DeviceGray" if img.mode == "L" else "/DeviceRGB"
        content = b"q 612 0 0 792 0 0 cm /Im0 Do Q"
        kids.append(f"{base} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /XObject << /Im0 {base + 2} 0 R >> >> "
                    f"/Contents {base + 1} 0 R >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
        objs.append(f"<< /Type /XObject /Subtype /Image /Width {img.width} /Height {img.height} /ColorSpace {space} "
                    f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for n, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (n, body))
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def render(answer: dict) -> tuple[str, bytes]:
    """(file name, bytes) for one answer file."""
    r = answer["render"]
    rng = random.Random(r["seed"])
    pages = draw_pages(answer)
    if r.get("stamp"):
        stamp(next(p for p in pages if r["stamp"] in p.boxes), r["stamp"])
    images = [degrade(p.img, r, rng) for p in pages]
    if r.get("multipage"):
        return f"{answer['id']}.pdf", pdf_bytes(images)
    # Coarser grey steps keep the committed PNGs small.
    img = images[0].point(lambda v: min(255, (v // 8) * 8 + 7))
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=9)
    return f"{answer['id']}.png", buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--answers", type=Path, default=SCANS)
    ap.add_argument("--out", type=Path, default=None, help="defaults to the answers folder")
    args = ap.parse_args(argv)
    out = args.out or args.answers
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for path in sorted(args.answers.glob("*.expected.json")):
        name, data = render(json.loads(path.read_text()))
        (out / name).write_bytes(data)
        total += len(data)
        print(f"{name}  {len(data) // 1024} KB")
    print(f"total {total // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
