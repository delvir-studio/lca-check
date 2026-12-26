# lca-check

Check an H-1B Labor Condition Application against the official OFLC prevailing-wage tables, flag problems with a plain fix for each, and build the public access file checklist and packet.

Live: https://lcacheck.delvir.co

Demo video (2:30): https://youtu.be/qL4G3kDubWk

Built for the Nebius AI Builder Hackathon. What the entry says, and the demo film's script: `devpost/SUBMISSION.md`, `video/SPEC.md`.

**All filings in this repository are synthetic:** made-up employers, addresses and roles, no real people. The wage tables are real. The reader scored 99.6% of fields and 100% of wage verdicts on 17 synthetic scans; no real certified filing has been tested (`docs/ACCURACY.md`).

## Set up
You need Python 3.11 or newer. No packages, key or build step are needed to run the app.

    git clone https://github.com/delvir-studio/lca-check && cd lca-check
    python3 tools/dev.py 8816            # http://127.0.0.1:8816, sample mode

To read your own files, start it with a [Nebius Token Factory](https://tokenfactory.nebius.com/) key. Each read is paid; the test scans cost $0.0031 on average.

    NEBIUS_API_KEY=<your key> python3 tools/dev.py 8816

Then upload `fixtures/demo/demo-county.png` or any file in `fixtures/scans/`.

## The Nebius call
One request per filing, from our server straight to `https://api.tokenfactory.nebius.com/v1/chat/completions` (`TokenFactoryExtractor` in `src/lcacheck/extraction.py`, plain `urllib`, no SDK):

- `model`: `nvidia/Nemotron-3.5-Super-VL`
- `messages`: one user message with the instructions and up to 6 page images as base64 data URLs
- `response_format`: `json_schema`, strict, 15 fields, each `{value, confidence}`
- `temperature` 0, `max_tokens` 8000 (the model reasons before it answers)

The model only reads the page. `rules.py` and `wages.py` look up the floor and do the arithmetic.

## How it works
1. **Upload** a PDF, JPG or PNG (10 MB max), or pick a sample filing. PDFs are turned into page images in the browser (PDF.js, served from our own origin); photos are resized and re-encoded in the browser, which strips photo metadata. Up to 6 pages are sent (the current ETA-9035 is 6 pages; the fields we read are on pages 1, 3 and 5). If a file has more pages than were read, the confirm page, the results and the packet all say how many.
2. **Extraction** (`POST /api/extract`): the server calls Nebius Token Factory directly (OpenAI-compatible `chat/completions`, model `nvidia/Nemotron-3.5-Super-VL`, override with `NEBIUS_VL_MODEL`), with a strict `json_schema` response format. Every field comes back as `{value, confidence}`; `extraction.validate` normalizes the ways a filing prints dates, states, pay, units, job codes and levels, and nulls anything malformed. Fields under 0.8 confidence, and empty required fields, are shown for the user to confirm. A county name that fits more than one place ("Baltimore" in Maryland, or "Houston" in Texas, which is a county far from the city) is never guessed: the user picks one. A county printed without its suffix is shown by its full name; if it is also the city in the worksite address, and the tables do not show that the two share a wage area, the user has to enter the full name. Pay that is unusual for its unit (`wages.UNUSUAL`), that contradicts it, or that is far from the usual wages for the job and place (`wages.far_from_usual`: over 2 times Level IV or under half of Level I a year) comes back with the unit blank.
   The model reasons before it answers (on by default; we send no setting for it). Only the answer is used; a reply that holds a second, different answer is a failed read. A reply cut off by the output limit is asked for once more, with the same request, if the day's total and the time left allow; cut off again, it is a failed read.
   A busy or failing service gets two short retries inside a 50-second limit, and a refused `response_format` gets one plain retry. Each failure has its own message (`web.READ_ERRORS`) and logs only a reason code.
   With no `NEBIUS_API_KEY`, the route loads a sample filing and the UI says so.
3. **Check** (`POST /api/check`): wage floor, level fit, worksite, dates and notice posting (Phase 1 rules), ranked by severity with a fix and the rule cited. Every number carries its source: OFLC table, wage year and effective dates.
4. **Packet** (`POST /api/packet`): a two-page PDF (wage-check memo + public access file checklist under 20 CFR 655.760), built with the Python standard library.

Nothing is stored. Page images live in memory for one request; our code writes no files and logs only a reason code and page count when a read fails or is retried.

## Environment
| Name | Where | Purpose |
|---|---|---|
| `NEBIUS_API_KEY` | Vercel production env (server only) | Token Factory key. Unset = sample mode. |
| `NEBIUS_VL_MODEL` | optional | Model id, default `nvidia/Nemotron-3.5-Super-VL`. |
| `NEBIUS_MAX_TOKENS` | optional | Output limit per read, reasoning included. Default 8000; 1,000 to 16,000 is accepted and anything else falls back to 8000. 2,000 failed every read; `docs/ACCURACY.md` lists what each document used. |
| `NEBIUS_DAILY_READS` | optional | Requests to the reading service per UTC day per server instance, instead of the built-in number (`limits.py`). 0 pauses reading; samples keep working. |
| `NEBIUS_BASE_URL` | tests only | Points at `tools/mock_tf.py`; only https or 127.0.0.1 accepted. |

Limits: reading is limited per address and per day; samples are free (`docs/LIMITS-PUBLIC.md`). Up to 6 pages, 2,000 pixels a side, 1.5 MB per page, 4.2 MB per request, 30 seconds for the request body to arrive (then 408).

## Test
Python tests need [uv](https://docs.astral.sh/uv/); browser tests need Node 20 or newer. Neither makes a paid call.

    uv run --no-project --with pytest --with pillow python3 -m pytest -q
    npm install && npx playwright install chromium   # once
    npx playwright test                              # starts the dev servers and a mock Token Factory
    E2E_BASE_URL=https://lcacheck.delvir.co npx playwright test --project nokey   # against production

## Reader accuracy test
17 synthetic scans with their answers are in `fixtures/scans/` (redraw with `tools/make_scans.py`). With a key, this reads them all and writes `docs/ACCURACY.md`:

    uv run --no-project --with pillow python3 tools/eval_live.py --price-in <usd> --price-out <usd>

Prices are per 1M tokens (the 2026-12-25 run used 0.30 and 0.90). Each run makes at least 17 paid reads (one more for any read that is cut off and asked again). The scans are synthetic; no real certified filing has been tested. PDFs need `pdftoppm` (poppler).

A separate check on five publicly posted filings, which are not scans or certified copies, is in [docs/REAL_FILINGS.md](docs/REAL_FILINGS.md).

## Deploy
Prebuilt, no remote build minutes, from a copy outside git:

    VERCEL_SCOPE=<team> VERCEL_TOKEN=<cli token> tools/deploy.sh

## Data
- Wage data: OFLC wage year July 2026 to June 2027, built by `pipeline/build_wage_data.py`. Source: https://flag.dol.gov/wage-data/wage-data-downloads
  They are works of the U.S. government. `data/meta.json` has the source file, its SHA-256 and its dates.
- Fixtures in `fixtures/` are synthetic: made-up employers and roles, no real people. `fixtures/scans` is the accuracy set; `fixtures/demo` is the filing in the demo film and is not scored.
- Probe notes on the model service: `docs/PROBE.md`.

## New and reused work
LCA Check was built during the hackathon's submission period; the first commit is 2026-12-21. It reuses the wage-data builder, the wage tables and the look-up code from our earlier project, Wage Floor; the look-up code was rewritten in Python and extended. Some standard clauses on the terms and privacy pages are reused too. Our earlier site PAF Desk also has a public access file checklist for the same regulation; the one here has its own wording and code.

## License
MIT, Gonzalo Alonso Castro. The live site is operated by Delvir Limited Liability Co. PDF.js (Apache-2.0) is vendored in `public/vendor/pdfjs` with its licenses.
