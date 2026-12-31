"""Tick 8 regressions and negative controls: Parquet layout, atlas-schemes labels, and row_locator hygiene."""

from __future__ import annotations

import csv
import importlib.util
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import ModuleType

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from refspec.atlas.agency_registry_codes import (
    USASPENDING_AGENCY_CODES_PATH,
    USASPENDING_AGENCY_CODES_URL,
    assert_no_test_fixture_row_locators,
    canonical_usaspending_row_locator,
    sanitize_fiscal_row_locator,
)
from refspec.atlas.us_civic_pack import ALL_SCHEME_LABELS, CORE_SCHEME_LABELS, SCHEME_LABELS
from refspec.atlas.vocabulary_pack_build import US_CIVIC_CORE_SCHEMES
from refspec.parquet_layout import (
    DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT,
    parquet_dictionary_columns,
    write_parquet_table,
)
from refspec.registry.infrastructure.managed_vocabulary_bundle import _parquet_bytes

ROOT = Path(__file__).resolve().parents[1]


def _load_ddk_sources_module() -> ModuleType:
    """Import deploy/ddk/sources.py cleanly without requiring the external ddk package."""
    ddk_dir = str(ROOT / "deploy/ddk")
    added = ddk_dir not in sys.path
    if added:
        sys.path.insert(0, ddk_dir)
    try:
        spec = importlib.util.spec_from_file_location("ddk_sources_tick8_test", ROOT / "deploy/ddk/sources.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if added and ddk_dir in sys.path:
            sys.path.remove(ddk_dir)


def test_write_parquet_table_uses_zstd_page_indexes_and_selective_bounded_dicts(tmp_path: Path) -> None:
    n = 4_000
    rows = {
        "resource": [f"urn:example:resource:{i:06d}" for i in range(n)],
        "title": [f"Unique Title Value Number {i:06d} With Extra Words" for i in range(n)],
        "url": [f"https://example.gov/records/{i:06d}" for i in range(n)],
        "definition_json": [f'{{"idx":{i},"text":"payload-{i:06d}"}}' for i in range(n)],
        "row_locator": [f"{USASPENDING_AGENCY_CODES_URL}#row={i + 1}" for i in range(n)],
        "high_card_code": [f"CODE-{i:06d}" for i in range(n)],
        "scheme": [f"scheme-{i % 5}" for i in range(n)],
        "events": [[{"original": f"o-{i % 2}", "results": [f"r-{i % 3}"]}] for i in range(n)],
    }
    schema = pa.schema(
        [
            pa.field("resource", pa.string(), nullable=False),
            pa.field("title", pa.string(), nullable=False),
            pa.field("url", pa.string(), nullable=False),
            pa.field("definition_json", pa.string(), nullable=False),
            pa.field("row_locator", pa.string(), nullable=False),
            pa.field("high_card_code", pa.string(), nullable=False),
            pa.field("scheme", pa.string(), nullable=False),
            pa.field(
                "events",
                pa.list_(pa.struct([("original", pa.string()), ("results", pa.list_(pa.string()))])),
                nullable=False,
            ),
        ]
    )
    table = pa.table(rows, schema=schema)
    path = tmp_path / "optimized.parquet"
    write_parquet_table(table, path, primary_keys=("resource",))

    pf = pq.ParquetFile(path)
    assert pf.metadata.num_rows == n
    rg = pf.metadata.row_group(0)
    by_name = {rg.column(i).path_in_schema: rg.column(i) for i in range(rg.num_columns)}
    for name, col in by_name.items():
        assert col.compression == "ZSTD", f"{name} must use ZSTD"
        assert col.has_column_index is True, f"{name} missing column index"
        assert col.has_offset_index is True, f"{name} missing offset index"
        if col.dictionary_page_offset is not None:
            assert col.data_page_offset - col.dictionary_page_offset <= DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT

    for plain_col in ("resource", "title", "url", "definition_json", "row_locator", "high_card_code"):
        assert by_name[plain_col].dictionary_page_offset is None, f"{plain_col} should not write a dictionary page"
        assert "RLE_DICTIONARY" not in by_name[plain_col].encodings

    assert by_name["scheme"].dictionary_page_offset is not None
    assert "RLE_DICTIONARY" in by_name["scheme"].encodings
    assert pq.read_table(path).to_pydict() == table.to_pydict()


def test_empty_table_string_view_and_managed_bundle_parquet_invariants(tmp_path: Path) -> None:
    empty = tmp_path / "empty.parquet"
    empty_schema = pa.schema([pa.field("id", pa.string(), nullable=False), pa.field("kind", pa.string())])
    write_parquet_table(empty_schema.empty_table(), empty)
    assert pq.ParquetFile(empty).metadata.num_rows == 0
    assert pq.read_schema(empty) == empty_schema

    sv_table = pa.table(
        {
            "low_view": pa.array([f"cat-{i % 3}" for i in range(40)], type=pa.string_view()),
            "high_view": pa.array([f"unique-{i}" for i in range(40)], type=pa.string_view()),
        }
    )
    assert parquet_dictionary_columns(sv_table) == ["low_view"]
    assert parquet_dictionary_columns(sv_table.schema) == ["low_view", "high_view"]
    sv_path = tmp_path / "string_view.parquet"
    write_parquet_table(sv_table, sv_path)
    sv_rg = pq.ParquetFile(sv_path).metadata.row_group(0)
    assert sv_rg.column(0).dictionary_page_offset is not None
    assert sv_rg.column(1).dictionary_page_offset is None

    bundle_bytes = _parquet_bytes(
        columns=("id", "url", "kind"),
        rows=[{"id": f"id-{i}", "url": f"https://example.gov/{i}", "kind": f"k-{i % 3}"} for i in range(100)],
    )
    pf = pq.ParquetFile(pa.BufferReader(bundle_bytes))
    rg = pf.metadata.row_group(0)
    by_name = {rg.column(i).path_in_schema: rg.column(i) for i in range(rg.num_columns)}
    assert all(col.compression == "ZSTD" and col.has_column_index and col.has_offset_index for col in by_name.values())
    assert by_name["id"].dictionary_page_offset is None
    assert by_name["url"].dictionary_page_offset is None
    assert by_name["kind"].dictionary_page_offset is not None


def test_storage_module_stays_decoupled_from_parquet_layout() -> None:
    storage_source = (ROOT / "src/refspec/storage.py").read_text(encoding="utf-8")
    assert "parquet_layout" not in storage_source


def test_core_scheme_labels_match_lists_tsv_and_cover_all_30_schemes() -> None:
    with (ROOT / "deploy/explorer/data/lists.tsv").open(newline="", encoding="utf-8") as handle:
        lists_labels = {
            f"urn:ref:atlas-resource-scheme:{row['scheme']}": row["name"]
            for row in csv.DictReader(handle, delimiter="\t")
        }
    assert set(CORE_SCHEME_LABELS) == set(US_CIVIC_CORE_SCHEMES)
    assert len(CORE_SCHEME_LABELS) == 26
    assert len(SCHEME_LABELS) == 4
    assert len(ALL_SCHEME_LABELS) == 30
    for uri, label in CORE_SCHEME_LABELS.items():
        assert isinstance(label, str) and label.strip()
        assert label == lists_labels[uri], f"label drift for {uri}"


def test_ddk_sources_scheme_rows_fills_legacy_pack_and_fails_closed_on_unknown(tmp_path: Path) -> None:
    sources = _load_ddk_sources_module()
    pack_path = tmp_path / "legacy-pack.sqlite"
    with closing(sqlite3.connect(pack_path)) as db:
        db.execute("CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE schemes (uri TEXT PRIMARY KEY)")
        # Simulate the currently pinned pack: only the 4 supplemental labels in scheme_labels_json.
        db.execute("INSERT INTO pack_meta VALUES ('scheme_labels_json', ?)", (json.dumps(SCHEME_LABELS),))
        db.executemany("INSERT INTO schemes VALUES (?)", [(uri,) for uri in sorted(ALL_SCHEME_LABELS)])
        db.commit()

    with closing(sqlite3.connect(pack_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = sources._scheme_rows(db)
    assert len(rows) == 30
    assert all(isinstance(row["name"], str) and row["name"].strip() for row in rows)
    by_uri = {row["scheme"]: row["name"] for row in rows}
    assert by_uri == ALL_SCHEME_LABELS

    # Negative control 1: non-empty pack metadata overrides fallback.
    with closing(sqlite3.connect(pack_path)) as db:
        override = {**SCHEME_LABELS, US_CIVIC_CORE_SCHEMES[0]: "Pack Override Label"}
        db.execute("UPDATE pack_meta SET value=? WHERE key='scheme_labels_json'", (json.dumps(override),))
        db.commit()
    with closing(sqlite3.connect(pack_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        overridden = {row["scheme"]: row["name"] for row in sources._scheme_rows(db)}
    assert overridden[US_CIVIC_CORE_SCHEMES[0]] == "Pack Override Label"

    # Negative control 2: unknown scheme with no label fails closed.
    with closing(sqlite3.connect(pack_path)) as db:
        db.execute("INSERT INTO schemes VALUES ('urn:ref:atlas-resource-scheme:unlabeled-test')")
        db.commit()
    with (
        closing(sqlite3.connect(pack_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db,
        pytest.raises(ValueError, match="atlas-schemes missing label"),
    ):
        sources._scheme_rows(db)


def test_fiscal_row_locator_sanitization_and_negative_controls() -> None:
    sources = _load_ddk_sources_module()
    legacy = f"{USASPENDING_AGENCY_CODES_PATH}#row=42"
    expected = f"{USASPENDING_AGENCY_CODES_URL}#row=42"
    assert canonical_usaspending_row_locator(42) == expected
    assert sanitize_fiscal_row_locator(legacy) == expected
    assert sanitize_fiscal_row_locator(expected) == expected

    table = pa.table(
        {"row_locator": pa.array([legacy, f"{USASPENDING_AGENCY_CODES_PATH}#row=43"], type=pa.string())},
        schema=pa.schema([pa.field("row_locator", pa.string(), nullable=False)]),
    )
    sanitized = sources.sanitize_fiscal_code_table(table, "agency-registry-fiscal-codes")
    assert sanitized.schema == table.schema
    assert sanitized["row_locator"].to_pylist() == [expected, f"{USASPENDING_AGENCY_CODES_URL}#row=43"]

    unsafe_locators = (
        "tests/fixtures/other_source/file.csv#row=1",
        "TESTS/FIXTURES/usaspending_agency_codes/agency-codes-2026-09-17.csv#row=1",
        r"tests\fixtures\usaspending_agency_codes\agency-codes-2026-09-17.csv#row=1",
        f"{USASPENDING_AGENCY_CODES_PATH}#row=0",
        f"{USASPENDING_AGENCY_CODES_PATH}#row=01",
        f"{USASPENDING_AGENCY_CODES_PATH}#row=\u0661",
        f"{USASPENDING_AGENCY_CODES_PATH}#row=abc",
        f"{USASPENDING_AGENCY_CODES_URL}#row=01",
        f"{USASPENDING_AGENCY_CODES_URL}#row=\u0661",
        "/" + "Users/example/data.csv#row=1",
        "/" + "home/example/data.csv#row=1",
        "~/data.csv#row=1",
        "file:///tmp/data.csv#row=1",
        "/private/tmp/data.csv#row=1",
        "/tmp/data.csv#row=1",
        r"C:\data\agency_codes.csv#row=1",
        r"\\server\share\agency_codes.csv#row=1",
        "http://files.usaspending.gov/reference_data/agency_codes.csv#row=1",
        "https://user:pass@files.usaspending.gov/reference_data/agency_codes.csv#row=1",
        " https://files.usaspending.gov/reference_data/agency_codes.csv#row=1",
        "",
        "   ",
    )
    for bad in unsafe_locators:
        with pytest.raises(ValueError):
            sanitize_fiscal_row_locator(bad)
        with pytest.raises(ValueError):
            assert_no_test_fixture_row_locators([{"row_locator": bad}], table_name="test")

    with pytest.raises(ValueError, match="leaks test fixture path"):
        sources.sanitize_fiscal_code_table(
            pa.table({"row_locator": ["tests/fixtures/planted/leak.csv#row=9"]}),
            "agency-registry-fiscal-codes",
        )


def test_cfr_parts_and_fr_topic_links_fk_gaps_match_documented_scope_boundaries() -> None:
    with (ROOT / "deploy/explorer/data/cfr/parts.tsv").open(newline="", encoding="utf-8") as handle:
        parts = {(row["title"], row["part"]) for row in csv.DictReader(handle, delimiter="\t")}
    with (ROOT / "research/evidence/cfr-subject-index-2026-08-20/part-subjects.csv").open(
        newline="", encoding="utf-8"
    ) as handle:
        indexed = {(row["cfr_title"], row["cfr_part"]) for row in csv.DictReader(handle)}
    missing = parts - indexed
    assert len(parts) == 8_507
    assert len(indexed) == 8_424
    assert len(missing) == 83
    assert parts >= indexed
    assert not [m for m in missing if (m[0], m[1].lower()) in indexed or (m[0], m[1].upper()) in indexed]

    ev_dir = ROOT / "research/evidence/fr-topic-entity-links-2026-12-28"
    with (ev_dir / "agency-matches.tsv").open(newline="", encoding="utf-8") as handle:
        agencies = list(csv.DictReader(handle, delimiter="\t"))
    with (ev_dir / "place-matches.tsv").open(newline="", encoding="utf-8") as handle:
        places = list(csv.DictReader(handle, delimiter="\t"))
    assert len(agencies) == 22
    assert len(places) == 54
    assert all(row["target_iri"].startswith("urn:ref:federal-register-agency:") for row in agencies)
    assert all(
        row["target_iri"].startswith(("http://eurovoc.europa.eu/", "https://id.nlm.nih.gov/mesh/")) for row in places
    )
