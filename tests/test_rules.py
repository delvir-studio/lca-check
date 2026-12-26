import json
from decimal import Decimal
from pathlib import Path

import pytest

from lcacheck import extraction, rules, wages

FIX = sorted((Path(__file__).parents[1] / "fixtures").glob("lca-*.json"))
D = Decimal


def load(i):
    return json.loads((Path(__file__).parents[1] / "fixtures" / f"lca-0{i}.json").read_text())


def base(**kw):
    e = dict(load(1)["extracted"]); e.update(kw); return e


# --- wage lookup
def test_soc_code_forms():
    assert wages.soc_code("151252") == "15-1252" and wages.soc_code("15-1252.00") == "15-1252"
    assert wages.soc_code("nope") is None


def test_prevailing_hourly_table():
    pw = wages.prevailing_wage("15-1252", "I", state="MD", place="Baltimore County")
    assert (pw.hourly, pw.yearly, pw.kind) == (D("44.93"), D("93454.40"), "hourly")


def test_area_by_msa_name_and_code():
    a = wages.resolve_area("MD", "Baltimore-Columbia-Towson, MD")
    b = wages.resolve_area(None, None, "12580")
    assert a[0] == b[0] == "12580"


def test_unknown_inputs_raise():
    for kw in (dict(soc="x", level="I"), dict(soc="15-1252", level="V"), dict(soc="15-1252", level="I", state="ZZ", place="x"),
               dict(soc="15-1252", level="I", state="MD", place="Nowhere County")):
        with pytest.raises(wages.WageError):
            wages.prevailing_wage(kw.pop("soc"), kw.pop("level"), **kw)


def test_annual_wage_label_converted_to_hourly():
    pw = wages.prevailing_wage("11-9032", "I", area="48260")
    assert pw.kind == "yearly" and pw.yearly == D("63590.00") and pw.hourly == (D("63590") / 2080).quantize(D("0.01"))


def test_annualize_units():
    assert wages.annualize(50, "hour")[1] == D("104000.00")
    assert wages.annualize(10000, "month")[1] == D("120000.00")
    assert wages.annualize(2000, "biweekly")[1] == D("52000.00")
    assert wages.annualize(1000, "week")[1] == D("52000.00")
    with pytest.raises(wages.WageError):
        wages.annualize(1, "decade")


def test_at_or_above_passes_and_one_cent_below_fails():
    pw = wages.prevailing_wage("15-1252", "I", state="MD", place="Baltimore County")
    assert wages.check_offered("44.93", "hour", pw)["passes"]
    assert not wages.check_offered("44.92", "hour", pw)["passes"]
    assert wages.check_offered("93454.40", "year", pw)["passes"]
    assert not wages.check_offered("93454.39", "year", pw)["passes"]


def test_unit_mix_up_hour_vs_year():
    pw = wages.prevailing_wage("15-1252", "II", state="MD", place="Montgomery County")
    assert not wages.check_offered(61.27, "hour", pw)["passes"]
    assert wages.check_offered("10621.86", "month", pw)["passes"] is False  # x12 = 127462.32, short
    assert wages.check_offered("10621.87", "month", pw)["passes"]


def test_level_reached():
    where = dict(soc="15-1252", state="MD", place="Baltimore County")
    assert wages.level_reached(60, "hour", **where) == "II"
    assert wages.level_reached(10, "hour", **where) is None


# --- fixtures
@pytest.mark.parametrize("path", FIX, ids=[p.stem for p in FIX])
def test_fixture_expected(path):
    f = json.loads(path.read_text()); r = rules.check(f["extracted"]); e = f["expected"]
    assert r.codes == e["flags"]
    if e.get("prevailing_yearly"):
        assert r.prevailing["yearly"] == e["prevailing_yearly"]
    if e.get("prevailing_hourly"):
        assert r.prevailing["hourly"] == e["prevailing_hourly"]
    if e["passes"] is not None:
        assert r.wage["passes"] is e["passes"]


def test_exactly_three_fixtures_flagged():
    assert len(FIX) == 8
    assert sum(rules.check(json.loads(p.read_text())["extracted"]).flagged for p in FIX) == 3


# --- rules
def test_below_floor_flag():
    assert "BELOW_FLOOR" in rules.check(base(offered_wage=100000)).codes


def test_missing_worksite():
    assert "MISSING_WORKSITE" in rules.check(base(worksite_county=None)).codes
    assert "MISSING_WORKSITE" not in rules.check(base(worksite_county=None, worksite_area="47900")).codes


