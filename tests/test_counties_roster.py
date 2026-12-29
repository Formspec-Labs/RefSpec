"""Prove the active geography, its provenance and the boundary with historical codes."""

import gzip
import json
import os
import shutil
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from deploy.ddk import county_roster_tables as ddk
from refspec.civic import counties_roster as roster
from refspec.civic.cfr import EXPLORER_DATA, read_rows
from refspec.civic.counties import county_rows, read_counties, read_county_roster, read_state_roster
from refspec.civic.records import Records
from refspec.spicyentities.keys import (
    CENSUS_STATE_FIPS_TO_ABBR,
    CT_LEGACY_COUNTY_FIPS,
    CountyFips2022Key,
    KeyErrorDiagnostic,
    StateFipsKey,
)
from tools import build_county_succession_view as succession
from tools.build_county_roster import check_eavs_dimensions, check_parity

RETIRED = {"02201", "02232", "02261", "02270", "02280", "12025", "30113", "46113", "51515", "51560"}
TERRITORIES = {"AS", "GU", "MP", "PR", "VI"}


@pytest.fixture(scope="module")
def rosters():
    return roster.build_rosters()


def test_state_coverage_and_identifiers(rosters):
    rows = rosters["us-states"]
    assert len(rows) == 60
    assert {r["state_fips"]: r["state_abbr"] for r in rows} == CENSUS_STATE_FIPS_TO_ABBR
    assert Counter(r["jurisdiction_kind"] for r in rows) == {
        "state": 50,
        "district": 1,
        "territory": 5,
        "freely_associated": 3,
        "minor_outlying": 1,
    }
    states = {r["state_abbr"]: r for r in rows}
    assert {abbr for abbr, r in states.items() if not r["in_eavs_56"]} == {"FM", "MH", "PW", "UM"}
    assert {abbr for abbr, r in states.items() if r["jurisdiction_kind"] == "territory"} == TERRITORIES
    assert {abbr for abbr, r in states.items() if r["ocd_id"] is None} == {"FM", "MH", "PW", "UM"}
    assert states["VA"]["ocd_id"] == "ocd-division/country:us/state:va"
    assert states["DC"]["ocd_id"] == "ocd-division/country:us/district:dc"
    assert states["PR"]["ocd_id"] == "ocd-division/country:us/territory:pr"
    assert states["VA"]["state_ns"] == "01779803"
    assert states["UM"]["state_ns"] == "01878752"
    assert {r["state_name"] for r in rows if r["state_ns"] is None} == {
        "Federated States of Micronesia",
        "Marshall Islands",
        "Palau",
    }
    pins = json.loads((roster.EVIDENCE / "sources.json").read_bytes())
    for row in rows:
        key = StateFipsKey.parse(row["state_fips"])
        assert row["in_eavs_56"] is key.is_eavs_unit
        assert row["source_vintage"] == "2020"
        source = roster.ANSI if row["jurisdiction_kind"] == "freely_associated" else roster.STATE
        assert row["source_sha256"] == pins[source]["raw_sha256"]


def test_active_counties_preserve_census_codes_and_provenance(rosters):
    rows = rosters["us-counties"]
    counties = {r["county_fips"]: r for r in rows}
    assert len(counties) == len(rows) == 3235
    assert counties.keys().isdisjoint(RETIRED | CT_LEGACY_COUNTY_FIPS | {"74300", "23099"})
    assert Counter(r["is_territory"] for r in rows) == {False: 3144, True: 91}
    assert {r["state_fips"] for r in rows} == {s["state_fips"] for s in rosters["us-states"] if s["in_eavs_56"]}
    assert {r["county_fips"]: r["county_name"] for r in rows if r["is_ct_planning_region"]} == {
        "09110": "Capitol Planning Region",
        "09120": "Greater Bridgeport Planning Region",
        "09130": "Lower Connecticut River Valley Planning Region",
        "09140": "Naugatuck Valley Planning Region",
        "09150": "Northeastern Connecticut Planning Region",
        "09160": "Northwest Hills Planning Region",
        "09170": "South Central Connecticut Planning Region",
        "09180": "Southeastern Connecticut Planning Region",
        "09190": "Western Connecticut Planning Region",
    }
    assert counties["51059"]["county_name_full"] == "Fairfax County, Virginia"
    assert counties["51059"]["county_ns"] == "01480119"
    assert counties["51059"]["is_independent_city"] is False
    assert counties["51510"]["county_name"] == "Alexandria city"
    assert counties["51510"]["is_independent_city"] is True
    assert sum(r["is_independent_city"] for r in rows) == 41
    history = {code for code, *_ in county_rows()}
    assert len(history) == 37
    assert len(history & counties.keys()) == 21
    pins = json.loads((roster.EVIDENCE / "sources.json").read_bytes())
    crosswalk = json.loads((succession.EVIDENCE / "sources.json").read_bytes())[succession.CROSSWALK]
    for fips, row in counties.items():
        key = CountyFips2022Key.parse(fips)
        assert (row["state_fips"], row["state_abbr"], row["vintage"]) == (key.state_fips, key.state_abbr, "2022")
        assert row["is_ct_planning_region"] is key.is_ct_planning_region
        assert row["is_territory"] is (key.state_abbr in TERRITORIES)
        assert row["is_independent_city"] is (row["class_fp"] == "C7")
        assert row["in_county_succession"] is (fips in history)
        if key.is_ct_planning_region:
            assert row["county_ns"] is row["class_fp"] is None
            assert row["source_id"] == "census-ct-cou-to-cousub-crosswalk-2022"
            assert row["source_sha256"] == crosswalk["sha256"].removeprefix("sha256:")
        else:
            assert row["source_id"] == "census-national-county-2020"
            assert row["source_sha256"] == pins[roster.COUNTY]["raw_sha256"]


