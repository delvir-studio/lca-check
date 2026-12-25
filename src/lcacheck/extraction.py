"""Extraction: read an LCA (PDF or photo) into the fields the rules use.

Two readers share one interface. FixtureExtractor returns saved results and needs no key.
TokenFactoryExtractor calls the Nebius Token Factory chat endpoint directly (OpenAI-compatible)
with the key from the NEBIUS_API_KEY environment variable.
"""
from __future__ import annotations

import base64
import http.client
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Protocol

from . import wages

log = logging.getLogger("lcacheck")  # reason codes only, never file contents, replies or the key

FIELDS = ("employer", "employer_type", "job_title", "soc_code", "worksite_address", "worksite_state",
          "worksite_county", "wage_level", "offered_wage", "wage_unit", "begin_date", "end_date",
          "filing_date", "notice_start", "notice_end")

BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
LOW_CONFIDENCE = 0.8  # fields below this are shown for the user to confirm
WAGE_UNITS = ("hour", "week", "biweekly", "month", "year")
EMPLOYER_TYPES = ("company", "higher_ed")
DATE_FIELDS = ("begin_date", "end_date", "filing_date", "notice_start", "notice_end")
MAX_TEXT = 200
UNIT_WORDS = {"hour": "hour", "hourly": "hour", "hr": "hour", "hrs": "hour", "week": "week", "weekly": "week", "wk": "week",
              "biweekly": "biweekly", "biweek": "biweekly", "twoweeks": "biweekly", "month": "month", "monthly": "month",
              "mo": "month", "year": "year", "yearly": "year", "yr": "year", "annual": "year", "annually": "year",
              "annum": "year"}
TOTAL_SECONDS = 50  # one read with its retries; the host stops the function at maxDuration (60) in vercel.json
MAX_RETRIES = 2  # extra tries when the service is busy or failing
BACKOFF = (1, 2)  # seconds before each of those tries
MIN_TRY_SECONDS = 5  # do not start another try with less time than this
MAX_REPLY = 2_000_000
MODEL = os.environ.get("NEBIUS_VL_MODEL", "nvidia/Nemotron-3.5-Super-VL")  # id per Nebius deprecation notice; confirm with /models
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"

PROMPT = ("Read this H-1B Labor Condition Application. Return only JSON with these keys (null if absent): "
          + ", ".join(FIELDS) + ". Dates as YYYY-MM-DD, offered_wage as a number, wage_unit one of "
          "hour|week|biweekly|month|year, wage_level one of I|II|III|IV, soc_code like 15-1252, "
          "worksite_state as a 2-letter code. Do not guess a value that is not on the page.")


SCHEMA_PROMPT = (
    "You read one H-1B Labor Condition Application (Form ETA-9035). The images are its pages in order. "
    "Return only a JSON object of the form {\"fields\": {<key>: {\"value\": <value or null>, \"confidence\": <0 to 1>}}} "
    "with exactly these keys: " + ", ".join(FIELDS) + ". Rules: dates as YYYY-MM-DD; offered_wage is the lowest "
    "number in the offered wage range, as a number with no symbols; wage_unit one of hour|week|biweekly|month|year; "
    "wage_level one of I|II|III|IV; soc_code like 15-1252; worksite_state a 2-letter code; worksite_county the county "
    "name as printed (for example Montgomery County); employer_type is higher_ed only if the employer is a college, "
    "university or nonprofit research body, else company. notice_start and notice_end are the dates the notice was posted. "
    "confidence is how sure you are that the value is printed on the page exactly so. Use null with confidence 1 when a "
    "field is truly blank, and never guess a value that is not on the page.")


def json_schema() -> dict:
    """Strict output schema sent as response_format (OpenAI-compatible json_schema)."""
    field = {"type": "object", "additionalProperties": False, "required": ["value", "confidence"],
             "properties": {"value": {"type": ["string", "number", "null"]}, "confidence": {"type": "number"}}}
    return {"type": "json_schema", "json_schema": {"name": "lca_fields", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["fields"],
        "properties": {"fields": {"type": "object", "additionalProperties": False, "required": list(FIELDS),
                                  "properties": {k: field for k in FIELDS}}}}}}


