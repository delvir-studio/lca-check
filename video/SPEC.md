# LCA Check demo film: spec

GOAL:    a judge sees one filing go from scan to answer on the live site, and hears how it uses Nebius Token Factory.
OUTPUT:  1920 x 1080, 30 fps, MP4 (H.264, AAC). `video/out/lca-check-demo.mp4`, 2:30, not in git. Captions: `video/captions.srt`.
LOOK:    the app's own paper look. Ground #f5f2ea, ink #17212b, green #2c5d4c, red #9a3a24 only for errors. EB Garamond, Inter, JetBrains Mono.
SOUND:   a generated voice (Kokoro-82M `af_heart`, Apache-2.0, made on this machine). **No music.** Mouse clicks on real clicks only
         (Pixabay Content License, `assets/sfx/CREDITS.md`). Levelled to -16 LUFS, -1.5 dBTP.
RULES:   under 3 minutes; footage of the working project; audio that explains the Nebius use; no logos; no personal names.
         Nebius, NVIDIA and the model are named in words because the rules and the NVIDIA prize ask for it.

## What is real

- Every screen of the site is https://lcacheck.delvir.co, recorded on 2026-12-25 by `capture/live.mjs`. The first filing was recorded after that
  day's release. The second was recorded earlier the same day, before a style change that made the two big pay figures a little smaller.
- Every clip plays at the speed it happened. The first read is shown whole: the answer came back 9.9 seconds after the drop.
- Left out, with a note on screen: the 6-second wait of the second read. Also left out: pauses and scrolling between steps.
- If the voice runs longer than a clip, the last frame is held.
- Added to the page for the film: a drawn mouse pointer (a headless browser has none) and 1.5x zoom. Nothing else was changed.
- The filings are synthetic and are called "sample filing" on screen. The first one was drawn for this film: its county box says "Richmond",
  and its wage box holds the Richmond County figure. It is not one of the 17 scored scans.

## Script and shots

The words are in `narration.json`, the times in `timing.json`, and when each word is spoken in `words.json` (for the captions).

| Time | Scene | On screen | Voice |
|---|---|---|---|
| 0:00 | hook | "Pay at least the prevailing wage. One wrong line, and the pay falls short." | The problem |
| 0:10 | doc | The sample scan; boxes on County, the $110,000 wage and the $100,838.40 floor on the form | It looks fine |
| 0:25 | read | Live: drop, wait, read. "Live site, real speed" | The real wait, on Nebius Token Factory |
| 0:37 | confirm | Live: County is marked "Please check"; "Richmond city" is typed; the check is run | Two Richmonds, so it asks |
| 0:47 | below | Live: below the floor, $116,646.40, short by $6,646.40, what to do | The gap |
| 1:01 | rural | Live: "Richmond County" instead; the same pay meets the floor | Why it never guesses |
| 1:11 | stamp, second | A scan with a stamp across the pay, then live: $40 against $39.88, meets the floor | The second filing |
| 1:25 | packet | Live: the public access file, download, the two packet pages, close enough to read | What the packet holds |
| 1:40 | nebius | Our server, Nebius Token Factory with NVIDIA Nemotron 3.5 Super VL, our own code; the endpoint, model id and format | How it uses Nebius |
| 2:02 | accuracy | 17 thumbnails of the test scans; 99.6% of fields, 100% of verdicts; "No real certified filing has been tested yet." | The numbers and the limit |
| 2:16 | cost | $0.0031 average; read once, then dropped | Cost and storage |
| 2:22 | close | Name, address, "Not legal advice" | |

## Numbers

Reader numbers come from `docs/ACCURACY.md` (`facts()` in `build.py`). Wage figures come from the check itself.
`tests/test_submission.py` compares the script, cards, captions, this file, the YouTube text and the write-up with both.

## Build

From the repository root; needs ffmpeg, poppler and Node. Steps 1 and 2 are only needed again if the site or the words change.

    node video/capture/live.mjs county && node video/capture/live.mjs stamp    # 1. two paid reads on the live site
    cd video
    HYPERFRAMES_PYTHON=<python with kokoro-onnx> python3 voice.py              # 2. or: python3 voice.py <line id>
    python3 build.py                                                           # 3. clips, timing, index.html, captions
    npx --yes hyperframes@0.10.46 check
    ./render.sh                                                                # 4. render and level the sound

To rehearse for free, run `tools/dev.py` with `tools/mock_tf.py` and give `live.mjs` the local address as its second argument; that take goes to
its own folder and is never used in the film. A failed take leaves the reason in `log.txt`. `CHROME_SHELL` picks the browser build: the film used
headless Chromium build 1243, because one take with 1260 stopped halfway and left blank squares.
The click sound (`assets/sfx/click.mp3`) comes with HyperFrames and is not in git.
