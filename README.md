# lca-check

Check an H-1B Labor Condition Application against the official OFLC prevailing-wage tables, flag problems, and build the public access file checklist.

Phase 1 (this commit): core checks and tests, no UI. A reader turns an LCA (PDF or photo) into fields; the rules compare the offered wage with the prevailing wage for the SOC code, area and wage level.

- Wage data library from our earlier Wage Floor project (OFLC wage year July 2026 to June 2027, data in `data/`, built by `pipeline/build_wage_data.py`). Source: https://flag.dol.gov/wage-data/wage-data-downloads
- Flags: below the wage floor, wage level that does not fit the job title, missing worksite, missing fields, bad SOC code, employment period, filing date, notice-posting length and window.
- Extraction: `FixtureExtractor` (no key, used in tests) and `TokenFactoryExtractor` (Nebius Token Factory called directly; reads `NEBIUS_API_KEY` from the environment).
- Fixtures in `fixtures/` are synthetic: made-up employers and roles, no real people.
- Probe notes on the model service: `docs/PROBE.md`.

## Run the tests

    uv run --no-project --with pytest python3 -m pytest -q

## License

MIT, Delvir LLC.
