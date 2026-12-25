"""A stand-in for the Token Factory chat endpoint, for tests. Replies with tests/e2e/mock-reply.json.

    python3 tools/mock_tf.py <port> <reply.json> [mode]

Modes (see MODES) switch the reply to one of the ways a real service misbehaves. GET /mode/<name> changes the mode
of a running mock; <name>:<n> uses it for the next n requests, then goes back to ok.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODES = ("ok", "fenced", "chatty", "reasoning", "thinking", "same_twice", "parts", "null", "empty", "length", "length_complete", "length_thinking", "no_schema",
         "always_400", "auth", "no_credit", "no_credit_403", "busy", "error_500", "error_503", "wrong_shape", "missing_key", "truncated", "draft_then_other", "draft_then_broken", "draft_then_short", "nested", "prose",
         "not_json", "no_choices", "slow", "slow_500", "slow_no_schema", "drip")


def message(mode: str, reply: dict) -> dict:
    """The choice object for a mode."""
    good = json.dumps(reply)
    draft = json.dumps({"fields": {k: {"value": "DRAFT", "confidence": 1} for k in reply["fields"]}})
    short = json.dumps({"fields": {k: v for k, v in reply["fields"].items() if k != "notice_end"}})
    content = {
        "fenced": f"```json\n{json.dumps(reply, indent=2)}\n```",
        "chatty": f"Here is the result:\n{good}\nLet me know if {{anything}} else is needed.",
        "reasoning": f"<think>The form {{page 1}} has {{\"a\": 1}}. Now the answer.</think>\n{good}",
        "same_twice": f"{good}\nFinal:\n{good}", "draft_then_other": f"{draft} final {good}", "draft_then_broken": f"{draft} final {good[:-1]}",
        "draft_then_short": f"{draft} final {short}", "nested": f'{{"thinking": oops {draft}}}', "length_thinking": None,
        "parts": [{"type": "text", "text": good[:40]}, {"type": "text", "text": good[40:]}],
        "null": None, "empty": "  \n", "length": good[:len(good) // 2], "length_complete": draft + good[:50],
        "wrong_shape": json.dumps({"answer": [1, 2, 3]}),
        "missing_key": json.dumps({"fields": {k: v for k, v in reply["fields"].items() if k != "offered_wage"}}),
        "truncated": good[:-20], "prose": "I cannot see a form on this page.",
    }.get(mode, good)
    extra = {"reasoning_content": f"THOUGHTS {draft}"} if mode.endswith("thinking") else {}
    return {"message": {"role": "assistant", "content": content, **extra},
            "finish_reason": "length" if mode.startswith("length") else "stop"}


def make_server(port: int, reply: dict, mode: str = "ok") -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            name, _, n = self.path.removeprefix("/mode/").partition(":")
            if name in MODES:
                self.server.mode, self.server.left = name, int(n) if n else None
            self.reply(200 if name in MODES else 404, b"{}")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            srv, mode = self.server, self.server.mode
            srv.seen.append(body)
            if srv.left is not None:
                srv.left -= 1
                if srv.left <= 0:
                    srv.mode, srv.left = "ok", None
            strict = body.get("response_format", {}).get("type") == "json_schema"
            ok = (self.headers.get("Authorization") == "Bearer test-key" and (strict or mode.endswith("no_schema"))
                  and any(c.get("type") == "image_url" for c in body["messages"][0]["content"]))
            if not ok or mode == "always_400":
                return self.reply(400, b'{"error": "bad request SECRET-DETAIL"}')
            if mode.startswith("slow_"):
                time.sleep(0.6)
            if mode.endswith("no_schema") and strict:
                return self.reply(400, b'{"error": {"message": "response_format json_schema is not supported"}}')
            if mode in ("no_credit", "no_credit_403"):
                return self.reply(402 if mode == "no_credit" else 403, b'{"detail": "Insufficient balance SECRET-DETAIL"}')
            status = {"auth": 401, "slow_500": 500, "slow_no_schema": 500, "busy": 429, "error_500": 500, "error_503": 503}.get(mode)
            if status:
                return self.reply(status, b'{"error": "SECRET-DETAIL"}')
            if mode == "not_json":
                return self.reply(200, b"<html>gateway</html>")
            if mode == "no_choices":
                return self.reply(200, b'{"error": "SECRET-DETAIL"}')
            if mode == "slow":
                time.sleep(4)
            self.reply(200, json.dumps({"choices": [message(mode, reply)]}).encode(), drip=mode == "drip")

        def reply(self, status, data, drip=False):
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if drip:  # never quiet long enough for a socket timeout
                    for i in range(20):
                        self.wfile.write(data[i:i + 1])
                        self.wfile.flush()
                        time.sleep(0.2)
                self.wfile.write(data[20 if drip else 0:])
            except OSError:  # the reader gave up first
                pass

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), H)
    server.daemon_threads = True
    server.mode, server.left, server.seen = mode, None, []
    return server


if __name__ == "__main__":
    with open(sys.argv[2]) as f:
        make_server(int(sys.argv[1]), json.load(f), sys.argv[3] if len(sys.argv) > 3 else "ok").serve_forever()
