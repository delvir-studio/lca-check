# LCA Check design brief

Audience: HR staff, small-company founders and immigration paralegals checking one H-1B Labor Condition Application before filing. They want a calm, exact answer they can defend, not a dashboard.

Direction: "compliance desk on paper". Warm paper background, ink-navy text, one deep green for pass and action, brick red only for errors, ochre only for "please check". Serif headings (system Iowan/Palatino/Georgia, no web fonts), sans body, monospace tabular figures for every money amount so numbers line up and read as exact.

Rules
- One idea per block, grade 6 copy, no tech names.
- Every number carries its source line (OFLC table, wage year, effective dates, link).
- Unsure fields get an ochre "Please check" tag that turns green "Checked" once edited.
- Results order: verdict, pay vs floor (big numbers + floor mark), what to fix (Fix before Review, each with "What to do" and the rule), public access file checklist, packet download.
- States styled: empty (upload + samples), loading (scanning sheet, reduced-motion safe), error (red alert, role=alert), no-key fallback (ochre notice), 404, legal pages.
- Strict CSP: no inline style or script; dynamic widths set through CSSOM only.
- Widths: content 1080 px; form column 360 px; one column under 900 px; no sideways scroll at 375 px (tested).

Exemplar bar: GOV.UK form clarity, Stripe receipt numerals, a well-set legal memo.

Shots: `docs/design/shots/` at 390 and 1440 (`node tools/shot.mjs` with the dev server on 8816).
