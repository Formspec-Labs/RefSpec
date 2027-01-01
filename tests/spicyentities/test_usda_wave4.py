"""Keep the strict Python, DuckDB RE2 and packaged USDA definitions in agreement."""

import duckdb
import pytest

from refspec import spicyentities as se


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        (se.UsdaNrcsPracticeCodeKey, ["0340", "34", "366a", "340AB"]),
        (se.UsdaRmaPlanCodeKey, ["1", "001", "RP", "０１"]),
        (se.UsdaAmsLmrSlugKey, ["lm_ct150", "LM_C150", "00", "LM_CT1500"]),
        (se.UsdaFasCommodityCodeKey, ["HS0101", "123456", "01234567"]),
        (se.UsdaFsaProgramCodeKey, ["ARC", "ARC_CO", "PLC/CRP", "cfap"]),
    ],
)
def test_code_grammar(key, invalid):
    spec = se.load_definition(key.scheme)
    props = {p["property"]: p["value"] for p in spec["customProperties"]}
    assert key.scheme in se.USDA_NON_MERGE_KEY_SYSTEMS
    assert props["multiplicity"] == "multiple"
    assert "NON_MERGE_KEY_SYSTEMS" in props["usageNote"]
    pattern = spec["logicalTypeOptions"]["pattern"]
    valid = spec["examples"]
    if key is se.UsdaNrcsPracticeCodeKey:
        valid = [*valid, "340A"]
    with duckdb.connect() as con:
        for value in valid:
            assert con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone() == (True,)
            assert key.parse(value).canonical_id == value
        for value in [*invalid, "", " " + valid[0], valid[0] + "\n"]:
            assert con.execute("SELECT regexp_full_match(?, ?)", [value, pattern]).fetchone() == (False,)
            with pytest.raises(se.KeyErrorDiagnostic):
                key.parse(value)


def test_lexical_collision_is_not_identity():
    assert se.UsdaNrcsPracticeCodeKey.parse("340") != se.UsdaFasCommodityCodeKey.parse("340")
