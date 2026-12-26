import base64
import json
import os
import re
from pathlib import Path

import pytest

import pictures
from lcacheck import extraction, limits, packet, web

ROOT = Path(__file__).parents[1]
PUBLIC = ROOT / "public"
FIX = json.loads((ROOT / "fixtures" / "lca-06.json").read_text())["extracted"]
PNG = pictures.png(400, 520)


def call(method, path, body=None, query=None, ip="198.51.100.1"):
    raw = json.dumps(body).encode() if body is not None else b""
    status, headers, out = web.handle(method, path, query or {}, raw, ip)
    return status, headers, (json.loads(out) if headers["Content-Type"].startswith("application/json") else out)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("NEBIUS_BASE_URL", raising=False)
    limits.reset()


# --- routes
def test_meta_says_sample_mode_without_key_and_never_returns_the_key(monkeypatch):
    s, _, j = call("GET", "/api/meta")
    assert s == 200 and j["reader"] == "sample" and len(j["samples"]) == 5
    monkeypatch.setenv("NEBIUS_API_KEY", "secret-value-123")
    s, _, j = call("GET", "/api/meta")
    assert j["reader"] == "live" and "secret-value-123" not in json.dumps(j)


def test_sample_extract_marks_low_confidence_fields():
    s, _, j = call("POST", "/api/extract", {"sample": "lca-03"})
    assert s == 200 and j["mode"] == "sample" and j["low"] == ["offered_wage", "wage_unit"]


def test_missing_county_is_always_shown_for_confirmation():
    _, _, j = call("POST", "/api/extract", {"sample": "lca-07"})
    assert "worksite_county" in j["low"]


def test_no_key_upload_falls_back_and_says_so():
    pages = [{"mime": "image/png", "data": base64.b64encode(PNG).decode()}]
    s, _, j = call("POST", "/api/extract", {"pages": pages})
    assert s == 200 and j["mode"] == "fallback" and "switched off" in j["notice"] and j["fields"]["employer"]


@pytest.mark.parametrize("pages,status", [
    ([{"mime": "image/gif", "data": "R0lGOD"}], 415),
    ([{"mime": "image/png", "data": base64.b64encode(b"%PDF-1.4").decode()}], 415),
    ([{"mime": "image/png", "data": "***"}], 400),
    ([{"mime": "image/png", "data": base64.b64encode(PNG).decode()}] * 7, 413),
    ([{"mime": "image/png", "data": base64.b64encode(PNG + b"\0" * web.MAX_PAGE_BYTES).decode()}], 413),
    ([], 400),
])
def test_upload_validation(pages, status):
    assert call("POST", "/api/extract", {"pages": pages})[0] == status


def test_body_size_and_method_limits():
    s, _, _ = web.handle("POST", "/api/extract", {}, b"x" * (web.MAX_BODY + 1))
    assert s == 413
    assert call("GET", "/api/check")[0] == 405
    assert call("GET", "/api/nope")[0] == 404
    assert call("POST", "/api/extract", {"sample": "../x"})[0] == 400


