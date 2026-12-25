"""Prevailing wage look-ups over the DOL OFLC wage shards in data/.

Adapted from our earlier Wage Floor project (wage-data.js). Wage year July 2026
to June 2027. Data source: https://flag.dol.gov/wage-data/wage-data-downloads
"""
from __future__ import annotations

import json
import re
import unicodedata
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

    def __init__(self, reason: str, field: str | None = None, candidates: tuple[str, ...] = ()):
        super().__init__(reason)
        self.reason = reason
        self.field = field
        self.candidates = candidates  # set when a place name fits more than one place in the state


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


# Words that say what kind of place a name is, longest first. "co" is the short form of County.
PLACE_KINDS = (("city and borough", "county"), ("city and county", "county"), ("planning region", "county"), ("census area", "county"),
               ("municipality", "county"), ("municipio", "county"), ("borough", "county"), ("parish", "county"),
               ("county", "county"), ("co", "county"), ("city", "city"))


def _place_words(text) -> str:
    """Lower case, no accents or punctuation, one spelling for Saint, Sainte and &."""
    t = unicodedata.normalize("NFKD", str(text)).lower()
    t = "".join(c for c in t if not unicodedata.combining(c) and c not in "'\u2018\u2019\u02bc`\u00b4")
    words = re.sub(r"[^a-z0-9]+", " ", t.replace("&", " and ")).split()
    return " ".join({"saint": "st", "sainte": "ste"}.get(w, w) for w in words)


def _split_kind(words: str) -> tuple[str, str | None]:
    """'baltimore city' or 'city of baltimore' -> ('baltimore', 'city'); no kind word -> (words, None)."""
    for word, kind in PLACE_KINDS:
        if words.endswith(f" {word}"):
            return words[:-len(word) - 1], kind
        if words.startswith(f"{word} of "):
            return words[len(word) + 4:], kind
    return words, None


@lru_cache(maxsize=None)
def _place_index(state: str) -> tuple[tuple[str, str, str, str | None], ...]:
    """(name, whole name, name without its kind, kind) for each place, spaces removed so De Kalb matches DeKalb."""
    out = []
    for name, _ in _load(f"geo/{state}.json")["places"]:
        whole = _place_words(name)
        # Carson City, NV is a full name; an independent city is written with a small "city".
        base, kind = (whole, None) if name.endswith(" City") else _split_kind(whole)
        out.append((name, whole.replace(" ", ""), base.replace(" ", ""), kind))
    return tuple(out)


@lru_cache(maxsize=None)
def _title_cities(state: str) -> dict[str, tuple[str, ...]]:
    """City name -> codes of the areas whose title names it. "Houston-Pasadena-The Woodlands, TX" names three."""
    out: dict[str, set[str]] = {}
    for code, title in _load(f"geo/{state}.json")["areas"].items():
        cities, comma, _ = title.rpartition(",")
        if not comma:  # "Kansas nonmetropolitan area" names no city
            continue
        parts = [p for p in re.split(r"[-/]+", cities) if p]
        for i in range(len(parts)):  # joined runs too: Winston-Salem is one city
            for j in range(i + 1, len(parts) + 1):
                words = re.sub(r"^urban | town$", "", _place_words(" ".join(parts[i:j])))
                out.setdefault(words.replace(" ", ""), set()).add(code)
    return {city: tuple(sorted(codes)) for city, codes in out.items()}


def _match(state: str, place: str) -> tuple[list[str], bool]:
    """(every place in the state that this name can mean, whether a single match is certain).

    A county and a city never stand in for each other. A bare name that is also a city named in another area's
    title ("Houston" in Texas) returns that title too. "Marion, AR" is how a city is written, so it is not certain.
    """
    head, comma, tail = place.rpartition(",")
    with_state = bool(comma) and _place_words(tail).replace(" ", "") in (
        state.lower(), _place_words(state_names()[state]).replace(" ", ""))
    if with_state:
        place = head
        head, comma, tail = place.rpartition(",")
    if comma and _place_words(tail).removesuffix(" of") in {word for word, _ in PLACE_KINDS} and _place_words(tail).endswith(" of"):
        place = f"{tail} {head}"  # "Fairfax, City of"
    whole = _place_words(place)
    base, kind = _split_kind(whole)
    whole, base = whole.replace(" ", ""), base.replace(" ", "")
    if not whole:
        return [], False
    index = _place_index(state)
    exact = [name for name, full, _, _ in index if full == whole]
    if exact:
        return exact, True
    named = [name for name, _, b, k in index if kind and b == base and k in (kind, None)]
    bare = [name for name, _, b, _ in index if b == whole and name not in named]
    if bare:
        geo = _load(f"geo/{state}.json")
        codes = {code for name, code in geo["places"] if name in bare}
        bare += [geo["areas"][c] for c in _title_cities(state).get(whole, ()) if c not in codes]
    return named + bare, not (bare and with_state)


def match_places(state: str, place: str) -> list[str]:
    return _match(state, place)[0]


@lru_cache(maxsize=None)
def state_names() -> dict[str, str]:
    return dict(_load("states.json")["states"])


# A name right before one of these is a street or a county, not the city. "ct" is left out: it is also Connecticut.
NOT_A_CITY = {"st", "street", "ave", "avenue", "rd", "road", "blvd", "boulevard", "dr", "drive", "ln", "lane", "way", "pkwy", "parkway",
              "hwy", "highway", "court", "pl", "place", "sq", "square", "cir", "circle", "ter", "terrace", "pike", "trail",
              "county", "co", "parish", "borough"}


