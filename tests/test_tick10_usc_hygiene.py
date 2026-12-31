"""Tick 10 (T10-M5) regressions: USLM subsection regex, Table III dups/titles, popular-name parens, and Parquet layout."""

from __future__ import annotations

import importlib.util
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from refspec.parquet_layout import DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT
from refspec.registry import usc_act_index
from refspec.usc_hygiene import (
    clean_act_sections_table,
    clean_popular_names_table,
    deduplicate_act_section_rows,
    extract_uslm_subsections,
    filter_subsection_oracle_table,
    is_uslm_structural_prefix_leak,
    normalize_popular_name_balanced,
    normalize_usc_title,
)

ROOT = Path(__file__).resolve().parents[1]
SUBSECTIONS_PARQUET = ROOT / "research/evidence/usc-section-oracle-2026-08-24/usc-oracle-subsections.parquet"
CORRECTIONS_JSON = ROOT / "tests/fixtures/usc-structure/structural-prefix-corrections.json"
ACT_SECTIONS_PARQUET = ROOT / "portfolio/distributions/usc-act-index-2026-08-22/usc-act-sections.parquet"
POPULAR_NAMES_PARQUET = ROOT / "portfolio/distributions/usc-act-index-2026-08-22/usc-popular-names.parquet"


def _load_ddk_sources() -> ModuleType:
    ddk_dir = str(ROOT / "deploy/ddk")
    added = ddk_dir not in sys.path
    if added:
        sys.path.insert(0, ddk_dir)
    try:
        spec = importlib.util.spec_from_file_location("ddk_sources_tick10_test", ROOT / "deploy/ddk/sources.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if added and ddk_dir in sys.path:
            sys.path.remove(ddk_dir)


def test_uslm_subsection_regex_accepts_sections_and_rejects_structural_prefixes() -> None:
    xml = (
        b"<uscDoc>"
        # Positive: numeric, lettered, hyphenated, single-alpha section, and ch1 subsection suffix.
        b'<subsection identifier="/us/usc/t1/s1a/b"/>'
        b'<subsection identifier="/us/usc/t21/s379j-21/a"/>'
        b'<subsection identifier="/us/usc/t42/s1395ww/d"/>'
        b'<subsection identifier="/us/usc/t26/s1400z-1/a"/>'
        b'<subsection identifier="/us/usc/t21/s321/p"/>'
        b'<subsection identifier="/us/usc/t5/sA/a"/>'
        b'<paragraph identifier="/us/usc/t5/s1/ch1"/>'
        b'<subsection identifier="/us/usc/t42/s100\xe2\x80\x931/c"/>'
        # Negative: depth > 1 and longer USLM structural prefixes starting with /s.
        b'<paragraph identifier="/us/usc/t21/s321/p/1"/>'
        b'<part identifier="/us/usc/t10/stA/ptI"/>'
        b'<chapter identifier="/us/usc/t14/stI/ch1"/>'
        b'<chapter identifier="/us/usc/t42/stIII/ch35"/>'
        b'<part identifier="/us/usc/t42/st-A/pt1"/>'
        b'<subsection identifier="/us/usc/t42/st/a"/>'
        b'<chapter identifier="/us/usc/t42/subtitleA/ch1"/>'
        b'<section identifier="/us/usc/t10/schI/s101"/>'
        b'<section identifier="/us/usc/t10/subchI/s101"/>'
        b'<section identifier="/us/usc/t10/subchapterI/s101"/>'
        b'<section identifier="/us/usc/t42/sptA/s101"/>'
        b'<section identifier="/us/usc/t42/subptA/s101"/>'
        b'<section identifier="/us/usc/t42/subpartA/s101"/>'
        b'<section identifier="/us/usc/t42/sdA/s101"/>'
        b'<section identifier="/us/usc/t42/subdA/s101"/>'
        b'<section identifier="/us/usc/t42/subdivisionA/s101"/>'
        b'<section identifier="/us/usc/t42/ch1/s101"/>'
        b'<section identifier="/us/usc/t42/ptA/s101"/>'
        b"</uscDoc>"
    )
    assert extract_uslm_subsections(xml) == {
        (1, "1a", "b"),
        (21, "379j-21", "a"),
        (42, "1395ww", "d"),
        (26, "1400z-1", "a"),
        (21, "321", "p"),
        (5, "a", "a"),
        (5, "1", "ch1"),
        (42, "100-1", "c"),
    }


def test_filter_subsection_oracle_table_removes_exact_364_structural_prefix_leaks() -> None:
    assert is_uslm_structural_prefix_leak("tiii", "ch37") is True
    assert is_uslm_structural_prefix_leak("ta", "pti") is True
    assert is_uslm_structural_prefix_leak("ti", "da") is True
    assert is_uslm_structural_prefix_leak("t1", "ch1") is True
    assert is_uslm_structural_prefix_leak("chi", "s101") is True
    assert is_uslm_structural_prefix_leak("pta", "s101") is True
    assert is_uslm_structural_prefix_leak("da", "s101") is True
    assert is_uslm_structural_prefix_leak("1", "ch1") is False
    assert is_uslm_structural_prefix_leak("1", "s101") is False
    assert is_uslm_structural_prefix_leak("a", "a") is False
    assert is_uslm_structural_prefix_leak("379j-21", "a") is False

    raw = pq.read_table(SUBSECTIONS_PARQUET)
    corrections = json.loads(CORRECTIONS_JSON.read_text(encoding="utf-8"))
    leaked_expected = {tuple(entry["row"]) for entry in corrections["rows"]}
    assert raw.num_rows == 160_209
    assert len(leaked_expected) == 364

    cleaned, dropped = filter_subsection_oracle_table(raw)
    assert dropped == 364
    assert cleaned.num_rows == 159_845

    raw_set = {(r["title"], r["section"], r["sub"]) for r in raw.to_pylist()}
    cleaned_set = {(r["title"], r["section"], r["sub"]) for r in cleaned.to_pylist()}
    assert raw_set - cleaned_set == leaked_expected
    assert all(not r["section"].startswith("t") for r in cleaned.to_pylist())


def test_normalize_usc_title_bounds_case_and_act_section_deduplication_determinism() -> None:
    assert normalize_usc_title(None) == (None, None)
    assert normalize_usc_title("") == (None, None)
    assert normalize_usc_title("1") == ("1", None)
    assert normalize_usc_title("42") == ("42", None)
    assert normalize_usc_title("54") == ("54", None)
    assert normalize_usc_title("53") == (None, "usc_title_unrecognized")
    assert normalize_usc_title("55") == (None, "usc_title_unrecognized")
    assert normalize_usc_title("99") == (None, "usc_title_unrecognized")
    assert normalize_usc_title("99A") == (None, "usc_title_unrecognized")
    assert normalize_usc_title("53A") == (None, "usc_title_unrecognized")
    assert normalize_usc_title("50 App.") == ("50 App.", None)
    assert normalize_usc_title("18 app.") == ("18 App.", None)
    assert normalize_usc_title("18A") == ("18 App.", "usc_title_appendix_normalized")
    assert normalize_usc_title("18a") == ("18 App.", "usc_title_appendix_normalized")
    assert normalize_usc_title("see 10") == (None, "usc_title_cross_reference")
    assert normalize_usc_title("See 42") == (None, "usc_title_cross_reference")
    assert normalize_usc_title("bogus title") == (None, "usc_title_unrecognized")

    cols = usc_act_index.ACT_SECTION_COLUMNS
    base = {
        "table3_key": "106-554",
        "act_section": "1(a)(6)",
        "usc_title": "42",
        "usc_section": "1395l nt",
        "status": None,
        "statutes_at_large_volume": "114",
        "statutes_at_large_page": "2763",
    }
    empty_status = {**base, "status": ""}
    distinct_status = {**base, "status": "Rep."}
    distinct_section = {**base, "usc_section": "1395m nt"}

    fwd_input = [base, empty_status, dict(base), distinct_status, distinct_section, dict(empty_status)]
    fwd_unique, fwd_dropped = deduplicate_act_section_rows(fwd_input, cols)
    rev_unique, rev_dropped = deduplicate_act_section_rows(list(reversed(fwd_input)), cols)
    assert fwd_unique == rev_unique
    assert fwd_dropped == rev_dropped
    assert len(fwd_unique) == 4
    assert len(fwd_dropped) == 2
    assert [r["status"] for r in fwd_unique if r["usc_section"] == "1395l nt"] == [None, "", "Rep."]


def test_clean_act_sections_table_preserves_non_string_columns() -> None:
    schema = pa.schema(
        [
            pa.field("table3_key", pa.string()),
            pa.field("usc_title", pa.string()),
            pa.field("statutes_at_large_page", pa.int64()),
        ]
    )
    table = pa.table(
        {
            "table3_key": ["116-182", "116-182", "102-190"],
            "usc_title": ["18a", "18A", "see 10"],
            "statutes_at_large_page": [894, 894, 1465],
        },
        schema=schema,
    )
    cleaned, stats = clean_act_sections_table(table)
    assert cleaned.schema == schema
    assert stats == {
        "appendix_titles_normalized": 2,
        "usc_title_cross_reference_dropped": 1,
        "usc_title_unrecognized_dropped": 0,
        "exact_duplicate_rows_dropped": 1,
    }
    assert cleaned.to_pylist() == [
        {"table3_key": "116-182", "usc_title": "18 App.", "statutes_at_large_page": 894},
    ]


def test_clean_act_sections_table_removes_all_exact_duplicates_and_fixes_titles() -> None:
    raw = pq.read_table(ACT_SECTIONS_PARQUET)
    assert raw.num_rows == 302_156

    cleaned, stats = clean_act_sections_table(raw)
    assert stats == {
        "appendix_titles_normalized": 4,
        "usc_title_cross_reference_dropped": 1,
        "usc_title_unrecognized_dropped": 0,
        "exact_duplicate_rows_dropped": 1_117,
    }
    assert cleaned.num_rows == 301_038
    assert cleaned.schema == raw.schema

    rows = cleaned.to_pylist()
    cols = cleaned.column_names
    counts = Counter(tuple(r[c] for c in cols) for r in rows)
    assert max(counts.values()) == 1
    titles = {r["usc_title"] for r in rows if r["usc_title"] is not None}
    assert "18A" not in titles
    assert "see 10" not in titles
    assert "18 App." in titles
    assert sum(1 for r in rows if r["usc_title"] == "18 App.") == 49
    # Legitimate historical App. titles stay intact.
    assert {"5 App.", "11 App.", "18 App.", "28 App.", "40 App.", "46 App.", "50 App."} <= titles


def test_usc_act_index_build_deduplicates_handles_titles_and_writes_zstd_page_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xml_member = (
        b"\n<act id='a' congress='106' statutes-at-large-volume='114' date='2000-12-21' sequence='1'"
        b" insertion='AAAA' format='3' search-key='106-554' print-in-supplement='false'"
        b" include-in-online-release-point='true'>\n"
        b" <num>106-554</num>\n"
        b" <record id='r1' sequence='1' usckey='42'>\n"
        b"  <act-section>1(a)(6)</act-section>\n"
        b"  <statutes-at-large-page>2763</statutes-at-large-page>\n"
        b"  <united-states-code-title>42</united-states-code-title>\n"
        b"  <united-states-code-section>1395l nt</united-states-code-section>\n"
        b" </record>\n"
        b" <record id='r2' sequence='2' usckey='42'>\n"
        b"  <act-section>1(a)(6)</act-section>\n"
        b"  <statutes-at-large-page>2763</statutes-at-large-page>\n"
        b"  <united-states-code-title>42</united-states-code-title>\n"
        b"  <united-states-code-section>1395l nt</united-states-code-section>\n"
        b" </record>\n"
        b" <record id='r3' sequence='3' usckey='42'>\n"
        b"  <act-section>1(a)(6)</act-section>\n"
        b"  <statutes-at-large-page>2763</statutes-at-large-page>\n"
        b"  <united-states-code-title>42</united-states-code-title>\n"
        b"  <united-states-code-section>1395l nt</united-states-code-section>\n"
        b"  <united-states-code-status>Rep.</united-states-code-status>\n"
        b" </record>\n"
        b" <record id='r4' sequence='4' usckey='18A'>\n"
        b"  <act-section>2</act-section>\n"
        b"  <statutes-at-large-page>2764</statutes-at-large-page>\n"
        b"  <united-states-code-title>18A</united-states-code-title>\n"
        b" </record>\n"
        b" <record id='r5' sequence='5' usckey='10'>\n"
        b"  <act-section>1045</act-section>\n"
        b"  <statutes-at-large-page>1465-1466</statutes-at-large-page>\n"
        b"  <united-states-code-title>see 10</united-states-code-title>\n"
        b"  <united-states-code-section>2350j</united-states-code-section>\n"
        b" </record>\n"
        b"</act>\n"
    )
    zip_path = tmp_path / "bulk.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(usc_act_index.BULK_MEMBER, xml_member)

    pop_dir = tmp_path / "popular"
    pop_dir.mkdir()
    pop_table = pa.table({col: pa.array([], type=pa.string()) for col in usc_act_index.POPULAR_NAME_COLUMNS})
    pq.write_table(pop_table, pop_dir / "usc-popular-names.parquet")
    (pop_dir / "receipt.json").write_text(
        json.dumps(
            {
                "inputs": {"popular_names_url": "https://example.invalid", "popular_names_digest": "sha256:0"},
                "rules": {},
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(usc_act_index, "verify_source", lambda _path: [])
    out_dir = tmp_path / "out"
    receipt = usc_act_index.build(out_dir, zip_path=zip_path, popular_names_from=pop_dir, compare_with=None)

    assert receipt["coverage"]["act_section_rows"] == 3
    assert receipt["measured"]["appendix_titles_normalized"] == 1
    assert receipt["measured"]["usc_title_placeholders_quarantined"] == 1
    assert receipt["measured"]["exact_duplicate_rows_dropped"] == 1
    # A dropped 'see 10' record with a page span is still counted in raw spans stated,
    # never narrowed or double-quarantined as statutes_at_large_page_span_narrowed.
    assert receipt["measured"]["page_spans_stated"] == 1
    assert receipt["measured"]["page_spans_narrowed_to_first_page"] == 0
    assert receipt["coverage"]["quarantine_reasons"] == {
        "exact_duplicate_row": 1,
        "usc_title_appendix_normalized": 1,
        "usc_title_cross_reference": 1,
    }
    assert {"refspec.usc_hygiene", "refspec.parquet_layout"} <= set(receipt["producers"])
    quarantine_rows = pq.read_table(out_dir / "quarantine.parquet").to_pylist()
    xref = [r for r in quarantine_rows if r["reason"] == "usc_title_cross_reference"]
    assert len(xref) == 1
    assert json.loads(xref[0]["raw_value"])["statutes_at_large_page"] == "1465-1466"

    sections_path = out_dir / "usc-act-sections.parquet"
    pf = pq.ParquetFile(sections_path)
    rg = pf.metadata.row_group(0)
    for col_idx in range(rg.num_columns):
        col = rg.column(col_idx)
        assert col.compression == "ZSTD"
        assert col.has_column_index is True
        assert col.has_offset_index is True
        if col.dictionary_page_offset is not None:
            assert col.data_page_offset - col.dictionary_page_offset <= DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT

    rows = pq.read_table(sections_path).to_pylist()
    assert [(r["act_section"], r["usc_title"], r["usc_section"], r["status"]) for r in rows] == [
        ("1(a)(6)", "42", "1395l nt", None),
        ("1(a)(6)", "42", "1395l nt", "Rep."),
        ("2", "18 App.", None, None),
    ]


def test_normalize_popular_name_balanced_probes_delegation_and_table_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import spicy_docs.interpretation.citation_grammar as sd_grammar

    from refspec.registry.citation_grammar import normalize_popular_name

    # Stack-matched balanced parens, outer wrappers, footnotes, and TeX quote unwrapping.
    cases = (
        ("Abolition of Slavery Act (Territories)", "abolition of slavery act (territories)"),
        ("Employers' Liability Act (1908) (Railroads)", "employers' liability act (1908) (railroads)"),
        ("7(a) Real Estate Appraisal Harmonization Act", "7(a) real estate appraisal harmonization act"),
        ("Foo Act (1990)", "foo act (1990)"),
        (")Foo Act (1990)", "foo act (1990)"),
        ("(Foo) Act (Bar", "(foo) act (bar"),
        (")Foo Act(", "foo act"),
        ("Foo ) Act (", "foo ) act"),
        ("Foo Act (1990) (", "foo act (1990)"),
        ("(Foo Act)", "foo act"),
        ("((Foo Act))", "foo act"),
        ("Foo Bar)", "foo bar"),
        ("(Foo Bar", "foo bar"),
        ("Foo (Bar)).", "foo (bar)"),
        ("Foo Act (1990) [12].", "foo act (1990)"),
        ("Foo Act [[3]]", "foo act"),
        ("Foo Act \\4\\", "foo act"),
        ("Foo Act) [12]", "foo act"),
        ("``SPARS'' Act", "spars act"),
        ("``Seeing-Eye'' Dogs on Railroads Act", "seeing-eye dogs on railroads act"),
        (
            "Safe, Accountable, Flexible, Efficient Transportation Equity Act: A Legacy for Users",
            "safe, accountable, flexible, efficient transportation equity act, a legacy for users",
        ),
    )
    for raw_name, expected in cases:
        got = normalize_popular_name_balanced(raw_name)
        assert got == expected, (raw_name, got, expected)
        assert normalize_popular_name_balanced(got) == got, raw_name

    # Delegate directly to upstream when upstream already satisfies all probes.
    called_with: list[object] = []

    def _fixed_upstream(value: object) -> str:
        called_with.append(value)
        if value in ("Foo Act (1990)", ")Foo Act (1990)"):
            return "foo act (1990)"
        if value == "``SPARS'' Act":
            return "spars act"
        return f"delegated:{value}"

    monkeypatch.setattr(sd_grammar, "normalize_popular_name", _fixed_upstream)
    assert normalize_popular_name_balanced("Example Act") == "delegated:Example Act"
    assert "Example Act" in called_with
    monkeypatch.undo()

    raw = pq.read_table(POPULAR_NAMES_PARQUET)
    assert raw.num_rows == 20_865
    raw_rows = raw.to_pylist()
    raw_unbalanced_names = sum(
        1 for r in raw_rows if r["name_key"] and r["name_key"].count("(") != r["name_key"].count(")")
    )
    raw_unbalanced_see = sum(
        1 for r in raw_rows if r["see_also_key"] and r["see_also_key"].count("(") != r["see_also_key"].count(")")
    )
    assert (raw_unbalanced_names, raw_unbalanced_see) == (386, 27)

    cleaned, stats = clean_popular_names_table(raw)
    assert cleaned.num_rows == 20_863
    assert stats["exact_duplicate_rows_dropped"] == 2
    assert cleaned.schema == raw.schema
    # 386 balanced trailing-parenthetical names + 12 TeX-quoted rows + 3 subtitle rows.
    assert stats["name_keys_fixed"] == 401
    # Two of the 25 broken pointers also had a missing closing parenthesis.
    assert stats["see_also_keys_fixed"] == 27 + 25 - 2

    rows = cleaned.to_pylist()
    assert all(r["name_key"].count("(") == r["name_key"].count(")") for r in rows if r["name_key"])
    assert all(r["see_also_key"].count("(") == r["see_also_key"].count(")") for r in rows if r["see_also_key"])
    assert all("``" not in r["name_key"] and "''" not in r["name_key"] for r in rows if r["name_key"])
    assert all(normalize_popular_name_balanced(r["name_key"]) == r["name_key"] for r in rows if r["name_key"])
    assert all(
        normalize_popular_name_balanced(r["see_also_key"]) == r["see_also_key"] for r in rows if r["see_also_key"]
    )
    # Exact parity with active spicy_docs normalize_popular_name on names without parens/TeX/subtitle edges.
    assert all(
        r["name_key"] == normalize_popular_name(r["name"])
        for r in rows
        if r["name"]
        and not r["name"].rstrip().endswith(")")
        and not r["name"].lstrip().startswith("(")
        and "``" not in r["name"]
        and "''" not in r["name"]
        and ": " not in r["name"]
    )
    assert all(r["name_key"].endswith(")") for r in rows if r["name"] and r["name"].rstrip().endswith(")"))


def test_popular_name_pointers_resolve_to_existing_entries_or_keep_only_the_text() -> None:
    raw = pq.read_table(POPULAR_NAMES_PARQUET)
    cleaned, _ = clean_popular_names_table(raw)
    rows = cleaned.to_pylist()
    names = {r["name_key"] for r in rows}
    pointers = [r for r in rows if r["see_also"]]
    assert len(pointers) == 597
    assert {r["see_also_key"] for r in rows} - {None} <= names
    # Compare with the previous direct normalization on every real pointer.
    changes = {
        r["name"]: r["see_also_key"]
        for r in pointers
        if r["see_also_key"] != normalize_popular_name_balanced(r["see_also"])
    }
    assert {name for name, key in changes.items() if key is None} == {
        "Canal Zone Code",  # The source prints "Panana Canal Code".
        "Civil Relief Act (Soldiers and Sailors)",
        "Farm Research Act",
        "Insurrection Act",  # A Code chapter, not a popular name.
        "Lea-Wagner Act",
        "Moratorium Act",
        "Newlands Act (Irrigation)",
        "OBRA",
        "PATRIOT Act",
        "Wagner-Lea Act",
    }
    # Check the law behind each spelling against the House cite rows.
    acts = defaultdict(set)
    for row in rows:
        if row["table3_key"]:
            acts[row["name_key"]].add(row["table3_key"])
    expected = {
        "Alaska Miner's Labor Lien Act": "1910:422",
        "Bill of Lading Act (Interstate and Foreign Commerce)": "1916:415",
        "ERISA": "93-406",
        "Export Trade Act": "1918:50",
        "Farm Bankruptcy Act": "1934:869",
        "Farm Mortgage Act": "1934:869",
        "Federal Anti-Injunction Act": "1932:90",
        "Fess-Kenyon Act": "1920:219",
        "Improving Emergency Communications Act of 2007": "110-53",
        "Labor Disputes Act": "1932:90",
        "Physical Valuation of Property Act": "1913:92",
        "Postal Salary Classification Act of 1925": "1925:368",
        "R.F.C. Relief Obligations Act": "1938:32",
        "Taft-Hartley Act": "1947:120",
        "Webb Exporter Combination Act": "1918:50",
    }
    assert {name: acts[key] for name, key in changes.items() if key} == {name: {law} for name, law in expected.items()}
    again, stats = clean_popular_names_table(cleaned)
    assert again.equals(cleaned) and not any(stats.values())


def test_popular_name_pointer_prefers_an_exact_entry_and_never_invents_a_target() -> None:
    raw = pq.read_table(POPULAR_NAMES_PARQUET, filters=[("name", "=", "ERISA")])
    (pointer,) = raw.to_pylist()
    target = pointer["see_also"]
    dated = "Employee Retirement Income Security Act of 1974"
    for names, expected in [([], None), ([dated], dated.lower()), ([dated, target], target.lower())]:
        entries = [pointer, *({"name": name} for name in names)]
        cleaned, _ = clean_popular_names_table(pa.Table.from_pylist(entries, schema=raw.schema))
        (row,) = [r for r in cleaned.to_pylist() if r["name"] == "ERISA"]
        assert (row["see_also"], row["see_also_key"]) == (target, expected)


def test_popular_names_deduplicate_only_identical_export_rows() -> None:
    raw = pq.read_table(POPULAR_NAMES_PARQUET)
    cleaned, _ = clean_popular_names_table(raw)
    counts = Counter(tuple(row.values()) for row in raw.to_pylist())
    assert [(row[0], row[2], n) for row, n in counts.items() if n > 1] == [
        ("PACT Act", "also-known-as", 2),
        ("READ Act", "also-known-as", 2),
    ]
    # The other ten columns come from the source. Keep every distinct combination.
    source = raw.drop(["name_key", "see_also_key"]).column_names
    expected = {tuple(row.values()) for row in raw.select(source).to_pylist()}
    actual = [tuple(row.values()) for row in cleaned.select(source).to_pylist()]
    assert len(actual) == len(expected) and set(actual) == expected


def test_popular_names_deduplicate_after_key_repair_and_preserve_metadata() -> None:
    row = {
        "name": "PACT Act",
        "name_key": "pact act",
        "see_also": None,
        "see_also_key": None,
        "usc_section": "375",
        "division": None,
        "page": 1,
    }
    rows = [row, dict(row, name_key="stale"), dict(row, usc_section="1"), dict(row, division=""), dict(row, page=2)]
    raw = pa.Table.from_pylist(rows).replace_schema_metadata({"source": "test"})
    cleaned, stats = clean_popular_names_table(raw)
    assert stats == {"name_keys_fixed": 1, "see_also_keys_fixed": 0, "exact_duplicate_rows_dropped": 1}
    assert cleaned.schema.equals(raw.schema, check_metadata=True)
    assert cleaned.num_rows == 4
    assert cleaned.equals(clean_popular_names_table(raw.take([4, 3, 2, 1, 0]))[0])
    again, stats = clean_popular_names_table(cleaned)
    assert again.equals(cleaned) and not any(stats.values())


def test_ddk_prepare_published_usc_table_routes_all_three_fixes() -> None:
    sources = _load_ddk_sources()
    assert sources.prepare_published_usc_table(
        "usc-oracle-subsections", pq.read_table(SUBSECTIONS_PARQUET)
    ).num_rows == (159_845)
    assert sources.prepare_published_usc_table("usc-act-sections", pq.read_table(ACT_SECTIONS_PARQUET)).num_rows == (
        301_038
    )
    pop = sources.prepare_published_usc_table("usc-popular-names", pq.read_table(POPULAR_NAMES_PARQUET))
    assert pop.num_rows == 20_863
    assert sum(1 for k in pop.column("name_key").to_pylist() if k and k.count("(") != k.count(")")) == 0
    assert sum(1 for k in pop.column("see_also_key").to_pylist() if k and k.count("(") != k.count(")")) == 0
    passthrough = pa.table({"x": ["a"]})
    assert sources.prepare_published_usc_table("usc-oracle-chapters", passthrough) is passthrough
