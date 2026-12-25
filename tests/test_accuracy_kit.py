"""The accuracy-test kit: scans, answer files and the scorer. Needs Pillow; skipped without it."""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("PIL")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import eval_live  # noqa: E402
import make_scans  # noqa: E402
from lcacheck import extraction  # noqa: E402

SCANS = ROOT / "fixtures" / "scans"
ANSWERS = {p.name.split(".")[0]: json.loads(p.read_text()) for p in sorted(SCANS.glob("*.expected.json"))}
needs_pdftoppm = pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm not installed")


def reply(fields: dict) -> dict:
    return {"fields": {k: {"value": v, "confidence": 0.99} for k, v in fields.items()}}


# --- scans and answer files
def test_every_scan_has_a_complete_answer_file():
    scans = {p.stem for p in SCANS.iterdir() if p.suffix in (".png", ".pdf")}
    assert len(scans) >= 12 and scans == set(ANSWERS)
    assert sum(p.suffix == ".pdf" for p in SCANS.iterdir()) >= 2
    for name, a in ANSWERS.items():
        assert a["id"] == name and set(a["expected"]) == set(extraction.FIELDS), name
        clean, conf = extraction.validate(reply(a["expected"]))
        assert clean == a["expected"] and min(conf.values()) > 0, name


def test_first_cases_match_the_app_fixtures():
    for n in range(1, 9):
        want = dict(json.loads((ROOT / "fixtures" / f"lca-{n:02d}.json").read_text())["extracted"])
        got = dict(ANSWERS[f"scan-{n:02d}"]["expected"])
        assert got.pop("employer").startswith("Example ")
        want.pop("employer")
        assert got == want


@pytest.mark.parametrize("name", ["scan-01", "scan-12", "scan-15"])
def test_generator_is_deterministic(name):
    first, second = make_scans.render(ANSWERS[name]), make_scans.render(ANSWERS[name])
    assert first == second
    changed = {**ANSWERS[name], "render": {**ANSWERS[name]["render"], "seed": 999}}
    assert make_scans.render(changed)[1] != first[1]


def test_the_address_answer_is_what_the_scan_prints():
    seen = 0
    for name, a in ANSWERS.items():
        x, r = a["expected"], a["render"]
        assert x["worksite_address"] == make_scans.full_address(r.get("street"), r.get("city"), x["worksite_state"]), name
        seen += bool(x["worksite_address"])
    assert seen >= 9 and ANSWERS["scan-09"]["expected"]["worksite_address"] == "200 Example Avenue, Chicago, IL 00000"
    drift = json.loads(json.dumps(ANSWERS["scan-09"]))
    drift["render"]["city"] = "Peoria 00000"
    with pytest.raises(ValueError):
        make_scans.render(drift)


def test_a_street_without_its_city_is_a_miss():
    want = ANSWERS["scan-09"]["expected"]
    assert not eval_live.score(want, {**want, "worksite_address": "200 Example Avenue"})["fields"]["worksite_address"]


# --- scorer
def test_score_perfect_and_normalized():
    want = ANSWERS["scan-09"]["expected"]
    got = {**want, "employer": "  EXAMPLE  lakefront consulting llc. ", "worksite_address": "200 EXAMPLE AVENUE  Chicago IL, 00000.",
           "offered_wage": 1800.0}
    res = eval_live.score(want, got)
    assert all(res["fields"].values()) and res["verdict_agrees"] and res["critical_wrong"] == []


@pytest.mark.parametrize("field,value", [("offered_wage", 2100), ("wage_unit", "biweekly"), ("soc_code", "13-1199"),
                                         ("wage_level", "III")])
def test_score_flags_wrong_critical_field(field, value):
    want = ANSWERS["scan-09"]["expected"]
    res = eval_live.score(want, {**want, field: value})
    assert field in res["critical_wrong"]
    docs = [{"id": "d", **res}] + [{"id": f"ok{i}", **eval_live.score(want, want)} for i in range(99)]
    summary = eval_live.summarize(docs, 0.97)
    assert summary["field_accuracy"] > 0.99 and not summary["passed"]


def test_score_county_error_reaches_prevailing_wage_and_verdict():
    want = ANSWERS["scan-09"]["expected"]
    res = eval_live.score(want, {**want, "worksite_county": "Crook"})
    assert res["critical_wrong"] == ["prevailing_wage"] and not res["verdict_agrees"]


def test_failed_read_scores_nothing():
    res = eval_live.score(ANSWERS["scan-01"]["expected"], None)
    assert not any(res["fields"].values()) and not res["verdict_agrees"] and res["critical_wrong"]


# --- end to end against mocks
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_eval(base: str, tmp_path: Path, *extra: str, key: str = "test-key"):
    env = {**os.environ, "NEBIUS_API_KEY": key, "NEBIUS_BASE_URL": base}
    return subprocess.run([sys.executable, str(ROOT / "tools" / "eval_live.py"), "--report", str(tmp_path / "A.md"),
                           "--json", str(tmp_path / "a.json"), *extra], env=env, capture_output=True, text=True, timeout=300)


@pytest.mark.parametrize("wrong,code", [({}, 0), ({"offered_wage": 13000}, 1)])
def test_eval_against_mock_tf(tmp_path, wrong, code):
    (tmp_path / "reply.json").write_text(json.dumps(reply({**ANSWERS["scan-01"]["expected"], **wrong})))
    port = free_port()
    server = subprocess.Popen([sys.executable, str(ROOT / "tools" / "mock_tf.py"), str(port), str(tmp_path / "reply.json")])
    try:
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.05)
        done = run_eval(f"http://127.0.0.1:{port}/v1/", tmp_path, "--only", "scan-01")
    finally:
        server.terminate()
        server.wait(timeout=10)
    assert done.returncode == code, done.stderr
    assert "MOCK RUN" in done.stdout and "test-key" not in done.stdout + done.stderr
    result = json.loads((tmp_path / "a.json").read_text())
    assert result["date"] and result["summary"]["passed"] is (code == 0)
    assert "test-key" not in (tmp_path / "A.md").read_text() + (tmp_path / "a.json").read_text()


@needs_pdftoppm
def test_eval_perfect_run_over_every_scan(tmp_path):
    by_image = {}
    for name, a in ANSWERS.items():
        path = next(p for p in (SCANS / f"{name}.png", SCANS / f"{name}.pdf") if p.exists())
        by_image[base64.b64encode(eval_live.pages_for(path)[0][0]).decode()] = a["expected"]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            url = body["messages"][0]["content"][1]["image_url"]["url"]
            fields = by_image[url.split(",", 1)[1]]
            data = json.dumps({"choices": [{"message": {"content": json.dumps(reply(fields))}}],
                               "usage": {"prompt_tokens": 2000, "completion_tokens": 500}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        done = run_eval(f"http://127.0.0.1:{server.server_port}/v1/", tmp_path, "--price-in", "1", "--price-out", "2",
                        key="secret-key-value")
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    result = json.loads((tmp_path / "a.json").read_text())
    s = result["summary"]
    assert s["documents"] == len(ANSWERS) and s["field_accuracy"] == 1 and s["verdict_agreement"] == 1
    assert result["docs"][0]["cost"] == pytest.approx(0.003)
    assert {d["id"]: d["pages"] for d in result["docs"]}["scan-15"] == 3
    assert "secret-key-value" not in done.stdout + done.stderr + (tmp_path / "a.json").read_text()


def test_eval_without_key_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    assert eval_live.main(["--report", str(tmp_path / "A.md"), "--json", str(tmp_path / "a.json")]) == 2
    assert not (tmp_path / "A.md").exists()
