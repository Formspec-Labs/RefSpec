"""The shared keys and graph algorithm must work without any installed dependencies."""

import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from refspec import text_norm
from refspec.atlas import agency_projection, vocabulary_pack_build
from refspec.civic import crosswalks

ROOT = Path(__file__).resolve().parents[1]


def test_crosswalks_and_text_norm_need_only_the_standard_library():
    script = """
import sys
sys.path.insert(0, sys.argv[1])
import refspec.civic
import refspec.civic.crosswalks
import refspec.text_norm
assert not {'pymarc', 'duckdb', 'pyarrow', 'orjson', 'spicy_docs'} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-IS", "-c", script, str(ROOT / "src")], check=True)


def test_existing_imports_share_one_implementation():
    assert crosswalks.name_key is agency_projection.name_key is text_norm.name_key
    assert agency_projection.word_order_key is text_norm.word_order_key
    assert agency_projection.NAME_KEY_VERSION == text_norm.NAME_KEY_VERSION == "1"
    assert agency_projection.ORGANIZATION_WORDS is text_norm.ORGANIZATION_WORDS
    assert vocabulary_pack_build._iterative_tarjan_sccs is text_norm.iterative_tarjan_sccs
    assert text_norm.word_order_key("Land Management Bureau") == "bureau of land management"
    assert text_norm.word_order_key("Bureau of Land Management") is None


def _old_crosswalk_key(text: str) -> str:
    """Frozen Explorer implementation before the two readers shared a key."""
    folded = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", " ", folded)).split())
    return " ".join(re.sub(r"\b(the|u s|us|united states|of america)\b", " ", folded).split())


def test_name_keys_agree_on_both_rosters_and_qualifier_mutations():
    names = {
        row[column]
        for path in crosswalks.CROSSWALK_FILES
        for row in crosswalks.read_crosswalk(path)
        for column in ("source_name", "agency_name")
    }
    assert names
    for name in names:
        for variant in (name, f"The U. S. {name} (HQ)", f"ＵＳ {name} & Research", name.swapcase() + " of America"):
            assert text_norm.name_key(variant) == _old_crosswalk_key(variant), variant


def test_lcsh_memberships_include_non_suffix_cases_and_deprecated_exceptions():
    from refspec.atlas.v3_registry_alignments_lcsh import LCSH_BULK_SHA256

    assert "sha256:" + text_norm.LCSH_SUBDIVISIONS_SOURCE_SHA256 == LCSH_BULK_SHA256
    excluded = text_norm.is_lcsh_subdivision_or_untraced
    assert excluded("sh99005716")  # 180 $xHousing, subdivision
    assert not excluded("sh85062603")  # 150 $aHousing, authorized
    assert excluded("sh85000820")  # 150 $aAdditives, untraced
    assert not excluded("sh85040845")  # 150 $aEconomic statistics, traced
    assert excluded("sh00000015-781")
    assert not excluded("sh00002850-781")  # Deprecated geographic variant with no collection.


def test_tarjan_reports_only_multi_node_components_and_tolerates_missing_sinks():
    graph = {0: [1, 1], 1: [2], 2: [1, 3], 3: [4], 4: [3, 5], 6: [6]}
    assert [sorted(group) for group in text_norm.iterative_tarjan_sccs(graph)] == [[3, 4], [1, 2]]