MONTHS = {name: i for i, full in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
     "december"), 1) for name in (full, full[:3])} | {"sept": 9}
STATE_ALIASES = {"washington dc": "DC", "us virgin islands": "VI"}
MONEY = re.compile(r"(?:USD\s*)?\$?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{2}(?:00)?|[0-9])?)?\s*(?:USD)?\s*([A-Za-z/.\- ]*)", re.I)


def _date(text: str) -> str | None:
    """ISO date from the ways a filing prints one. Numbers are month first, as the form asks (mm/dd/yyyy)."""
    if m := re.fullmatch(r"([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})", text):
        y, mo, d = m[1], m[3], m[4]
    elif m := re.fullmatch(r"([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4})", text):
        mo, d, y = m[1], m[3], m[4]
    elif m := re.fullmatch(r"([A-Za-z]+)\.? ([0-9]{1,2})(?:st|nd|rd|th)?,? ?([0-9]{4})", text):
        mo, d, y = MONTHS.get(m[1].lower(), 0), m[2], m[3]
    else:
        return None
    try:
        out = date(int(y), int(mo), int(d))
    except ValueError:  # 02/30, month 13
        return None
    return out.isoformat() if 1900 <= out.year < 2100 else None


def _unit(text: str) -> str | None:
    """hour, week, biweekly, month or year from 'per hour', '/hr', 'Bi-Weekly', 'Annual'."""
    words = re.sub(r"[^a-z]+", " ", text.lower()).split()
    if words and words[0] in ("per", "a", "an"):
        words = words[1:]
    return UNIT_WORDS.get("".join(words))


def _money(text: str) -> tuple[int | float | None, str | None]:
    """(amount, unit printed after it). (None, None) if the text is not one plain dollar amount."""
    m = MONEY.fullmatch(text)
    if not m:
        return None, None
    unit = _unit(m[3]) if m[3].strip() else None
    if m[3].strip() and not unit:
        return None, None
    v = float(m[1].replace(",", "") + "." + (m[2] or "0"))
    return v, unit


def _state(text: str) -> str | None:
    names = wages.state_names()
    plain = " ".join(re.sub(r"[^a-z]+", " ", text.lower().replace(".", "")).split())
    if plain.upper() in names:
        return plain.upper()
    return {n.lower(): code for code, n in names.items()}.get(plain) or STATE_ALIASES.get(plain)


