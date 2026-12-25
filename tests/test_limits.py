"""Reading limits: per address, per day, what is kept and for how long, the size of a request, and the firewall script."""
import base64
import json
import sys
import time
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
import firewall  # noqa: E402
from pictures import frame, jpeg, png, segment  # noqa: E402
from lcacheck import extraction, limits, web  # noqa: E402

NOON = 1_804_852_800.0  # 2027-03-12 12:00 UTC, the first busy day


def page(raw, mime="image/png"):
    return {"mime": mime, "data": base64.b64encode(raw).decode()}


def post(ip="203.0.113.1", pages=None, route="/api/extract", payload=None):
    body = json.dumps(payload or {"pages": pages or [page(png(1237, 1600))]}).encode()
    status, _, out = web.handle("POST", route, {}, body, ip)
    return status, json.loads(out)


class FakeTimer:
    """Stands in for threading.Timer: runs when the fake clock passes it."""
    waiting = []

    def __init__(self, delay, fn):
        self.at, self.fn, self.daemon = web_clock[0] + delay, fn, False

    def start(self):
        FakeTimer.waiting.append(self)

    def cancel(self):
        if self in FakeTimer.waiting:
            FakeTimer.waiting.remove(self)


web_clock = [NOON]


def advance(seconds):
    end = web_clock[0] + seconds
    while due := [t for t in FakeTimer.waiting if t.at <= end]:
        t = min(due, key=lambda t: t.at)
        FakeTimer.waiting.remove(t)
        web_clock[0] = t.at
        t.fn()
    web_clock[0] = end


@pytest.fixture
def clock(monkeypatch):
    limits.reset()
    web_clock[0] = NOON
    FakeTimer.waiting = []
    monkeypatch.setattr(limits.time, "time", lambda: web_clock[0])
    monkeypatch.setattr(limits.threading, "Timer", FakeTimer)
    monkeypatch.delenv("NEBIUS_DAILY_READS", raising=False)
    yield
    FakeTimer.waiting = []
    limits._timer = None
    limits.reset()


@pytest.fixture
def reader(monkeypatch, clock):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    calls = []
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "extract_pages", lambda self, pages, timeout: (calls.append(1), ({}, {}))[1])
    return calls


def test_each_reads_time_goes_after_its_own_ten_minutes(clock):
    limits.take("q")
    first = web_clock[0]
    advance(599)
    limits.take("q")  # a later read does not keep the first one's time
    advance(1.1)
    assert limits._hits["q"] == [first + 599]
    advance(599)
    assert limits._hits == {}


def oldest_kept(step, minutes, ips):
    """The greatest age any kept time reaches, looking right before every timer and every tenth of a second."""
    worst = 0
    for n in range(int(minutes * 60 / step)):
        limits.take(ips[n % len(ips)])
        for _ in range(int(step * 10)):
            advance(0.1)
            worst = max([worst, *(web_clock[0] - t for times in limits._hits.values() for t in times)])
    for _ in range(7000):  # then nobody comes
        advance(0.1)
        worst = max([worst, *(web_clock[0] - t for times in limits._hits.values() for t in times)])
    return worst


@pytest.mark.parametrize("step,ips", [(97, ["q"]), (31, ["q", "r", "s"]), (7, [f"a{n}" for n in range(40)])])
def test_no_time_is_ever_kept_longer_than_ten_minutes_and_a_tick(clock, monkeypatch, step, ips):
    monkeypatch.setenv("NEBIUS_DAILY_READS", "1000")
    assert 599 < oldest_kept(step, 30, ips) <= limits.BURST[1] + 0.05 + 1e-3  # the timer is set 0.05 s late, so it never fires early
    assert limits._hits == {}


def test_a_quiet_address_is_dropped_with_no_further_reads(clock):
    assert limits.take("quiet") is None and "quiet" in limits._hits
    advance(limits.BURST[1] - 1)
    assert "quiet" in limits._hits
    advance(2)
    assert limits._hits == {}  # nobody came back; the timer did it
    advance(83 * 60)
    assert limits._hits == {}


def test_the_days_counts_are_dropped_at_midnight_with_no_further_reads(clock):
    limits.take("quiet")
    advance(11.9 * 3600)
    assert limits._day["addresses"] == {"quiet": 1} and limits._day["total"] == 1
    advance(0.2 * 3600)
    assert limits._day == {"date": "2027-03-13", "total": 0, "addresses": {}} and FakeTimer.waiting == []


