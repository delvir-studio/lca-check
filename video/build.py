# Builds the film's project from the recordings, the voice and the test results: clips, stills, timing.json, index.html, captions.srt.
#   python3 build.py [--no-media]      (--no-media: keep the clips and stills already made)
# Numbers about the reader come from docs/ACCURACY.md through facts(); nothing is typed twice.
import difflib, json, re, statistics, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "video"
W = "assets"


def facts() -> dict:
    t = (ROOT / "docs/ACCURACY.md").read_text()
    cost = [float(r.rstrip(" |").split("|")[-1]) for r in t.splitlines() if r.startswith("| scan-")]
    return {"fields": re.search(r"field accuracy ([\d.]+%)", t)[1], "verdicts": re.search(r"verdict agreement (\d+)\.0%", t)[1] + "%",
            "scans": re.search(r"(\d+) synthetic scans", t)[1], "cost": f"${statistics.mean(cost):.4f}"}


# clip name: (take, from, to) in seconds of the recording. Every clip plays at the speed it happened.
CLIPS = {"read": ("county", 0.0, 11.97), "confirm": ("county", 11.87, 22.47), "below": ("county", 22.62, 33.3),
         "rural": ("county", 34.17, 44.55), "second": ("stamp", 11.6, 22.6), "packet": ("stamp", 22.9, 30.6)}
# scene: (voice lines, lead, tail, shortest)
SCENES = [("hook", ["hook"], 0.5, 0.6, 0), ("doc", ["doc"], 0.5, 0.7, 0), ("read", ["read1", "read2"], 0.4, 0.4, 11.97),
          ("confirm", ["confirm"], 0.3, 0.5, 10.6), ("below", ["below"], 0.4, 0.5, 10.6), ("rural", ["rural"], 0.6, 0.8, 10.3),
          ("stamp", ["stamp1"], 0.5, 0.6, 0), ("second", ["stamp2"], 3.6, 0.8, 11.0), ("packet", ["packet"], 0.4, 0.8, 14.4),
          ("nebius", ["neb1", "neb2", "neb3"], 0.5, 0.9, 0), ("accuracy", ["acc1", "acc2"], 0.5, 0.8, 0), ("cost", ["cost"], 0.5, 0.8, 0),
          ("close", ["close"], 0.5, 4.2, 0)]
GAP = 0.45


def run(*a, **k):
    subprocess.run(a, check=True, **k)


def seconds(p) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))


def media():
    (HERE / W / "clips").mkdir(parents=True, exist_ok=True)
    for name, (take, a, b) in CLIPS.items():
        # the last frame is held for up to 6 s if the voice runs longer; no frame is sped up or left out
        run("ffmpeg", "-v", "error", "-y", "-safe", "0", "-f", "concat", "-i", f"raw/{take}/frames.txt", "-vf",
            f"fps=30,trim={a}:{b},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=6,format=yuv420p", "-c:v", "libx264", "-crf", "12",
            "-g", "15", "-movflags", "+faststart", f"{W}/clips/{name}.mp4", cwd=HERE)
    run("cp", str(ROOT / "fixtures/demo/demo-county.png"), str(HERE / W / "doc.png"))
    run("cp", str(ROOT / "fixtures/scans/scan-14.png"), str(HERE / W / "stamp.png"))
    run("pdftoppm", "-r", "200", "-png", "raw/stamp/packet.pdf", f"{W}/packet", cwd=HERE)
    for p in sorted((ROOT / "fixtures/scans").iterdir()):
        if p.suffix in (".png", ".pdf"):
            src = p
            if p.suffix == ".pdf":
                run("pdftoppm", "-r", "50", "-f", "1", "-singlefile", "-png", str(p), f"{W}/t", cwd=HERE); src = HERE / W / "t.png"
            run("ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", "scale=170:220", f"{W}/thumb-{p.stem}.png", cwd=HERE)


