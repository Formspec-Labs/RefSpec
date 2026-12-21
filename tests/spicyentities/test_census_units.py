"""Original Census finance directory keys and 2026 legislative assignments (ss-hn93)."""

import re

import pytest

from refspec.spicyentities import (
    CENSUS_COG_ID_PATTERN,
    CONCEPT_CENSUS_COG_ID,
    CONCEPT_SLDL,
    CONCEPT_SLDU,
    SLDL_PATTERN,
    SLDU_PATTERN,
    CensusCogIdKey,
    KeyErrorDiagnostic,
    SldlKey,
    SlduKey,
    load_definition,
)


@pytest.mark.parametrize(("key", "stem", "concept", "pattern"), [
    (SlduKey, "sldu", CONCEPT_SLDU, SLDU_PATTERN),
    (SldlKey, "sldl", CONCEPT_SLDL, SLDL_PATTERN),
    (CensusCogIdKey, "census-cog-id", CONCEPT_CENSUS_COG_ID, CENSUS_COG_ID_PATTERN),
])
def test_published_forms_match_the_packaged_grammar(key, stem, concept, pattern):
    namespace = "entity" if stem == "census-cog-id" else "geography"
    assert concept == f"urn:ddk:{namespace}:concept:{stem}"
    definition = load_definition(stem)
    assert pattern == definition["logicalTypeOptions"]["pattern"]
    for example in definition["examples"]:
        assert re.fullmatch(pattern, example)
        assert key.parse(example).canonical_id == example
        for bad in (example + "\n", " " + example, "０" + example[1:], None, 1001, example.encode()):
            with pytest.raises(KeyErrorDiagnostic):
                key.parse(bad)


def test_chamber_and_vintage_are_part_of_a_district_reading():
    upper, lower = SlduKey.parse("01001"), SldlKey.parse("01001")
    assert upper != lower
    assert upper.vintage == lower.vintage == 2026
    assert upper.state_abbr == "AL" and upper.state_fips == "01"
    assert lower.district_code == "001"
    assert SlduKey.parse("31049").state_abbr == "NE"
    assert SlduKey.parse("11008").state_abbr == "DC"
    assert SldlKey.parse("50A-1").district_code == "A-1"
    for value in ("2401C", "2734B", "33007", "33543", "33906", "3804A", "4628B", "50C25", "50GIC", "50Y-W"):
        assert SldlKey.parse(value).canonical_id == value


@pytest.mark.parametrize(("key", "invalid"), [
    (SlduKey, ("01000", "01036", "0200U", "02001", "25D41", "25001", "50001", "50ABC", "50A-1",
               "2401A", "11009", "5500a", "66ZZZ", "55ZZZ", "66001", "72009", "99001")),
    (SldlKey, ("01000", "01106", "11001", "31001", "0200A", "24001", "2402C", "27001", "2768A",
               "33008", "33541", "33907", "38004", "3803A", "46028", "4626C", "50001", "50ADD",
               "50--1", "50A-9", "50C26", "55ZZZ", "72041", "99001")),
])
def test_reject_unassigned_missing_chambers_and_split_parents(key, invalid):
    for value in invalid:
        with pytest.raises(KeyErrorDiagnostic):
            key.parse(value)


def test_finance_layouts_keep_their_own_state_and_unit_meanings():
    # Fin_GID_2012.txt rows 10644-10645 and Fin_PID_2022.txt rows 11552-11553.
    gid = CensusCogIdKey.parse("07000000000000")
    pid = CensusCogIdKey.parse("090000226350")
    assert (gid.layout, gid.state_code, gid.state_fips, gid.unit_code) == ("GID", "07", None, "000")
    assert (pid.layout, pid.state_code, pid.state_fips, pid.unit_code) == ("PID", "09", "09", "226350")
    assert gid.county_fips is None and pid.county_fips is None
    assert CensusCogIdKey.parse("07200100100000").county_fips is None
    hartford = CensusCogIdKey.parse("092110161441")
    assert hartford.county_fips == "09110" and hartford.government_type == "2"
    assert CensusCogIdKey.parse("09200100100000").state_code == "09"  # DC in the GID directory
    assert CensusCogIdKey.parse("112001124214").state_fips == "11"


@pytest.mark.parametrize("bad", [
    "0100000000000", "01100100100001", "00000000000000", "52000000000000", "09000000000000",
    "01100100000000", "01100000100000", "01600100100000", "01000100100000",
    "010000000000", "030000226085", "110000226085", "720000226085", "011000100001",
    "010001100001", "011001000000", "016001100001", "092001161441", "019999999999",
])
def test_refuse_finance_totals_invalid_state_types_and_malformed_units(bad):
    with pytest.raises(KeyErrorDiagnostic):
        CensusCogIdKey.parse(bad)
