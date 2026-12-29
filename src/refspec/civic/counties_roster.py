"""Build Census state codes and the 2022 county geography of the 56 EAVS jurisdictions."""

import csv
import gzip
import json
import re
from hashlib import sha256
from io import StringIO
from pathlib import Path
from xml.etree import ElementTree

from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT
from refspec.input_pin import read_verified_file_pin
from refspec.spicyentities.keys import (
    CENSUS_STATE_FIPS_TO_ABBR,
    CT_LEGACY_COUNTY_FIPS,
    CT_PLANNING_REGION_FIPS,
    CountyFips2022Key,
    OcdDivisionIdKey,
    StateFipsKey,
)

EVIDENCE = REPO_ROOT / "research/evidence/us-counties-states-2026-12"
SUCCESSION = EVIDENCE.with_name("county-succession-2026-12-20")
SOURCES_PIN = "sha256:f9850c6076658a63b66f4b63bbb8563eed224ac4f58d9c4c387a2ad6b9e3b2c9"
STATE = "national_state2020.txt"
COUNTY = "national_county2020.txt"
ANSI = "ansi.html"
CROSSWALK = "ct_cou_to_cousub_crosswalk.txt"


def _manifest(directory: Path) -> dict:
    return json.loads(
        read_verified_file_pin(
            directory / "sources.json",
            expected_sha256=SOURCES_PIN,
            expected_byte_length=1402,
        )
    )


def _capture(directory: Path, name: str, pin: dict) -> str:
    compressed = read_verified_file_pin(
        directory / (name + ".gz"),
        expected_sha256="sha256:" + pin["gz_sha256"],
        expected_byte_length=pin["gz_bytes"],
    )
    raw = gzip.decompress(compressed)
    if len(raw) != pin["raw_bytes"] or sha256(raw).hexdigest() != pin["raw_sha256"]:
        raise ValueError(f"Raw Census pin differs for {name}")
    return raw.decode("utf-8-sig")


def _ns(value: str) -> str | None:
    if value and not re.fullmatch("[0-9]{8}", value):
        raise ValueError(f"Invalid Census national standard code: {value!r}")
    return value or None


def _states(directory: Path, pins: dict) -> dict[str, dict]:
    states = {}

    def add(abbr, fips, ns, name, source):
        key = StateFipsKey.parse(fips)
        if fips in states or abbr != key.state_abbr or not name.strip():
            raise ValueError(f"Duplicate or inconsistent Census state: {fips} {abbr} {name}")
        kind = kinds.get(fips, "state")
        ocd = None
        if key.is_eavs_unit:
            ocd = OcdDivisionIdKey.parse(f"ocd-division/country:us/{kind}:{abbr.lower()}").canonical_id
        states[fips] = {
            "state_fips": fips,
            "state_abbr": abbr,
            "state_name": name,
            "state_ns": _ns(ns),
            "jurisdiction_kind": kind,
            "ocd_id": ocd,
            "in_eavs_56": key.is_eavs_unit,
            "source_vintage": "2020",
            "source_sha256": pins[source]["raw_sha256"],
        }

    # Census publishes the three freely associated states only in the companion table.
    html = _capture(directory, ANSI, pins[ANSI])
    title = "State FIPS Codes for Outlying Areas of the United States and the Freely Associated States"
    for heading in re.finditer(r"<h5>([^<]*)</h5>", html):
        if " ".join(heading[1].split()) == title:
            break
    else:
        raise ValueError("Missing Census companion table heading")
    start = html.index("<table", heading.end())
    table = ElementTree.fromstring(html[start : html.index("</table>", start) + len("</table>")])
    status = {"1": "territory", "2": "minor_outlying", "3": "freely_associated"}
    expected = dict.fromkeys(("60", "66", "69", "72", "78"), "1")
    expected.update({"74": "2", "64": "3", "68": "3", "70": "3"})
    kinds = {"11": "district"}
    for row in table.findall(".//tr"):
        cells = row.findall("td")
        if len(cells) == 4:
            name, fips, abbr, code = ((cell.text or "").strip() for cell in cells)
            if expected.pop(fips, None) != code or CENSUS_STATE_FIPS_TO_ABBR[fips] != abbr or not name:
                raise ValueError(f"Invalid Census companion area: {fips} {abbr} status {code}")
            kinds[fips] = status[code]
            if code == "3":
                add(abbr, fips, "", name, ANSI)
    if expected:
        raise ValueError(f"Missing Census companion area codes: {', '.join(sorted(expected))}")
    reader = csv.reader(StringIO(_capture(directory, STATE, pins[STATE])), delimiter="|")
    next(reader)
    for abbr, fips, ns, name in reader:
        add(abbr, fips, ns, name, STATE)
    if (
        states.keys() != CENSUS_STATE_FIPS_TO_ABBR.keys()
        or len(states) != 60
        or sum(row["in_eavs_56"] for row in states.values()) != 56
    ):
        raise ValueError("Expected 60 Census state codes including all 56 EAVS jurisdictions")
    return dict(sorted(states.items()))


