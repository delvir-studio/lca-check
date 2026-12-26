"""County names, printed formats, page counts and misbehaving replies."""
import base64
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import pictures
from lcacheck import advice, extraction, limits, rules, wages, web

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mock_tf  # noqa: E402

REPLY = json.loads((ROOT / "tests/e2e/mock-reply.json").read_text())
FIX = json.loads((ROOT / "fixtures/lca-01.json").read_text())["extracted"]
PNG = pictures.png(400, 520)
PAGE = {"mime": "image/png", "data": base64.b64encode(PNG).decode()}


def post(path, body, ip="198.51.100.7"):
    status, headers, out = web.handle("POST", path, {}, json.dumps(body).encode(), ip)
    return status, json.loads(out) if "json" in headers["Content-Type"] else out


# --- 1. counties
@pytest.mark.parametrize("state,typed,name", [
    ("MD", "Montgomery", "Montgomery County"), ("MD", "MONTGOMERY COUNTY", "Montgomery County"),
    ("MD", " montgomery   co. ", "Montgomery County"), ("MD", "Montgomery Co", "Montgomery County"),
    ("MD", "County of Montgomery", "Montgomery County"), ("MD", "Montgomery County, MD", "Montgomery County"),
    ("MD", "Montgomery Co., Maryland", "Montgomery County"), ("CA", "City and County of San Francisco", "San Francisco County"),
    ("HI", "City and County of Honolulu", "Honolulu County"), ("VA", "Fairfax, City of", "Fairfax city"), ("VA", "Fairfax, City of, VA", "Fairfax city"),
    ("TX", "Houston County", "Houston County"), ("MS", "Jackson Co.", "Jackson County"), ("TX", "County of Austin", "Austin County"), ("TX", "Dallas", "Dallas County"),
    ("MD", "Prince Georges", "Prince George's County"),
    ("MD", "PRINCE GEORGE\u2019S COUNTY", "Prince George's County"), ("MD", "Saint Mary's", "St. Mary's County"),
    ("MD", "St Marys County", "St. Mary's County"), ("MD", "St.Mary's", "St. Mary's County"),
    ("MD", "Baltimore city", "Baltimore city"), ("MD", "BALTIMORE CITY", "Baltimore city"),
    ("MD", "City of Baltimore", "Baltimore city"), ("MD", "Baltimore (City)", "Baltimore city"),
    ("MD", "Baltimore County", "Baltimore County"), ("MD", "Baltimore Co.", "Baltimore County"),
    ("LA", "Orleans", "Orleans Parish"), ("LA", "orleans parish", "Orleans Parish"), ("LA", "Orleans County", "Orleans Parish"),
    ("LA", "Saint John the Baptist", "St. John the Baptist Parish"),
    ("AK", "Denali", "Denali Borough"), ("AK", "Denali Borough", "Denali Borough"),
    ("AK", "Bethel", "Bethel Census Area"), ("AK", "Bethel Census Area", "Bethel Census Area"),
    ("AK", "Anchorage", "Anchorage Municipality"), ("AK", "Municipality of Anchorage", "Anchorage Municipality"),
    ("AK", "Juneau", "Juneau City and Borough"), ("AK", "Matanuska Susitna", "Matanuska-Susitna Borough"),
    ("MO", "Sainte Genevieve", "Ste. Genevieve County"), ("MO", "Ste Genevieve Co.", "Ste. Genevieve County"),
    ("MO", "Saint Louis City", "St. Louis city"), ("IL", "De Kalb", "DeKalb County"),
    ("VA", "Alexandria", "Alexandria city"), ("VA", "James City", "James City County"),
    ("VA", "Charles City County", "Charles City County"), ("NV", "Carson City", "Carson City"),
    ("PR", "San Juan", "San Juan Municipio"), ("PR", "Mayag\u00fcez", "Mayaguez Municipio"), ("VI", "Saint Croix", "ST. CROIX"),
    ("DC", "District of Columbia", "District of Columbia"),
])
def test_county_variants(state, typed, name):
    assert wages.match_places(state, typed) == [name]
    code = dict(wages._load(f"geo/{state}.json")["places"])[name]
    assert wages.resolve_area(state, typed)[0] == wages.resolve_area(state.lower(), name)[0] == code