def _names_city(address, name: str) -> bool:
    """True if the address holds this name (lower case, no spaces) anywhere but in a street or county name. Doubt counts as true."""
    for part in re.split(r"[,;\n]", str(address or "")):
        words = _place_words(part).split()
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                if "".join(words[i:j]) == name and (j == len(words) or words[j] not in NOT_A_CITY):
                    return True
    return False


def resolve_area(state: str | None, place: str | None, area: str | None = None, address: str | None = None) -> tuple[str, str]:
    """Return (area_code, area_name) from an explicit area code or a state + county/city/MSA."""
    if area:
        area = str(area).strip()
        if not (DATA / "wages" / f"{area}.json").exists():
            raise WageError(f"Unknown OFLC area code {area}.", "area")
        return area, _load(f"wages/{area}.json")["areaName"]
    return resolve_place(state, place, address)[:2]


def resolve_place(state: str | None, place: str | None, address: str | None = None) -> tuple[str, str, str]:
    """(area_code, area_name, the name in the tables that this place text means). A WageError if that is not certain.

    address: the worksite address from the filing. A county printed without "County" that is also the city there
    may be the city by mistake (Decatur, GA is not in Decatur County), so it has to be entered in full, unless an area
    title shows that the city and the county share one wage area (Denver).
    """
    if not state or not place:
        raise WageError("Need a state and county (or an OFLC area code).", "worksite")
    state, place = state.strip().upper(), str(place)
    if state not in state_names():
        raise WageError(f"No wage data for state {state}.", "worksite")
    geo, want, found, certain = _load(f"geo/{state}.json"), _place_words(place).replace(" ", ""), [], False
    if not re.search(r"[^\w\s.,'\u2018\u2019\u02bc`\u00b4&()/\u2010-\u2014\x81-]|_", place):  # "Kent?" is not a clean read; \x81 is in a table title
        for code, name in geo["areas"].items():  # a full area title always means that area
            if want and _place_words(name).replace(" ", "") == want:
                return code, name, name
        found, certain = _match(state, place)
    if len(found) == 1 and certain:
        _, full, base, kind = next(p for p in _place_index(state) if p[0] == found[0])
        code = dict(geo["places"])[found[0]]
        if kind == "county" and want == base != full and _title_cities(state).get(base) != (code,) and _names_city(address, base):
            raise WageError(f'"{place}" is also in the worksite address, so it may be the city. If the county is {found[0]}, enter that name.',
                            "worksite", tuple(found))
        return code, geo["areas"].get(code, _load(f"wages/{code}.json")["areaName"]), found[0]
    if len(found) == 1:
        raise WageError(f'"{place}" may be a city. If you mean {found[0]}, enter that name.', "worksite", tuple(found))
    if found:
        raise WageError(f'"{place}" could be {" or ".join(found)}. Pick one.', "worksite", tuple(found))
    raise WageError(f'"{place}" is not a known county or area in {state}.', "worksite")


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


def prevailing_wage(soc, level, *, state=None, place=None, area=None, address=None, table="all_industries") -> Prevailing:
    """Prevailing wage for a SOC code, area and wage level (I to IV)."""
    code = soc_code(soc)
    if not code:
        raise WageError(f'"{soc}" is not a SOC code. Use the form 15-1252.', "soc")
    level = str(level or "").strip().upper()
    if level not in LEVELS:
        raise WageError(f'"{level}" is not a wage level. Use I, II, III or IV.', "level")
    if table not in TABLES:
        raise WageError("Table must be all_industries or acwia.", "table")
    area_code, area_name = resolve_area(state, place, area, address)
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


# Pay outside UNUSUAL is not taken from a scan until the user picks the unit: a yearly salary read as monthly, weekly
# or hourly falls outside. Pay outside ABSURD gets no verdict at all, even when typed in.
UNUSUAL = {"hour": (7, 500), "week": (250, 10_000), "biweekly": (500, 20_000), "month": (1_000, 35_000), "year": (15_000, 1_500_000)}
ABSURD = {"hour": (1, 1_500), "week": (20, 60_000), "biweekly": (40, 120_000), "month": (80, 260_000), "year": (1_000, 3_120_000)}


def pay_fits(amount, unit: str | None, bounds: dict) -> bool:
    low, high = bounds.get(unit, (0, float("inf")))
    return low <= float(amount) <= high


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


FAR_ABOVE, FAR_BELOW = 2, Decimal("0.5")  # times the Level IV wage, times the Level I wage
TYPICAL_TOP = Decimal("1.5")  # times the Level IV wage
NEIGHBOURS = {"week": ("biweekly", "month"), "biweekly": ("week", "month"), "month": ("week", "biweekly", "year"), "year": ("month",)}


def far_from_usual(offered, unit: str, **where) -> str | None:
    """"above" or "below" if the yearly pay is far outside the wages for this job and area, else None."""
    yearly = annualize(offered, unit)[1]
    if yearly > FAR_ABOVE * prevailing_wage(level="IV", **where).yearly:
        return "above"
    return "below" if yearly < FAR_BELOW * prevailing_wage(level="I", **where).yearly else None


def typical_as(offered, unit: str, **where) -> list[str]:
    """The neighbouring pay periods under which this amount would be ordinary pay for this job and area."""
    low, high = prevailing_wage(level="I", **where).yearly, TYPICAL_TOP * prevailing_wage(level="IV", **where).yearly
    return [u for u in NEIGHBOURS.get(unit, ()) if low <= annualize(offered, u)[1] <= high]


def level_reached(offered, unit: str, **where) -> str | None:
    """Highest wage level whose prevailing wage the offered wage meets (None if below Level I)."""
    best = None
    for lv in LEVELS:
        if check_offered(offered, unit, prevailing_wage(level=lv, **where))["passes"]:
            best = lv
    return best
