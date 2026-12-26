"""The submission pack says only what the test results and the code say: write-up, film script, cards, captions, limits."""
import difflib
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "video"), str(ROOT / "tools")]
import build  # noqa: E402
import firewall  # noqa: E402
from lcacheck import extraction, web  # noqa: E402

read = lambda p: (ROOT / p).read_text()  # noqa: E731
ACC = read("docs/ACCURACY.md")
ROWS = [[c.strip() for c in r.strip("|").split("|")] for r in ACC.splitlines() if r.startswith("| scan-")]
COST = [float(r[-1]) for r in ROWS]
SECONDS = [float(r[-2]) for r in ROWS]
FIELDS_RIGHT = re.search(r"field accuracy ([\d.]+%)", ACC)[1]
AVERAGE = f"${statistics.mean(COST):.4f}"
WRITEUP, YOUTUBE, SPEC = read("devpost/SUBMISSION.md"), read("video/YOUTUBE.md"), read("video/SPEC.md")
LINES = {l["id"]: l for l in json.loads(read("video/narration.json"))["lines"]}
TIMING = json.loads(read("video/timing.json"))
SCENES = {s["id"]: s for s in TIMING["scenes"]}
PAGE, CAPTIONS = read("video/index.html"), read("video/captions.srt")


def demo(county, scan="fixtures/demo/demo-county.expected.json"):
    x = json.loads(read(scan))["expected"]
    return web.run_check({**{k: x[k] for k in extraction.FIELDS}, **({"worksite_county": county} if county else {})})


CITY, RURAL, STAMP = demo("Richmond city"), demo("Richmond County"), demo(None, "fixtures/scans/scan-14.expected.json")
# every dollar amount the pack may use, and where it comes from
MONEY = {AVERAGE, "$110,000", "$40", "$1.83", "$5,000", "$25",
         f"${float(CITY['prevailing']['yearly']):,.2f}", f"${float(RURAL['prevailing']['yearly']):,.2f}",
         f"${float(CITY['wage']['short']):,.2f}", f"${float(STAMP['prevailing']['hourly']):,.2f}"}


def test_the_wage_story_is_what_the_check_says():
    assert CITY["verdict"]["headline"] == "The offered wage is below the floor" and "$6,646.40 per year" in CITY["verdict"]["detail"]
    assert RURAL["verdict"]["ok"] and STAMP["verdict"]["ok"]
    austin = json.loads(read("fixtures/lca-06.json"))["extracted"]
    assert "$1.83 per hour" in web.run_check(austin)["verdict"]["detail"]
    x = json.loads(read("fixtures/demo/demo-county.expected.json"))["expected"]
    assert web._county(x) == (False, ["Richmond County", "Richmond city"])  # the site asks, as the film shows


@pytest.mark.parametrize("name,text", [("write-up", WRITEUP), ("youtube", YOUTUBE), ("spec", SPEC), ("captions", CAPTIONS), ("cards", PAGE),
                                       ("narration", " ".join(l["text"] for l in LINES.values()))])
def test_every_amount_and_percent_has_a_source(name, text):
    text = re.sub(r"\s+", " ", text)
    assert {m.rstrip(".,") for m in re.findall(r"\$[\d,]+(?:\.\d+)?", text)} <= MONEY, name
    assert set(re.findall(r"[\d.]+%", re.sub(r"(inset|transform)[^;]*;|<style>.*</style>|<script>.*</script>", "", text))) <= {FIELDS_RIGHT, "100%"}, name


def test_reader_numbers_match_the_accuracy_run():
    assert "wage-check verdict agreement 100.0%" in ACC and len(ROWS) == 17
    for text in (WRITEUP, YOUTUBE):
        assert f"{FIELDS_RIGHT} of fields" in text and "17 synthetic" in text
    assert f"{min(SECONDS):.1f} to {max(SECONDS):.1f} seconds" in WRITEUP and f"cost {AVERAGE} on average" in WRITEUP
    assert "100% of wage verdicts matched" in WRITEUP
    assert sum(r.count("FAIL") for r in ROWS) == 1 and "`Example Calloway Data LLC`, got `Example Callaway Data LLC`" in ACC  # "one letter"
    said = " ".join(l["text"] for l in LINES.values())
    assert f"On 17 synthetic test filings, {FIELDS_RIGHT} of the fields were right" in said
    assert "about a third of a cent" in said and 0.0028 <= statistics.mean(COST) <= 0.0038
    assert min(SECONDS) < 10 < max(SECONDS)
    for card in (FIELDS_RIGHT, "100%", AVERAGE, "17 synthetic test filings", "No real certified filing"):
        assert card in PAGE, card
    assert build.facts() == {"fields": FIELDS_RIGHT, "verdicts": "100%", "scans": "17", "cost": AVERAGE}


@pytest.mark.parametrize("text", [WRITEUP, YOUTUBE, PAGE, read("README.md"), " ".join(l["text"] for l in LINES.values())])
def test_accuracy_never_goes_without_the_caveat(text):
    assert "synthetic" in text and re.search(r"(not tested a|No|no) real certified filing", text)


def test_model_schema_and_page_count():
    assert len(extraction.FIELDS) == 15
    for text in (WRITEUP, YOUTUBE, PAGE, LINES["neb2"]["text"]):
        assert "15 fields" in re.sub(r"<br>|\s+", " ", text)
    for text in (WRITEUP, PAGE):
        assert "nvidia/Nemotron-3.5-Super-VL" in text and extraction.BASE_URL + "chat/completions" in text
    assert f"up to {web.MAX_PAGES} page images" in WRITEUP
    body = extraction.TokenFactoryExtractor(api_key="k").pages_body([(b"x", "image/png")])
    assert body["response_format"]["json_schema"]["strict"] is True and body["model"] == "nvidia/Nemotron-3.5-Super-VL"