@pytest.mark.parametrize("bad", ["09001", "51515", "09000", "09999", "23099"])
def test_invalid_active_county_reaches_the_vintage_parser(monkeypatch, bad):
    # Plant after the eight deliberate legacy exclusions, at the point new codes enter the active set.
    monkeypatch.setattr(roster, "_regions", lambda: ({bad: "Planted region"}, "0" * 64))
    with pytest.raises(KeyErrorDiagnostic) as error:
        roster.build_rosters()
    assert (error.value.code, error.value.key_value) == ("KEY-COUNTY-FIPS-2022-FORMAT", bad)


@pytest.mark.parametrize("bad", ["1", "03", "07", "14", "43", "52", "00", "99"])
def test_invalid_state_reaches_the_state_parser(monkeypatch, bad):
    _plant(monkeypatch, roster.STATE, "AL|01|", f"AL|{bad}|")
    with pytest.raises(KeyErrorDiagnostic) as error:
        roster.build_rosters()
    assert (error.value.code, error.value.key_value) == ("KEY-STATE-FIPS-FORMAT", bad)


def _plant(monkeypatch, target, before, after):
    """Mutate verified text so the byte checks cannot mask a missing semantic check."""
    original = roster._capture

    def capture(directory, name, pin):
        text = original(directory, name, pin)
        if name == target:
            assert before in text
            return text.replace(before, after, 1)
        return text

    monkeypatch.setattr(roster, "_capture", capture)


@pytest.fixture
def repin_companion(tmp_path, monkeypatch):
    directory = shutil.copytree(roster.EVIDENCE, tmp_path / "evidence")
    archive = directory / (roster.ANSI + ".gz")
    manifest = directory / "sources.json"
    pins = json.loads(manifest.read_bytes())

    def repin(raw):
        compressed = gzip.compress(raw, mtime=0)
        archive.write_bytes(compressed)
        pins[roster.ANSI].update(
            raw_bytes=len(raw),
            raw_sha256=sha256(raw).hexdigest(),
            gz_bytes=len(compressed),
            gz_sha256=sha256(compressed).hexdigest(),
        )
        manifest.write_text(json.dumps(pins, ensure_ascii=False, indent=2) + "\n")
        monkeypatch.setattr(roster, "SOURCES_PIN", "sha256:" + sha256(manifest.read_bytes()).hexdigest())

    return directory, gzip.decompress(archive.read_bytes()), repin


UM_ROW = b"<tr><td>U.S. Minor Outlying Islands</td>\n<td>74</td>\n<td>UM</td>\n<td>2</td>\n</tr>"


def test_repinned_companion_accepts_heading_whitespace_but_requires_um(repin_companion, rosters):
    directory, original, repin = repin_companion
    spaced = original.replace(b"Freely Associated States</h5>", b"Freely  Associated States </h5>", 1)
    assert spaced != original
    repin(spaced)
    assert {r["state_fips"]: r["jurisdiction_kind"] for r in roster.state_roster(directory)} == {
        r["state_fips"]: r["jurisdiction_kind"] for r in rosters["us-states"]
    }
    assert spaced.count(UM_ROW) == 1
    repin(spaced.replace(UM_ROW, b""))
    with pytest.raises(ValueError, match="Missing Census companion.*74"):
        roster.state_roster(directory)


