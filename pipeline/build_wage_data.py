"""Turn the official DOL OFLC wage files into small JSON shards for Wage Floor.

Usage (run from anywhere; the input folder holds only the unzipped DOL files):

    uv run --no-project --with openpyxl python3 -I pipeline/build_wage_data.py \
        <unzipped OFLC_Wages_2026-27 folder> <zip file> sites/wage-floor/data

Inputs (all from https://flag.dol.gov/wage-data/wage-data-downloads, wage year 7/2026-6/2027):
  ALC_Export.csv     All Industries prevailing wages (hourly unless Label says "Annual Wage")
  EDC_Export.csv     ACWIA / higher-education prevailing wages
  Geography.csv      county or town -> OFLC area code
  oes_soc_occs.csv   SOC code -> title
  Wage Year 2026-27 ACWIA Crosswalks as of July 2026.xlsx   SOC -> ACWIA SOC codes

The files are treated as data only. Nothing in them is executed.
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

WAGE_YEAR = "2026-27"
EFFECTIVE_FROM = "2026-07-01"
EFFECTIVE_TO = "2027-06-30"
UPDATED_ON = "2026-07-01"
SOURCE_PAGE = "https://flag.dol.gov/wage-data/wage-data-downloads"
SOURCE_ZIP = "https://flag.dol.gov/sites/default/files/wages/OFLC_Wages_2026-27.zip"
RELEASE_NOTES = "FINAL-OEWS-Technical-Release-Notes-for-July-2026-Wage-Year.pdf"
CROSSWALK = "Wage Year 2026-27 ACWIA Crosswalks as of July 2026.xlsx"


def num(text):
    text = (text or "").strip()
    return None if text == "" else float(text)


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def read_crosswalk(path):
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True)
    sheet = book.worksheets[0]
    mapping = {}
    titles = {}
    for index, row in enumerate(sheet.iter_rows(values_only=True)):
        if index == 0 or not row or not row[0]:
            continue
        onet, _onet_title, acwia, acwia_title = [str(v).strip() if v is not None else "" for v in row[:4]]
        soc = onet.split(".")[0]
        pairs = mapping.setdefault(soc, [])
        if acwia and acwia not in pairs:
            pairs.append(acwia)
        titles[acwia] = acwia_title
    return mapping, titles


def wage_rows(path):
    table = {}
    for row in read_csv(path):
        area = row["Area"].strip()
        soc = row["SocCode"].strip()
        table.setdefault(area, {})[soc] = [
            num(row["Level1"]),
            num(row["Level2"]),
            num(row["Level3"]),
            num(row["Level4"]),
            num(row["Average"]),
            row["Label"].strip(),
            int(str(row["GeoLvl"]).strip() or 0),
        ]
    return table


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def main(src, zip_path, out):
    src, out = Path(src), Path(out)
    alc = wage_rows(src / "ALC_Export.csv")
    edc = wage_rows(src / "EDC_Export.csv")
    geography = read_csv(src / "Geography.csv")
    occupations = read_csv(src / "oes_soc_occs.csv")
    crosswalk, crosswalk_titles = read_crosswalk(src / CROSSWALK)

    titles = {row["soccode"].strip(): row["Title"].strip() for row in occupations}
    occ_list = sorted([soc, title] for soc, title in titles.items())
    acwia_only = {}
    for code, title in crosswalk_titles.items():
        if code not in titles:
            acwia_only[code] = title
    write_json(out / "occupations.json", {"occupations": occ_list, "acwiaCodes": acwia_only, "acwiaCrosswalk": crosswalk})

    areas = {}
    states = {}
    by_state = {}
    for row in geography:
        code = row["Area"].strip()
        areas[code] = row["AreaName"].strip()
        st = row["StateAb"].strip()
        states[st] = row["State"].strip()
        by_state.setdefault(st, []).append([row["CountyTownName"].strip(), code])
    for st, places in by_state.items():
        places.sort()
        used = sorted({code for _place, code in places})
        write_json(out / "geo" / f"{st}.json", {"state": st, "stateName": states[st], "places": places, "areas": {c: areas[c] for c in used}})
    write_json(out / "states.json", {"states": sorted([st, name] for st, name in states.items())})

    for code in sorted(set(alc) | set(edc)):
        write_json(out / "wages" / f"{code}.json", {
            "area": code,
            "areaName": areas.get(code, ""),
            "columns": ["level1", "level2", "level3", "level4", "average", "label", "geoLevel"],
            "allIndustries": alc.get(code, {}),
            "acwia": edc.get(code, {}),
        })

    digest = hashlib.sha256(Path(zip_path).read_bytes()).hexdigest()
    write_json(out / "meta.json", {
        "wageYear": WAGE_YEAR,
        "effectiveFrom": EFFECTIVE_FROM,
        "effectiveTo": EFFECTIVE_TO,
        "updatedOn": UPDATED_ON,
        "sourcePage": SOURCE_PAGE,
        "sourceZip": SOURCE_ZIP,
        "sourceZipSha256": digest,
        "tables": {
            "allIndustries": {"file": "ALC_Export.csv", "name": "All Industries"},
            "acwia": {"file": "EDC_Export.csv", "name": "ACWIA (higher education and research)"},
        },
        "releaseNotes": RELEASE_NOTES,
        "hoursPerYear": 2080,
        "highWage": {"hourly": 115.0, "annual": 239200.0},
        "counts": {
            "areas": len(set(alc) | set(edc)),
            "allIndustriesRows": sum(len(v) for v in alc.values()),
            "acwiaRows": sum(len(v) for v in edc.values()),
            "places": len(geography),
            "occupations": len(occ_list),
        },
    })
    print(json.dumps({"areas": len(set(alc) | set(edc)), "states": len(states), "occupations": len(occ_list), "sha256": digest}))


if __name__ == "__main__":
    main(*sys.argv[1:4])