def test_code_links_point_at_the_named_function():
    links = re.findall(r"main/([\w./]+)#L(\d+)\) `(\w+)`", WRITEUP)
    assert len(links) == 8
    for path, line, name in links:
        assert name in read(path).splitlines()[int(line) - 1], (path, line, name)


def test_film_length_chapters_and_captions():
    assert TIMING["total"] < 170 and f'data-duration="{TIMING["total"]}"' in PAGE
    chapters = [int(m) * 60 + int(s) for m, s in re.findall(r"^(\d):(\d\d) ", YOUTUBE, re.M)]
    starts = {int(s["start"]) for s in TIMING["scenes"]}
    assert chapters[0] == 0 and set(chapters) <= starts
    ends = chapters[1:] + [TIMING["total"]]
    assert all(b - a >= 10 for a, b in zip(chapters, ends))
    joined = lambda t: re.sub(r"\s+", " ", t).strip()  # noqa: E731
    cues = [joined(" ".join(b.split("\n")[2:])) for b in CAPTIONS.strip().split("\n\n")]
    assert joined(" ".join(cues)) == joined(" ".join(l["text"] for l in LINES.values()))


def test_film_clips_run_at_real_speed_and_keep_the_wait():
    take, a, b = build.CLIPS["read"]
    assert (take, a) == ("county", 0.0) and b >= 11.82  # the read came back at 11.82 s
    assert SCENES["read"]["dur"] >= b - a
    assert "setpts=PTS-STARTPTS" in read("video/build.py") and "playback-rate" not in PAGE


def test_no_personal_paths_or_keys_in_the_pack():
    files = [p for d in ("devpost", "video", "docs", "tools", "fixtures/demo") for p in subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", d], cwd=ROOT, text=True).split()]
    for p in [*files, "README.md", "LICENSE"]:
        if p.endswith((".png", ".pdf")):
            continue
        text = read(p)
        assert "/Users/" + "z" not in text, p
        assert set(re.findall(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text)) <= {"team@delvir.co", "pat@example.com"}, p
        assert not re.search(r"-----BEGIN|eyJ[A-Za-z0-9_-]{20}|ghp_\w+", text), p


def test_no_private_notes_in_the_repository():
    tracked = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, text=True).split()
    assert not [p for p in tracked if p.startswith("internal/") or "KIT" in p]
    for p in tracked:
        if p.startswith(("docs/", "devpost/", "video/", "tools/", "src/")) and p.endswith((".md", ".py", ".mjs", ".sh")):
            assert not re.search(r"\$24|credit left|requests per minute\.\s*$|[Ww]eak spot|\bowner\b", read(p), re.M), p


def test_one_reuse_statement_everywhere():
    start, end = "It reuses the wage-data builder, the wage tables and the look-up code", "has its own wording and code."
    said = {re.search(re.escape(start) + ".*?" + re.escape(end), text, re.S)[0] for text in (WRITEUP, read("README.md"))}
    assert len(said) == 1 and all("reuses one thing" not in t for t in (WRITEUP, read("README.md")))


def test_owner_and_site_operator_names():
    """The entrant owns the code (LICENSE); the company operates the live site (terms)."""
    owner, operator = "Gonzalo Alonso Castro", "Delvir Limited Liability Co."
    assert f"Copyright (c) 2026 {owner}" in read("LICENSE") and operator not in read("LICENSE")
    assert operator in read("public/terms.html") and owner in read("README.md") and operator in read("README.md")
    assert "Delvir LLC" not in read("LICENSE") + read("README.md") + WRITEUP


def test_video_notes_are_the_same_in_both_places():
    for line in ("Nebius, NVIDIA and Nemotron are named only to say what the project uses. No endorsement is implied.",
                 "The mouse pointer is drawn in, the page is enlarged, and pauses between steps are cut."):
        assert line in WRITEUP and line in YOUTUBE
    note = "Recorded on the live site. The mouse pointer is drawn in, the page is enlarged, and pauses between steps are cut."
    assert note in WRITEUP and note in YOUTUBE and "local copy" not in WRITEUP + YOUTUBE + SPEC
    assert {take for take, _, _ in build.CLIPS.values()} == {"county", "stamp"}  # the live takes; local ones end in -local


def test_captions_follow_the_voice():
    clock = lambda t: sum(float(x) * m for x, m in zip(t.replace(",", ".").split(":"), (3600, 60, 1)))  # noqa: E731
    cues = [(clock(a), clock(b)) for a, b in re.findall(r"(\S+) --> (\S+)", CAPTIONS)]
    assert all(b - a > 0.5 for a, b in cues) and all(a[1] <= b[0] + 0.002 for a, b in zip(cues, cues[1:])) and cues[-1][1] <= TIMING["total"]
    lines = {round(l["start"], 2) for l in TIMING["lines"]}
    assert lines <= {round(a, 2) for a, _ in cues}  # every spoken line starts a caption
    heard = json.loads(read("video/words.json"))
    plain = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    for i, l in LINES.items():
        same = difflib.SequenceMatcher(None, plain(l["text"]), plain("".join(w[0] for w in heard[i]))).ratio()
        assert same > 0.93, (i, same)