@pytest.mark.parametrize("state,typed", [
    ("MD", "Baltimore"), ("MD", "baltimore, MD"), ("MO", "St. Louis"), ("MO", "Saint Louis"),
    ("VA", "Richmond"), ("VA", "Fairfax"), ("VA", "Franklin"), ("VA", "Roanoke")])
def test_ambiguous_name_is_never_guessed(state, typed):
    with pytest.raises(wages.WageError) as e:
        wages.resolve_area(state, typed)
    assert len(e.value.candidates) == 2 and all(c in e.value.reason for c in e.value.candidates)
    r = rules.check({**FIX, "worksite_state": state, "worksite_county": typed})
    assert "AMBIGUOUS_AREA" in r.codes and "UNKNOWN_AREA" not in r.codes and r.prevailing is None


@pytest.mark.parametrize("state,typed", [
    ("MD", "Atlantis"), ("MD", "Atlantis County"), ("MD", "Travis County"), ("MD", "Montgomery County, VA"),
    ("MD", "Montgomery city"), ("VA", "Alexandria County"), ("MD", "County"), ("MD", "..."), ("MD", "Mont"), ("MD", ","),
    ("MD", "Kent?"), ("KS", "Wichita, KS?"), ("TX", "City of Houston"), ("ZZ", "Montgomery"), ("../MD", "Montgomery")])
def test_county_not_found(state, typed):
    with pytest.raises(wages.WageError) as e:
        wages.resolve_area(state, typed)
    assert e.value.field == "worksite" and not e.value.candidates


KIND = re.compile(r" (City and Borough|Planning Region|Census Area|Municipality|Municipio|Borough|Parish|County|city)$")


def titles():
    """(state, code, title, every city the title names) straight from the tables."""
    for state in wages.state_names():
        for code, title in wages._load(f"geo/{state}.json")["areas"].items():
            if "," in title:
                parts = [p for p in re.split(r"[-/]+", title.rpartition(",")[0]) if p]
                yield state, code, title, {"-".join(parts[i:j]) for i in range(len(parts)) for j in range(i + 1, len(parts) + 1)}


def test_every_area_title_means_that_area():
    for state in wages.state_names():
        for code, title in wages._load(f"geo/{state}.json")["areas"].items():
            assert wages.resolve_area(state, title) == (code, title)


def test_no_city_named_in_an_area_title_silently_becomes_a_county_elsewhere():
    named, refused = {}, set()
    for state, code, _, cities in titles():
        for city in cities:
            if city.endswith(" County"):  # "Louisville/Jefferson County" names a county, and that is what it means
                continue
            named.setdefault((state, city), set()).add(code)
    for (state, city), codes in named.items():
        for typed in (city, city.upper(), f"{city}, {state}", f"{city}, {wages.state_names()[state]}"):
            try:
                got = wages.resolve_area(state, typed)[0]
            except wages.WageError as e:
                if e.candidates:
                    refused.add((state, city))
                continue
            assert got in codes, (state, typed)
    assert {("TX", "Houston"), ("TX", "Austin"), ("TX", "Tyler"), ("TX", "Sherman"), ("KS", "Wichita"), ("MS", "Jackson"), ("TN", "Jackson"),
            ("TN", "Franklin"), ("NE", "Lincoln"), ("IA", "Des Moines"), ("AR", "Conway"), ("GA", "Macon"), ("NC", "Lenoir"), ("OH", "Ashland"),
            ("OH", "Sandusky"), ("OH", "Warren"), ("MD", "Washington"), ("VA", "Washington")} <= refused