def test_level_mismatch_both_directions():
    assert "LEVEL_MISMATCH" in rules.check(base(job_title="Senior Software Developer", wage_level="I", offered_wage=200000)).codes
    assert "LEVEL_MISMATCH" in rules.check(base(job_title="Junior Software Developer", wage_level="IV", offered_wage=200000)).codes
    assert "LEVEL_MISMATCH" not in rules.check(base(job_title="Senior Software Developer", wage_level="III", offered_wage=200000)).codes


def test_missing_required_field_and_bad_level():
    assert "MISSING_FIELD" in rules.check(base(job_title=None)).codes
    assert "BAD_LEVEL" in rules.check(base(wage_level="V")).codes


def test_bad_soc_and_unknown_county():
    assert "BAD_SOC" in rules.check(base(soc_code="abc")).codes
    assert "UNKNOWN_AREA" in rules.check(base(worksite_county="Atlantis County")).codes


def test_soc_without_wage_in_area_is_warning():
    r = rules.check(base(soc_code="99-9999"))
    assert "WAGE_UNAVAILABLE" in r.codes and r.flags[-1].severity == "warning"


def test_period_rules():
    assert "PERIOD_INVERTED" in rules.check(base(begin_date="2027-02-01", end_date="2027-01-01")).codes
    assert "PERIOD_TOO_LONG" in rules.check(base(begin_date="2027-01-04", end_date="2030-01-04")).codes
    assert "PERIOD_TOO_LONG" not in rules.check(base(begin_date="2027-01-04", end_date="2030-01-03")).codes


def test_filed_too_early_and_wage_year():
    assert "FILED_TOO_EARLY" in rules.check(base(filing_date="2026-07-02", begin_date="2027-02-01", end_date="2029-12-31")).codes
    assert "FILING_OUTSIDE_WAGE_YEAR" in rules.check(base(filing_date="2025-12-01")).codes
    assert "FILING_OUTSIDE_WAGE_YEAR" not in rules.check(base()).codes


def test_posting_rules():
    assert "POSTING_TOO_SHORT" in rules.check(base(notice_start="2026-09-14", notice_end="2026-09-16")).codes
    assert "POSTING_OUT_OF_WINDOW" in rules.check(base(notice_start="2026-07-01", notice_end="2026-07-20")).codes
    assert rules.business_days(__import__("datetime").date(2026, 9, 7), __import__("datetime").date(2026, 9, 18)) == 10


def test_acwia_table_used_for_higher_ed():
    assert rules.check(load(4)["extracted"]).prevailing["table"] == "acwia"


# --- extraction
def test_fixture_extractor_runs_without_key(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    e = extraction.FixtureExtractor().extract("lca-06.pdf")
    assert e["soc_code"] == "13-2011"


def test_token_factory_needs_env_key(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    with pytest.raises(extraction.MissingKey):
        extraction.TokenFactoryExtractor()
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    ex = extraction.TokenFactoryExtractor()
    body = ex.request_body(b"x")
    assert body["model"] == "nvidia/Nemotron-3.5-Super-VL" and ex.base_url.startswith("https://api.tokenfactory.nebius.com")


def test_no_hardcoded_key_in_source():
    src = (Path(extraction.__file__)).read_text()
    assert "NEBIUS_API_KEY" in src and "Bearer sk" not in src


def test_parse_model_json_keeps_known_fields_only():
    out = extraction.parse_model_json('Sure:\n```json\n{"soc_code":"15-1252","evil":1}\n```')
    assert out["soc_code"] == "15-1252" and "evil" not in out and set(out) == set(extraction.FIELDS)


# --- no filing date: does the start date fit the loaded wage year (2026-07-01 to 2027-06-30)?

@pytest.mark.parametrize("begin, warns", [
    ("2020-10-05", True),
    ("2026-06-30", True),   # one day before the wage year
    ("2026-07-01", False),  # first day of it
    ("2026-12-01", False),
    ("2027-12-30", False),  # last day + 183: could still be filed on 2027-06-30
    ("2027-12-31", True),   # last day + 184
])
def test_begin_date_against_the_wage_year_when_there_is_no_filing_date(begin, warns):
    codes = rules.check(base(filing_date=None, begin_date=begin, end_date=begin)).codes
    assert ("BEGIN_OUTSIDE_WAGE_YEAR" in codes) is warns


def test_filing_date_governs_and_a_missing_begin_date_is_quiet():
    old = rules.check(base(filing_date="2020-09-01", begin_date="2020-10-05", end_date="2023-10-04")).codes
    assert "FILING_OUTSIDE_WAGE_YEAR" in old and "BEGIN_OUTSIDE_WAGE_YEAR" not in old
    assert "BEGIN_OUTSIDE_WAGE_YEAR" not in rules.check(base(filing_date="2026-09-16", begin_date="2028-03-01")).codes
    assert "BEGIN_OUTSIDE_WAGE_YEAR" not in rules.check(base(filing_date=None, begin_date=None)).codes
