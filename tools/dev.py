"""Local server: static files from public/ with the production headers, /api/* through the same handler code.

    python3 tools/dev.py [port]
"""
import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lcacheck.entry import make_handler  # noqa: E402

CONFIG = json.loads((ROOT / "vercel.json").read_text())
HEADERS = {h["key"]: h["value"] for block in CONFIG["headers"] if block["source"] == "/(.*)" for h in block["headers"]}
Api = make_handler(None)


class Dev(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript", ".wasm": "application/wasm"}

    def end_headers(self):
        for k, v in HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def _api(self, method):
        Api._run(self, method)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        path = self.path.split("?")[0]
        if path.startswith("/_vercel/insights/"):  # the host serves this in production
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path != "/" and (ROOT / "public" / (path.lstrip("/") + ".html")).exists():
            self.path = path + ".html"
        elif not (ROOT / "public" / path.lstrip("/")).exists():
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            body = (ROOT / "public" / "404.html").read_bytes()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self._api("POST")
        self.send_error(405)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    ThreadingHTTPServer.request_queue_size = 128  # the default of 5 drops connections when several pages load at once
    ThreadingHTTPServer(("127.0.0.1", port), partial(Dev, directory=str(ROOT / "public"))).serve_forever()