@pytest.mark.parametrize("state,typed,county,title", [
    ("TX", "Houston", "Houston County", "Houston-Pasadena-The Woodlands, TX"), ("TX", "Austin", "Austin County", "Austin-Round Rock-San Marcos, TX"),
    ("KS", "Wichita", "Wichita County", "Wichita, KS"), ("MS", "Jackson", "Jackson County", "Jackson, MS"),
    ("IA", "Des Moines", "Des Moines County", "Des Moines-West Des Moines, IA")])
def test_bare_city_name_offers_the_county_and_the_area(state, typed, county, title):
    with pytest.raises(wages.WageError) as e:
        wages.resolve_area(state, typed)
    assert e.value.candidates == (county, title)
    assert wages.resolve_area(state, county) != wages.resolve_area(state, title)  # each pick works, and they differ


def test_city_comma_state_is_not_taken_as_a_county():
    for state, typed, county in [("AR", "Marion, AR", "Marion County"), ("MD", "Montgomery, Maryland", "Montgomery County")]:
        with pytest.raises(wages.WageError) as e:
            wages.resolve_area(state, typed)
        assert e.value.candidates == (county,)


@pytest.mark.parametrize("state,place,wage", [("TX", "Austin", 112000), ("TX", "Austin, TX", 112000), ("TX", "Houston", 109900), ("KS", "Wichita", 86000)])
def test_a_city_name_from_a_scan_never_passes_on_the_wrong_area(state, place, wage):
    raw = {**FIX, "worksite_state": state, "worksite_county": place, "offered_wage": wage, "wage_unit": "year", "soc_code": "15-1252", "wage_level": "II"}
    f, c = extraction.validate({"fields": {k: {"value": raw.get(k), "confidence": 0.97} for k in extraction.FIELDS}})
    assert "worksite_county" in web._low(f, c)
    j = web.run_check(f)
    assert not j["verdict"]["ok"] and j["wage"] is None and j["flags"][0]["code"] == "AMBIGUOUS_AREA"


def test_every_place_in_the_tables_resolves_with_and_without_its_suffix():
    for state in wages.state_names():
        names = [n for n, _ in wages._load(f"geo/{state}.json")["places"]]
        for name in names:
            bare = KIND.sub("", name)
            same = [n for n in names if KIND.sub("", n) == bare]
            assert wages.match_places(state, name) == [name], (state, name)
            assert [n for n in wages.match_places(state, bare.upper()) if "," not in n] == same, (state, bare)


def test_fixture_counties_resolve_with_and_without_suffix():
    seen = 0
    for path in [*(ROOT / "fixtures").glob("lca-*.json"), *(ROOT / "fixtures/scans").glob("*.expected.json")]:
        d = json.loads(path.read_text())
        f = d.get("extracted") or d["expected"]
        state, county = f.get("worksite_state"), f.get("worksite_county")
        if not (state and county):
            continue
        seen += 1
        code = wages.resolve_area(state, county)[0]
        bare = KIND.sub("", county)
        if len(wages.match_places(state, bare)) > 1:
            assert (state, bare) in {("MD", "Baltimore"), ("VA", "Fairfax")}, path.name
        else:
            assert wages.resolve_area(state, bare)[0] == code, path.name
    assert seen >= 20


def test_check_route_says_pick_one_with_the_names():
    s, j = post("/api/check", {"fields": {**FIX, "worksite_county": "Baltimore"}})
    flag = j["flags"][0]
    assert s == 200 and flag["code"] == "AMBIGUOUS_AREA" and flag["severity"] == "error" and flag["title"] == "Pick one place"
    assert "Baltimore County or Baltimore city" in flag["message"] and j["wage"] is None


