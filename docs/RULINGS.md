# Rulings

One place for calls on labels and disagreeing sources. A label is not changed after a run without an entry here.

## 2026-12-25: worksite_address labels changed from street to full address

- What changed: `fixtures/scans/scan-09` to `scan-17.expected.json` had `worksite_address` as the street line only ("200 Example Avenue"). They now hold the full address the scan prints ("200 Example Avenue, Chicago, IL 00000"). The scan images did not change.
- Why: the reader is now asked for the full place-of-employment address (street, city, state, ZIP) so the county check can compare a bare county name with the city. The old label no longer matched the question.
- Effect on scores: address scores before and after this change are not comparable. Runs on 2026-12-25 before the change scored the street line; the run recorded in `docs/ACCURACY.md` scores the full address. All other fields and labels are unchanged.
- Who: orchestrator decision, flagged by the independent reviewer (round 3).
