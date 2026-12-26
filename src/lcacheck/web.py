"""HTTP routes shared by the Vercel functions (api/*.py) and the local dev server (tools/dev.py).

Nothing here writes uploads to disk or logs their contents. Page images live in memory for one request.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import zlib
from pathlib import Path

from . import advice, extraction, limits, packet, rules, wages

FIXTURES = extraction.FIXTURES
MAX_BODY = 4_200_000  # under the host's 4.5 MB request limit
MAX_PAGES = 6
MAX_PAGE_BYTES = 1_500_000
MIMES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
MAX_SIDE = 2000  # pixels; the browser sends no page larger than this
MAX_PATCHES = 12_300  # 32-pixel squares in one request: six Letter pages at the size the browser sends
SAMPLES = (
    ("lca-01", "Software Developer in Maryland", "A clean filing"),
    ("lca-06", "Accountant in Austin, Texas", "Pay below the floor"),
    ("lca-08", "Principal Engineer in Detroit", "Level may not fit"),
    ("lca-07", "Systems Analyst in Florida", "County is missing"),
    ("lca-03", "Operations Analyst in Virginia", "Monthly pay, two unsure fields"),
)

PAUSED = "Reading is paused right now. You can still open a sample filing."
PAUSED_TODAY = "Reading is paused for today. You can still open a sample filing, or come back tomorrow."
# why limits.take said no -> (status, code, message)
LIMITED = {
    "burst": (429, "rate_limited", "Too many files in a short time. Please wait a few minutes."),
    "address_day": (429, "rate_limited", "That is all the files we can read for you today. You can still open a sample filing, or come back tomorrow."),
    "day": (503, "paused_today", PAUSED_TODAY),
}

# reason code from extraction.ReadError -> (status, message)
READ_ERRORS = {
    "busy": (503, "Reading is busy right now. Please wait a minute and try again."),
    "service_error": (502, "Reading is down for a moment. Please try again in a few minutes."),
    "timeout": (504, "Reading your file took too long. Try again, or add a file with fewer pages."),
    "unreachable": (502, "We could not start reading your file. Please try again in a few minutes."),
    "refused": (502, "We cannot read files right now. You can still open a sample filing."),
    "bad_reply": (502, "Something went wrong while reading your file. Please try again."),
    "empty_reply": (502, "We found nothing to read in that file. Try a clearer scan."),
    "cut_short": (502, "We ran out of room before we finished reading. Try a file with only the form's own pages."),
    "no_json": (502, "We could not pick out the details in that file. Check that it is an LCA, then try a clearer scan."),
    "unclear": (502, "We could not read that file clearly. Please try again."),
    "account": (503, PAUSED),
    "content": (502, "We could not read that file. Please try another scan or photo."),
    "day": (503, PAUSED_TODAY),
    "wrong_shape": (502, "We read only part of that file. Please try again, or try a clearer scan."),
}
MAX_TOTAL_PAGES = 1_000_000


class HttpError(Exception):
    def __init__(self, status: int, message: str, code: str = "bad_request"):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def reader_live() -> bool:
    return bool(os.environ.get("NEBIUS_API_KEY"))


def _fixture(fid: str) -> dict:
    if not re.fullmatch(r"lca-\d{2}", fid or ""):
        raise HttpError(400, "That sample does not exist.")
    path = FIXTURES / f"{fid}.json"
    if not path.exists():
        raise HttpError(404, "That sample does not exist.", "not_found")
    return json.loads(path.read_text())


def _from_fixture(fid: str) -> tuple[dict, dict]:
    d = _fixture(fid)
    fields = {k: d["extracted"].get(k) for k in extraction.FIELDS}
    conf = {k: float(d.get("confidence", {}).get(k, 1.0)) for k in extraction.FIELDS}
    return fields, conf


def _low(fields: dict, conf: dict) -> list[str]:
    need = set(rules.REQUIRED) | {"worksite_state", "worksite_county"}
    return [k for k in extraction.FIELDS if conf.get(k, 1) < extraction.LOW_CONFIDENCE
            or (k in need and fields.get(k) in (None, "")) or (k == "worksite_county" and not _county(fields)[0])]


def _county(fields: dict) -> tuple[bool, list[str]]:
    """(the county is in the tables, the places it could be if the name fits more than one)."""
    try:
        wages.resolve_place(fields.get("worksite_state"), fields.get("worksite_county"), fields.get("worksite_address"))
        return True, []
    except wages.WageError as e:
        return False, list(e.candidates)


def _full_county(fields: dict) -> None:
    """Swap the county for its full name in the tables ("Warren" -> "Warren County"), so the user sees what the check uses."""
    try:
        fields["worksite_county"] = wages.resolve_place(fields.get("worksite_state"), fields.get("worksite_county"), fields.get("worksite_address"))[2]
    except wages.WageError:
        pass


def _doubt_pay(fields: dict, conf: dict) -> None:
    """Pay read from a scan that is far from usual for the job and place comes back without a unit: the user picks it."""
    if fields.get("offered_wage") is None or not fields.get("wage_unit"):
        return
    try:
        far = wages.far_from_usual(fields["offered_wage"], fields["wage_unit"], **rules.pay_where(fields))
    except wages.WageError:  # job or place not settled yet; run_check looks again
        return
    if far:
        fields["wage_unit"], conf["wage_unit"], conf["offered_wage"] = None, 0.0, 0.0


def _page_count(raw, read: int | None = None) -> dict | None:
    """{"read": n, "total": n} from the browser, or None if it is absent or makes no sense."""
    if read is None:
        read = raw.get("read") if isinstance(raw, dict) else None
        raw = raw.get("total") if isinstance(raw, dict) else None
    if type(read) is not int or type(raw) is not int or not 1 <= read <= MAX_PAGES or not read <= raw <= MAX_TOTAL_PAGES:
        return None
    return {"read": read, "total": raw}


def pages_text(pages: dict) -> str:
    return f"We read the first {pages['read']} of {pages['total']} pages." if pages["read"] > 1 \
        else f"We read only the first page of {pages['total']}."


def _pages(payload: dict) -> list[tuple[bytes, str]]:
    pages = payload.get("pages")
    if not isinstance(pages, list) or not pages:
        raise HttpError(400, "Add a file first.")
    if len(pages) > MAX_PAGES:
        raise HttpError(413, f"Send {MAX_PAGES} pages or fewer.", "too_many_pages")
    out, patches = [], 0
    for p in pages:
        mime = (p or {}).get("mime")
        if mime not in MIMES:
            raise HttpError(415, "Use a PDF, JPG or PNG file.", "bad_type")
        try:
            raw = base64.b64decode(str(p.get("data", "")), validate=True)
        except ValueError:
            raise HttpError(400, "The file could not be read.") from None
        if not raw.startswith(MIMES[mime]):
            raise HttpError(415, "Use a PDF, JPG or PNG file.", "bad_type")
        if len(raw) > MAX_PAGE_BYTES:
            raise HttpError(413, "A page is too large. Try a smaller scan.", "too_large")
        size = _pixels(raw, mime)
        if not size:
            raise HttpError(400, "The file could not be read.")
        patches += -(-size[0] // 32) * -(-size[1] // 32)
        if max(size) > MAX_SIDE or patches > MAX_PATCHES:
            raise HttpError(413, "A page is too large. Try a smaller scan.", "too_large")
        out.append((raw, mime))
    return out


def _pixels(raw: bytes, mime: str) -> tuple[int, int] | None:
    """(width, height) as a picture decoder will see it, or None unless the file is plainly well formed.

    A size smaller than the real one would get past the limits, so anything unusual is refused, not guessed.
    """
    try:
        size = _png_size(raw) if mime == "image/png" else _jpeg_size(raw)
    except struct.error:  # it ends too soon
        return None
    return size if size and min(size) > 0 else None


def _png_size(raw: bytes) -> tuple[int, int] | None:
    """Every chunk in turn, checksums included: one IHDR, first and 13 bytes long; IEND last, with nothing after it."""
    at, size, data = 8, None, False
    while True:
        length, kind = struct.unpack(">I4s", raw[at:at + 8])
        end = at + 8 + length
        if struct.unpack(">I", raw[end:end + 4])[0] != zlib.crc32(raw[at + 4:end]):
            return None
        if (kind == b"IHDR") != (size is None) or (kind == b"IHDR" and length != 13):
            return None
        if kind == b"IHDR":
            size = struct.unpack(">II", raw[at + 8:at + 16])
        data = data or kind == b"IDAT"
        at = end + 4
        if kind == b"IEND":
            return size if data and length == 0 and at == len(raw) else None


# Frame headers. The site itself sends the first; the others are the progressive and extended forms of a scan or photo.
_FRAMES = (0xC0, 0xC1, 0xC2)
# the other parts a picture may have before its data: tables, restart interval, application data (Exif and the like), comment
_PARTS = frozenset({0xC4, 0xDB, 0xDD, *range(0xE0, 0xF0), 0xFE})
_ANY_FRAME = re.compile(rb"\xff+[\xc0-\xc3\xc5-\xc7\xc9-\xcb\xcd-\xcf]")


def _jpeg_size(raw: bytes) -> tuple[int, int] | None:
    """Marker by marker from the start to the picture data (FF DA), which must hold no second frame header."""
    at, size = 2, None
    while True:
        if raw[at:at + 1] != b"\xff":
            return None
        while raw[at:at + 1] == b"\xff":  # any number of FF bytes may come before a marker
            at += 1
        kind, length = struct.unpack(">BH", raw[at:at + 3])
        if kind != 0xDA and kind not in _FRAMES and kind not in _PARTS:  # 01 and D0 to D9 have no length; decoders differ on the rest
            return None
        end = at + 1 + length
        if length < 2 or end > len(raw):
            return None
        if kind == 0xDA:
            return size if not _ANY_FRAME.search(raw, end) else None
        if kind in _FRAMES:
            _, height, width, parts = struct.unpack(">BHHB", raw[at + 3:at + 9])
            if size or length != 8 + 3 * parts:
                return None
            size = (width, height)
        at = end


def sample(payload: dict) -> dict:
    """A saved sample filing. It has its own route, so opening one never counts as reading a file."""
    fields, conf = _from_fixture(str(payload.get("sample") or ""))
    return {"mode": "sample", "fields": fields, "confidence": conf, "low": _low(fields, conf)}


def extract(payload: dict, ip: str = "-", spent: float = 0) -> dict:
    """spent: seconds the upload already took. The host's limit covers both, so a slow upload leaves less time to read."""
    if payload.get("sample"):
        return sample(payload)
    pages = _pages(payload)
    if not reader_live():
        fields, conf = _from_fixture("lca-01")
        return {"mode": "fallback", "fields": fields, "confidence": conf, "low": _low(fields, conf),
                "notice": "Reading your own file is switched off on this site right now. "
                          "We loaded a sample filing so you can see the check. Your file was not kept."}
    if refused := limits.take(ip):
        status, code, message = LIMITED[refused]
        raise HttpError(status, message, code)
    reader, day = extraction.TokenFactoryExtractor(may_retry=limits.take_retry), limits.today()
    try:
        fields, conf = reader.extract_pages(
            pages, timeout=min(extraction.TOTAL_SECONDS, extraction.HOST_SECONDS - 5 - spent))
    except extraction.ReadError as e:
        if e.reason in extraction.FILE_FAULT:
            limits.give_back(reader.requests, day)
        status, message = READ_ERRORS.get(e.reason, READ_ERRORS["bad_reply"])
        raise HttpError(status, message, "read_failed") from None
    except Exception:  # never echo the upstream error; it can carry request details
        raise HttpError(502, "We could not read that file. Please try a clearer scan.", "read_failed") from None
    _full_county(fields)
    _doubt_pay(fields, conf)
    count = _page_count(payload.get("pages_total"), len(pages)) or {"read": len(pages), "total": len(pages)}
    return {"mode": "live", "fields": fields, "confidence": conf, "low": _low(fields, conf), "pages": count,
            "pages_note": pages_text(count) if count["read"] < count["total"] else None,
            "county_choices": _county(fields)[1]}


