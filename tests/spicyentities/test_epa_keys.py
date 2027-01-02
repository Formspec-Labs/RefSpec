"""Name the program before comparing EPA identifiers, even where their formats overlap."""

import re

import duckdb
import pytest

from refspec import spicyentities as keys


@pytest.mark.parametrize(
    ("scheme", "parser", "valid", "invalid"),
    [
        (
            "epa-frs-registry-id",
            keys.EpaFrsRegistryIdKey,
            ["110000350174", "000012345678", "120000350174"],
            ["11000035017", "1100003501749", "11000035017A", "1100-0035-0174", "１10000350174"],
        ),
        (
            "epa-npdes-id",
            keys.EpaNpdesIdKey,
            ["NC0001234", "CAG010001", "01R10I04Y", "04R10I001", "10R10I001"],
            ["N00001234", "00R10I001", "11R10I001", "nc0001234", "NC000123", "NC00012345", "CA-010001", "CAg010001", "CAÉ010001"],
        ),
        (
            "epa-pwsid",
            keys.EpaPwsidKey,
            ["TX1010013", "PR00000A1"],
            ["06037", "010106001", "10A123456", "T11010013", "tx1010013", "TX101001", "TX10100134", "TX10100-3", "TX10100é3"],
        ),
        (
            "epa-orispl",
            keys.EpaOrisplKey,
            ["3", "55248", "999999"],
            ["0", "003", "1000001", "1.0", "3-A", "３"],
        ),
        (
            "epa-fifra-reg-no",
            keys.EpaFifraRegNoKey,
            ["1-1", "67702-6", "67702-6-11204", "999999-99999-99999"],
            [
                "67702", "67702-6-", "67702--11204", "1-2-3-4", "67702-6-X", "67702-6-0", "0-1", "1-0",
                "01-2", "1-02", "1-2-03", "1234567-1", "1-123456", "1-2-123456", "67702–6",
            ],
        ),
        (
            "epa-ghgrp-id",
            keys.EpaGhgrpIdKey,
            ["1000001", "0012345"],
            ["123456", "12345678", "110000350174", "100000A", "١000001"],
        ),
        (
            "epa-sems-site-id",
            keys.EpaSemsSiteIdKey,
            ["NED981713837", "CA1234567890"],
            ["981713837", "NE981713837", "NED9817138370", "neD981713837", "N1D981713837", "NE-981713837"],
        ),
    ],
)
def test_epa_identifier_parity(scheme, parser, valid, invalid):
    definition = keys.load_definition(scheme)
    pattern = definition["logicalTypeOptions"]["pattern"]
    symbol = scheme.replace("-", "_").upper()
    assert parser.scheme == scheme
    assert getattr(keys, f"{symbol}_PATTERN") == pattern
    assert pattern.startswith("^") and pattern.endswith("$")
    assert getattr(keys, f"CONCEPT_{symbol}") == keys.definition_concept_urn(definition) == (
        f"urn:ddk:environment:concept:{scheme}"
    )
    metadata = {
        prop["property"]: prop["value"] for prop in definition["customProperties"] if prop["vendor"] == "refspec"
    }
    assert metadata["multiplicity"] == "multiple"
    assert scheme in keys.NON_MERGE_KEY_SYSTEMS
    assert "NON_MERGE_KEY_SYSTEMS" in metadata["usageNote"]
    if scheme == "epa-pwsid":
        assert "Tribal" in metadata["usageNote"] and "01 through 10" in metadata["usageNote"]
    assert definition["authoritativeDefinitions"]

    bad_text = [*invalid, "", f" {valid[0]}", f"{valid[0]}\n", f"{valid[0]}\u00a0"]
    with duckdb.connect() as con:
        for expected, values in [(True, [*valid, *definition["examples"]]), (False, bad_text)]:
            for value in values:
                assert bool(re.fullmatch(pattern, value)) is expected, value
                assert con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone()[0] is expected, value
    for value in valid:
        assert parser.parse(value).canonical_id == value
        assert parser.parse(value) == parser(value)
    for value in [*bad_text, None, 1000001, valid[0].encode()]:
        with pytest.raises(keys.KeyErrorDiagnostic) as exc:
            parser.parse(value)
        assert exc.value.code == f"KEY-{scheme.upper()}-FORMAT"


def test_same_text_cannot_collapse_permits_water_systems_or_legacy_registry_keys():
    shared = "NC0001234"
    assert keys.EpaNpdesIdKey.parse(shared) != keys.EpaPwsidKey.parse(shared)
    common = "110000350174"
    assert keys.EpaFrsRegistryIdKey.parse(common) != keys.EpaFrsIdKey.parse(common)
    assert keys.CONCEPT_EPA_FRS_REGISTRY_ID != keys.CONCEPT_EPA_FRS_ID
    with pytest.raises(keys.KeyErrorDiagnostic, match="KEY-EPA-FRS-FORMAT"):
        keys.EpaFrsIdKey.parse("120000350174")


def test_distributors_preserve_full_registrations_but_share_the_primary_product():
    # PPLS publishes epadistno 67702-6-11204 alongside sec3rinum 67702-6.
    labels = {"67702-6", "67702-6-11204", "67702-6-11111", "67702-7-11204"}
    registrations = {keys.EpaFifraRegNoKey.parse(label) for label in labels}
    assert {key.canonical_id for key in registrations} == labels
    assert {key.base_epa_reg_no for key in registrations} == {"67702-6", "67702-7"}


def test_non_merge_key_systems_follow_the_packaged_multiplicity():
    assert keys.NON_MERGE_KEY_SYSTEMS == {
        name
        for name, definition in keys.load_all_definitions().items()
        for prop in definition["customProperties"]
        if prop["vendor"] == "refspec" and prop["property"] == "multiplicity" and prop["value"] == "multiple"
    }
    assert {"epa-frs-id", "epa-tri-facility-id", "fsis-est-number"} <= keys.NON_MERGE_KEY_SYSTEMS
    assert "uei" not in keys.NON_MERGE_KEY_SYSTEMS
