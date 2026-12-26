"""Plain-language fixes, rule citations, severity order and the public access file checklist."""
from __future__ import annotations

from . import wages

# Order inside a severity: the problems that stop a filing first.
ORDER = ("BELOW_FLOOR", "PAY_UNLIKELY", "MISSING_WORKSITE", "AMBIGUOUS_AREA", "UNKNOWN_AREA", "BAD_SOC", "BAD_LEVEL", "MISSING_FIELD",
         "PERIOD_INVERTED", "PERIOD_TOO_LONG", "FILED_TOO_EARLY", "POSTING_TOO_SHORT", "PAY_UNUSUAL", "WAGE_UNAVAILABLE",
         "LEVEL_MISMATCH", "POSTING_OUT_OF_WINDOW", "FILING_OUTSIDE_WAGE_YEAR", "BEGIN_OUTSIDE_WAGE_YEAR",
         "PAGES_LEFT_OUT")
SEVERITY_RANK = {"error": 0, "warning": 1}
# Either code means the loaded floor may not be the one that applied to the filing.
OTHER_YEAR_CODES = ("FILING_OUTSIDE_WAGE_YEAR", "BEGIN_OUTSIDE_WAGE_YEAR")

FIXES = {
    "BELOW_FLOOR": ("Pay is below the floor", "Raise the offered wage to at least the prevailing wage. Or check that the job code, county and level are right.", "20 CFR 655.731(a)"),
    "PAY_UNLIKELY": ("Check the wage and its unit", "Fix the offered wage, or pick the pay period that goes with it. Then check again.", "20 CFR 655.731(a)"),
    "PAY_UNUSUAL": ("Pay is far outside the usual range", "Check the amount and the pay period. If both are right, you can leave them.", "20 CFR 655.731(a)"),
    "MISSING_WORKSITE": ("Worksite is missing", "Add the state and county where the work happens. The wage depends on the place.", "20 CFR 655.731(a)(2)"),
    "UNKNOWN_AREA": ("County not found", "Check the county name. Pick it from the list so it matches the wage tables.", "20 CFR 655.731(a)(2)"),
    "AMBIGUOUS_AREA": ("Pick one place", "That name can mean more than one place. Pick the right one in the County field, then check again.", "20 CFR 655.731(a)(2)"),
    "BAD_SOC": ("Job code is not valid", "Use a six-digit job code like 15-1252. You can look it up on O*NET.", "20 CFR 655.731(a)(2)"),
    "BAD_LEVEL": ("Wage level is not valid", "Pick Level I, II, III or IV.", "20 CFR 655.731(a)(2)"),
    "MISSING_FIELD": ("A field is empty", "Find this field on the form and fill it in. The check needs it.", "Form ETA-9035"),
    "PERIOD_INVERTED": ("Dates are in the wrong order", "Fix the dates. The end date must come after the begin date.", "Form ETA-9035, section B"),
    "PERIOD_TOO_LONG": ("Job period is too long", "Shorten the period to three years or less.", "20 CFR 655.750(a)"),
    "FILED_TOO_EARLY": ("Filed too early", "File no more than six months before the job starts.", "20 CFR 655.730(b)"),
    "POSTING_TOO_SHORT": ("Notice was not up long enough", "Post the notice for 10 business days in a row, in two places workers can see.", "20 CFR 655.734(a)(1)(ii)"),
    "WAGE_UNAVAILABLE": ("No set wage in the tables", "The tables have no set wage for this job here. Ask DOL for one with Form ETA-9141.", "20 CFR 655.731(a)(2)"),
    "LEVEL_MISMATCH": ("Level may not fit the title", "Make sure the level fits the job's duties and skills. A senior title usually needs a higher level.", "DOL prevailing wage guidance"),
    "POSTING_OUT_OF_WINDOW": ("Notice date is outside the window", "Post the notice on or within the 30 days before you file.", "20 CFR 655.734(a)(1)(ii)"),
    "FILING_OUTSIDE_WAGE_YEAR": ("Filing date is outside this wage year", "These tables cover July 1, 2026 to June 30, 2027. For another date, check the tables in force then.", "20 CFR 655.731(a)(2)"),
    "BEGIN_OUTSIDE_WAGE_YEAR": ("Start date is outside this wage year", "Check the wage table in force on the filing date.", "20 CFR 655.731(a)(2)"),
    "PAGES_LEFT_OUT": ("Some pages were not read", "Compare the details with the pages we did not read. Or add a file with only the form's own pages.", "Form ETA-9035"),
}


