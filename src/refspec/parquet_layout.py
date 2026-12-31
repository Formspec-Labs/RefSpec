"""Shared Parquet layout defaults and writer helpers for DDK and unpinned tables.

Kept separate from :mod:`refspec.storage` because Atlas release adapters hash
every module in their transitive ``refspec.*`` import closure; keeping Parquet
layout helpers here avoids perturbing sealed Atlas recipe digests.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

DEFAULT_PARQUET_COMPRESSION = "zstd"
DEFAULT_PARQUET_COMPRESSION_LEVEL = 3
DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT = 48 * 1024
DEFAULT_ROW_GROUP_SIZE = 50_000
_MAX_DICT_CARDINALITY = 1024
_MIN_DICT_AVG_REPEAT = 4

_NO_DICT_EXACT_NAMES = frozenset(
    {
        "alias_id",
        "anchor",
        "authority_note",
        "candidate_id",
        "canonical_ref",
        "citation",
        "control_number",
        "court_id",
        "definition",
        "description",
        "event_id",
        "evidence_note",
        "heading",
        "id",
        "item_id",
        "label",
        "label_id",
        "law",
        "link_id",
        "name",
        "name_key",
        "nos_title",
        "official_title",
        "pattern",
        "pref_label",
        "provenance",
        "resource",
        "row_locator",
        "see_also",
        "see_also_key",
        "source_key",
        "source_label",
        "source_locator",
        "source_name",
        "source_note",
        "source_record",
        "statement_id",
        "table3_key",
        "target_label",
        "target_name",
        "title",
        "topic_name",
        "url",
    }
)
_NO_DICT_SUFFIXES = (
    "_digest",
    "_html",
    "_iri",
    "_json",
    "_locator",
    "_note",
    "_notes",
    "_sha256",
    "_text",
    "_uri",
    "_url",
)


def _is_string_type(arrow_type: pa.DataType) -> bool:
    return pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type) or pa.types.is_string_view(arrow_type)


def _is_high_cardinality_name(name: str) -> bool:
    lowered = name.lower()
    return lowered in _NO_DICT_EXACT_NAMES or lowered.endswith(_NO_DICT_SUFFIXES)


def parquet_dictionary_columns(
    table_or_schema: pa.Table | pa.Schema,
    *,
    primary_keys: Sequence[str] = (),
) -> list[str]:
    """Return low-cardinality string columns eligible for dictionary encoding.

    Disables dictionary encoding on unique primary keys, high-cardinality text/URL/JSON/ID
    columns, and (when given a table) columns whose distinct count exceeds the repetition cap
    so HTTP byte-range readers do not stall on oversized DICTIONARY_PAGE chunks.
    """
    is_table = isinstance(table_or_schema, pa.Table)
    schema = table_or_schema.schema if is_table else table_or_schema
    if is_table and table_or_schema.num_rows == 0:
        return []
    pk_exclude = {primary_keys[0]} if len(primary_keys) == 1 else set()
    eligible: list[str] = []
    for field in schema:
        if not _is_string_type(field.type):
            continue
        if field.name in pk_exclude or _is_high_cardinality_name(field.name):
            continue
        if is_table:
            column = table_or_schema[field.name]
            non_null = len(column) - column.null_count
            if non_null == 0:
                continue
            if pa.types.is_string_view(field.type):
                # PyArrow 25.0.1 lacks a count_distinct kernel for string_view.
                column = column.cast(pa.large_string())
            distinct = int(pc.count_distinct(column).as_py())
            if distinct > _MAX_DICT_CARDINALITY or distinct * _MIN_DICT_AVG_REPEAT > non_null:
                continue
        eligible.append(field.name)
    return eligible


def write_parquet_table(
    table: pa.Table,
    path: Path,
    *,
    primary_keys: Sequence[str] = (),
    row_group_size: int = DEFAULT_ROW_GROUP_SIZE,
    compression_level: int = DEFAULT_PARQUET_COMPRESSION_LEVEL,
    dictionary_pagesize_limit: int = DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT,
) -> Path:
    """Write a Parquet table with ZSTD, page indexes, and bounded selective dictionaries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        table,
        path,
        compression=DEFAULT_PARQUET_COMPRESSION,
        compression_level=compression_level,
        write_page_index=True,
        write_statistics=True,
        dictionary_pagesize_limit=dictionary_pagesize_limit,
        use_dictionary=parquet_dictionary_columns(table, primary_keys=primary_keys),
        row_group_size=row_group_size,
        sorting_columns=None,
    )
    return path


__all__ = [
    "DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT",
    "DEFAULT_PARQUET_COMPRESSION",
    "DEFAULT_PARQUET_COMPRESSION_LEVEL",
    "DEFAULT_ROW_GROUP_SIZE",
    "parquet_dictionary_columns",
    "write_parquet_table",
]