def test_the_real_timer_runs(monkeypatch):
    limits.reset()
    monkeypatch.setattr(limits, "BURST", (20, 0.1))
    limits.take("quiet")
    time.sleep(0.6)
    assert limits._hits == {}
    limits.reset()


def test_any_request_drops_what_is_past_its_time(clock, monkeypatch):
    """A paused server's timers do not run; the first request of any kind after it wakes cleans up."""
    limits.take("quiet")
    FakeTimer.waiting = []
    web_clock[0] += 5000
    web.handle("GET", "/api/meta", {}, b"")
    assert limits._hits == {}
    web_clock[0] += 86400
    web.handle("GET", "/api/places", {"state": ["VA"]}, b"")
    assert limits._day["addresses"] == {}


def test_one_address_cannot_use_up_the_day(reader):
    for _ in range(98):  # the reviewer's 98 minutes, eight tries a minute
        for _ in range(8):
            status, out = post("203.0.113.9")
        advance(60)
    assert len(reader) == limits.ADDRESS_DAY
    assert status == 429 and out["message"].startswith("That is all the files we can read for you today.")
    assert post("203.0.113.10")[0] == 200


def test_burst_then_wait(reader, monkeypatch):
    codes = [post()[0] for _ in range(limits.BURST[0] + 1)]
    assert codes == [200] * limits.BURST[0] + [429]
    advance(limits.BURST[1] + 1)
    assert post()[0] == 200


def test_six_judges_behind_one_address_each_do_a_full_walk(reader):
    for _ in range(6):
        for s in web.SAMPLES:  # samples have their own route and are never counted
            assert post(route="/api/sample", payload={"sample": s[0]})[0] == 200
        assert [post()[0] for _ in range(3)] == [200] * 3
    assert len(reader) == 18


def test_the_days_total_pauses_reading_and_leaves_samples_open(reader):
    total = limits.BUSY_DAYS[2]
    assert [post(f"198.51.100.{n}")[0] for n in range(total)] == [200] * total
    status, out = post("198.51.100.200")
    assert (status, out) == (503, {"error": "paused_today", "message": web.PAUSED_TODAY}) and len(reader) == total
    assert post("198.51.100.200", route="/api/sample", payload={"sample": "lca-06"})[0] == 200
    advance(86400)
    assert post("198.51.100.200")[0] == 200


@pytest.mark.parametrize("date,want", [("2027-03-11", limits.DAY), ("2027-03-12", limits.BUSY_DAYS[2]), ("2027-04-09", limits.BUSY_DAYS[2]), ("2027-04-10", limits.DAY)])
def test_the_total_rises_and_falls_on_its_dates(monkeypatch, date, want):
    monkeypatch.delenv("NEBIUS_DAILY_READS", raising=False)
    assert limits.day_total(date) == want


@pytest.mark.parametrize("value,want", [("", None), ("0", 0), ("250", 250), ("1000", 1000), ("1001", None), ("-1", None), ("ten", None)])
def test_the_total_from_the_environment(monkeypatch, value, want):
    monkeypatch.setenv("NEBIUS_DAILY_READS", value)
    assert limits.day_total("2026-12-25") == (limits.DAY if want is None else want)


def test_every_request_to_the_reader_is_counted(clock, monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setattr(extraction.time, "sleep", lambda s: None)
    sent = []
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", lambda self, body, seconds: (sent.append(1), (400, b"response_format") if len(sent) == 1 else (500, b""))[1])
    assert post()[0] == 502
    assert len(sent) == 4 and limits._day["total"] == 4  # the first try, one without the strict format, two retries
    monkeypatch.setenv("NEBIUS_DAILY_READS", "6")
    sent.clear()
    status, out = post()
    assert len(sent) == 2 and limits._day["total"] == 6  # no more than the day allows
    sent.clear()
    assert post()[1]["error"] == "paused_today" and sent == []


def replies(monkeypatch, *answers):
    """The service gives these answers, one per request; the last one again and again. Returns the list of requests sent."""
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setattr(extraction.time, "sleep", lambda s: None)
    sent = []
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", lambda self, body, seconds: (sent.append(1), answers[min(len(sent), len(answers)) - 1])[1])
    return sent


def said(content, finish="stop"):
    return 200, json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}]}).encode()


