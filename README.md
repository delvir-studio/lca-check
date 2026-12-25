# lca-check

Check an H-1B Labor Condition Application against the official OFLC prevailing-wage tables, flag problems with a plain fix for each, and build the public access file checklist and packet.

Live: https://lcacheck.delvir.co

## How it works
1. **Upload** a PDF, JPG or PNG (10 MB max), or pick a sample filing. PDFs are turned into page images in the browser (PDF.js, served from our own origin); photos are resized and re-encoded in the browser, which strips photo metadata. Up to 6 pages are sent.
2. **Extraction** (`POST /api/extract`): the server calls Nebius Token Factory directly (OpenAI-compatible `chat/completions`, model `nvidia/Nemotron-3.5-Super-VL`, override with `NEBIUS_VL_MODEL`), with a strict `json_schema` response format. Every field comes back as `{value, confidence}`; `extraction.validate` normalizes formats and nulls anything malformed. Fields under 0.8 confidence, and empty required fields, are shown for the user to confirm.
   With no `NEBIUS_API_KEY`, the route loads a sample filing and the UI says so.
3. **Check** (`POST /api/check`): wage floor, level fit, worksite, dates and notice posting (Phase 1 rules), ranked by severity with a fix and the rule cited. Every number carries its source: OFLC table, wage year and effective dates.
4. **Packet** (`POST /api/packet`): a two-page PDF (wage-check memo + public access file checklist under 20 CFR 655.760), built with the Python standard library.

Nothing is stored. Page images live in memory for one request; our code writes no files and logs no requests.

## Environment
| Name | Where | Purpose |
|---|---|---|
| `NEBIUS_API_KEY` | Vercel production env (server only) | Token Factory key. Unset = sample mode. |
| `NEBIUS_VL_MODEL` | optional | Model id if `/v1/models` shows a different spelling. |
| `NEBIUS_BASE_URL` | tests only | Points at `tools/mock_tf.py`; only https or 127.0.0.1 accepted. |

Abuse limits: 8 reads per IP per 10 minutes and 300 a day per server instance; 6 pages, 1.5 MB per page, 4.2 MB per request.

## Run
    python3 tools/dev.py 8816            # http://127.0.0.1:8816
    uv run --no-project --with pytest --with pillow python3 -m pytest -q
    npm install && npm run vendor && npx playwright test   # starts the dev servers and a mock Token Factory
    E2E_BASE_URL=https://lcacheck.delvir.co npx playwright test --project nokey   # against production

## Reader accuracy test
17 synthetic scans with their answers are in `fixtures/scans/` (redraw with `tools/make_scans.py`). With a key, this reads them all and writes `docs/ACCURACY.md`:

    uv run --no-project --with pillow python3 tools/eval_live.py --price-in <usd> --price-out <usd>

Prices are per 1M tokens. PDFs need `pdftoppm` (poppler).

## Deploy
Prebuilt, no remote build minutes, from a copy outside git:

    VERCEL_SCOPE=<team> VERCEL_TOKEN=<cli token> tools/deploy.sh

## Data
- Wage data from our earlier Wage Floor project (OFLC wage year July 2026 to June 2027, built by `pipeline/build_wage_data.py`). Source: https://flag.dol.gov/wage-data/wage-data-downloads
- Fixtures in `fixtures/` are synthetic: made-up employers and roles, no real people.
- Probe notes on the model service: `docs/PROBE.md`.

## License
MIT, Delvir LLC. PDF.js (Apache-2.0) is vendored in `public/vendor/pdfjs` with its licenses.