# --- 3. formats
OK, BAD = True, False
DATES = [("09/16/2026", "2026-09-16"), ("9/6/2026", "2026-09-06"), ("2026-09-16", "2026-09-16"), ("Sep 16, 2026", "2026-09-16"),
         ("September 16, 2026", "2026-09-16"), ("SEPT. 16, 2026", "2026-09-16"), ("Jan 4 2027", "2027-01-04"), ("May 1, 2027", "2027-05-01"),
         ("03/04/2027", "2027-03-04"), ("02/29/2028", "2028-02-29"), (" 09/16/2026 ", "2026-09-16"),
         ("02/30/2026", None), ("2026-02-30", None), ("Feb 30, 2026", None), ("02/29/2027", None), ("13/01/2026", None), ("16/09/2026", None),
         ("9/16/26", None), ("Sept 16", None), ("Septober 16, 2026", None), ("0026-09-16", None), ("N/A", None), ("__/__/____", None),
         ("09/16/2026 to 09/15/2029", None), ("\u0660\u0669/16/2026", None), (20260916, None)]
STATES = [("MD", "MD"), ("md", "MD"), ("Maryland", "MD"), ("NEW YORK", "NY"), ("N.Y.", "NY"), ("D.C.", "DC"), ("Washington, DC", "DC"),
          ("District of Columbia", "DC"), ("Washington", "WA"), ("West Virginia", "WV"), ("Virginia", "VA"), ("Guam", "GU"), ("Puerto Rico", "PR"),
          ("Virgin Islands", "VI"), ("U.S. Virgin Islands", "VI"), ("XX", None), ("Mary", None), ("Ontario", None), ("MD VA", None), ("MD?", None), ("CA 2", None), ("MD 20850", None), ("VA/MD", None)]
WAGES = [("$130,000.00", 130000), ("130000", 130000), ("130,000", 130000), ("$62.50 per hour", 62.5), ("62.50/hr", 62.5), ("$ 62.50 an hour", 62.5),
         ("$98,500.00 per year", 98500), ("98,500 annually", 98500), ("USD 98,500", 98500), ("43.8300", 43.83), (62.5, 62.5), (130000, 130000),
         ("1,30,000", None), ("130.000", None), ("130.000,00", None), ("$130,000 - $150,000", None), ("$42 per widget", None), ("42 45", None),
         ("-5", None), ("0", None), (0, None), (-1, None), ("abc", None), ("$2,500 per 2 weeks", 2500), ("$9,000 per 4 weeks", None), (True, None), (float("nan"), None), (float("inf"), None), ("99999999", None)]
UNITS = [("Hour", "hour"), ("Hourly", "hour"), ("hr", "hour"), ("per hour", "hour"), ("Year", "year"), ("Annual", "year"), ("Yearly", "year"),
         ("per annum", "year"), ("Bi-Weekly", "biweekly"), ("Biweekly", "biweekly"), ("bi weekly", "biweekly"), ("Week", "week"), ("Weekly", "week"),
         ("Month", "month"), ("Monthly", "month"), ("Semi-Monthly", None), ("Daily", None), ("Hour Week", None), ("?", None), ("2-week", "biweekly"), ("2 wk", "biweekly"), ("per 2 week", "biweekly"), ("per 2 weeks", "biweekly"),
         ("every two weeks", "biweekly"), ("Every 2 Weeks", "biweekly"), ("2 weeks", "biweekly"), ("4 week", None), ("6-month", None), ("1/2 year", None), ("2/week", None),
         (".2 week", None), ("12 week", None), ("2 months", None), ("0.2 week", None), ("week\u00b2", None), ("hour?", None), ("hour/week", None)]
SOCS = [("15-1252", "15-1252"), ("151252", "15-1252"), ("15-1252.00", "15-1252"), ("151252.00", "15-1252"), (151252, "15-1252"),
        ("15\u20131252", "15-1252"), ("15 - 1252", "15-1252"), ("15-125", None), ("15-12521", None), ("Software", None)]
LEVELS = [("I", "I"), ("ii", "II"), ("III", "III"), ("IV", "IV"), ("1", "I"), (2, "II"), ("3", "III"), ("4", "IV"), ("Level II", "II"),
          ("LEVEL 4", "IV"), ("Level II.", "II"), ("Level II?", None), ("Wage Level III", "III"), ("V", None), ("5", None), ("0", None), ("I II", None), ("Level", None)]