NO_FORMAT, DOWN, BUSY = (400, b"response_format is not supported"), (500, b""), (429, b"rate limit")


@pytest.mark.parametrize("answers,reason,sent,counted", [
    ([said("no form here")], "no_json", 1, 1),
    ([DOWN, said("no form here")], "no_json", 2, 2),
    ([DOWN, BUSY, said("no form here")], "no_json", 3, 2),
    ([NO_FORMAT, DOWN, DOWN, said('{"fields": {}}')], "wrong_shape", 4, 2),
    ([DOWN, DOWN, said("")], "empty_reply", 3, 2),
    ([DOWN, DOWN, (403, b"Blocked by our content policy")], "content", 3, 2),
    ([DOWN], "service_error", 3, 3), ([BUSY], "busy", 3, 3), ([NO_FORMAT, DOWN], "service_error", 4, 4),
    ([DOWN, DOWN, (200, b"<html>")], "bad_reply", 3, 3), ([DOWN, (402, b"")], "account", 2, 2)])
def test_a_bad_file_counts_two_requests_at_most_and_a_bad_service_counts_all(clock, monkeypatch, answers, reason, sent, counted):
    log = replies(monkeypatch, *answers)
    status, out = post()
    assert (status, out["message"]) == web.READ_ERRORS[reason]
    assert len(log) == sent and limits._day["total"] == counted and limits._day["addresses"] == {"203.0.113.1": 1}


def test_nothing_is_given_back_to_another_day(clock, monkeypatch):
    replies(monkeypatch, DOWN)
    post()
    limits.give_back(4, "2027-03-11")
    assert limits._day["total"] == 3


@pytest.mark.parametrize("status,body", [(401, b""), (402, b""), (403, b"Your balance is negative"), (400, b'{"detail":"Insufficient balance"}'), (429, b'{"error":"You have insufficient_quota"}'), (429, b"credits exhausted")])
def test_no_credit_left_reads_as_paused(clock, monkeypatch, status, body):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    sent = []
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", lambda self, b, seconds: (sent.append(1), (status, body))[1])
    code, out = post()
    assert code == 503 and out["message"] == web.PAUSED and len(sent) == 1
    assert post(route="/api/sample", payload={"sample": "lca-01"})[0] == 200


@pytest.mark.parametrize("raw,mime,want", [
    (png(2000, 1500), "image/png", 200), (png(2001, 10), "image/png", 413), (png(0, 10), "image/png", 400), (png(400, 520)[:20], "image/png", 400),
    (jpeg(1500, 2000), "image/jpeg", 200), (jpeg(1500, 2001), "image/jpeg", 413), (b"\xff\xd8\xff\xda\0\x02", "image/jpeg", 400)])
def test_picture_size_is_checked_before_anything_is_sent(reader, raw, mime, want):
    assert post(pages=[page(raw, mime)])[0] == want and len(reader) == (want == 200)


def test_size_of_the_whole_request(reader):
    assert post(pages=[page(png(1237, 1600))] * 6)[0] == 200  # six Letter pages, as the browser sends them
    assert post(pages=[page(png(2000, 2000))] * 4)[0] == 413


# --- the firewall script
class Host:
    """A pretend firewall. fail: the call numbers that go wrong."""
    def __init__(self, rules=(), fail=()):
        self.rules, self.fail, self.n = {r["id"]: dict(r) for r in rules}, set(fail), 0

    def __call__(self, method, path, query, token, body=None):
        if method == "GET":
            return {"rules": list(self.rules.values())} if self.rules else {"active": None, "configured": False}
        self.n += 1
        if self.n in self.fail:
            raise urllib.error.URLError("no")
        if body["action"] == "rules.insert":
            self.rules[f"new{self.n}"] = {**body["value"], "id": f"new{self.n}"}
        elif body["action"] == "rules.update":
            self.rules[body["id"]] = {**body["value"], "id": body["id"]}
        else:
            del self.rules[body["id"]]
        return {}


OTHER = {"id": "x", "name": "someone else's"}


def test_rules_sit_above_the_apps_own_limits():
    first, second = firewall.RULES
    get = lambda r: r["action"]["mitigate"]["rateLimit"]  # noqa: E731
    assert (get(first)["limit"], get(first)["window"]) == (30, 600) and (get(second)["limit"], get(second)["window"]) == (200, 60)
    assert get(first)["limit"] > limits.BURST[0]  # so the app's own message comes first
    assert second["conditionGroup"][0]["conditions"][1] == {"type": "path", "op": "pre", "neg": True, "value": "/api/extract"}


