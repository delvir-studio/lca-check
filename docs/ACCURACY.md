# Reader accuracy

Run 2026-12-25, model `nvidia/Nemotron-3.5-Super-VL`, service `api.tokenfactory.nebius.com`, 17 synthetic scans.

**PASS**: field accuracy 99.6% (bar 97%), wage-check verdict agreement 100.0%, documents with a wrong wage-critical value: 0.

| Document | employer | employer_type | job_title | soc_code | worksite_address | worksite_state | worksite_county | wage_level | offered_wage | wage_unit | begin_date | end_date | filing_date | notice_start | notice_end | verdict | tokens in | tokens out | seconds | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| scan-01 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2804 | 8.3 | 0.003241 |
| scan-02 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 4418 | 12.92 | 0.004693 |
| scan-03 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 4040 | 10.27 | 0.004353 |
| scan-04 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2927 | 8.22 | 0.003351 |
| scan-05 | FAIL | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 3529 | 9.14 | 0.003893 |
| scan-06 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 4083 | 10.38 | 0.004392 |
| scan-07 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 4964 | 15.81 | 0.005185 |
| scan-08 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 3906 | 13.07 | 0.004232 |
| scan-09 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2159 | 9.65 | 0.002660 |
| scan-10 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2292 | 8.17 | 0.002780 |
| scan-11 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 1851 | 7.82 | 0.002383 |
| scan-12 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2066 | 8.72 | 0.002576 |
| scan-13 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2359 | 10.27 | 0.002840 |
| scan-14 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2390 | 2191 | 9.18 | 0.002689 |
| scan-15 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 6179 | 1956 | 8.53 | 0.003614 |
| scan-16 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 1450 | 1600 | 7.12 | 0.001875 |
| scan-17 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 6179 | 1779 | 6.17 | 0.003455 |
| accuracy | 94% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | | | | |

## Misses

- scan-05 employer: expected `Example Pinecrest Semiconductor Inc.`, got `Example Pincrest Semiconductor Inc.`

## How values are compared

- Both sides go through extraction.validate first (ISO dates, unit and level words, SOC like 15-1252, wage without $ or commas).
- offered_wage: compared as a number rounded to cents.
- Text fields: Unicode NFKC, curly quotes and long dashes made plain, runs of whitespace made one space, letter case ignored, trailing periods and commas dropped.
- worksite_address: additionally, all commas and periods ignored.
- null and an empty string are the same. Nothing else is forgiven ("Montgomery" is not "Montgomery County").

Wage-critical: offered_wage, wage_unit, soc_code, wage_level, prevailing_wage (prevailing_wage is the table look-up the wage check makes from the returned fields). Pages are re-encoded with Pillow to the browser's size limits, so they are close to, not identical to, what a browser sends.