def timing() -> dict:
    t, out = 0.0, {"scenes": [], "lines": []}
    for name, ids, lead, tail, least in SCENES:
        s0 = t
        t += lead
        for k, i in enumerate(ids):
            t += GAP if k else 0
            d = seconds(HERE / W / "voice" / f"{i}.wav")
            out["lines"].append({"id": i, "scene": name, "start": round(t, 2), "local": round(t - s0, 2), "dur": round(d, 2)})
            t += d
        t = max(t + tail, s0 + least)
        out["scenes"].append({"id": name, "start": round(s0, 2), "dur": round(t - s0, 2)})
    out["total"] = round(t, 2)
    (HERE / "timing.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def cue_starts(cues: list[str], words: list, dur: float) -> list[float]:
    """When each caption's first word is spoken, from the word times of that voice line."""
    key = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
    script, first = [], []
    for c in cues:
        first.append(len(script)); script += [key(w) for w in c.split()]
    match = {a + k: b + k for a, b, n in difflib.SequenceMatcher(None, script, [key(w[0]) for w in words], autojunk=False).get_matching_blocks() for k in range(n)}
    near = lambda i: words[match[i]][1] if i in match else words[min(len(words) - 1, round(i * len(words) / len(script)))][1]
    return [0.0] + [min(dur, near(i)) for i in first[1:]]


def captions(tim: dict):
    heard = json.loads((HERE / "words.json").read_text())
    said = {l["id"]: l["text"] for l in json.loads((HERE / "narration.json").read_text())["lines"]}
    stamp = lambda t: "{:02}:{:02}:{:02},{:03}".format(*(lambda ms: (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000))(round(t * 1000)))
    out = []
    for l in tim["lines"]:
        cues = []
        for s in re.split(r"(?<=[.?!\"])\s+(?=[A-Z])", said[l["id"]]):
            while len(s) > 84:
                cut = max((m.start() for m in re.finditer(r"[,:]\s", s) if 25 < m.start() < 84 and len(s) - m.start() > 20), default=None)
                if cut is None:
                    cut = min((m.start() for m in re.finditer(" ", s)), key=lambda k: abs(k - len(s) // 2))
                cues.append(s[:cut + 1].strip()); s = s[cut + 1:].strip()
            cues.append(s)
        starts = [l["start"] + t for t in cue_starts(cues, heard[l["id"]], l["dur"])]
        for c, t0, t1 in zip(cues, starts, [*starts[1:], l["start"] + l["dur"]]):
            if len(c) > 42:
                i = min((m.start() for m in re.finditer(" ", c)), key=lambda k: abs(k - len(c) // 2)); c = c[:i] + "\n" + c[i + 1:]
            out.append(f"{len(out) + 1}\n{stamp(t0)} --> {stamp(t1)}\n{c}\n")
    (HERE / "captions.srt").write_text("\n".join(out))


def page(tim: dict) -> str:
    f = facts()
    S = {s["id"]: s for s in tim["scenes"]}
    L = {l["id"]: l["start"] for l in tim["lines"]}
    at = lambda s, d=0.0: round(S[s]["start"] + d, 2)
    end = lambda s: round(S[s]["start"] + S[s]["dur"], 2)
    clip = lambda s, body, cls="": f'<div id="s-{s}" class="clip scene {cls}" data-start="{at(s)}" data-duration="{S[s]["dur"]}" data-track-index="2">{body}</div>'
    video = lambda s: f'<div class="cam" id="cam-{s}" data-layout-allow-overflow><video id="v-{s}" class="clip" src="{W}/clips/{s}.mp4" muted playsinline data-start="{at(s)}" data-duration="{S[s]["dur"]}" data-track-index="1"></video></div>'
    chip = lambda i, s, text, a=0.0, d=None, top=False: f'<div id="{i}" class="clip chip{" top" if top else ""}" data-start="{at(s, a)}" data-duration="{d or round(S[s]["dur"] - a, 2)}" data-track-index="3">{text}</div>'
    stem = lambda n: f"{W}/thumb-scan-{n:02d}.png"
    html = [
        clip("hook", '<p class="k">H-1B Labor Condition Application</p><h1 id="h1a">Pay at least the<br>prevailing wage.</h1><h1 id="h1b" class="red">One wrong line,<br>and the pay falls short.</h1>'),
        clip("doc", f'<div class="cam" id="cam-doc" data-layout-allow-overflow><img id="i-doc" class="paper" src="{W}/doc.png" alt="Sample filing"><div class="hl" id="d-county" style="left:372px;top:818px;width:882px;height:58px"></div><div class="hl" id="d-pay" style="left:373px;top:874px;width:586px;height:57px"></div><div class="hl" id="d-floor" style="left:375px;top:971px;width:586px;height:56px"></div></div><div class="chip" id="c-doc">Sample filing: made-up employer</div>'),
        video("read"), chip("c-read", "read", "Live site, real speed", top=True),
        video("confirm"), video("below"), video("rural"), chip("c-rural", "rural", "Same filing, same pay, other Richmond", 0, 5.8),
        clip("stamp", f'<div class="cam" id="cam-stamp" data-layout-allow-overflow><img id="i-stamp" class="paper" src="{W}/stamp.png" alt="Second sample filing"></div><div class="chip">Second sample filing: made-up employer</div>'),
        video("second"), chip("c-second", "second", "Live site. The 6-second read is not shown.", 0, 4.0),
        video("packet"),
        f'<div id="p-packet" class="clip packet" data-start="{at("packet", 6.0)}" data-duration="{round(S["packet"]["dur"] - 6.0, 2)}" data-track-index="4"><img id="pk1" src="{W}/packet-1.png" alt="Packet page 1"><img id="pk2" src="{W}/packet-2.png" alt="Packet page 2"></div>',
        clip("nebius", '''<p class="k">How it uses Nebius</p>
<div class="flow"><div class="st" id="n1"><b>Our server</b><span>sends the page images</span></div><div class="ar" id="a1"></div>
<div class="st mid" id="n2"><b>Nebius Token Factory</b><span id="n2m">NVIDIA Nemotron 3.5 Super VL</span><span id="n2f">reads the pages and<br>returns 15 fields</span></div><div class="ar" id="a2"></div>
<div class="st" id="n3"><b>Our own code</b><span>checks them against the Department of Labor wage tables</span></div></div>
<pre id="ncode">POST https://api.tokenfactory.nebius.com/v1/chat/completions
model            nvidia/Nemotron-3.5-Super-VL
response_format  json_schema, strict</pre>'''),
        clip("accuracy", f'''<p class="k">Tested on {f["scans"]} synthetic test filings</p><div class="strip">{"".join(f'<img class="th" src="{stem(n)}" alt="">' for n in range(1, int(f["scans"]) + 1))}</div>
<div class="two"><div id="ac1"><div class="big">{f["fields"]}</div><p>of fields right</p></div><div id="ac2"><div class="big">{f["verdicts"]}</div><p>of wage verdicts matched</p></div></div>
<p class="note" id="ac3">Synthetic test filings only. No real certified filing has been tested yet.</p>'''),
        clip("cost", f'<div class="two tall"><div id="co1"><div class="big">{f["cost"]}</div><p>average cost to read one of the<br>synthetic test filings</p></div><div id="co2"><div class="big sm">Read once,<br>then dropped.</div><p>Your file is not stored after the request.</p></div></div>'),
        clip("close", '<div class="mark"><i></i>LCA Check</div><h1 id="cl1">Check the wage before you file.</h1><p class="url" id="cl2">lcacheck.delvir.co</p><p class="note" id="cl3">Not legal advice. Sample employers are made up; the wage tables are the Department of Labor\'s. A Delvir product.</p>', "end"),
    ]
    sound = [f'<audio id="a-{l["id"]}" class="clip" src="{W}/voice/{l["id"]}.wav" data-start="{l["start"]}" data-duration="{l["dur"]}" data-track-index="5" data-volume="1"></audio>' for l in tim["lines"]]
    clicks = [at("read", 1.85), at("confirm", 10.5), at("rural", 5.15), at("second", 5.65), at("packet", 5.75)]
    sound += [f'<audio id="fx-{i}" class="clip" src="{W}/sfx/click.mp3" data-start="{t}" data-duration="0.37" data-track-index="6" data-volume="0.5"></audio>' for i, t in enumerate(clicks)]
    js = f'''
const tl = gsap.timeline({{ paused: true }});
const cam = (x, y, s) => ({{ x: 960 - s * x, y: 540 - s * y, scale: s }});
const push = (id, c, at) => tl.to("#cam-" + id, {{ ...c, duration: 0.9, ease: "power2.inOut" }}, at);
const up = (sel, at, stagger = 0) => tl.fromTo(sel, {{ opacity: 0, y: 26 }}, {{ opacity: 1, y: 0, duration: 0.5, ease: "power3.out", stagger }}, at);
const draw = (sel, at) => tl.fromTo(sel, {{ clipPath: "inset(0 100% 0 0)" }}, {{ clipPath: "inset(0 0% 0 0)", duration: 0.35, ease: "power2.out" }}, at);
up("#h1a", {at("hook", 0.3)}); up("#h1b", {at("hook", 5.6)});
tl.set("#cam-doc", cam(960, 640, 1), 0); push("doc", cam(860, 870, 1.55), {at("doc", 2.2)});
draw("#d-county", {at("doc", 3.0)}); draw("#d-pay", {at("doc", 4.6)}); draw("#d-floor", {at("doc", 8.0)});
push("confirm", cam(1280, 620, 1.45), {at("confirm", 5.0)});
tl.set("#cam-below", cam(738, 415, 1.3), {at("below")});
push("rural", cam(738, 415, 1.3), {at("rural", 5.9)});
tl.set("#cam-stamp", cam(960, 640, 1), 0); push("stamp", cam(760, 885, 1.9), {at("stamp", 0.4)});
push("second", cam(738, 415, 1.3), {at("second", 6.4)});
tl.set("#pk1", {{ y: -60 }}, 0); tl.fromTo("#pk1", {{ x: 1800 }}, {{ x: 0, duration: 0.6, ease: "power3.out" }}, {at("packet", 6.0)});
tl.set("#pk2", {{ y: -60 }}, 0); tl.fromTo("#pk2", {{ x: 1800 }}, {{ x: 0, duration: 0.6, ease: "power3.out" }}, {at("packet", 10.0)});
tl.to("#pk2", {{ y: -290, duration: 1.4, ease: "power2.inOut" }}, {at("packet", 11.6)});
up("#n1", {at("nebius", 0.05)}); up("#ncode", {at("nebius", 0.5)}); draw("#a1", {at("nebius", 1.2)}); up("#n2", {at("nebius", 1.5)});
up("#n2m", {L["neb2"] + 0.4:.2f}); up("#n2f", {L["neb2"] + 4.0:.2f}); draw("#a2", {L["neb3"] + 1.8:.2f}); up("#n3", {L["neb3"] + 2.1:.2f});
up(".th", {at("accuracy", 0.4)}, 0.05); up("#ac1", {L["acc1"] + 2.4:.2f}); up("#ac2", {L["acc1"] + 5.2:.2f}); up("#ac3", {L["acc2"]:.2f});
up("#co1", {at("cost", 0.0)}); up("#co2", {L["cost"] + 2.4:.2f});
up("#cl1", {at("close", 0.6)}); up("#cl2", {at("close", 1.4)}); up("#cl3", {at("close", 2.0)});
window.__timelines = window.__timelines || {{}}; window.__timelines["main"] = tl;'''
    css = '''
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1920px;height:1080px;overflow:hidden;background:#f5f2ea}
#root{position:relative;width:1920px;height:1080px;background:#f5f2ea;color:#17212b;font-family:'Inter',sans-serif;overflow:hidden}
.scene{position:absolute;inset:0;padding:130px 150px;overflow:hidden}
.cam{position:absolute;left:0;top:0;width:1920px;height:1080px;transform-origin:0 0}
.cam video{position:absolute;left:0;top:0;width:1920px;height:1080px}
.paper{position:absolute;left:310px;top:0;width:1300px;box-shadow:0 0 0 2px #b9b09f}
.hl{position:absolute;border:4px solid #9a3a24;transform:rotate(-0.8deg)}
.k{font-weight:700;font-size:30px;letter-spacing:3px;text-transform:uppercase;color:#2c5d4c}
h1{font-family:'EB Garamond',serif;font-weight:600;font-size:140px;line-height:1.05;letter-spacing:-2px;margin-top:50px}
.red{color:#9a3a24}
.chip{position:absolute;left:96px;bottom:70px;background:#17212b;color:#f5f2ea;font-weight:700;font-size:32px;padding:16px 26px;border-radius:6px}
.chip.top{left:760px;bottom:auto;top:18px}
.packet{position:absolute;inset:0;background:#f5f2ea}
.packet img{position:absolute;left:160px;top:0;width:1600px;box-shadow:0 0 0 2px #b9b09f}
.flow{display:flex;align-items:stretch;margin-top:90px}
.st{width:420px;border-top:6px solid #17212b;padding-top:26px;font-size:36px;line-height:1.3;color:#33404d}
.st.mid{width:560px;border-color:#2c5d4c}
.st b{display:block;font-family:'EB Garamond',serif;font-weight:600;font-size:58px;line-height:1.1;color:#17212b;margin-bottom:18px}
.st span{display:block}
.st #n2m{font-weight:700;color:#2c5d4c}
.ar{position:relative;width:110px;height:30px;margin-top:-12px;background:linear-gradient(#2c5d4c,#2c5d4c) 0 50%/84px 6px no-repeat}
.ar::after{content:"";position:absolute;right:4px;top:0;border:15px solid transparent;border-left:24px solid #2c5d4c;border-right:0}
pre{position:absolute;left:150px;bottom:130px;font-family:'JetBrains Mono',monospace;font-size:32px;line-height:1.6;color:#33404d;border-left:4px solid #b9b09f;padding-left:28px}
.strip{display:flex;gap:9px;margin-top:44px}
.strip img{width:86px;height:112px;box-shadow:0 0 0 1px #b9b09f}
.two{display:flex;gap:150px;margin-top:70px}
.two.tall{margin-top:210px;gap:110px}
.two p{font-size:40px;line-height:1.35;color:#33404d;margin-top:16px}
.big{font-family:'EB Garamond',serif;font-weight:600;font-size:250px;line-height:1;letter-spacing:-5px;color:#2c5d4c}
.big.sm{font-size:104px;line-height:1.1;letter-spacing:-2px;height:250px;white-space:nowrap}
.note{font-size:34px;line-height:1.4;color:#5b6470;margin-top:56px}
.mark{display:flex;align-items:center;gap:34px;font-family:'EB Garamond',serif;font-weight:600;font-size:92px;margin-top:140px}
.mark i{width:78px;height:78px;border-radius:50%;background:#2c5d4c;box-shadow:inset 0 0 0 10px #f5f2ea,0 0 0 5px #2c5d4c}
.end h1{font-size:120px}
.url{font-weight:700;font-size:54px;color:#2c5d4c;margin-top:50px}'''
    nl = "\n"
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><title>LCA Check demo</title>
<meta name="viewport" content="width=1920, height=1080">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>{css}
</style>
</head>
<body>
<!-- Written by build.py. Change that file, not this one. -->
<div id="root" data-composition-id="main" data-start="0" data-duration="{tim["total"]}" data-width="1920" data-height="1080">
{nl.join(html)}
{nl.join(sound)}
</div>
<script>{js}
</script>
</body>
</html>
'''


if __name__ == "__main__":
    if "--no-media" not in sys.argv:
        media()
    tim = timing()
    (HERE / "index.html").write_text(page(tim))
    captions(tim)
    for s in tim["scenes"]:
        print(s)
    print("total", tim["total"])
