"""A filing from another wage year names the loaded year beside the floor; a current filing reads as before."""
import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from lcacheck import packet, web

ROOT = Path(__file__).parents[1]
sample = lambda n: json.loads((ROOT / f"fixtures/lca-{n}.json").read_text())["extracted"]  # noqa: E731


@pytest.mark.parametrize("change, code", [
    ({"filing_date": "2020-09-01", "begin_date": "2020-10-05", "end_date": "2023-10-04"}, "FILING_OUTSIDE_WAGE_YEAR"),
    ({"filing_date": None, "begin_date": "2020-10-05", "end_date": "2023-10-04"}, "BEGIN_OUTSIDE_WAGE_YEAR"),
])
def test_another_wage_year_is_named_on_the_packet_row(change, code):
    r = web.run_check({**sample("06"), **change})
    assert code in [f["code"] for f in r["flags"]] and r["other_year"] is True
    pdf = packet.build(r["fields"], r)
    assert rb"(Prevailing wage \(2026-27\))" in pdf and b"(Prevailing wage)" not in pdf


# SHA-256 of the packet that main built for these current filings, prepared on 2026-12-01
@pytest.mark.parametrize("n, digest", [
    ("01", "2f35e7d3a2dd3d3500ad3a5470b330916b2ecf03e043d1ded93f4d5510c6036d"),
    ("06", "295c2e5fc9d5e48e8c963b7cbbbf75cd5f7d2472a8b92d650cf45830dda1ac4f"),
    ("07", "de823cb22567678e9a704b12b8f4cd9622c13289796647f1ec470ed89db95784"),
    ("08", "4be0753529cf77e3d9feb4a6c83336b174ebd4a61a50b58fa314e74b4bde74c1"),
])
def test_a_current_filing_keeps_the_same_packet(n, digest):
    r = web.run_check(sample(n))
    assert r["other_year"] is False
    pdf = packet.build(r["fields"], r, date(2026, 12, 1))
    assert hashlib.sha256(pdf).hexdigest() == digest