def test_apply_twice_then_remove():
    host = Host([OTHER])
    assert firewall.apply("t", "team", host) == ["added lca-read-limit", "added lca-api-limit"]
    assert firewall.apply("t", "team", host) == ["updated lca-read-limit", "updated lca-api-limit"] and len(host.rules) == 3
    assert firewall.remove("t", "team", host) == ["removed lca-read-limit", "removed lca-api-limit"]
    assert host.rules == {"x": OTHER} and firewall.remove("t", "team", host) == ["no rules of ours were there"]


def test_a_failed_second_rule_undoes_the_first():
    host = Host([OTHER], fail={2})
    with pytest.raises(firewall.Failed, match="lca-api-limit failed.*as they were before"):
        firewall.apply("t", "team", host)
    assert host.rules == {"x": OTHER}
    old = {**firewall.RULES[0], "id": "r1", "active": False}
    host = Host([old], fail={2})
    with pytest.raises(firewall.Failed):
        firewall.apply("t", "team", host)
    assert host.rules == {"r1": old}
    with pytest.raises(firewall.Failed, match="may be in force"):
        firewall.apply("t", "team", Host(fail={2, 3}))


def test_nothing_is_sent_by_default_and_failure_has_an_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(firewall, "_call", lambda *a, **k: pytest.fail("sent"))
    assert firewall.main([]) == 0 and json.loads(capsys.readouterr().out) == firewall.RULES
    assert firewall.main(["--aply"]) == 2
    monkeypatch.setenv("VERCEL_TOKEN", "t")
    monkeypatch.setenv("VERCEL_TEAM_ID", "team")
    monkeypatch.setattr(firewall, "apply", lambda *a: (_ for _ in ()).throw(firewall.Failed("x")))
    assert firewall.main(["--apply"]) == 1 and "FAILED" in capsys.readouterr().err


# --- what the pages say
PRIVACY = (ROOT / "public/privacy.html").read_text()


def test_privacy_page_keeps_its_exact_words():
    assert ("It drops the time of each read after about 10 minutes. It keeps each address with its number of reads for the day, "
            "and a total for everyone, until midnight UTC.") in PRIVACY
    for words in ("All of this is only in server memory and is never saved.", "It goes sooner when the server restarts.", "this happens when it wakes",
                  "The time of each read: about 10 minutes, in server memory. Each address with its number of reads for the day, and the total for everyone: until midnight UTC",
                  "Our host may also count requests per IP address for up to 10 minutes."):
        assert words in PRIVACY, words
    assert "drops an address" not in PRIVACY


def test_what_is_kept_and_for_how_long_is_what_the_page_says(clock, monkeypatch):
    monkeypatch.setattr("builtins.open", lambda *a, **k: pytest.fail("opened a file"))
    limits.take("203.0.113.1")
    assert limits._hits == {"203.0.113.1": [NOON]}  # the time of each read
    assert limits._day == {"date": "2027-03-12", "total": 1, "addresses": {"203.0.113.1": 1}}  # the address with its number, and the total
    advance(601)
    assert limits._hits == {} and limits._day["addresses"] == {"203.0.113.1": 1}  # the time is gone, the number stays
    advance(43_200 - 601 - 1)
    assert limits._day["total"] == 1 and limits._day["addresses"]
    advance(1.1)  # midnight UTC
    assert limits._day == {"date": "2027-03-13", "total": 0, "addresses": {}}


def test_limits_keeps_nothing_else_and_writes_nothing():
    source = (ROOT / "src/lcacheck/limits.py").read_text()
    state = {k for k, v in vars(limits).items() if isinstance(v, (dict, list, set)) and not k.startswith("__")}
    assert state == {"_hits", "_day"}
    for word in ("open(", "write", "print(", "logging", "sqlite", "socket", "urllib"):
        assert word not in source.replace("Nothing is written to disk.", ""), word


def test_the_page_opens_samples_on_their_own_route_and_explains_a_host_limit():
    js = (ROOT / "public/app.js").read_text()
    assert 'body.sample ? "/api/sample" : "/api/extract"' in js and "Too many requests in a short time. Please wait a few minutes." in js
    assert (ROOT / "api/sample.py").exists()
