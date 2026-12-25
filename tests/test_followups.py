"""City names read as counties, unusual pay, stray answers, slow senders and the privacy wording."""
import base64
import json
import re
import socket
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from lcacheck import advice, entry, extraction, rules, wages, web

ROOT = Path(__file__).parents[1]
FIX = json.loads((ROOT / "fixtures/lca-01.json").read_text())["extracted"]
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
PAGE = {"mime": "image/png", "data": base64.b64encode(PNG).decode()}


def post(path, body):
    status, headers, out = web.handle("POST", path, {}, json.dumps(body).encode(), "198.51.100.9")
    return status, json.loads(out) if "json" in headers["Content-Type"] else out


@pytest.fixture
def scan(monkeypatch):
    """Upload a page whose reading is lca-01 with these changes; returns the /api/extract answer."""
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    web.reset_limits()

    def go(**changes):
        raw = {**FIX, **changes}
        read = extraction.validate({"fields": {k: {"value": raw.get(k), "confidence": 0.97} for k in extraction.FIELDS}})
        monkeypatch.setattr(extraction.TokenFactoryExtractor, "extract_pages", lambda self, pages: read)
        status, j = post("/api/extract", {"pages": [PAGE]})
        assert status == 200
        return j
    return go


# --- 1. bare city names
BARE = [("NJ", "Warren"), ("MA", "Franklin"), ("GA", "Decatur"), ("WI", "Monroe")]


@pytest.mark.parametrize("state,name", BARE)
def test_a_bare_county_name_is_shown_in_full(scan, state, name):
    j = scan(worksite_state=state, worksite_county=name)
    assert j["fields"]["worksite_county"] == f"{name} County" and "worksite_county" not in j["low"]
    s, j = post("/api/check", {"fields": {**FIX, "worksite_state": state, "worksite_county": name}})  # typed in by hand
    assert j["fields"]["worksite_county"] == f"{name} County"
    assert f"({name} County, {state})".encode() in post("/api/packet", {"fields": {**FIX, "worksite_state": state, "worksite_county": name}})[1]


@pytest.mark.parametrize("state,name", BARE)
@pytest.mark.parametrize("address", ["12 Main St, {n}, {s}", "12 Main St {n} {s} 07882", "{n}, {s}", "9 {n} St, {n}, {s}", "12 MAIN ST, {n}, {n} COUNTY, {s}"])
def test_a_bare_county_that_is_the_city_gets_no_verdict_until_it_is_entered_in_full(scan, state, name, address):
    address = address.format(n=name, s=state)
    j = scan(worksite_state=state, worksite_county=name, worksite_address=address, offered_wage=140000)
    assert "worksite_county" in j["low"] and j["county_choices"] == [f"{name} County"] and j["fields"]["worksite_county"] == name
    r = web.run_check(j["fields"])
    assert r["wage"] is None and not r["verdict"]["ok"] and r["flags"][0]["code"] == "AMBIGUOUS_AREA" and f"{name} County" in r["flags"][0]["message"]
    assert web.run_check({**j["fields"], "worksite_county": f"{name} County"})["verdict"]["ok"]


@pytest.mark.parametrize("state,county,address", [
    ("CO", "Denver County", "1 Main St, Denver, CO"), ("CO", "DENVER COUNTY", "1 Main St, Denver, CO 80202"), ("CO", "Denver Co.", "Denver, CO"),
    ("MD", "Montgomery", "5 Montgomery Ave, Rockville, MD"), ("MD", "Montgomery", "5 Main St, Rockville, Montgomery County, MD"),
    ("MD", "Montgomery", "5 Main St, Rockville, MD"), ("MD", "Montgomery", None), ("VA", "Alexandria", "1 King St, Alexandria, VA"),
    ("DC", "District of Columbia", "1 K St, Washington, DC"), ("NV", "Carson City", "1 Main St, Carson City, NV")])
def test_a_printed_suffix_or_another_city_is_not_flagged(scan, state, county, address):
    j = scan(worksite_state=state, worksite_county=county, worksite_address=address)
    assert "worksite_county" not in j["low"] and j["county_choices"] == []


