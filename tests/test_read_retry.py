"""A reply cut off at the output limit is asked for once more, inside the day's total and the time limit."""
import json
import logging

import pytest

from pictures import png
from test_limits import BUSY, DOWN, NO_FORMAT, clock, page, post, said  # noqa: F401 (clock is a fixture)
from lcacheck import extraction, limits, web

GOOD = said(json.dumps({"fields": {k: {"value": None, "confidence": 1} for k in extraction.FIELDS}}))
CUT = said('{"fields": {"empl', "length")
CUT_MESSAGE = (502, {"error": "read_failed", "message": web.READ_ERRORS["cut_short"][1]})
IP = "203.0.113.1"


@pytest.fixture
def service(monkeypatch, clock):
    """Run: service(answer, ...) sets the replies in turn; .sent holds the bodies, .took the seconds each one takes."""
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setattr(extraction.time, "sleep", lambda s: None)
    now = [0.0]
    monkeypatch.setattr(extraction.time, "monotonic", lambda: now[0])

    class Service:
        sent, seconds, took = [], [], 12

        def __call__(self, *answers):
            def send(reader, body, seconds):
                self.sent.append(json.dumps(body))
                self.seconds.append(seconds)
                now[0] += self.took
                return answers[min(len(self.sent), len(answers)) - 1]

            monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", send)
            return self

    s = Service()
    s.sent, s.seconds = [], []
    return s


def counted():
    return limits._day["total"], limits._day["addresses"][IP], len(limits._hits[IP])


def test_cut_off_then_good(service, caplog):
    log = service(CUT, GOOD)
    with caplog.at_level(logging.DEBUG):
        status, out = post()
    assert status == 200 and out["mode"] == "live"
    assert len(log.sent) == 2 and log.sent[0] == log.sent[1] and log.seconds == [50, 38]
    assert counted() == (2, 1, 1)
    assert [r.getMessage() for r in caplog.records] == ["read_retry reason=cut_short status=200"]


def test_cut_off_twice(service):
    log = service(CUT, CUT, GOOD)
    assert post() == CUT_MESSAGE and len(log.sent) == 2 and counted() == (2, 1, 1)


def test_the_retry_repeats_the_request_that_was_cut_off(service):
    log = service(NO_FORMAT, CUT, GOOD)
    log.took = 5
    assert post()[0] == 200 and len(log.sent) == 3 and log.sent[1] == log.sent[2] != log.sent[0]


def test_no_retry_when_the_day_is_used_up(service, monkeypatch):
    monkeypatch.setenv("NEBIUS_DAILY_READS", "1")
    log = service(CUT, GOOD)
    assert post() == CUT_MESSAGE and len(log.sent) == 1 and counted() == (1, 1, 1)


@pytest.mark.parametrize("took,calls", [(24.9, 2), (30, 2), (30.1, 1), (31, 1)])  # 30 s leaves exactly 20, 30.1 leaves 19.9
def test_retry_needs_twenty_seconds_left(service, took, calls):
    log = service(CUT, GOOD)
    log.took = took
    status, out = post()
    assert len(log.sent) == calls and counted()[0] == calls
    assert status == 200 if calls == 2 else (status, out) == CUT_MESSAGE


@pytest.mark.parametrize("took,calls", [(20, 2), (21, 1)])
def test_a_slow_upload_leaves_less_time_to_retry(service, took, calls):
    log = service(CUT, GOOD)  # 15 s of upload leaves 40 to read, and the retry needs 20 of them
    log.took = took
    try:
        web.extract({"pages": [page(png(1237, 1600))]}, IP, 15)
    except web.HttpError as e:
        assert e.message == web.READ_ERRORS["cut_short"][1]
    assert len(log.sent) == calls


@pytest.mark.parametrize("answer,reason", [(BUSY, "busy"), (DOWN, "service_error")])
def test_the_second_answer_is_final(service, answer, reason):
    log = service(CUT, answer, GOOD)
    status, out = post()
    assert (status, out["message"]) == web.READ_ERRORS[reason] and len(log.sent) == 2 and counted() == (2, 1, 1)


@pytest.mark.parametrize("answer,reason", [
    ((401, b""), "account"), ((402, b""), "account"), ((400, b"bad"), "refused"), ((400, b"unsupported image"), "content"),
    (said("x", "content_filter"), "content"), (said(""), "empty_reply"), (said("no form here"), "no_json"),
    (said('{"fields": {}}'), "wrong_shape"), (said('{"fields": {"empl'), "unclear"), ((200, b"<html>"), "bad_reply")])
def test_other_failures_are_sent_once(service, answer, reason):
    log = service(answer, GOOD)
    status, out = post()
    assert (status, out["message"]) == web.READ_ERRORS[reason] and len(log.sent) == 1 and counted() == (1, 1, 1)


@pytest.mark.parametrize("reason", ["timeout", "unreachable"])
def test_a_lost_request_is_sent_once(service, monkeypatch, reason):
    sent = []

    def send(reader, body, seconds):
        sent.append(1)
        raise extraction.ReadError(reason)

    monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", send)
    status, out = post()
    assert (status, out["message"]) == web.READ_ERRORS[reason] and len(sent) == 1


def test_a_good_read_is_sent_once(service):
    log = service(GOOD)
    assert post()[0] == 200 and len(log.sent) == 1 and counted() == (1, 1, 1)


def test_the_clock_can_be_given():
    ticks = iter([0, 0, 40])
    reader = extraction.TokenFactoryExtractor(api_key="k", clock=lambda: next(ticks))
    reader._send = lambda body, seconds: CUT
    with pytest.raises(extraction.ReadError, match="cut_short"):
        reader.extract_pages([(b"x", "image/png")])
    assert reader.requests == 1