def test_repinned_companion_rejects_duplicate_um(repin_companion):
    directory, original, repin = repin_companion
    assert original.count(UM_ROW) == 1
    repin(original.replace(UM_ROW, UM_ROW * 2))
    with pytest.raises(ValueError, match="Invalid Census companion area: 74 UM status 2"):
        roster.state_roster(directory)


@pytest.mark.parametrize(("abbr", "status"), [("UM", "2"), ("FM", "3"), ("MH", "3"), ("PW", "3"), ("PR", "1")])
def test_companion_rejects_wrong_area_status(monkeypatch, abbr, status):
    cells = f"<td>{abbr}</td>\n<td>"
    _plant(monkeypatch, roster.ANSI, cells + status, cells + ("2" if status == "1" else "1"))
    with pytest.raises(ValueError, match="Invalid Census companion"):
        roster.state_roster()


def test_duplicate_county_and_conflicting_region_names_fail(monkeypatch):
    with monkeypatch.context() as patch:
        _plant(patch, roster.COUNTY, "AL|01|003|", "AL|01|001|")
        with pytest.raises(ValueError, match="Duplicate county_fips: 01001"):
            roster.build_rosters()
    _plant(monkeypatch, roster.CROSSWALK, "Greater Bridgeport Planning Region", "Wrong region")
    with pytest.raises(ValueError, match="Inconsistent Connecticut"):
        roster.build_rosters()


def test_city_flag_follows_only_classfp(monkeypatch):
    _plant(monkeypatch, roster.COUNTY, "Alexandria city|C7|F", "Alexandria city|H1|F")
    city = next(row for row in roster.build_rosters()["us-counties"] if row["county_fips"] == "51510")
    assert city["is_independent_city"] is False