def state_roster(directory: Path = EVIDENCE) -> list[dict]:
    """Read just the two state sources for Explorer."""
    return list(_states(directory, _manifest(directory)).values())


def _regions() -> tuple[dict[str, str], str]:
    # Reuse the existing capture in place. Its manifest uses prefixed digests.
    sources = json.loads(
        read_verified_file_pin(
            SUCCESSION / "sources.json",
            expected_byte_length=2056,
            expected_sha256="sha256:ceaabc9cedc75043be180c72b8e45cecc88201518f6fda3a83b5335dfeea0d52",
        )
    )
    source = sources[CROSSWALK]
    pin = {
        "gz_sha256": source["gzipSha256"].removeprefix("sha256:"),
        "gz_bytes": source["gzipBytes"],
        "raw_sha256": source["sha256"].removeprefix("sha256:"),
        "raw_bytes": source["bytes"],
    }
    rows = csv.reader(StringIO(_capture(SUCCESSION, CROSSWALK, pin)), delimiter="|")
    next(rows)  # One quoted header across five physical lines.
    regions = {}
    for row in rows:
        if not row:  # A glossary follows the town records.
            break
        state, old, _, new, name = row[:5]
        fips = state + new
        if state + old not in CT_LEGACY_COUNTY_FIPS or regions.setdefault(fips, name) != name:
            raise ValueError(f"Inconsistent Connecticut crosswalk row at line {rows.line_num}")
    if regions.keys() != CT_PLANNING_REGION_FIPS:
        raise ValueError("Expected nine Connecticut planning regions")
    return regions, pin["raw_sha256"]


def _history_codes() -> set[str]:
    # The same 37 endpoints used by both county_rows() and read_counties().
    names = read_verified_file_pin(
        EXPLORER_DATA / "county-names.tsv",
        expected_byte_length=1581,
        expected_sha256="sha256:4a9e287648d91732e4aa38f3c0d8be02a25c9566a4f3ddb137a6c0dfb719ac25",
    )
    return {row["code"] for row in csv.DictReader(StringIO(names.decode()), delimiter="\t")}


def _counties(directory: Path, pins: dict, states: dict) -> list[dict]:
    history = _history_codes()
    regions, region_digest = _regions()
    counties = {}

    def add(fips, name, ns, class_fp):
        key = CountyFips2022Key.parse(fips)
        state = states[key.state_fips]
        if fips in counties:
            raise ValueError(f"Duplicate county_fips: {fips}")
        if not state["in_eavs_56"] or not name.strip():
            raise ValueError(f"Inconsistent Census county: {fips} {name}")
        ct = key.is_ct_planning_region
        counties[fips] = {
            "county_fips": fips,
            "state_fips": key.state_fips,
            "state_abbr": key.state_abbr,
            "county_name": name,
            "county_name_full": f"{name}, {state['state_name']}",
            "county_ns": _ns(ns),
            "class_fp": class_fp or None,
            "vintage": key.vintage,
            "is_ct_planning_region": ct,
            "is_independent_city": class_fp == "C7",
            "is_territory": state["jurisdiction_kind"] == "territory",
            "in_county_succession": fips in history,
            "source_id": "census-ct-cou-to-cousub-crosswalk-2022" if ct else "census-national-county-2020",
            "source_sha256": region_digest if ct else pins[COUNTY]["raw_sha256"],
        }

    reader = csv.reader(StringIO(_capture(directory, COUNTY, pins[COUNTY])), delimiter="|")
    next(reader)
    excluded = set()
    for abbr, state, county, ns, name, class_fp, _ in reader:
        if state not in states or states[state]["state_abbr"] != abbr:
            raise ValueError(f"Invalid county parent: {state} {abbr}")
        fips = state + county
        # Midway Islands belongs to UM, outside the 56 jurisdictions. No other exceptions.
        if fips in CT_LEGACY_COUNTY_FIPS or fips == "74300":
            if fips in excluded:
                raise ValueError(f"Duplicate county_fips: {fips}")
            excluded.add(fips)
            continue
        add(fips, name, ns, class_fp)
    if excluded != CT_LEGACY_COUNTY_FIPS | {"74300"}:
        raise ValueError("Unexpected coverage of legacy Connecticut counties or Midway Islands")
    for fips, name in regions.items():
        # The crosswalk's national standard and class codes describe towns, not regions.
        add(fips, name, "", "")
    if len(counties) != 3235 or sum(row["is_territory"] for row in counties.values()) != 91:
        raise ValueError("Expected 3,144 counties in the states and DC and 91 in the five territories")
    return [counties[fips] for fips in sorted(counties)]


def build_rosters(directory: Path = EVIDENCE) -> dict[str, list[dict]]:
    """Verify the retained Census inputs and return both rosters in FIPS order."""
    pins = _manifest(directory)
    states = _states(directory, pins)
    return {"us-states": list(states.values()), "us-counties": _counties(directory, pins, states)}