CASES = [(k, raw, want) for k, table in (("begin_date", DATES), ("worksite_state", STATES), ("offered_wage", WAGES), ("wage_unit", UNITS),
                                         ("soc_code", SOCS), ("wage_level", LEVELS)) for raw, want in table]


@pytest.mark.parametrize("key,raw,want", CASES, ids=[f"{k}-{r!r}" for k, r, _ in CASES])
def test_formats(key, raw, want):
    f, c = extraction.validate({"fields": {key: {"value": raw, "confidence": 0.9}}})
    assert f[key] == want and c[key] == (0.9 if want is not None else 0.0)


def test_every_state_in_the_tables_reads_by_code_and_name():
    assert len(wages.state_names()) == 54
    for code, name in wages.state_names().items():
        assert extraction._state(code.lower()) == extraction._state(name.upper()) == code


def test_blank_stays_blank_and_non_text_values_are_dropped():
    f, c = extraction.validate({"fields": {"begin_date": {"value": " ", "confidence": 1}, "employer": {"value": ["x"], "confidence": 1}}})
    assert (f["begin_date"], c["begin_date"]) == (None, 1.0) and (f["employer"], c["employer"]) == (None, 0.0)


def scan(**changes):
    raw = {**FIX, **changes}
    return extraction.validate({"fields": {k: {"value": raw.get(k), "confidence": 0.95} for k in extraction.FIELDS}})


def test_unit_printed_with_the_wage_must_agree():
    f, c = scan(offered_wage="$62.50 per hour", wage_unit="Hourly")
    assert (f["wage_unit"], c["wage_unit"]) == ("hour", 0.95)
    f, c = scan(offered_wage="$65,000 per year", wage_unit="hour")
    assert f["offered_wage"] == 65000 and f["wage_unit"] is None and c["wage_unit"] == 0.0 and "wage_unit" in web._low(f, c)
    j = web.run_check(f)
    assert j["wage"] is None and not j["verdict"]["ok"]
    assert web.run_check({**FIX, "offered_wage": "$65,000 per year", "wage_unit": "hour"})["wage"] is None


@pytest.mark.parametrize("wage,unit", [(65000, "hour"), (1501, "hour"), (2500, "hour"), (65000, "week"), (65000, "biweekly"), (65000, "month"),
                                       (62, "year"), (900, "year"), (62, "month"), (62, "week"), (62, "biweekly")])
def test_unusual_pay_from_a_scan_comes_back_without_a_unit(wage, unit):
    f, c = scan(offered_wage=wage, wage_unit=unit)
    assert f["offered_wage"] == wage and f["wage_unit"] is None and {"offered_wage", "wage_unit"} <= set(web._low(f, c))
    j = web.run_check(f)
    assert j["wage"] is None and not j["verdict"]["ok"]


@pytest.mark.parametrize("wage,unit", [(62.5, "hour"), (2500, "week"), (5000, "biweekly"), (10900, "month"), (130000, "year")])
def test_ordinary_pay_is_left_alone(wage, unit):
    f, c = scan(offered_wage=wage, wage_unit=unit)
    assert (f["wage_unit"], c["wage_unit"], c["offered_wage"]) == (unit, 0.95, 0.95) and web.run_check(f)["verdict"]["ok"]


def test_the_user_can_confirm_unusual_pay_but_never_absurd_pay():
    assert web.run_check({**FIX, "offered_wage": 600, "wage_unit": "hour"})["verdict"]["ok"]
    for wage, unit in [(65000, "hour"), (65000, "week"), (130000, "biweekly"), (300000, "month"), (9_000_000, "year"), (900, "year")]:
        j = web.run_check({**FIX, "offered_wage": wage, "wage_unit": unit})
        assert j["wage"] is None and not j["verdict"]["ok"] and j["flags"][0]["code"] == "PAY_UNLIKELY", (wage, unit)
    assert set(wages.UNUSUAL) == set(wages.ABSURD) == set(extraction.WAGE_UNITS)


