import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from http.server import BaseHTTPRequestHandler  # noqa: E402

from lcacheck.entry import make_handler  # noqa: E402


class handler(make_handler("/api/extract"), BaseHTTPRequestHandler):
    pass
