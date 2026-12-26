"""The checks: wage floor, level fit, worksite, dates."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from . import wages

MAX_PERIOD_YEARS = 3
MIN_POSTING_BUSINESS_DAYS = 10
MAX_FILING_LEAD_DAYS = 183  # an LCA may be filed no earlier than six months before the start date
POSTING_WINDOW_DAYS = 30  # notice goes up on or within 30 days before filing

# Title words and the lowest / highest level they fit. Heuristic, reported as a warning.
MIN_LEVEL_WORDS = {"principal": 3, "director": 3, "head": 3, "chief": 3, "staff": 2, "senior": 2, "sr": 2, "lead": 2, "manager": 2}
MAX_LEVEL_WORDS = {"intern": 1, "junior": 2, "jr": 2, "entry": 1, "trainee": 1, "associate": 2, "assistant": 2}
PAY_WORDS = {"week": "weekly", "biweekly": "two-week", "month": "monthly", "year": "yearly"}
LEVEL_NUM = {"I": 1, "II": 2, "III": 3, "IV": 4}

REQUIRED = ("employer", "job_title", "soc_code", "wage_level", "offered_wage", "wage_unit", "begin_date", "end_date")


@dataclass
class Flag:
    code: str
    severity: str  # error | warning
    message: str


@dataclass
class Result:
    flags: list[Flag] = field(default_factory=list)
    prevailing: dict | None = None
    wage: dict | None = None

    @property
    def codes(self) -> list[str]:
        return [f.code for f in self.flags]

    @property
    def flagged(self) -> bool:
        return bool(self.flags)

    def to_dict(self) -> dict:
        return {"flags": [asdict(f) for f in self.flags], "prevailing": self.prevailing, "wage": self.wage}


def _date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def business_days(start: date, end: date) -> int:
    """Weekdays from start to end inclusive. Holidays are not subtracted."""
    n, d = 0, start
    while d <= end:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return n


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


def level_fit(title: str, level: str) -> str | None:
    """A message if the title's seniority words do not fit the stated level, else None."""
    words = set(re.findall(r"[a-z]+", (title or "").lower()))
    n = LEVEL_NUM.get(level)
    if not n:
        return None
    for w, lo in MIN_LEVEL_WORDS.items():
        if w in words and n < lo:
            return f'Title says "{w}" but the stated wage level is {level}; a {w} role usually fits Level {["", "I", "II", "III", "IV"][lo]} or higher.'
    for w, hi in MAX_LEVEL_WORDS.items():
        if w in words and n > hi:
            return f'Title says "{w}" but the stated wage level is {level}; an entry-type role usually fits Level {["", "I", "II", "III", "IV"][hi]} or lower.'
    return None


def pay_where(lca: dict) -> dict:
    """The look-up arguments for this filing's job and place."""
    return {"soc": lca.get("soc_code"), "state": lca.get("worksite_state"), "place": lca.get("worksite_county"), "area": lca.get("worksite_area"),
            "address": lca.get("worksite_address"), "table": "acwia" if lca.get("employer_type") == "higher_ed" else "all_industries"}