def _clean(key: str, value):
    """Normalize one value; return (value, ok). Values that fail the format come back as (None, False)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, True
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None, False
    text = " ".join(str(value).split())[:MAX_TEXT]
    if key == "offered_wage":
        v = _money(text)[0] if isinstance(value, str) else value
        if v is None or not 0 < v < 10_000_000:
            return None, False
        return (int(v) if v == int(v) else round(v, 2)), True
    if key in DATE_FIELDS:
        t = _date(text)
    elif key == "wage_unit":
        t = _unit(text)
    elif key == "wage_level":
        t = re.sub(r"^(WAGE )?LEVEL ?", "", text.upper())
        t = {"1": "I", "2": "II", "3": "III", "4": "IV"}.get(t, t)
        t = t if t in ("I", "II", "III", "IV") else None
    elif key == "soc_code":
        m = re.fullmatch(r"([0-9]{2}) ?[-\u2010-\u2014]? ?([0-9]{4})(\.[0-9]{1,2})?", text)
        t = f"{m[1]}-{m[2]}" if m else None
    elif key == "worksite_state":
        t = _state(text)
    elif key == "employer_type":
        return (text, True) if text in EMPLOYER_TYPES else ("company", False)
    else:
        t = text
    return t, t is not None


def validate(data) -> tuple[dict, dict]:
    """Model output -> (fields, confidence). Unknown keys dropped, bad formats nulled with confidence 0."""
    raw = data.get("fields", data) if isinstance(data, dict) else {}
    fields, conf, printed_unit = {}, {}, None
    for k in FIELDS:
        item = raw.get(k) if isinstance(raw, dict) else None
        if isinstance(item, dict) and "value" in item:
            value, c = item.get("value"), item.get("confidence")
        else:
            value, c = item, None
        try:
            c = min(1.0, max(0.0, float(c))) if c is not None else 0.5
        except (TypeError, ValueError):
            c = 0.5
        v, ok = _clean(k, value)
        fields[k], conf[k] = v, (round(c, 2) if ok else 0.0)
        if k == "offered_wage" and v is not None and isinstance(value, str):
            printed_unit = _money(" ".join(value.split()))[1]
    if printed_unit and fields["wage_unit"] not in (None, printed_unit):
        conf["wage_unit"] = 0.0  # "$42 per hour" next to a yearly unit: the user decides
    return fields, conf


class Extractor(Protocol):
    def extract(self, document: bytes | Path | str) -> dict: ...


class FixtureExtractor:
    """Returns the saved extraction for a fixture id or file name. No network, no key."""

    def __init__(self, folder: Path = FIXTURES):
        self.folder = Path(folder)

    def extract(self, document) -> dict:
        name = Path(str(document)).stem
        path = self.folder / f"{name}.json"
        if not path.exists():
            raise FileNotFoundError(f"No fixture named {name} in {self.folder}")
        return json.loads(path.read_text())["extracted"]


class MissingKey(RuntimeError):
    pass


class ReadError(RuntimeError):
    """A failed read. reason is a short code that is safe to log."""

    def __init__(self, reason: str, status: int | None = None):
        super().__init__(reason)
        self.reason, self.status = reason, status


def _within(seconds: float, fn):
    """Run fn, but give up after this many seconds in all. A socket timeout only covers each single wait."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(0.0, seconds))
    if t.is_alive():
        raise TimeoutError
    if "error" in box:
        raise box["error"]
    return box["value"]


def _fits_schema(obj) -> bool:
    """{"fields": {every key: {"value": text, number or null, ...}}}, as SCHEMA_PROMPT asks."""
    fields = obj.get("fields") if isinstance(obj, dict) else None
    return isinstance(fields, dict) and all(
        isinstance(fields.get(k), dict) and "value" in fields[k]
        and (fields[k]["value"] is None or (isinstance(fields[k]["value"], (str, int, float)) and not isinstance(fields[k]["value"], bool)))
        for k in FIELDS)


def find_fields(text: str) -> dict:
    """The last complete JSON object in the text that fits the schema; text, fences and drafts around it are skipped."""
    decoder, at, best, seen = json.JSONDecoder(), 0, None, False
    while (at := text.find("{", at)) >= 0:
        try:
            obj, end = decoder.raw_decode(text, at)
        except (ValueError, RecursionError):
            at += 1
            continue
        seen, at = True, end
        if _fits_schema(obj):
            best = obj
    if best is None:
        raise ReadError("wrong_shape" if seen else "no_json")
    return best


def _reply_text(raw: bytes) -> str:
    """The message text of a chat reply, or a ReadError that says what is wrong with it."""
    try:
        choice = json.loads(raw)["choices"][0]
        content, finish = choice["message"].get("content"), choice.get("finish_reason")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ReadError("bad_reply") from None
    if finish == "length":  # cut off: anything complete in it may be a draft
        raise ReadError("cut_short")
    if isinstance(content, list):
        content = "".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    if not isinstance(content, str) or not content.strip():
        raise ReadError("empty_reply")
    return content