@pytest.mark.parametrize("state,name,address", [("CT", "Warren", "12 Main St, Warren CT 06754"), ("IL", "De Kalb", "12 Main St, DeKalb, IL"), ("MO", "Saint Francois", "St. Francois, MO")])
def test_city_words_are_matched_like_county_words(state, name, address):
    assert wages._names_city(address, wages._place_words(name).replace(" ", ""))


# --- 2. pay far from usual
TX = {"soc_code": "13-2011", "worksite_state": "TX", "worksite_county": "Travis County", "wage_level": "II"}  # Level I $61,193.60, Level IV $106,142.40
FAR = [(9000, "week", "above"), (30000, "month", "above"), (130000, "month", "above"), (2000, "month", "below")]


@pytest.mark.parametrize("wage,unit,far", FAR)
def test_typed_pay_far_from_usual_gets_a_review_note_and_keeps_its_verdict(wage, unit, far):
    body = {"fields": {**FIX, **TX, "offered_wage": wage, "wage_unit": unit}}
    j = post("/api/check", body)[1]
    flag = next(f for f in j["flags"] if f["code"] == "PAY_UNUSUAL")
    assert flag["severity"] == "warning" and flag["message"] == f"This pay is far {far} the usual range for this job and place."
    assert flag["fix"].startswith("Check the amount and the pay period.") and j["wage"] and j["verdict"]["ok"] == (far == "above")
    assert b"Pay is far outside the usual range" in post("/api/packet", body)[1]


@pytest.mark.parametrize("wage,unit,far", FAR)
def test_scanned_pay_far_from_usual_needs_a_pick(scan, wage, unit, far):
    j = scan(**TX, offered_wage=wage, wage_unit=unit)
    assert j["fields"]["offered_wage"] == wage and j["fields"]["wage_unit"] is None and {"offered_wage", "wage_unit"} <= set(j["low"])
    assert web.run_check(j["fields"])["wage"] is None


def test_scanned_pay_is_looked_at_again_when_the_place_is_settled_later(scan):
    j = scan(**{**TX, "worksite_county": "Austin"}, offered_wage=9000, wage_unit="week")
    assert j["fields"]["wage_unit"] == "week"  # no single place yet, so no usual range
    body = {"fields": {**j["fields"], "worksite_county": "Travis County"}, "pay_confirmed": False}
    r = post("/api/check", body)[1]
    assert r["wage"] is None and r["prevailing"] is None and r["fields"]["wage_unit"] is None and not r["verdict"]["ok"]
    assert [f["code"] for f in r["flags"]] == ["PAY_UNLIKELY"] and "far above" in r["flags"][0]["message"]
    assert b"meets the floor" not in post("/api/packet", body)[1]
    assert post("/api/check", {**body, "pay_confirmed": True})[1]["verdict"]["ok"]


@pytest.mark.parametrize("wage,unit,ok", [(300000, "year", True), (31000, "year", False), (150, "hour", True), (15, "hour", False)])
def test_high_and_low_pay_inside_the_range_is_left_alone(scan, wage, unit, ok):
    j = scan(**TX, offered_wage=wage, wage_unit=unit)
    assert j["fields"]["wage_unit"] == unit and j["low"] == []
    r = web.run_check(j["fields"], pay_confirmed=False)
    assert r["wage"] and r["verdict"]["ok"] == ok and "PAY_UNUSUAL" not in [f["code"] for f in r["flags"]]


def test_usual_range_edges():
    where = rules.pay_where(TX)
    assert wages.far_from_usual("318427.20", "year", **where) is None and wages.far_from_usual("318427.21", "year", **where) == "above"
    assert wages.far_from_usual("30596.80", "year", **where) is None and wages.far_from_usual("30596.79", "year", **where) == "below"
    assert "PAY_UNUSUAL" in advice.ORDER


# --- 3. stray answers
def answer(**changes):
    return {"fields": {k: {"value": {**FIX, **changes}.get(k), "confidence": 0.9} for k in extraction.FIELDS}}


def flat(**changes):
    return {k: {**FIX, **changes}.get(k) for k in extraction.FIELDS}


@pytest.mark.parametrize("stray", [
    flat(offered_wage=45000), {"offered_wage": 45000}, {"fields": {"offered_wage": 45000}}, {"fields": {"offered_wage": {"value": 45000}}},
    {"draft": {"offered_wage": 45000}}, {"rows": [{"offered_wage": 45000}]}, {"Offered Wage": 45000}, {"offeredWage": 45000}, {"employer": "Someone else"}])
