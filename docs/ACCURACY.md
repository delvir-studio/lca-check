# Reader accuracy

Run 2026-12-25, model `nvidia/Nemotron-3.5-Super-VL`, service `api.tokenfactory.nebius.com`, 17 synthetic scans.

**PASS**: field accuracy 99.6% (bar 97%), wage-check verdict agreement 100.0%, documents with a wrong wage-critical value: 0.

| Document | employer | employer_type | job_title | soc_code | worksite_address | worksite_state | worksite_county | wage_level | offered_wage | wage_unit | begin_date | end_date | filing_date | notice_start | notice_end | verdict | tokens in | tokens out | seconds | cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| scan-01 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2312 | 12.4 | 0.002818 |
| scan-02 | FAIL | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2005 | 6.23 | 0.002542 |
| scan-03 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 3226 | 8.73 | 0.003641 |
| scan-04 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2113 | 6.56 | 0.002639 |
| scan-05 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 3315 | 8.62 | 0.003721 |
| scan-06 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2427 | 7.11 | 0.002921 |
| scan-07 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 3933 | 10.09 | 0.004277 |
| scan-08 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2652 | 7.46 | 0.003124 |
| scan-09 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2372 | 7.69 | 0.002872 |
| scan-10 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 1949 | 6.13 | 0.002491 |
| scan-11 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2828 | 7.85 | 0.003282 |
| scan-12 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2221 | 6.35 | 0.002736 |
| scan-13 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2743 | 7.14 | 0.003206 |
| scan-14 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 2457 | 2041 | 6.47 | 0.002574 |
| scan-15 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 6246 | 2101 | 6.79 | 0.003765 |
| scan-16 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 1517 | 1868 | 5.49 | 0.002136 |
| scan-17 | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | pass | 6246 | 2325 | 7.13 | 0.003966 |
| accuracy | 94% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | | | | |

## Misses

- scan-02 employer: expected `Example Calloway Data LLC`, got `Example Callaway Data LLC`

## How values are compared

- Both sides go through extraction.validate first (ISO dates, unit and level words, SOC like 15-1252, wage without $ or commas).
- offered_wage: compared as a number rounded to cents.
- Text fields: Unicode NFKC, curly quotes and long dashes made plain, runs of whitespace made one space, letter case ignored, trailing periods and commas dropped.
- worksite_address: additionally, all commas and periods ignored.
- null and an empty string are the same. Nothing else is forgiven ("Montgomery" is not "Montgomery County").

Wage-critical: offered_wage, wage_unit, soc_code, wage_level, prevailing_wage (prevailing_wage is the table look-up the wage check makes from the returned fields). Pages are re-encoded with Pillow to the browser's size limits, so they are close to, not identical to, what a browser sends.