def _clean_fields(raw) -> dict:
    if not isinstance(raw, dict):
        raise HttpError(400, "Missing fields.")
    fields, _ = extraction.validate({k: {"value": raw.get(k), "confidence": 1} for k in extraction.FIELDS}, confirmed=True)
    return fields


def run_check(raw: dict, pages=None, pay_confirmed: bool = True) -> dict:
    """pay_confirmed False: the pay came from a scan and the user has not touched it, so unusual pay gets no verdict."""
    fields = _clean_fields(raw)
    _full_county(fields)
    res = rules.check(fields).to_dict()
    unusual = next((f for f in res["flags"] if f["code"] == "PAY_UNUSUAL"), None)
    if unusual and not pay_confirmed:
        fields["wage_unit"] = res["wage"] = res["prevailing"] = None
        res["flags"] = [f for f in res["flags"] if f["code"] not in ("PAY_UNUSUAL", "BELOW_FLOOR")]
        res["flags"].append({**unusual, "code": "PAY_UNLIKELY", "severity": "error"})
    pages = _page_count(pages)
    note = pages_text(pages) if pages and pages["read"] < pages["total"] else None
    if note:
        res["flags"].append({"code": "PAGES_LEFT_OUT", "severity": "warning", "message": note})
    soc = wages.soc_code(fields.get("soc_code") or "")
    titles = dict(wages._load("occupations.json")["occupations"])
    errors = [f for f in res["flags"] if f["severity"] == "error"]
    codes = {f["code"] for f in res["flags"]}
    other_year = not codes.isdisjoint(advice.OTHER_YEAR_CODES)
    if res["wage"] and other_year:  # the floor may be the wrong year's, so neither a pass nor a fail is stated
        unit = "hour" if fields.get("wage_unit") == "hour" else "year"
        year = res["prevailing"]["wage_year"]
        dated = "filing date" if "FILING_OUTSIDE_WAGE_YEAR" in codes else "start date"
        against = (f"Pay is at or above the {year} floor" if res["wage"]["passes"] in (True, "True")
                   else f"Pay is {advice._usd(res['wage']['short'])} per {unit} below the {year} floor")
        verdict = {"ok": False, "headline": "Check the wage year before you rely on this result",
                   "detail": f"The {dated} is outside the {year} wage year loaded. {against}. "
                             "The floor that applied to this filing may be different."
                             + (" Also fix the other items below." if any(f["code"] != "BELOW_FLOOR" for f in errors) else "")}
        for f in res["flags"]:
            if f["code"] == "BELOW_FLOOR":
                f["severity"] = "warning"  # set before ranking, so it sorts with the other items to review
    elif res["wage"] and res["wage"]["passes"] in (True, "True") and not errors:
        verdict = {"ok": True, "headline": "The offered wage meets the floor",
                   "detail": "Pay is at or above the prevailing wage for this job, place and level."
                             + (" Review the notes, then finish your public file." if res["flags"] else " Next, finish your public file.")}
    elif res["wage"] and res["wage"]["passes"] in (True, "True"):
        verdict = {"ok": False, "headline": "Pay meets the floor, but fix the items below",
                   "detail": "The wage is fine. Other parts of the filing need a fix before you file."}
    elif res["wage"]:
        verdict = {"ok": False, "headline": "The offered wage is below the floor",
                   "detail": f"Pay is short by {advice._usd(res['wage']['short'])} per "
                             f"{'hour' if (fields.get('wage_unit') == 'hour') else 'year'}. Fix this before you file."}
    else:
        verdict = {"ok": False, "headline": "We could not finish the wage check",
                   "detail": "Some details are missing or do not match the tables. Fix the items below."}
    flags = advice.ranked(res["flags"])
    for f in flags:
        if f["code"] == "BELOW_FLOOR" and res["prevailing"]:
            unit = "hour" if fields.get("wage_unit") == "hour" else "year"
            pwv = res["prevailing"]["hourly" if unit == "hour" else "yearly"]
            f["message"] = (f"You offer {advice._usd(fields['offered_wage'])} per {fields['wage_unit']}. The Level "
                            f"{res['prevailing']['level']} floor in {res['prevailing']['area_name']} is "
                            f"{advice._usd(pwv)} per {unit}. That is {advice._usd(res['wage']['short'])} short per {unit}.")
            if other_year:
                f["title"] = f"Pay is below the {res['prevailing']['wage_year']} floor"
                f["message"] += f" This is the {res['prevailing']['wage_year']} floor, which may not be the one for this filing."
                f["fix"] = "Check the wage table in force on the filing date before you change the pay."
    out = {"fields": fields, "verdict": verdict, "flags": flags,
           "prevailing": res["prevailing"], "wage": res["wage"], "source": advice.source_line(res["prevailing"]),
           "soc_title": titles.get(soc), "pages": pages, "pages_note": note, "other_year": other_year}
    out["paf"] = advice.paf_checklist(fields, out)
    return out


