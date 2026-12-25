# lca-check

Check an H-1B Labor Condition Application against the official OFLC prevailing-wage tables, flag problems with a plain fix for each, and build the public access file checklist and packet.

Live: https://lcacheck.delvir.co

## How it works
1. **Upload** a PDF, JPG or PNG (10 MB max), or pick a sample filing. PDFs are turned into page images in the browser (PDF.js, served from our own origin); photos are resized and re-encoded in the browser, which strips photo metadata. Up to 6 pages are sent (the current ETA-9035 is 6 pages; the fields we read are on pages 1, 3 and 5). If a file has more pages than were read, the confirm page, the results and the packet all say how many.
2. **Extraction** (`POST /api/extract`): the server calls Nebius Token Factory directly (OpenAI-compatible `chat/completions`, model `nvidia/Nemotron-3.5-Super-VL`, override with `NEBIUS_VL_MODEL`), with a strict `json_schema` response format. Every field comes back as `{value, confidence}`; `extraction.validate` normalizes the ways a filing prints dates, states, pay, units, job codes and levels, and nulls anything malformed. Fields under 0.8 confidence, and empty required fields, are shown for the user to confirm. A county name that fits more than one place ("Baltimore" in Maryland, or "Houston" in Texas, which is a county far from the city) is never guessed: the user picks one. A county printed without its suffix is shown by its full name; if it is also the city in the worksite address, and the tables do not show that the two share a wage area, the user has to enter the full name. Pay that is unusual for its unit (`wages.UNUSUAL`), that contradicts it, or that is far from the usual wages for the job and place (`wages.far_from_usual`: over 2 times Level IV or under half of Level I a year) comes back with the unit blank.
   The model reasons before it answers (on by default; we send no setting for it). Only the answer is used; a reply cut off by the output limit, or one that holds a second, different answer, is a failed read.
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
| `NEBIUS_BASE_URL` | tests only | Points at `tools/mock_tf.py`; only https or 127.0.0.1 accepted. |

Abuse limits: 8 reads per IP per 10 minutes and 300 a day per server instance; 6 pages, 1.5 MB per page, 4.2 MB per request, 30 seconds for the request body to arrive (then 408).

## Run
    python3 tools/dev.py 8816            # http://127.0.0.1:8816
    uv run --no-project --with pytest --with pillow python3 -m pytest -q
    npm install && npm run vendor && npx playwright test   # starts the dev servers and a mock Token Factory
    E2E_BASE_URL=https://lcacheck.delvir.co npx playwright test --project nokey   # against production

## Reader accuracy test
17 synthetic scans with their answers are in `fixtures/scans/` (redraw with `tools/make_scans.py`). With a key, this reads them all and writes `docs/ACCURACY.md`:

    uv run --no-project --with pillow python3 tools/eval_live.py --price-in <usd> --price-out <usd>

Prices are per 1M tokens (the 2026-12-25 run used 0.30 and 0.90). Each run makes 17 paid reads. The scans are synthetic; no real certified filing has been tested. PDFs need `pdftoppm` (poppler).

## Deploy
Prebuilt, no remote build minutes, from a copy outside git:

    VERCEL_SCOPE=<team> VERCEL_TOKEN=<cli token> tools/deploy.sh

## Data
- Wage data from our earlier Wage Floor project (OFLC wage year July 2026 to June 2027, built by `pipeline/build_wage_data.py`). Source: https://flag.dol.gov/wage-data/wage-data-downloads
- Fixtures in `fixtures/` are synthetic: made-up employers and roles, no real people.
- Probe notes on the model service: `docs/PROBE.md`.

## License
MIT, Delvir LLC. PDF.js (Apache-2.0) is vendored in `public/vendor/pdfjs` with its licenses.
