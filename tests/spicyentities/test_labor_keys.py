"""Labor identifiers retain their source namespace across Python, SQL and packaged definitions."""

import re

import duckdb
import pytest

from refspec import spicyentities as entities

# ACTIVITY_NR 11494119 appeared alongside REPORTING_ID 0214700 in OSHA's
# inspection ZIP. WHD's enforcement ZIP pairs CASE_ID 1460300 with NAIC_CD
# 311811. Only the first of each pair identifies the agency record.
CASES = [
    (
        "osha-activity-nr",
        entities.OshaActivityNrKey,
        ("1", "11494119", "107525263"),
        ("0", "0214700", "1000000000", "11494119.015", "+1", "−1"),
    ),
    (
        "whd-case-id",
        entities.WhdCaseIdKey,
        ("0", "1", "1428484", "1460300"),
        ("00", "01460300", "+1", "1,460,300", "1460300.0", "1e3"),
    ),
    (
        "oflc-case-number",
        entities.OflcCaseNumberKey,
        (
            "A-18043-42507",
            "C-08001-12345",
            "G-100-12345-123456",
            "G-101-23123-123456",
            "H-300-21238-548879",
            "H-400-18267-651956",
            "I-200-09212-329210",
            "I-201-23001-000001",
            "I-202-23001-000001",
            "I-203-23001-000001",
        ),
        (
            "H-200-21238-548879",
            "I-300-21238-548879",
            "G-200-12345-123456",
            "C-08001-123456",
            "A-18043-4250",
            "H-300-21238-54887",
            "H-400-1826-651956",
            "P-100-21238-548879",
            "G-100-12345-1234567",
            "I-200-09212-32921X",
        ),
    ),
    (
        "nlrb-case-number",
        entities.NlrbCaseNumberKey,
        tuple(
            f"01-{kind}-315875"
            for kind in ["CA", "CB", "CC", "CD", "CE", "CG", "CP", "RC", "RD", "RM", "UC", "UD", "AC", "WH"]
        ),
        ("1-CA-315875", "01-CA-15875", "01-CA-0315875", "01-XX-315875", "CA-01-315875", "01-CA-315875-A"),
    ),
    (
        "olms-file-number",
        entities.OlmsFileNumberKey,
        ("C-01234", "E-01234", "000-197"),
        ("C-1234", "E-123456", "D-12345", "000197", "00-197", "000-1970", "C-08001-12345"),
    ),
]


@pytest.mark.parametrize(("scheme", "key", "valid", "invalid"), CASES, ids=[row[0] for row in CASES])
def test_labor_key_parity(scheme, key, valid, invalid):
    definition = entities.load_definition(scheme)
    name = scheme.upper().replace("-", "_")
    pattern = definition["logicalTypeOptions"]["pattern"]
    assert pattern == getattr(entities, f"{name}_PATTERN") == key.pattern.pattern
    concept = entities.definition_concept_urn(definition)
    assert concept == getattr(entities, f"CONCEPT_{name}") == f"urn:ddk:labor:concept:{scheme}"
    assert scheme == key.scheme and scheme in entities.NON_MERGE_KEY_SYSTEMS
    assert {"vendor": "refspec", "property": "multiplicity", "value": "multiple"} in definition["customProperties"]
    assert not hasattr(key, "uri")

    first = valid[0]
    negatives = ["", *invalid, " " + first, first + "\n", first + " ", first[:-1] + "９"]
    if first.lower() != first:
        negatives.append(first.lower())
    samples = [*valid, *definition["examples"], *negatives]
    expected = [True] * (len(samples) - len(negatives)) + [False] * len(negatives)
    with duckdb.connect() as con:
        results = con.execute("SELECT regexp_full_match(unnest(?), ?)", [samples, pattern]).fetchall()
    assert [row[0] for row in results] == expected
    assert [bool(re.fullmatch(pattern, value)) for value in samples] == expected
    for value in (*valid, *definition["examples"]):
        assert key.parse(value).canonical_id == value
    for value in (*negatives, 123, True, None, b"123"):
        with pytest.raises(entities.KeyErrorDiagnostic) as error:
            key.parse(value)
        assert error.value.code == f"KEY-{scheme.upper()}-FORMAT"


def test_same_digits_have_distinct_inspection_and_case_identities():
    inspection = entities.OshaActivityNrKey.parse("1428484")
    case = entities.WhdCaseIdKey.parse("1428484")
    assert inspection.canonical_id == case.canonical_id
    assert len({inspection, case}) == 2


def test_non_merge_guard_tracks_the_packaged_multiplicities():
    expected = {
        name
        for name, definition in entities.load_all_definitions().items()
        if {"vendor": "refspec", "property": "multiplicity", "value": "multiple"} in definition["customProperties"]
    }
    assert entities.NON_MERGE_KEY_SYSTEMS == expected
    assert "fsis-est-number" in expected and "uei" not in expected
