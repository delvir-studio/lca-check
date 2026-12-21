"""Extraction: read an LCA (PDF or photo) into the fields the rules use.

Two readers share one interface. FixtureExtractor returns saved results and needs no key.
TokenFactoryExtractor calls the Nebius Token Factory chat endpoint directly (OpenAI-compatible)
with the key from the NEBIUS_API_KEY environment variable.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Protocol

FIELDS = ("employer", "employer_type", "job_title", "soc_code", "worksite_address", "worksite_state",
          "worksite_county", "wage_level", "offered_wage", "wage_unit", "begin_date", "end_date",
          "filing_date", "notice_start", "notice_end")

BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
LOW_CONFIDENCE = 0.8  # fields below this are shown for the user to confirm
WAGE_UNITS = ("hour", "week", "biweekly", "month", "year")
EMPLOYER_TYPES = ("company", "higher_ed")
DATE_FIELDS = ("begin_date", "end_date", "filing_date", "notice_start", "notice_end")
MAX_TEXT = 200
UNIT_WORDS = {"hour": "hour", "hourly": "hour", "hr": "hour", "week": "week", "weekly": "week",
              "bi-weekly": "biweekly", "biweekly": "biweekly", "month": "month", "monthly": "month",
              "year": "year", "yearly": "year", "annual": "year", "annually": "year", "annum": "year"}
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


def _clean(key: str, value):
    """Normalize one value; return (value, ok). Values that fail the format come back as (None, False)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, True
    if key == "offered_wage":
        try:
            v = float(str(value).replace(",", "").replace("$", "").strip())
        except ValueError:
            return None, False
        if not 0 < v < 10_000_000:
            return None, False
        return (int(v) if v == int(v) else round(v, 2)), True
    text = " ".join(str(value).split())[:MAX_TEXT]
    if key in DATE_FIELDS:
        return (text, True) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else (None, False)
    if key == "wage_unit":
        t = UNIT_WORDS.get(text.lower().replace("per ", "").strip(), "")
        return (t, True) if t in WAGE_UNITS else (None, False)
    if key == "wage_level":
        t = text.upper().replace("LEVEL", "").strip()
        t = {"1": "I", "2": "II", "3": "III", "4": "IV"}.get(t, t)
        return (t, True) if t in ("I", "II", "III", "IV") else (None, False)
    if key == "soc_code":
        m = re.match(r"^\s*(\d{2})-?(\d{4})(\.\d{2})?\s*$", text)
        return (f"{m.group(1)}-{m.group(2)}", True) if m else (None, False)
    if key == "worksite_state":
        return (text.upper(), True) if re.fullmatch(r"[A-Za-z]{2}", text) else (None, False)
    if key == "employer_type":
        return (text, True) if text in EMPLOYER_TYPES else ("company", False)
    return text, True


def validate(data) -> tuple[dict, dict]:
    """Model output -> (fields, confidence). Unknown keys dropped, bad formats nulled with confidence 0."""
    raw = data.get("fields", data) if isinstance(data, dict) else {}
    fields, conf = {}, {}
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

    def extract_pages(self, pages: list[tuple[bytes, str]], timeout: int = 55) -> tuple[dict, dict]:
        """Read page images; return (fields, confidence) after validation."""
        req = urllib.request.Request(self.base_url + "chat/completions",
                                     data=json.dumps(self.pages_body(pages)).encode(),
                                     headers={"Authorization": f"Bearer {self.api_key}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = json.loads(resp.read())["choices"][0]["message"]["content"]
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("No JSON object in the reply.")
        return validate(json.loads(text[start:end + 1]))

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
