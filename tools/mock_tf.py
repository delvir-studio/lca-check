"""A stand-in for the Token Factory chat endpoint, for tests. Replies with tests/e2e/mock-reply.json.

    python3 tools/mock_tf.py <port> <reply.json>
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = json.loads(open(sys.argv[2]).read())


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ok = (self.headers.get("Authorization") == "Bearer test-key" and body.get("response_format", {}).get("type") == "json_schema"
              and any(c.get("type") == "image_url" for c in body["messages"][0]["content"]))
        out = {"choices": [{"message": {"role": "assistant", "content": json.dumps(REPLY)}}]} if ok else {"error": "bad request"}
        data = json.dumps(out).encode()
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
