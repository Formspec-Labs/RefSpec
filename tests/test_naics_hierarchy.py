"""Check the derived NAICS hierarchy independently of the sealed Atlas."""

import os
from pathlib import Path

import pytest

from conftest import missing_pinned_input
from refspec.civic.naics_hierarchy import NAICS_DERIVATION_RULE, derive_naics_hierarchy
from refspec.registry.naics_psc_codes import NAICS_CODES_2022_XLSX, acquire_naics_psc_source, parse_naics_codes

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("codes", "error"),
    [
        (["31-33", "3111"], "Orphan.*3111.*311"),
        (["311"], "Orphan.*311.*31"),
        (["33-31"], "Inverted"),
        (["31-31"], "Inverted or empty"),
        (["31-33", "33-35"], "Overlapping"),
        (["31-33", "33"], "Overlapping"),
        (["11", "11"], "Duplicate"),
        (["11x"], "Invalid"),
    ],
)
def test_rejects_invalid_hierarchies(codes, error):
    with pytest.raises(ValueError, match=error):
        derive_naics_hierarchy([(code, code) for code in codes], source_sha256="fixture")


def test_range_parent_and_deepest_industry_are_deterministic():
    codes = [(code, f"Label for {code}") for code in ("311111", "3111", "31-33", "31111", "311", "11", "111")]
    rows = derive_naics_hierarchy(codes, edition="fixture", source_sha256="fixture digest")
    assert rows == derive_naics_hierarchy(codes[::-1], edition="fixture", source_sha256="fixture digest")
    assert [row.code for row in rows] == sorted(code for code, _ in codes)
    found = {row.code: row for row in rows}
    assert (found["31-33"].parent_code, found["31-33"].depth, found["31-33"].level) == (None, 0, "sector")
    assert (found["311"].parent_code, found["311"].sector_code, found["311"].depth) == ("31-33", "31-33", 1)
    assert (found["111"].parent_code, found["111"].sector_code) == ("11", "11")
    row = found["311111"]
    assert (row.parent_code, row.sector_code, row.depth, row.level) == ("31111", "31-33", 4, "nationalIndustry")
    assert (row.label, row.edition, row.derivation_rule, row.source_sha256) == (
        "Label for 311111", "fixture", NAICS_DERIVATION_RULE, "fixture digest"
    )


def test_real_2022_workbook_is_a_forest(tmp_path):
    pin = NAICS_CODES_2022_XLSX
    directory = Path(os.environ.get("REFSPEC_REGISTRY_SOURCES") or ROOT / "output/registry-real-data-sources")
    path = Path(os.environ.get("REFSPEC_NAICS_2022_XLSX_PATH") or directory / pin.source.filename)
    if not path.is_file():
        missing_pinned_input("full official Census NAICS workbook is not materialized")
    source = parse_naics_codes(acquire_naics_psc_source(pin, tmp_path, source_path=path))
    rows = derive_naics_hierarchy(
        [(code, row.publisher_label) for code, row in source.by_code().items()],
        edition=source.edition,
        source_sha256=source.source_sha256,
    )
    by_code = {row.code: row for row in rows}
    roots = {row.code for row in rows if row.parent_code is None}
    assert len(rows) == len(by_code) == 2_125
    assert len(roots) == 20
    assert {code for code in roots if "-" in code} == {"31-33", "44-45", "48-49"}
    for row in rows:
        chain = [row.code]
        while (parent := by_code[chain[-1]].parent_code) is not None:
            assert parent in by_code and parent not in chain, (row.code, parent)
            chain.append(parent)
        assert len(chain) - 1 == row.depth <= 4
        assert chain[-1] == row.sector_code
    assert {code: by_code[code].parent_code for code in ("311", "339", "441", "459", "481", "493")} == {
        "311": "31-33", "339": "31-33", "441": "44-45", "459": "44-45", "481": "48-49", "493": "48-49"
    }