# --- 4. replies
@pytest.fixture
def mock(monkeypatch):
    server = mock_tf.make_server(0, REPLY)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    monkeypatch.setenv("NEBIUS_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1/")
    monkeypatch.setattr(extraction, "BACKOFF", (0.01, 0.02))
    limits.reset()
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("mode,calls", [("ok", 1), ("fenced", 1), ("chatty", 1), ("reasoning", 1), ("thinking", 1), ("same_twice", 1), ("parts", 1), ("no_schema", 2)])
def test_readable_replies(mock, mode, calls):
    mock.mode = mode
    s, j = post("/api/extract", {"pages": [PAGE]})
    assert s == 200 and j["fields"]["offered_wage"] == 130000 and j["fields"]["job_title"].startswith("Software Developer")
    assert len(mock.seen) == calls
    if mode == "no_schema":
        assert "response_format" in mock.seen[0] and "response_format" not in mock.seen[1]


@pytest.mark.parametrize("mode,reason,status,calls", [
    ("null", "empty_reply", 502, 1), ("empty", "empty_reply", 502, 1), ("length", "cut_short", 502, 2), ("length_complete", "cut_short", 502, 2),
    ("wrong_shape", "wrong_shape", 502, 1), ("missing_key", "wrong_shape", 502, 1), ("truncated", "unclear", 502, 1), ("length_thinking", "cut_short", 502, 2),
    ("draft_then_other", "unclear", 502, 1), ("draft_then_broken", "unclear", 502, 1), ("draft_then_short", "unclear", 502, 1), ("nested", "unclear", 502, 1), ("prose", "no_json", 502, 1),
    ("not_json", "bad_reply", 502, 1), ("no_choices", "bad_reply", 502, 1), ("always_400", "refused", 502, 1), ("auth", "account", 503, 1), ("no_credit", "account", 503, 1), ("no_credit_403", "account", 503, 1),
    ("busy", "busy", 503, 3), ("error_500", "service_error", 502, 3), ("error_503", "service_error", 502, 3)])
def test_failed_replies_have_a_plain_message_and_a_logged_reason(mock, caplog, mode, reason, status, calls):
    mock.mode = mode
    with caplog.at_level(logging.DEBUG):
        s, j = post("/api/extract", {"pages": [PAGE]})
    assert (s, j) == (status, {"error": "read_failed", "message": web.READ_ERRORS[reason][1]})
    assert len(mock.seen) == calls
    lines = [r.getMessage() for r in caplog.records if r.name == "lcacheck"]
    if reason == "cut_short":
        assert lines.pop(0) == "read_retry reason=cut_short status=200"
    assert len(lines) == 1 and f"reason={reason} " in lines[0]
    for secret in ("test-key", "SECRET-DETAIL", "Northwind", "DRAFT", "THOUGHTS", PAGE["data"]):
        assert secret not in caplog.text


@pytest.mark.parametrize("mode", ["busy", "error_500", "error_503"])
@pytest.mark.parametrize("times", [1, 2])
def test_a_short_outage_is_retried(mock, mode, times):
    mock.mode, mock.left = mode, times
    assert post("/api/extract", {"pages": [PAGE]})[0] == 200 and len(mock.seen) == times + 1


@pytest.mark.parametrize("mode", ["slow", "drip"])
def test_total_time_is_bounded(mock, mode):
    mock.mode = mode
    start = time.monotonic()
    with pytest.raises(extraction.ReadError) as e:
        extraction.TokenFactoryExtractor().extract_pages([(PNG, "image/png")], timeout=1)
    assert e.value.reason == "timeout" and time.monotonic() - start < 2


@pytest.mark.parametrize("mode,reason,calls", [("slow_500", "service_error", 2), ("slow_no_schema", "service_error", 2)])
def test_a_retry_that_cannot_finish_is_dropped(mock, mode, reason, calls):
    mock.mode = mode  # each try takes 0.6 of the 2 seconds; one started with under half the time left is not worth it
    start = time.monotonic()
    with pytest.raises(extraction.ReadError) as e:
        extraction.TokenFactoryExtractor().extract_pages([(PNG, "image/png")], timeout=2)
    assert e.value.reason == reason and len(mock.seen) == calls and time.monotonic() - start < 2


