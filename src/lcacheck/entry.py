"""Adapter from a BaseHTTPRequestHandler (Vercel Python runtime and the dev server) to web.handle."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from . import web


def make_handler(route: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        def _run(self, method: str):
            parts = urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            if length > web.MAX_BODY:
                left = min(length, 4 * web.MAX_BODY)  # read and drop it, or the sender may see a reset instead of the 413
                while left > 0 and (chunk := self.rfile.read(min(left, 65536))):
                    left -= len(chunk)
                status, headers, body = web.handle("POST", "/api/extract", {}, b" " * (web.MAX_BODY + 1))
            else:
                raw = self.rfile.read(length) if length else b""
                ip = (self.headers.get("x-forwarded-for") or self.client_address[0] or "-").split(",")[0].strip()
                status, headers, body = web.handle(method, route or parts.path, parse_qs(parts.query), raw, ip)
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