def places(state: str) -> dict:
    state = (state or "").upper()
    if not re.fullmatch(r"[A-Z]{2}", state) or not (wages.DATA / "geo" / f"{state}.json").exists():
        raise HttpError(404, "Unknown state.", "not_found")
    geo = wages._load(f"geo/{state}.json")
    return {"state": state, "places": sorted({n for n, _ in geo["places"]})}


def meta() -> dict:
    m = wages.meta()
    return {"reader": "live" if reader_live() else "sample", "wageYear": m["wageYear"],
            "effectiveFrom": m["effectiveFrom"], "effectiveTo": m["effectiveTo"],
            "samples": [{"id": i, "label": a, "note": b} for i, a, b in SAMPLES],
            "states": wages._load("states.json")["states"],
            "limits": {"pages": MAX_PAGES, "fileMB": 10}}


JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}


def error(status: int, code: str, message: str) -> tuple[int, dict, bytes]:
    return status, JSON_HEADERS, json.dumps({"error": code, "message": message}).encode()


def handle(method: str, path: str, query: dict, body: bytes, ip: str = "-", spent: float = 0) -> tuple[int, dict, bytes]:
    """One entry point: returns (status, headers, body)."""
    def ok(data, status=200):
        return status, JSON_HEADERS, json.dumps(data).encode()
    limits.sweep()
    try:
        route = path.rstrip("/")
        if route == "/api/meta" and method == "GET":
            return ok(meta())
        if route == "/api/places" and method == "GET":
            return ok(places((query.get("state") or [""])[0]))
        if route in ("/api/extract", "/api/sample", "/api/check", "/api/packet"):
            if method != "POST":
                raise HttpError(405, "Use POST.", "method")
            if len(body) > MAX_BODY:
                raise HttpError(413, "That file is too large. Keep it under 10 MB.", "too_large")
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                raise HttpError(400, "The request could not be read.") from None
            if not isinstance(payload, dict):
                raise HttpError(400, "The request could not be read.")
            if route == "/api/extract":
                return ok(extract(payload, ip, spent))
            if route == "/api/sample":
                return ok(sample(payload))
            result = run_check(payload.get("fields"), payload.get("pages"), payload.get("pay_confirmed") is not False)
            if route == "/api/check":
                return ok(result)
            pdf = packet.build(result["fields"], result)
            return 200, {"Content-Type": "application/pdf", "Cache-Control": "no-store",
                         "Content-Disposition": 'attachment; filename="public-access-file-packet.pdf"'}, pdf
        raise HttpError(404, "Not found.", "not_found")
    except HttpError as e:
        return error(e.status, e.code, e.message)
    except Exception:
        return error(500, "server", "Something went wrong on our side. Please try again.")