def test_retry_budget_covers_a_format_retry_and_one_more_at_15_seconds_each():
    assert 15 * 2 + extraction.BACKOFF[0] + extraction.MIN_TRY_SECONDS <= extraction.TOTAL_SECONDS and extraction.MIN_TRY_SECONDS >= 15


def test_no_retry_without_time_left(mock, monkeypatch):
    monkeypatch.setattr(extraction, "BACKOFF", (30, 30))
    mock.mode = "busy"
    start = time.monotonic()
    with pytest.raises(extraction.ReadError):
        extraction.TokenFactoryExtractor().extract_pages([(PNG, "image/png")], timeout=20)
    assert len(mock.seen) == 1 and time.monotonic() - start < 5


def test_limits_fit_the_host():
    host = json.loads((ROOT / "vercel.json").read_text())["functions"]["api/*.py"]["maxDuration"]
    assert extraction.TOTAL_SECONDS <= host - 10 and extraction.MAX_RETRIES == len(extraction.BACKOFF) == 2


def test_unreachable_service_has_its_own_message(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("NEBIUS_BASE_URL", "http://127.0.0.1:9/v1/")
    limits.reset()
    s, j = post("/api/extract", {"pages": [PAGE]})
    assert s == 502 and j["message"] == web.READ_ERRORS["unreachable"][1]


def test_every_reason_has_its_own_message():
    src = Path(extraction.__file__).read_text()
    reasons = {r for call in re.findall(r"ReadError\((.*)\)", src) for r in re.findall(r'"([a-z_]+)"', call)} - {"reason"}
    reasons |= {r for r, _ in extraction._ERROR_TEXT} | {"refused", "service_error"}  # from error_reason
    assert reasons == set(web.READ_ERRORS)
    messages = [m for _, m in web.READ_ERRORS.values()]
    assert len(set(messages)) == len(messages)


def answer(**changes):
    return {"fields": {k: {"value": {**FIX, **changes}.get(k), "confidence": 0.9} for k in extraction.FIELDS}}


def test_only_one_undoubted_answer_is_accepted():
    good, draft = answer(offered_wage=60000), answer(offered_wage=999999)
    g, d = json.dumps(good), json.dumps(draft)
    short = {"fields": {k: v for k, v in good["fields"].items() if k != "notice_end"}}
    twice = g.replace('"offered_wage": ', '"offered_wage": {"value": 1, "confidence": 1}, "offered_wage": ', 1)
    for text in (d + " final " + g[:-1], d + " final " + json.dumps(short), d + " final " + g, g + " The page also shows: " + d,
                 '{"thinking": oops ' + d + "}", "{ answer: " + d + "}", "{'a': 1} " + g, f"[{d},{g}]", g + ' {"offered_wage": 5}', g + " {", twice,
                 d + " final " + json.dumps({k: v["value"] for k, v in good["fields"].items()})):
        with pytest.raises(extraction.ReadError):
            extraction.find_fields(text)
    for text in (g, "{page 1} " + g, '{"a": 1} ' + g, g + " " + json.dumps(answer(offered_wage="60,000.00")), f"```json\n{g}\n```"):
        assert extraction.validate(extraction.find_fields(text))[0]["offered_wage"] == 60000


@pytest.mark.parametrize("unit", ['{"a', "{", "{}", "{x}", '{"a":', '{"a":1}', "{x} \n", '{"a', "a"])
def test_a_huge_reply_is_scanned_quickly(unit):
    for size in (extraction.MAX_REPLY_TEXT, extraction.MAX_REPLY):
        text, start = unit * (size // len(unit)), time.monotonic()
        with pytest.raises(extraction.ReadError):
            extraction.find_fields(text)
        assert time.monotonic() - start < 0.5


def test_request_settings(mock):
    body = extraction.TokenFactoryExtractor().pages_body([(PNG, "image/png")])
    assert body["max_tokens"] == extraction.MAX_TOKENS == 8000 and "reasoning_effort" not in body
    assert "exactly as printed (mm/dd/yyyy)" in extraction.SCHEMA_PROMPT and "YYYY-MM-DD" not in extraction.SCHEMA_PROMPT


@pytest.mark.parametrize("value,want", [("12000", 12000), ("1000", 1000), ("16000", 16000), ("999", 8000), ("16001", 8000), ("99999", 8000), ("999999", 8000),
                                        ("8000.5", 8000), ("", 8000), ("lots", 8000), ("0", 8000), ("-5", 8000)])
def test_token_limit_from_the_environment(value, want):
    code = "import sys; sys.path.insert(0, 'src'); from lcacheck import extraction; print(extraction.MAX_TOKENS)"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "NEBIUS_MAX_TOKENS": value}, capture_output=True, text=True)
    assert out.stdout.strip() == str(want), out.stderr