def check(lca: dict) -> Result:
    """Run every rule over one extracted LCA (a dict of the fields in extraction.FIELDS)."""
    r = Result()
    add = lambda code, sev, msg: r.flags.append(Flag(code, sev, msg))

    for name in REQUIRED:
        if lca.get(name) in (None, ""):
            add("MISSING_FIELD", "error", f"Field not found on the filing: {name}.")

    state, place, area = lca.get("worksite_state"), lca.get("worksite_county"), lca.get("worksite_area")
    if not (area or (state and place)):
        add("MISSING_WORKSITE", "error", "No worksite state and county on the filing; the wage area cannot be set.")

    # Wage floor
    pay, unit = lca.get("offered_wage"), lca.get("wage_unit")
    pay_ok = pay in (None, "") or wages.pay_fits(pay, unit, wages.ABSURD)
    if not pay_ok:
        add("PAY_UNLIKELY", "error", f"{pay} per {unit} does not look right, so we did not compare it with the floor.")
    level = str(lca.get("wage_level") or "").upper()
    if level and level not in LEVEL_NUM:
        add("BAD_LEVEL", "error", f'"{level}" is not a wage level (I, II, III or IV).')
    elif lca.get("soc_code") and lca.get("offered_wage") not in (None, "") and lca.get("wage_unit") and level:
        if not wages.soc_code(lca["soc_code"]):
            add("BAD_SOC", "error", f'"{lca["soc_code"]}" is not a SOC code.')
        elif pay_ok and (area or (state and place)):
            where = pay_where(lca)
            try:
                pw = wages.prevailing_wage(level=level, **where)
                res = wages.check_offered(lca["offered_wage"], lca["wage_unit"], pw)
                r.prevailing = {"soc": pw.soc, "area": pw.area, "area_name": pw.area_name, "level": pw.level,
                                "table": where["table"], "hourly": str(pw.hourly), "yearly": str(pw.yearly), "wage_year": pw.wage_year}
                r.wage = {k: (str(v) if not isinstance(v, bool) else v) for k, v in res.items()}
                if not res["passes"]:
                    unit = "hour" if str(lca["wage_unit"]).lower().startswith("hour") else "year"
                    pwv = pw.hourly if unit == "hour" else pw.yearly
                    add("BELOW_FLOOR", "error",
                        f"Offered {lca['offered_wage']} per {lca['wage_unit']} is below the Level {level} prevailing wage "
                        f"of {pwv} per {unit} in {pw.area_name}; short by {res['short']} per {unit}.")
                if far := wages.far_from_usual(pay, lca["wage_unit"], **where):
                    msg = f"This pay is far {far} the usual range for this job and place."
                    if far == "above" and (units := wages.typical_as(pay, lca["wage_unit"], **where)):
                        msg += f" This amount would be typical as {' or '.join(PAY_WORDS[u] for u in units)} pay. Check the pay period."
                    add("PAY_UNUSUAL", "warning", msg)
            except wages.WageError as e:
                code = "AMBIGUOUS_AREA" if e.candidates else "UNKNOWN_AREA" if e.field == "worksite" else "WAGE_UNAVAILABLE"
                add(code, "warning" if code == "WAGE_UNAVAILABLE" else "error", e.reason)

    # Level fit
    msg = level_fit(lca.get("job_title"), level)
    if msg:
        add("LEVEL_MISMATCH", "warning", msg)

    # Dates
    begin, end, filed = _date(lca.get("begin_date")), _date(lca.get("end_date")), _date(lca.get("filing_date"))
    if begin and end:
        if end < begin:
            add("PERIOD_INVERTED", "error", "End date is before the begin date.")
        elif end > _add_years(begin, MAX_PERIOD_YEARS) - timedelta(days=1):
            add("PERIOD_TOO_LONG", "error", f"Employment period is longer than {MAX_PERIOD_YEARS} years.")
    if begin and filed and (begin - filed).days > MAX_FILING_LEAD_DAYS:
        add("FILED_TOO_EARLY", "error", "Filed more than six months before the begin date.")
    if filed:
        m = wages.meta()
        if not (m["effectiveFrom"] <= filed.isoformat() <= m["effectiveTo"]):
            add("FILING_OUTSIDE_WAGE_YEAR", "warning",
                f"Filing date is outside the loaded wage year {m['wageYear']} ({_long(m['effectiveFrom'])} to {_long(m['effectiveTo'])}).")
    elif begin:  # no filing date: it was filed at some point in the six months up to the start date
        m = wages.meta()
        if (begin.isoformat() < m["effectiveFrom"]
                or (begin - date.fromisoformat(m["effectiveTo"])).days > MAX_FILING_LEAD_DAYS):
            add("BEGIN_OUTSIDE_WAGE_YEAR", "warning",
                f"The start date is outside the wage year loaded ({m['wageYear']}, {_long(m['effectiveFrom'])} to {_long(m['effectiveTo'])}). "
                "The floor shown is for that year. It may not be the floor that applied to this filing.")
    ps, pe = _date(lca.get("notice_start")), _date(lca.get("notice_end"))
    if ps and pe:
        if business_days(ps, pe) < MIN_POSTING_BUSINESS_DAYS:
            add("POSTING_TOO_SHORT", "error", f"Notice posted {business_days(ps, pe)} business days; 10 are required.")
        if filed and not (filed - timedelta(days=POSTING_WINDOW_DAYS) <= ps <= filed):
            add("POSTING_OUT_OF_WINDOW", "warning", "Notice should go up on or within 30 days before the filing date.")
    return r


def _long(iso: str) -> str:
    """2026-07-01 -> July 1, 2026, as the page writes dates."""
    d = date.fromisoformat(iso)
    return f"{d:%B} {d.day}, {d.year}"
