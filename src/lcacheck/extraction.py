"""Extraction: read an LCA (PDF or photo) into the fields the rules use.

Two readers share one interface. FixtureExtractor returns saved results and needs no key.
TokenFactoryExtractor calls the Nebius Token Factory chat endpoint directly (OpenAI-compatible)
with the key from the NEBIUS_API_KEY environment variable.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request
from pathlib import Path
from typing import Protocol

FIELDS = ("employer", "employer_type", "job_title", "soc_code", "worksite_address", "worksite_state",
          "worksite_county", "wage_level", "offered_wage", "wage_unit", "begin_date", "end_date",
          "filing_date", "notice_start", "notice_end")

BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
MODEL = os.environ.get("NEBIUS_VL_MODEL", "nvidia/Nemotron-3.5-Super-VL")  # id per Nebius deprecation notice; confirm with /models
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"

PROMPT = ("Read this H-1B Labor Condition Application. Return only JSON with these keys (null if absent): "
          + ", ".join(FIELDS) + ". Dates as YYYY-MM-DD, offered_wage as a number, wage_unit one of "
          "hour|week|biweekly|month|year, wage_level one of I|II|III|IV, soc_code like 15-1252, "
          "worksite_state as a 2-letter code. Do not guess a value that is not on the page.")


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

    def __init__(self, api_key: str | None = None, model: str = MODEL, base_url: str = BASE_URL):
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY")
        if not self.api_key:
            raise MissingKey("Set NEBIUS_API_KEY to use the Token Factory reader.")
        self.model, self.base_url = model, base_url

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
