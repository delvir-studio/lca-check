# QA walk, 2026-12-21: lcacheck.delvir.co

Walked top to bottom on production with `E2E_BASE_URL=https://lcacheck.delvir.co npx playwright test --project nokey` (16/16) plus manual probes.

| Step | Evidence | Result |
|---|---|---|
| Home: samples, facts, no console errors | e2e "home loads" | PASS |
| Sample clean filing: verdict, sourced numbers, source link | e2e; $127,462.40/yr, OFLC All Industries 2026-27 | PASS |
| Below-floor sample: Fix first, rule cited | e2e; 20 CFR 655.731(a) | PASS |
| Edit and re-check | e2e (42 -> 45 /hr flips to pass) | PASS |
| Unsure fields marked, confirm state | e2e lca-03, lca-07 | PASS |
| Packet PDF download | e2e; %PDF-, 2 pages | PASS |
| Upload validation (type, fake type, empty, >10 MB, 7 pages, gif, oversize body, path in sample id) | e2e + pytest | PASS |
| No-key upload falls back and says so | e2e on prod | PASS |
| Mocked reader: fill, confidence, hostile text rendered as text, real PDF rasterized | e2e live project (local, mock Token Factory) | PASS |
| Rate limit 429 | pytest + e2e | PASS |
| Headers: CSP without unsafe-inline, HSTS, XFO, nosniff, Referrer, Permissions | curl + e2e | PASS |
| /.env, /.git/config, /src, /fixtures, /vercel.json | all 404 | PASS |
| Terms, Privacy, 404 styled | e2e | PASS |
| Mobile 375 px, no sideways scroll | e2e | PASS |
| Analytics script | /_vercel/insights/script.js 200 | PASS |

GO for judges in sample mode.

Live reading: GO as of 2026-12-25.
- Accuracy run (`docs/ACCURACY.md`): 17 synthetic scans, 99.6% of fields right, 100% wage-verdict agreement, about $0.0034 and 9.6 s per document on average, slowest 15.8 s.
- Live check on the production site the same day, done by the orchestrator: scan-12 uploaded through the page. All fields were read correctly, including a job code under a stamp. The verdict was "meets the floor" at exactly the floor, $116,646.40. The console was clean.
- Limit: the test set is synthetic. No real certified filing has been tested.