def test_missing_file_changed_gzip_manifest_and_raw_pin_fail(tmp_path, monkeypatch):
    directory = shutil.copytree(roster.EVIDENCE, tmp_path / "evidence")
    archive = directory / (roster.COUNTY + ".gz")
    saved = archive.read_bytes()
    archive.unlink()
    with pytest.raises(ValueError, match="missing"):
        roster.build_rosters(directory)
    archive.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
    with pytest.raises(ValueError, match="input pin differs"):
        roster.build_rosters(directory)
    archive.write_bytes(saved)
    manifest = directory / "sources.json"
    pins = json.loads(manifest.read_bytes())
    pins[roster.COUNTY]["raw_sha256"] = "0" * 64
    manifest.write_text(json.dumps(pins, ensure_ascii=False, indent=2) + "\n")
    with pytest.raises(ValueError, match="input pin differs"):
        roster.build_rosters(directory)
    # Even a freshly pinned manifest cannot vouch for a different uncompressed payload.
    monkeypatch.setattr(roster, "SOURCES_PIN", "sha256:" + sha256(manifest.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="Raw Census pin differs"):
        roster.build_rosters(directory)


def test_standalone_reader_supplies_parents_and_preserves_source_numbers():
    records = Records()
    sources = read_county_roster(records)
    assert len(records.edges) == 3235
    assert records.at("us-state/51")["label"] == "Virginia"
    assert {source for *_, source in records.edges} == {sources["stated", "Census Bureau", "2026-12-29"]}
    with pytest.raises(ValueError, match="shared Explorer sources"):
        read_county_roster(records)


def test_explorer_can_include_active_counties_without_the_state_list():
    records = Records()
    assert read_county_roster(records, include_states=False) == {}
    assert set(records.lists) == {"us-county"}
    assert len(records.rows) == 3235
    assert records.at("us-county/51059")["label"] == "Fairfax County, Virginia"
    assert not records.edges


def test_explorer_rosters_preserve_separate_history_and_parent_links(tmp_path):
    records = Records()
    view = tmp_path / "view.json"
    payload = succession.build()
    view.write_bytes(payload)
    read_counties(view, {"sha256": succession.VIEW_PIN, "bytes": len(payload)}, records)
    read_state_roster(records)
    sources = {("stated", "Unrelated publisher", "2020-01-01"): 0}
    read_county_roster(records, sources)
    fairfax = records.at("us-county/51059")
    assert (fairfax["label"], fairfax["code"]) == ("Fairfax County, Virginia", "51059")
    assert fairfax["also"] == ["Fairfax County", "Fairfax County, VA", "51059", "FIPS 51059"]
    assert records.at("us-state/51")["label"] == "Virginia"
    assert records.at("us-county/09001") is None
    assert records.at("county/09001")["status"] == "Code no longer used"
    assert len(records.edges) == 3235 + 21
    for a, b, out, back, source in records.edges:
        fips = records.rows[a]["local"]
        assert records.key(a) == f"us-county/{fips}"
        if out == "parent":
            assert (records.key(b), back, source) == (f"us-state/{fips[:2]}", "children", 1)
        else:
            assert (records.key(b), out, back, source) == (f"county/{fips}", "related", "related", 2)
    lists = {r["scheme"]: r for r in read_rows(EXPLORER_DATA / "lists.tsv")}
    for name, slug in (("us-counties", "us-county"), ("us-states", "us-state"), ("county-succession", "county")):
        row = lists[name]
        assert (row["slug"], row["collection"], row["rights"], row["publisher"]) == (
            slug,
            "codes",
            "pd",
            "Census Bureau",
        )


def test_catalog_fragment_matches_the_rows_and_geography_definitions(rosters):
    tables = ddk.county_roster_tables()
    assert tables.keys() == rosters.keys() == ddk.COUNTY_ROSTER_TABLES.keys() == ddk.COUNTY_ROSTER_PUBLISHERS.keys()
    for name, table in tables.items():
        assert table.to_pylist() == rosters[name]
        assert table.column_names == list(ddk.COUNTY_ROSTER_COLUMNS[name])
        assert all(ddk.COUNTY_ROSTER_COLUMNS[name].values())
        key = ddk.COUNTY_ROSTER_TABLES[name].keys
        assert len(set(table[key].to_pylist())) == table.num_rows
        assert table.schema.field(key).type == pa.string()
        for field in table.schema:
            assert field.nullable is (field.name in {"class_fp", "county_ns", "state_ns", "ocd_id"})
            if not field.nullable:
                assert not table[field.name].null_count
    fields = {(entry["dataset"], *entry["fields"]) for entry in ddk.COUNTY_ROSTER_LOOKUPS}
    assert fields == ddk.COUNTY_ROSTER_CONCEPTS.keys()
    assert not ddk.COUNTY_ROSTER_ATTRIBUTE_CONCEPTS
    for (name, field), concept in ddk.COUNTY_ROSTER_CONCEPTS.items():
        suffix = "county-fips-2022" if field == "county_fips" else field.replace("_", "-")
        assert concept == f"urn:ddk:geography:concept:{suffix}"
        assert field in tables[name].column_names
    state, history = ddk.COUNTY_ROSTER_RELATIONSHIPS
    assert (state["target"]["dataset"], state["resolution"], state["cardinality"]) == (
        "us-states",
        "required",
        "many_to_one",
    )
    assert (history["target"]["dataset"], history["resolution"], history["cardinality"]) == (
        "county-succession",
        "unresolved_allowed",
        "one_to_one",
    )
    for link, key in ((state, "state_fips"), (history, "county_fips")):
        assert link["source"]["dataset"] == "us-counties"
        assert link["source"]["paths"] == link["target"]["paths"] == [[{"field": key}]]


def test_offline_key_checks_reject_a_same_size_substitution(rosters):
    check_parity(rosters)
    _, *rest = rosters["us-counties"]
    with pytest.raises(ValueError, match="dim_county_2022 key set differs"):
        check_parity({**rosters, "us-counties": [{"county_fips": "01002"}, *rest]})


def test_eavs_dimension_key_sets(rosters, tmp_path):
    import pyarrow as pa

    # Always verify Parquet dimension comparison offline (zero CI skips under REF-071).
    dims = tmp_path / "data/enriched/companions/dimensions"
    dims.mkdir(parents=True)
    pq.write_table(
        pa.table({"county_fips_2022": [r["county_fips"] for r in rosters["us-counties"]]}),
        dims / "dim_county_2022.parquet",
    )
    pq.write_table(
        pa.table({"state_fips": [r["state_fips"] for r in rosters["us-states"] if r["in_eavs_56"]]}),
        dims / "dim_state.parquet",
    )
    check_eavs_dimensions(rosters, tmp_path)

    # Planted negative control: substituting one county FIPS must fail closed.
    bad_counties = [r["county_fips"] for r in rosters["us-counties"]]
    bad_counties[0] = "01002"
    pq.write_table(pa.table({"county_fips_2022": bad_counties}), dims / "dim_county_2022.parquet")
    with pytest.raises(ValueError, match="dim_county_2022.parquet key set differs"):
        check_eavs_dimensions(rosters, tmp_path)

    # When a local eavs_clc sibling checkout is configured, cross-check its real Parquet dimensions too.
    if root := os.getenv("REFSPEC_EAVS_CLC_DIR"):
        check_eavs_dimensions(rosters, Path(root))