def test_another_object_with_field_names_is_refused_before_or_after(stray):
    good = json.dumps(answer(offered_wage=999999))
    for text in (f"{json.dumps(stray)} {good}", f"{good} {json.dumps(stray)}", f"[{json.dumps(stray)}, {good}]"):
        with pytest.raises(extraction.ReadError) as e:
            extraction.find_fields(text)
        assert e.value.reason == "unclear"


def test_the_same_answer_in_another_shape_and_plain_notes_are_fine():
    good = answer(offered_wage=60000)
    for first in (flat(offered_wage="$60,000.00"), {"fields": flat(offered_wage=60000)}, {"note": "page 1", "pages": 2}):
        assert extraction.find_fields(f"{json.dumps(first)} {json.dumps(good)}") == good
    with pytest.raises(extraction.ReadError):
        extraction.find_fields(json.dumps({**good, "offered_wage": 45000}))


def test_many_stray_objects_are_scanned_quickly():
    start = time.monotonic()
    with pytest.raises(extraction.ReadError):
        extraction.find_fields('{"employer":1}' * 13000 + json.dumps(answer()))
    assert time.monotonic() - start < 1


# --- 4. slow senders
@pytest.fixture
def talk(monkeypatch):
    monkeypatch.setattr(entry, "BODY_SECONDS", 0.6)
    server = ThreadingHTTPServer(("127.0.0.1", 0), entry.make_handler("/api/check"))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def go(length, body=b"", drip=0):
        start = time.monotonic()
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as s:
            header = b"" if length is None else f"Content-Length: {length}\r\n".encode()
            s.sendall(b"POST /api/check HTTP/1.1\r\nHost: x\r\n" + header + b"\r\n" + body)
            for _ in range(drip):  # never quiet for long
                try:
                    s.sendall(b" ")
                except OSError:
                    break
                time.sleep(0.1)
            raw = b""
            try:
                while chunk := s.recv(65536):
                    raw += chunk
            except ConnectionResetError:
                pass
        head, _, out = raw.partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(out), time.monotonic() - start
    yield go
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("length", [5_000_000, 1000])
def test_a_stalled_body_is_answered_with_408(talk, length):
    status, j, took = talk(length, b"0123456789")
    assert status == 408 and set(j) == {"error", "message"} and "too long" in j["message"] and 0.5 < took < 2


def test_a_dripping_body_cannot_stretch_the_limit(talk):
    status, _, took = talk(1000, b"{", drip=9)
    assert status == 408 and took < 2


@pytest.mark.parametrize("length", ["-1", "abc", "1_0", "+5", "1.5", "9" * 5000])
def test_a_bad_content_length_is_a_plain_400(talk, length):
    status, j, took = talk(length, b'{"fields": {}}')
    assert status == 400 and j == {"error": "bad_request", "message": "The request could not be read."} and took < 2


def test_normal_and_oversize_bodies_still_work(talk):
    body = json.dumps({"fields": FIX}).encode()
    status, j, took = talk(len(body), body)
    assert status == 200 and j["verdict"]["ok"] and took < 1
    assert talk(None)[0] == 400
    assert talk(web.MAX_BODY + 1, b" " * (web.MAX_BODY + 1))[0] == 413


def test_the_body_limit_leaves_time_for_a_read():
    host = json.loads((ROOT / "vercel.json").read_text())["functions"]["api/*.py"]["maxDuration"]
    src = (ROOT / "src/lcacheck/entry.py").read_text()
    assert int(re.search(r"^BODY_SECONDS = (\d+)", src, re.M)[1]) + extraction.TOTAL_SECONDS <= host


# --- 6. privacy wording
def test_privacy_page_says_exactly_what_was_verified():
    p = (ROOT / "public/privacy.html").read_text()
    for sentence in ("Our account with it is set so that page images and results are not stored after the request is processed.",
                     "It does not use them for training.",
                     "The provider chooses the processing location at the time of each request.",
                     "It can be outside your country, including in the United States or Europe."):
        assert sentence in p
    assert "Netherlands" not in p and "retention terms apply" not in p and "Last updated December 25, 2026" in p
