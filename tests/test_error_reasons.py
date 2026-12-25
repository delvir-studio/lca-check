"""What an error from the reading service means for the visitor: status code and specific phrases."""
import base64
import json

import pytest
import pictures

from lcacheck import extraction, limits, web

CASES = [
    # out of credit or on hold: reading is paused
    (402, "", "account"), (402, "Payment Required", "account"), (401, "", "account"),
    (403, "Your balance is negative.", "account"), (403, "Insufficient balance", "account"), (400, "insufficient funds", "account"),
    (429, "You exceeded your current quota, please check your plan and billing details: https://x.test/billing", "account"),
    (429, '{"error": {"code": "insufficient_quota"}}', "account"), (429, "Quota exceeded", "account"), (403, "quota has been exceeded", "account"),
    (429, "All credits have been used up", "account"), (403, "Account is suspended", "account"),
    (429, "Budget exhausted for project", "account"), (403, "Spending limit reached", "account"), (429, "You have reached your monthly spend limit", "account"),
    (403, "Project budget has been exceeded", "account"),
    # busy, whatever else the text links to
    (429, "", "busy"), (429, "Too many requests. See https://tokenfactory.test/billing for higher limits.", "busy"),
    (429, "Rate limit reached: 60 requests per minute. Upgrade at www.x.test/billing/insufficient-balance", "busy"),
    (429, "Quota exceeded for requests per minute", "busy"), (429, "Insufficient capacity, try again later", "busy"), (429, "Visit billing to raise your tier", "busy"),
    (429, "Token quota exceeded for this minute", "busy"), (429, "Quota exceeded: 60 RPM", "busy"), (429, "Token budget exceeded for the current minute", "busy"),
    (429, "Request too large for this model on tokens per minute", "busy"),
    # it cannot or will not read this file
    (400, "Image too large", "content"), (413, "The image size is too large", "content"), (400, "Invalid image", "content"), (400, '{"code": "invalid_image_url"}', "content"),
    (400, "This model's maximum context length is 131072 tokens", "content"), (422, "Unsupported image format", "content"), (400, "Too many images in the request", "content"),
    (403, "This request was blocked by our content policy", "content"), (400, '{"code": "content_filter"}', "content"), (403, "The image was flagged by moderation", "content"),
    (400, "Unable to process this image", "content"), (403, "Your input violates our usage policies. https://x.test/billing", "content"),
    # anything else
    (403, "", "refused"), (403, "Forbidden", "refused"), (404, "model not found", "refused"), (400, "invalid value for temperature", "refused"), (400, "the limit reached an unknown state", "refused"), (400, "bad request, see https://x.test/billing", "refused"),
    (500, "insufficient balance", "service_error"), (503, "rate limit", "service_error"),
]


@pytest.mark.parametrize("status,text,reason", CASES)
def test_reason(status, text, reason):
    assert extraction.error_reason(status, text.encode()) == reason
    assert extraction.error_reason(status, text.upper().encode() + b"\xff") == reason


@pytest.mark.parametrize("status,text,reason", CASES)
def test_the_visitor_sees_our_words_only(monkeypatch, caplog, status, text, reason):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("NEBIUS_DAILY_READS", "100")
    monkeypatch.setattr(extraction.time, "sleep", lambda s: None)
    monkeypatch.setattr(extraction.TokenFactoryExtractor, "_send", lambda self, body, seconds: (status, f"{text} PROVIDER-WORDS".encode()))
    limits.reset()
    body = {"pages": [{"mime": "image/png", "data": base64.b64encode(pictures.png(400, 520)).decode()}]}
    code, _, out = web.handle("POST", "/api/extract", {}, json.dumps(body).encode())
    want = web.READ_ERRORS[reason]
    assert (code, json.loads(out)) == (want[0], {"error": "read_failed", "message": want[1]})
    assert (want[1] == web.PAUSED) == (reason == "account")
    assert "PROVIDER-WORDS" not in caplog.text and "PROVIDER-WORDS" not in out.decode()
    limits.reset()


def test_a_filtered_reply_is_about_the_file():
    with pytest.raises(extraction.ReadError) as e:
        extraction._reply_text(b'{"choices": [{"message": {"content": null}, "finish_reason": "content_filter"}]}')
    assert e.value.reason == "content"
