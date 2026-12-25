"""Adapter from a BaseHTTPRequestHandler (Vercel Python runtime and the dev server) to web.handle."""
from __future__ import annotations

import re
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from . import web

BODY_SECONDS = 30  # for the whole body, however slowly it drips in: 4.2 MB at about 1.2 Mbps


def _body(handler: BaseHTTPRequestHandler, length: int, seconds: float, keep: bool = True) -> bytes:
    """Up to length bytes of the request body. TimeoutError if they do not arrive in time."""
    conn, chunks, deadline = handler.connection, [], time.monotonic() + seconds
    before = conn.gettimeout()
    try:
        while length > 0:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            conn.settimeout(left)
            chunk = handler.rfile.read1(min(length, 65536))  # one wait at most, so the deadline holds
            if not chunk:
                break
            length -= len(chunk)
            if keep:
                chunks.append(chunk)
    finally:
        conn.settimeout(before)
    return b"".join(chunks)


def _answer(handler: BaseHTTPRequestHandler, method: str, route: str | None) -> tuple[int, dict, bytes]:
    parts = urlsplit(handler.path)
    start = time.monotonic()
    declared = (handler.headers.get("Content-Length") or "0").strip()
    try:
        if not re.fullmatch(r"[0-9]{1,18}", declared):
            try:  # drop what was sent, or the sender may see a reset instead of the answer
                _body(handler, web.MAX_BODY, 0.5, keep=False)
            except TimeoutError:
                pass
            return web.error(400, "bad_request", "The request could not be read.")
        length = int(declared)
        if length > web.MAX_BODY:
            _body(handler, min(length, 4 * web.MAX_BODY), BODY_SECONDS, keep=False)  # same reason
            return web.handle("POST", "/api/extract", {}, b" " * (web.MAX_BODY + 1))
        raw = _body(handler, length, BODY_SECONDS)
    except TimeoutError:
        return web.error(408, "timeout", "Your request took too long to arrive. Check your connection and try again.")
    ip = (handler.headers.get("x-forwarded-for") or handler.client_address[0] or "-").split(",")[0].strip()
    return web.handle(method, route or parts.path, parse_qs(parts.query), raw, ip, time.monotonic() - start)


def make_handler(route: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        def _run(self, method: str):
            status, headers, body = _answer(self, method, route)
            if status in (400, 408, 413):
                self.close_connection = True  # part of the body may still be on its way
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._run("GET")

        def do_POST(self):
            self._run("POST")

        def log_message(self, *args):  # no request logging from our code
            pass

    return Handler
