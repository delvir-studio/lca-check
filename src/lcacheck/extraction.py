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
              "biweekly": "biweekly", "biweek": "biweekly", "month": "month", "monthly": "month",
              "mo": "month", "year": "year", "yearly": "year", "yr": "year", "annual": "year", "annually": "year",
              "annum": "year"}
HOST_SECONDS = 60  # maxDuration in vercel.json
TOTAL_SECONDS = 50  # one read with its retries; the host stops the function at HOST_SECONDS
MAX_RETRIES = 2  # extra tries when the service is busy or failing
BACKOFF = (1, 2)  # seconds before each of those tries
MIN_TRY_SECONDS = 15  # a read takes 11 to 15 seconds; do not start another try with less time than this
RETRY_ROOM_SECONDS = 20  # a normal read takes 14 to 19 s; a cut-off read is asked again only with this much left
MAX_REPLY = 2_000_000
MAX_REPLY_TEXT = 200_000  # a full answer is about 2,000 characters
MODEL = os.environ.get("NEBIUS_VL_MODEL", "nvidia/Nemotron-3.5-Super-VL")  # id per Nebius deprecation notice; confirm with /models
_tokens = os.environ.get("NEBIUS_MAX_TOKENS", "")
MAX_TOKENS = int(_tokens) if re.fullmatch(r"[1-9][0-9]{3,4}", _tokens) and int(_tokens) <= 16_000 else 8000  # about 3,000 are used, most before the answer
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"

PROMPT = ("Read this H-1B Labor Condition Application. Return only JSON with these keys (null if absent): "
          + ", ".join(FIELDS) + ". Dates as YYYY-MM-DD, offered_wage as a number, wage_unit one of "
          "hour|week|biweekly|month|year, wage_level one of I|II|III|IV, soc_code like 15-1252, "
          "worksite_state as a 2-letter code. Do not guess a value that is not on the page.")