def test_upstream_failure_is_502_without_details(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("NEBIUS_BASE_URL", "http://127.0.0.1:9/v1/")  # nothing listens
    s, _, j = call("POST", "/api/extract", {"pages": [{"mime": "image/png", "data": base64.b64encode(PNG).decode()}]})
    assert s == 502 and "127.0.0.1" not in j["message"] and j["error"] == "read_failed"


def test_rate_limit_per_address(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("NEBIUS_DAILY_READS", "100")
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "extract_pages", lambda self, pages, timeout: ({}, {}))
    body = {"pages": [{"mime": "image/png", "data": base64.b64encode(PNG).decode()}]}
    codes = [call("POST", "/api/extract", body, ip="203.0.113.5")[0] for _ in range(limits.BURST[0] + 1)]
    assert codes[:-1] == [200] * limits.BURST[0] and codes[-1] == 429
    assert call("POST", "/api/extract", body, ip="203.0.113.6")[0] == 200


def test_check_ranks_errors_first_with_fix_and_rule():
    s, _, j = call("POST", "/api/check", {"fields": {**FIX, "job_title": "Senior Accountant", "wage_level": "I", "offered_wage": 10}})
    sev = [f["severity"] for f in j["flags"]]
    assert sev == sorted(sev, key=lambda x: x != "error")
    assert j["flags"][0]["code"] == "BELOW_FLOOR" and j["flags"][0]["fix"] and j["flags"][0]["rule"].startswith("20 CFR")
    assert all(f["fix"] and f["title"] for f in j["flags"])


def test_check_sources_every_number():
    _, _, j = call("POST", "/api/check", {"fields": FIX})
    src = j["source"]
    assert (src["table"], src["wageYear"], src["effectiveFrom"], src["effectiveTo"]) == ("All Industries", "2026-27", "2026-07-01", "2027-06-30")
    assert src["url"].startswith("https://flag.dol.gov/")
    assert j["verdict"]["ok"] is False and "1.83" in j["verdict"]["detail"]  # 43.83 - 42.00


def test_every_flag_code_has_a_fix():
    import inspect
    from lcacheck import advice, rules
    codes = set(re.findall(r'add\("([A-Z_]+)"', inspect.getsource(rules))) | {"UNKNOWN_AREA", "WAGE_UNAVAILABLE"}
    assert codes <= set(advice.FIXES) and codes <= set(advice.ORDER)


def test_paf_checklist_lists_all_required_items():
    _, _, j = call("POST", "/api/check", {"fields": FIX})
    rules_cited = [i["rule"] for i in j["paf"] if i["required"]]
    assert rules_cited == [f"20 CFR 655.760(a)({n})" for n in range(1, 7)]
    assert any("Posted 2026-09-01 to 2026-09-16" in (i["filled"] or "") for i in j["paf"])


def test_places_route():
    s, _, j = call("GET", "/api/places", query={"state": ["md"]})
    assert s == 200 and "Montgomery County" in j["places"]
    assert call("GET", "/api/places", query={"state": ["../"]})[0] == 404


# --- extraction validation
def test_validate_normalizes_and_rejects_bad_formats():
    raw = {"fields": {"soc_code": {"value": "151252", "confidence": 0.9}, "wage_unit": {"value": "Annually", "confidence": 2},
                      "wage_level": {"value": "Level 3", "confidence": 0.9}, "offered_wage": {"value": "$98,500.00", "confidence": 0.9},
                      "begin_date": {"value": "Jan 4 2027", "confidence": 0.99}, "worksite_state": {"value": "Maryland", "confidence": 0.9},
                      "employer": {"value": "x" * 500, "confidence": "high"}, "filing_date": {"value": "sometime", "confidence": 0.9}, "evil": {"value": 1, "confidence": 1}}}
    f, c = extraction.validate(raw)
    assert set(f) == set(extraction.FIELDS)
    assert (f["soc_code"], f["wage_unit"], f["wage_level"], f["offered_wage"]) == ("15-1252", "year", "III", 98500)
    assert c["wage_unit"] == 1.0
    assert f["begin_date"] == "2027-01-04" and f["worksite_state"] == "MD"
    assert f["filing_date"] is None and c["filing_date"] == 0.0
    assert len(f["employer"]) == extraction.MAX_TEXT and c["employer"] == 0.5


def test_request_uses_strict_schema_and_all_pages(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    body = extraction.TokenFactoryExtractor().pages_body([(PNG, "image/png"), (PNG, "image/jpeg")])
    assert body["response_format"]["type"] == "json_schema" and body["response_format"]["json_schema"]["strict"] is True
    assert sum(c["type"] == "image_url" for c in body["messages"][0]["content"]) == 2
    assert set(body["response_format"]["json_schema"]["schema"]["properties"]["fields"]["required"]) == set(extraction.FIELDS)


def test_base_url_override_only_https_or_loopback(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("NEBIUS_BASE_URL", "http://evil.example/v1/")
    assert extraction.TokenFactoryExtractor().base_url == extraction.BASE_URL


# --- packet
def test_packet_is_a_pdf_and_escapes_text():
    _, h, pdf = call("POST", "/api/packet", {"fields": {**FIX, "employer": "A (B) \\ é \u4e2d"}})
    assert h["Content-Type"] == "application/pdf" and pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"A \\(B\\) \\\\ \xe9" in pdf and b"Public access file checklist" in pdf


def test_packet_xref_offsets_are_right():
    _, _, pdf = call("POST", "/api/packet", {"fields": FIX})
    start = int(pdf.rsplit(b"startxref", 1)[1].split()[0])
    rows = pdf[start:].split(b"\n")[3:]
    for n, row in enumerate(rows[:5], 1):
        off = int(row.split()[0])
        assert pdf[off:].startswith(f"{n} 0 obj".encode())


def test_wrap_respects_width():
    for line in packet.wrap("word " * 200, 10, 300):
        assert packet.width(line, 10) <= 300


# --- copy, legal and identity invariants
PAGES = {p.name: p.read_text() for p in PUBLIC.glob("*.html")}
APP_COPY = "\n".join(PAGES.values()) + (PUBLIC / "app.js").read_text() + (ROOT / "src/lcacheck/advice.py").read_text() \
    + (ROOT / "src/lcacheck/web.py").read_text() + (ROOT / "src/lcacheck/packet.py").read_text()


def test_copy_never_names_the_tech():
    words = re.compile(r"\b(AI|A\.I\.|artificial intelligence|LLM|GPT|model|machine learning|Nebius|Nemotron|NVIDIA|neural|OCR)\b", re.I)
    assert not words.findall(APP_COPY)


def test_entity_name_in_every_footer_and_no_personal_names():
    for name, html in PAGES.items():
        assert "Delvir Limited Liability Co." in html, name
    terms = [t for t in os.environ.get("IDENTITY_TERMS", "").split(",") if t]
    for path in ROOT.rglob("*"):
        if path.is_file() and not any(x in path.parts for x in ("node_modules", ".git", "vendor", "data", "test-results")):
            text = path.read_text(errors="ignore").lower()
            for t in terms:
                assert t.lower() not in text, path


def test_terms_carry_required_clauses():
    t = PAGES["terms.html"]
    for clause in ["a Wyoming limited liability company", "30 N Gould St", "team@delvir.co", "Effective", "Last updated",
                   "There is no arbitration clause in these terms. You are not giving up your right to go to court.",
                   "waive a jury trial", "class", "that claim alone is severed", "18 or older", "as is",
                   "which is zero", "consequential", "hold us harmless", "within one year", "Wyoming law",
                   "small-claims", "not legal", "always the authority", "never an all-clear", "not affiliated",
                   "assign", "entire agreement", "survive"]:
        assert clause.lower() in t.lower(), clause
    assert not re.search(r"agree to (binding )?arbitrat|arbitration agreement", t, re.I)


def test_privacy_matches_the_code():
    p = PAGES["privacy.html"]
    assert f"Up to {web.MAX_PAGES} page images" in p
    assert f"{limits.BURST[1] // 60} minutes" in p
    for clause in ["do not sell", "GDPR", "under 13", "no more than 30 days", "No system is perfectly secure",
                   "Legal requests", "Business transfer", "standard contractual clauses", "a Wyoming limited liability company",
                   "No cookies", "Hosting and content delivery (United States)"]:
        assert clause.lower() in p.lower(), clause
    src = (ROOT / "src/lcacheck/web.py").read_text() + (ROOT / "src/lcacheck/entry.py").read_text()
    assert not re.search(r"\bopen\(|\bprint\(|import logging|\.write_(text|bytes)\(", src)  # nothing written or logged
    assert "def log_message(self, *args):  # no request logging" in (ROOT / "src/lcacheck/entry.py").read_text()
    assert "10 MB" in PAGES["index.html"] and "MAX_FILE = 10 * 1024 * 1024" in (PUBLIC / "app.js").read_text()


def test_no_inline_script_or_style_and_no_html_sinks():
    for name, html in PAGES.items():
        assert not re.search(r"<script(?![^>]*\bsrc=)", html), name
        assert "<style" not in html and " style=" not in html and " on" + "click=" not in html, name
    js = (PUBLIC / "app.js").read_text()
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js
    csp = json.loads((ROOT / "vercel.json").read_text())["headers"][0]["headers"][0]["value"]
    assert "unsafe-inline" not in csp and "'unsafe-eval'" not in csp


CORNELL = {"employer": "Cornell University", "employer_type": "higher_ed", "job_title": "Postdoctoral Associate", "soc_code": "19-1023",
           "worksite_state": "NY", "worksite_county": "Tompkins County", "wage_level": "I", "offered_wage": "53460", "wage_unit": "year",
           "begin_date": "2020-10-05", "end_date": "2023-10-04"}


def test_an_old_filing_with_no_filing_date_gets_no_flat_verdict():
    _, _, j = call("POST", "/api/check", {"fields": CORNELL})
    assert j["verdict"] == {"ok": False, "headline": "Check the wage year before you rely on this result",
                            "detail": "The start date is outside the 2026-27 wage year loaded. "
                                      "Pay is $4,780 per year below the 2026-27 floor. The floor that applied to this filing may be different."}
    below, note = j["flags"]
    assert (below["code"], note["code"]) == ("BELOW_FLOOR", "BEGIN_OUTSIDE_WAGE_YEAR")
    assert below["message"].endswith("This is the 2026-27 floor, which may not be the one for this filing.")
    assert (below["severity"], below["title"]) == ("warning", "Pay is below the 2026-27 floor")
    assert below["fix"] == "Check the wage table in force on the filing date before you change the pay."
    assert "(2026-27, July 1, 2026 to June 30, 2027)" in note["message"]
    assert next(i for i in j["paf"] if i["id"] == "prevailing")["filled"] is None
    assert "may not be the floor that applied" in note["message"]


def test_an_old_filing_that_meets_this_years_floor_is_not_a_flat_pass():
    _, _, j = call("POST", "/api/check", {"fields": {**CORNELL, "offered_wage": "70000"}})
    assert j["verdict"]["ok"] is False and j["verdict"]["headline"] == "Check the wage year before you rely on this result"
    assert "Pay is at or above the 2026-27 floor." in j["verdict"]["detail"]


def test_a_current_filing_with_no_filing_date_is_unchanged():
    _, _, j = call("POST", "/api/check", {"fields": {**CORNELL, "begin_date": "2026-12-01", "end_date": "2029-11-30"}})
    assert "BEGIN_OUTSIDE_WAGE_YEAR" not in [f["code"] for f in j["flags"]]
    assert j["verdict"] == {"ok": False, "headline": "The offered wage is below the floor",
                            "detail": "Pay is short by $4,780 per year. Fix this before you file."}
    assert "2026-27 floor" not in j["flags"][0]["message"]


@pytest.mark.parametrize("change, against, codes", [
    ({"filing_date": "2020-09-01"}, "Pay is $4,780 per year below the 2026-27 floor.", ["BELOW_FLOOR", "FILING_OUTSIDE_WAGE_YEAR"]),
    ({"filing_date": "2020-09-01", "offered_wage": "70000"}, "Pay is at or above the 2026-27 floor.", ["FILING_OUTSIDE_WAGE_YEAR"]),
    ({"filing_date": "2026-06-30", "begin_date": "2026-08-01", "end_date": "2029-07-31", "offered_wage": "70000"},
     "Pay is at or above the 2026-27 floor.", ["FILING_OUTSIDE_WAGE_YEAR"]),
])
def test_a_filing_date_outside_the_wage_year_gets_no_flat_verdict(change, against, codes):
    fields = {**CORNELL, **change}
    _, _, j = call("POST", "/api/check", {"fields": fields})
    assert j["verdict"] == {"ok": False, "headline": "Check the wage year before you rely on this result",
                            "detail": f"The filing date is outside the 2026-27 wage year loaded. {against} "
                                      "The floor that applied to this filing may be different."}
    assert [f["code"] for f in j["flags"]] == codes
    assert {f["severity"] for f in j["flags"]} == {"warning"}
    if "BELOW_FLOOR" in codes:
        assert j["flags"][0]["title"] == "Pay is below the 2026-27 floor"
    assert next(i for i in j["paf"] if i["id"] == "prevailing")["filled"] is None
    status, _, pdf = web.handle("POST", "/api/packet", {}, json.dumps({"fields": fields}).encode(), ip="198.51.100.1")
    assert status == 200
    assert b"Check the wage year before you rely on this result" in pdf and b"The filing date is outside" in pdf
    assert b"From your filing: $58,240" not in pdf and b"Offered wage meets" not in pdf


@pytest.mark.parametrize("begin", ["2020-10-05", "2026-12-01"])
def test_the_packet_names_the_wage_source_only_for_the_loaded_year(begin):
    status, _, pdf = web.handle("POST", "/api/packet", {}, json.dumps({"fields": {**CORNELL, "begin_date": begin,
                                "end_date": "2029-11-30"}}).encode(), ip="198.51.100.1")
    assert status == 200 and (b"From your filing: $58,240" in pdf) is (begin == "2026-12-01")