def ranked(flags: list[dict]) -> list[dict]:
    """Errors before warnings; inside each, the order above. Adds title, fix and rule."""
    out = []
    for f in flags:
        title, fix, rule = FIXES.get(f["code"], ("Check this item", "Review this part of the filing.", "Form ETA-9035"))
        out.append({**f, "title": title, "fix": fix, "rule": rule})
    pos = {c: i for i, c in enumerate(ORDER)}
    return sorted(out, key=lambda f: (SEVERITY_RANK.get(f["severity"], 2), pos.get(f["code"], 99)))


def source_line(prevailing: dict | None) -> dict:
    """Where every number comes from: table, wage year, effective period and the download page."""
    m = wages.meta()
    table = (prevailing or {}).get("table", "all_industries")
    name = m["tables"]["acwia" if table == "acwia" else "allIndustries"]["name"]
    return {"publisher": "U.S. Department of Labor, Office of Foreign Labor Certification (OFLC)",
            "table": name, "wageYear": m["wageYear"], "effectiveFrom": m["effectiveFrom"],
            "effectiveTo": m["effectiveTo"], "url": m["sourcePage"], "hoursPerYear": m["hoursPerYear"]}


PAF_ITEMS = (
    ("lca", "A copy of the certified LCA (Form ETA-9035 or 9035E)", "20 CFR 655.760(a)(1)", True),
    ("wage_rate", "The wage rate you will pay the H-1B worker", "20 CFR 655.760(a)(2)", True),
    ("actual_wage", "How you set the actual wage: a short memo on your pay system", "20 CFR 655.760(a)(3)", True),
    ("prevailing", "The source of the prevailing wage you used", "20 CFR 655.760(a)(4)", True),
    ("notice", "Proof of notice: the posted notice with dates and places, or the union notice", "20 CFR 655.760(a)(5)", True),
    ("benefits", "A summary of the benefits you offer U.S. and H-1B workers", "20 CFR 655.760(a)(6)", True),
    ("successor", "If your company changed owners or structure: the successor statement", "20 CFR 655.760(a)(7)", False),
    ("dependent", "If you are H-1B dependent or a willful violator: your employer-group list, exempt-worker list and recruitment summary", "20 CFR 655.760(a)(8)-(10)", False),
)


def paf_checklist(fields: dict, check: dict) -> list[dict]:
    """Each required item, with what this check already filled in for you."""
    pw, wage = check.get("prevailing"), check.get("wage")
    src = source_line(pw)
    if any(f["code"] in OTHER_YEAR_CODES for f in check["flags"]):
        pw = None  # the figure is from the loaded table, not from this filing, and may be the wrong year's
    filled = {
        "lca": "You have this: it is the filing you checked." if fields.get("employer") else None,
        "wage_rate": (f"{_usd(fields['offered_wage'])} per {fields.get('wage_unit')}"
                      + (f" ({_usd(wage['offered_yearly'])} a year)" if wage else "")) if fields.get("offered_wage") else None,
        "prevailing": (f"{_usd(pw['yearly'])} a year ({_usd(pw['hourly'])} an hour), Level {pw['level']}, "
                       f"{pw['area_name']}, {src['table']} table, wage year {src['wageYear']}. In the wage memo.") if pw else None,
        "notice": (f"Posted {fields['notice_start']} to {fields['notice_end']}. Add a copy of the notice and where it hung."
                   if fields.get("notice_start") and fields.get("notice_end") else None),
    }
    return [{"id": i, "item": text, "rule": rule, "required": req, "filled": filled.get(i)}
            for i, text, rule, req in PAF_ITEMS]


def _usd(value) -> str:
    v = float(value)
    return f"${v:,.2f}" if v != int(v) else f"${int(v):,}"
