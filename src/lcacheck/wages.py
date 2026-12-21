"""Prevailing wage look-ups over the DOL OFLC wage shards in data/.

Adapted from our earlier Wage Floor project (wage-data.js). Wage year July 2026
to June 2027. Data source: https://flag.dol.gov/wage-data/wage-data-downloads
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
LEVELS = ("I", "II", "III", "IV")
TABLES = {"all_industries": "allIndustries", "acwia": "acwia"}
HOURS_PER_YEAR = Decimal(2080)
CENT = Decimal("0.01")

# How many pay periods a year each unit has. Hourly is handled separately.
PERIODS = {"year": 1, "month": 12, "biweekly": 26, "week": 52}


class WageError(Exception):
    """A look-up the data cannot answer."""

    def __init__(self, reason: str, field: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.field = field


@lru_cache(maxsize=None)
def _load(rel: str):
    return json.loads((DATA / rel).read_text(encoding="utf-8"))


def meta() -> dict:
    return _load("meta.json")


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def soc_code(text) -> str | None:
    """'15-1252' from '15-1252', '151252' or '15-1252.00'."""
    m = re.match(r"^\s*(\d{2})-?(\d{4})(\.\d{2})?\s*$", str(text or ""))
    return f"{m.group(1)}-{m.group(2)}" if m else None


def resolve_area(state: str | None, place: str | None, area: str | None = None) -> tuple[str, str]:
    """Return (area_code, area_name) from an explicit area code or a state + county/city/MSA."""
    if area:
        area = str(area).strip()
        if not (DATA / "wages" / f"{area}.json").exists():
            raise WageError(f"Unknown OFLC area code {area}.", "area")
        return area, _load(f"wages/{area}.json")["areaName"]
    if not state or not place:
        raise WageError("Need a state and county (or an OFLC area code).", "worksite")
    path = DATA / "geo" / f"{state.strip().upper()}.json"
    if not path.exists():
        raise WageError(f"No wage data for state {state}.", "worksite")
    geo = _load(f"geo/{state.strip().upper()}.json")
    want = " ".join(place.lower().split())
    for name, code in geo["places"]:
        if name.lower() == want:
            return code, geo["areas"].get(code, _load(f"wages/{code}.json")["areaName"])
    for code, name in geo["areas"].items():
        if name.lower() == want:
            return code, name
    raise WageError(f'"{place}" is not a known county or area in {state.upper()}.', "worksite")


@dataclass(frozen=True)
class Prevailing:
    soc: str
    table: str
    area: str
    area_name: str
    level: str
    kind: str  # hourly | yearly | high
    hourly: Decimal
    yearly: Decimal
    wage_year: str


def prevailing_wage(soc, level, *, state=None, place=None, area=None, table="all_industries") -> Prevailing:
    """Prevailing wage for a SOC code, area and wage level (I to IV)."""
    code = soc_code(soc)
    if not code:
        raise WageError(f'"{soc}" is not a SOC code. Use the form 15-1252.', "soc")
    level = str(level or "").strip().upper()
    if level not in LEVELS:
        raise WageError(f'"{level}" is not a wage level. Use I, II, III or IV.', "level")
    if table not in TABLES:
        raise WageError("Table must be all_industries or acwia.", "table")
    area_code, area_name = resolve_area(state, place, area)
    row = _load(f"wages/{area_code}.json").get(TABLES[table], {}).get(code)
    if row is None:
        raise WageError(f"No {table} wage for {code} in {area_name}.", "soc")
    l1, l2, l3, l4, avg, label = row[:6]
    if label == "No Leveled Wage":
        raise WageError("OFLC publishes only a mean wage for this job here; request a PWD (Form ETA-9141).", "soc")
    if label == "No ACWIA":
        raise WageError("The ACWIA table has no wage for this job here; request a PWD (Form ETA-9141).", "soc")
    m = meta()
    if label == "High Wage":
        hourly = money(m["highWage"]["hourly"])
        return Prevailing(code, table, area_code, area_name, level, "high", hourly, money(m["highWage"]["annual"]), m["wageYear"])
    value = money([l1, l2, l3, l4][LEVELS.index(level)])
    if label == "Annual Wage":
        yearly, hourly, kind = value, (value / HOURS_PER_YEAR).quantize(CENT, rounding=ROUND_HALF_UP), "yearly"
    else:
        hourly, yearly, kind = value, (value * HOURS_PER_YEAR).quantize(CENT, rounding=ROUND_HALF_UP), "hourly"
    return Prevailing(code, table, area_code, area_name, level, kind, hourly, yearly, m["wageYear"])


def annualize(amount, unit: str) -> tuple[Decimal, Decimal]:
    """Return (hourly, yearly) for an amount in hour/week/biweekly/month/year."""
    amount = money(amount)
    unit = (unit or "").lower()
    if unit in ("hour", "hourly"):
        return amount, (amount * HOURS_PER_YEAR).quantize(CENT, rounding=ROUND_HALF_UP)
    if unit in PERIODS:
        yearly = amount * PERIODS[unit]
        return (yearly / HOURS_PER_YEAR).quantize(CENT, rounding=ROUND_HALF_UP), yearly
    raise WageError(f'Unknown wage unit "{unit}". Use hour, week, biweekly, month or year.', "unit")


def check_offered(offered, unit: str, pw: Prevailing) -> dict:
    """The offered wage passes only if it is at or above the prevailing wage, in the offered unit."""
    hourly, yearly = annualize(offered, unit)
    if unit.lower() in ("hour", "hourly"):
        ok, short = hourly >= pw.hourly, max(Decimal(0), pw.hourly - hourly)
    else:
        ok, short = yearly >= pw.yearly, max(Decimal(0), pw.yearly - yearly)
    return {"passes": ok, "offered_hourly": hourly, "offered_yearly": yearly,
            "prevailing_hourly": pw.hourly, "prevailing_yearly": pw.yearly, "short": short}


def level_reached(offered, unit: str, **where) -> str | None:
    """Highest wage level whose prevailing wage the offered wage meets (None if below Level I)."""
    best = None
    for lv in LEVELS:
        if check_offered(offered, unit, prevailing_wage(level=lv, **where))["passes"]:
            best = lv
    return best