def test_privacy_page_says_retries_are_noted():
    assert "If a read fails or is retried, a short error code" in (ROOT / "public/privacy.html").read_text()


def test_deep_or_odd_json_does_not_crash():
    for text in ('{"a":' * 5000, "{" * 5000, '{"fields": []}', '{"fields": {"employer": 1}}', '{"n": ' + "9" * 5000 + "}"):
        with pytest.raises(extraction.ReadError):
            extraction.find_fields(text)


# --- 2. page counts
def test_extract_reports_pages_left_out(mock):
    s, j = post("/api/extract", {"pages": [PAGE] * 6, "pages_total": 9})
    assert s == 200 and j["pages"] == {"read": 6, "total": 9} and j["pages_note"] == "We read the first 6 of 9 pages."
    s, j = post("/api/extract", {"pages": [PAGE], "pages_total": 9})
    assert j["pages_note"] == "We read only the first page of 9."


@pytest.mark.parametrize("total", [None, 2, 1, 0, -1, "9", 9.5, True, [9], 10**9])
def test_no_note_when_all_pages_were_read_or_the_count_is_nonsense(mock, total):
    s, j = post("/api/extract", {"pages": [PAGE] * 2, "pages_total": total})
    assert s == 200 and j["pages"] == {"read": 2, "total": 2} and j["pages_note"] is None


def test_results_and_packet_say_pages_were_left_out():
    body = {"fields": FIX, "pages": {"read": 6, "total": 9}}
    s, j = post("/api/check", body)
    assert s == 200 and j["pages"] == body["pages"] and [f["code"] for f in j["flags"]] == ["PAGES_LEFT_OUT"] and j["verdict"]["ok"]
    assert "6 of 9 pages" in j["flags"][0]["message"] and j["flags"][0]["title"] == advice.FIXES["PAGES_LEFT_OUT"][0]
    assert b"We read the first 6 of 9 pages." in post("/api/packet", body)[1]
    crowded = {**FIX, "employer": None, "job_title": None, "soc_code": None, "wage_level": None, "offered_wage": None, "wage_unit": None,
               "begin_date": None, "end_date": None, "worksite_county": None}
    assert b"We read the first 6 of 9 pages." in post("/api/packet", {**body, "fields": crowded})[1]
    for pages in (None, "x", {"read": 6}, {"read": 6, "total": 6}, {"read": 9, "total": 6}, {"read": "<b>", "total": 9}, {"read": 7, "total": 9}):
        assert post("/api/check", {"fields": FIX, "pages": pages})[1]["flags"] == []


def test_ambiguous_county_from_a_scan_is_marked_with_its_choices(mock, monkeypatch):
    reply = json.loads(json.dumps(REPLY))
    reply["fields"]["worksite_county"] = {"value": "Baltimore", "confidence": 1}
    monkeypatch.setattr(mock_tf, "message", lambda mode, _: {"message": {"content": json.dumps(reply)}, "finish_reason": "stop"})
    _, j = post("/api/extract", {"pages": [PAGE]})
    assert "worksite_county" in j["low"] and j["county_choices"] == ["Baltimore County", "Baltimore city"]