SCHEMA_PROMPT = (
    "You read one H-1B Labor Condition Application (Form ETA-9035). The images are its pages in order. "
    "Return only a JSON object of the form {\"fields\": {<key>: {\"value\": <value or null>, \"confidence\": <0 to 1>}}} "
    "with exactly these keys: " + ", ".join(FIELDS) + ". Rules: copy dates exactly as printed (mm/dd/yyyy); offered_wage is the lowest "
    "number in the offered wage range, as a number with no symbols; wage_unit one of hour|week|biweekly|month|year; "
    "wage_level one of I|II|III|IV; soc_code like 15-1252; worksite_state a 2-letter code; worksite_county the county "
    "name as printed (for example Montgomery County); worksite_address the full address of the first place of employment as printed, "
    "with its street, city, state and ZIP boxes joined in that order (for example 200 Example Avenue, Springfield, IL 00000), "
    "null if its street and city boxes are blank, and never the employer's own address; employer_type is higher_ed only if the employer is a college, "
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
MONEY = re.compile(r"(?:USD\s*)?\$?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{2}(?:00)?|[0-9])?)?\s*(?:USD)?\s*([A-Za-z0-9/.\- ]*)", re.I)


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
    """hour, week, biweekly, month or year from 'per hour', '/hr', 'Bi-Weekly', 'Annual', '2 weeks'."""
    m = re.fullmatch(r"/? ?(?:(?:per|an?|every) )?(?:(2|two)[ -]?)?([a-z]+(?:[ -][a-z]+)?)\.?", text.lower().strip())
    if not m:  # any other number or sign: "4 week" and "1/2 year" are not units we know
        return None
    if m[1]:
        return "biweekly" if m[2] in ("week", "weeks", "wk", "wks") else None
    return UNIT_WORDS.get(re.sub(r"[ -]", "", m[2]))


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
    if re.search(r"[^A-Za-z., ]", text):  # "MD?" and "CA 2" are not clean reads
        return None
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
    text = " ".join(str(value).split())[:2 * MAX_TEXT if key == "worksite_address" else MAX_TEXT]  # the city comes late in an address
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
        t = re.sub(r"^(WAGE )?LEVEL ?", "", text.upper()).removesuffix(".")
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


def validate(data, confirmed: bool = False) -> tuple[dict, dict]:
    """Model output -> (fields, confidence). Unknown keys dropped, bad formats nulled with confidence 0.

    confirmed: the values come from the form the user looked over, so unusual pay is their choice.
    """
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
        fields["wage_unit"], conf["wage_unit"] = None, 0.0  # "$42 per hour" next to a yearly unit: the user decides
    if not confirmed and fields["offered_wage"] is not None and not wages.pay_fits(fields["offered_wage"], fields["wage_unit"], wages.UNUSUAL):
        fields["wage_unit"], conf["wage_unit"], conf["offered_wage"] = None, 0.0, 0.0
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


def _no_repeats(pairs: list) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("repeated key")
    return out


_KEYS = {k.replace("_", "") for k in FIELDS}


def _has_field_keys(obj) -> bool:
    """True if any key at any depth is one of FIELDS, however it is spelled ("Offered Wage", "offeredWage")."""
    todo = [obj]
    while todo:
        item = todo.pop()
        if isinstance(item, dict):
            if any(re.sub(r"[^a-z]", "", k.lower()) in _KEYS for k in item):
                return True
            todo.extend(item.values())
        elif isinstance(item, list):
            todo.extend(item)
    return False


def find_fields(text: str) -> dict:
    """The one answer in the text. Prose, fences and {notes} around it are skipped.

    Anything that leaves doubt is a failed read, never a pick: two different answers in any shape, or a broken
    object or another object after the answer. The scan stops at the first broken object, so it is linear in the text.
    """
    if len(text) > MAX_REPLY_TEXT:
        raise ReadError("unclear")
    decoder, at, best, other, drafts = json.JSONDecoder(object_pairs_hook=_no_repeats), 0, None, False, []
    while (at := text.find("{", at)) >= 0:
        if note := re.compile(r"\{[^{}\"':]*\}").match(text, at):  # {page 1}: prose, not an object
            at = note.end()
            continue
        try:
            obj, at = decoder.raw_decode(text, at)
        except (ValueError, RecursionError):
            raise ReadError("unclear") from None
        if not _fits_schema(obj):
            if best is not None:
                raise ReadError("unclear")
            other = True
            if _has_field_keys(obj):
                drafts.append(obj)
        elif best is not None and validate(obj) != validate(best):
            raise ReadError("unclear")
        else:
            best = obj
    if best is None:
        raise ReadError("wrong_shape" if other else "no_json")
    if _has_field_keys({k: v for k, v in best.items() if k != "fields"}) or any(validate(d)[0] != validate(best)[0] for d in drafts):
        raise ReadError("unclear")
    return best


def _reply_text(raw: bytes) -> str:
    """The message text of a chat reply, or a ReadError that says what is wrong with it."""
    try:
        choice = json.loads(raw)["choices"][0]  # only content is used; reasoning_content is never read or logged
        content, finish = choice["message"].get("content"), choice.get("finish_reason")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ReadError("bad_reply") from None
    if finish == "content_filter":
        raise ReadError("content")
    if finish == "length":  # cut off: anything complete in it may be a draft
        raise ReadError("cut_short")
    if isinstance(content, list):
        content = "".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    if not isinstance(content, str) or not content.strip():
        raise ReadError("empty_reply")
    return content


def _cut_off(raw: bytes) -> bool:
    """True if this reply stopped at the output limit."""
    try:
        _reply_text(raw)
    except ReadError as e:
        return e.reason == "cut_short"
    return False


# What the service's error text says, for a status that can mean several things. Links are taken out first: a busy
# reply may point to a billing page. The text itself is never shown or logged.
_ERROR_TEXT = tuple((reason, re.compile(words)) for reason, words in (
    ("account", r"insufficient[ _](funds|balance|credits?|quota)|negative balance|balance (is |was )?(negative|too low|exhausted|depleted|used up)"
                r"|(out of|no( more| remaining)?) credits?\b|credits? (is |are |have been |has been )?(exhausted|depleted|used up|run out|expired)"
                r"|exceeded your current quota|payment[ _]required|account (is |has been )?(suspended|on hold|disabled)"),
    ("busy", r"rate[ _-]?limit|too many requests|(per|this|a|current) (second|minute|min|hour)\b|\b[rt]pm\b|try again (later|in )|overloaded|capacity"),
    ("account", r"(quota|budget|spend(ing)?[ _-](limit|cap)) (is |was |has been )?(exceeded|exhausted|reached|used up|hit)"
                r"|(exceeded|exhausted|reached|hit) (your |the )?(quota|budget|(monthly |project )?spend(ing)?[ _-](limit|cap))"),
    ("content", r"content[ _-]?(policy|filter|management|moderation|safety)|safety (policy|filter|system)|usage polic|moderation|was flagged"
                r"|violat\w+ .{0,40}polic|(cannot|can't|unable to|refuse to) process this (image|content|document)"
                r"|(image|picture|file|document|payload|input|request)( \w+)? (is |are )?too (large|big|long)"
                r"|(invalid|unsupported|corrupt(ed)?|unreadable|malformed)[ _]image|(maximum |max )?context[ _](length|window)|too many (tokens|images)"),
))
_LINK = re.compile(r"(https?://|www\.)[^\s\"'<>)\\]+")


def error_reason(status: int, raw: bytes) -> str:
    """Why the service said no: account (no credit, or on hold), busy, content (it cannot or will not read this file), service_error or refused."""
    if status >= 500:
        return "service_error"
    if status in (401, 402):
        return "account"
    text = _LINK.sub(" ", " ".join(raw.decode("utf-8", "replace").lower().split()))
    said = next((reason for reason, words in _ERROR_TEXT if words.search(text)), None)
    if status == 429:
        return "account" if said == "account" else "busy"
    return said if said in ("account", "content") else "refused"


# These failures come from the file, not from the service.
FILE_FAULT = frozenset({"empty_reply", "cut_short", "no_json", "unclear", "wrong_shape", "content"})


class TokenFactoryExtractor:
    """Nebius Token Factory, called directly. Images only; rasterize PDFs first (see docs/PROBE.md)."""

    def __init__(self, api_key: str | None = None, model: str = MODEL, base_url: str | None = None, may_retry=lambda: True,
                 clock=None):
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY")
        if not self.api_key:
            raise MissingKey("Set NEBIUS_API_KEY to use the Token Factory reader.")
        override = os.environ.get("NEBIUS_BASE_URL", "")  # tests point this at a local mock
        if not base_url and (override.startswith("https://") or override.startswith("http://127.0.0.1:")):
            base_url = override
        self.requests = 0  # sent so far
        self.may_retry = may_retry  # asked before every request after the first, so each one is counted
        self.clock = clock or time.monotonic
        self.model, self.base_url = model, (base_url or BASE_URL).rstrip("/") + "/"

    def pages_body(self, pages: list[tuple[bytes, str]]) -> dict:
        """One request for every page image, with the strict JSON schema."""
        content = [{"type": "text", "text": SCHEMA_PROMPT}]
        for image, mime in pages:
            content.append({"type": "image_url", "image_url": {
                "url": f"data:{mime};base64,{base64.b64encode(image).decode()}"}})
        return {"model": self.model, "temperature": 0, "max_tokens": MAX_TOKENS,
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
        """Send, with bounded retries: busy or failing service, one plain request if the strict format is refused,
        and the same request once more if the reply was cut off."""
        deadline, retries = self.clock() + timeout, 0
        while True:
            self.requests += 1
            sent = self.clock()
            status, raw = self._send(body, deadline - sent)
            if status == 200:
                left = deadline - self.clock()
                # only with room for a normal read, however long the cut-off one took
                if _cut_off(raw) and left >= RETRY_ROOM_SECONDS and self.may_retry():
                    log.warning("read_retry reason=cut_short status=200")
                    self.requests += 1
                    status, raw = self._send(body, left)  # its answer is final: nothing more is sent after it
                    if status != 200:
                        raise ReadError(error_reason(status, raw), status)
                return raw
            refused = b"response_format" in raw or b"json_schema" in raw
            left, enough = deadline - self.clock(), min(MIN_TRY_SECONDS, timeout / 2)
            reason = error_reason(status, raw)
            if reason in ("account", "content"):
                raise ReadError(reason, status)
            if status in (400, 422) and "response_format" in body and refused and left >= enough:
                if not self.may_retry():
                    raise ReadError("day", status)
                log.warning("read_retry reason=format_refused status=%d", status)
                body = {k: v for k, v in body.items() if k != "response_format"}  # the prompt already asks for JSON only
                continue
            if reason in ("busy", "service_error"):
                if retries < MAX_RETRIES and left - BACKOFF[retries] >= enough and self.may_retry():
                    time.sleep(BACKOFF[retries])
                    retries += 1
                    continue
            raise ReadError(reason, status)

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