class TokenFactoryExtractor:
    """Nebius Token Factory, called directly. Images only; rasterize PDFs first (see docs/PROBE.md)."""

    def __init__(self, api_key: str | None = None, model: str = MODEL, base_url: str | None = None):
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY")
        if not self.api_key:
            raise MissingKey("Set NEBIUS_API_KEY to use the Token Factory reader.")
        override = os.environ.get("NEBIUS_BASE_URL", "")  # tests point this at a local mock
        if not base_url and (override.startswith("https://") or override.startswith("http://127.0.0.1:")):
            base_url = override
        self.model, self.base_url = model, (base_url or BASE_URL).rstrip("/") + "/"

    def pages_body(self, pages: list[tuple[bytes, str]]) -> dict:
        """One request for every page image, with the strict JSON schema."""
        content = [{"type": "text", "text": SCHEMA_PROMPT}]
        for image, mime in pages:
            content.append({"type": "image_url", "image_url": {
                "url": f"data:{mime};base64,{base64.b64encode(image).decode()}"}})
        return {"model": self.model, "temperature": 0, "max_tokens": 2000,
                "response_format": json_schema(), "messages": [{"role": "user", "content": content}]}

    def _send(self, body: dict, seconds: float) -> tuple[int, bytes]:
        """One request, finished within the given seconds. Returns (status, reply bytes)."""
        req = urllib.request.Request(self.base_url + "chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.api_key}",
                                              "Content-Type": "application/json"})

        def go():
            try:
                with urllib.request.urlopen(req, timeout=seconds) as resp:
                    return 200, resp.read(MAX_REPLY)
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.read(65536)
        try:
            return _within(seconds, go)
        except TimeoutError:
            raise ReadError("timeout") from None
        except (OSError, http.client.HTTPException) as e:
            raise ReadError("timeout" if isinstance(getattr(e, "reason", None), TimeoutError) else "unreachable") from None

    def _reply(self, body: dict, timeout: float) -> bytes:
        """Send, with bounded retries: busy or failing service, and one plain request if the strict format is refused."""
        deadline, retries = time.monotonic() + timeout, 0
        while True:
            status, raw = self._send(body, deadline - time.monotonic())
            if status == 200:
                return raw
            refused = b"response_format" in raw or b"json_schema" in raw
            if status in (400, 422) and "response_format" in body and refused and deadline - time.monotonic() > 0:
                log.warning("read_retry reason=format_refused status=%d", status)
                body = {k: v for k, v in body.items() if k != "response_format"}  # the prompt already asks for JSON only
                continue
            if status == 429 or status >= 500:
                if retries < MAX_RETRIES and deadline - time.monotonic() - BACKOFF[retries] >= min(MIN_TRY_SECONDS, timeout / 2):
                    time.sleep(BACKOFF[retries])
                    retries += 1
                    continue
                raise ReadError("busy" if status == 429 else "service_error", status)
            raise ReadError("refused", status)

    def extract_pages(self, pages: list[tuple[bytes, str]], timeout: float = TOTAL_SECONDS) -> tuple[dict, dict]:
        """Read page images; return (fields, confidence) after validation. Raises ReadError."""
        try:
            return validate(find_fields(_reply_text(self._reply(self.pages_body(pages), timeout))))
        except ReadError as e:
            log.warning("read_failed reason=%s status=%s pages=%d", e.reason, e.status or "-", len(pages))
            raise

    def request_body(self, image: bytes, mime: str = "image/png") -> dict:
        url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        return {"model": self.model, "temperature": 0,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": url}}]}]}

    def extract(self, document, mime: str = "image/png") -> dict:
        image = document if isinstance(document, bytes) else Path(document).read_bytes()
        req = urllib.request.Request(self.base_url + "chat/completions",
                                     data=json.dumps(self.request_body(image, mime)).encode(),
                                     headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            text = json.loads(resp.read())["choices"][0]["message"]["content"]
        return parse_model_json(text)


def parse_model_json(text: str) -> dict:
    """Pull the JSON object out of a model reply and keep only known fields."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("No JSON object in the reply.")
    data = json.loads(text[start:end + 1])
    return {k: data.get(k) for k in FIELDS}
