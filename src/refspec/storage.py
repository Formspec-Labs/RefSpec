"""Provider-neutral storage helpers: stable ids, canonical JSON, all-string Parquet rows."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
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
        if not (pa.types.is_string(field.type) or pa.types.is_large_string(field.type)):
            continue
        if field.name in pk_exclude or _is_high_cardinality_name(field.name):
            continue
        if is_table:
            column = table_or_schema[field.name]
            non_null = len(column) - column.null_count
            if non_null == 0:
                continue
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


def stable_id(prefix: str, *parts: object, length: int = 24) -> str:
    """Return a stable opaque identifier derived from exact identity parts."""
    encoded = "\x1f".join("" if part is None else str(part) for part in parts).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()[:length]
    return f"{prefix}_{digest}"


def canonical_json(value: object) -> str:
    """Serialize JSON deterministically for identifiers and comparisons."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def parse_json_list(value: object) -> list[object] | None:
    """Parse a legacy JSON array without treating malformed input as empty."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, list) else None


def _normalize_row(
    row: dict[str, object],
    columns: Sequence[str],
) -> dict[str, str | None]:
    normalized: dict[str, str | None] = {}
    for column in columns:
        value = row.get(column)
        if value is None or isinstance(value, str):
            normalized[column] = value
        elif isinstance(value, (dict, list, tuple)):
            normalized[column] = canonical_json(value)
        else:
            normalized[column] = str(value)
    return normalized


def write_parquet_rows(
    path: Path,
    *,
    columns: Sequence[str],
    rows: Iterable[dict[str, object]],
    row_group_size: int = 50_000,
) -> Path:
    """Write normalized rows to an all-string Parquet table.

    Mapping and sequence values are serialized with canonical_json; an empty
    input still writes a valid file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema([(column, pa.string()) for column in columns])
    writer = pq.ParquetWriter(
        path,
        schema,
        compression=DEFAULT_PARQUET_COMPRESSION,
        compression_level=DEFAULT_PARQUET_COMPRESSION_LEVEL,
        write_page_index=True,
        write_statistics=True,
        dictionary_pagesize_limit=DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT,
        use_dictionary=parquet_dictionary_columns(schema),
    )
    batch: list[dict[str, str | None]] = []
    written = 0
    try:
        for row in rows:
            batch.append(_normalize_row(row, columns))
            if len(batch) >= row_group_size:
                writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                written += len(batch)
                batch.clear()
        if batch:
            writer.write_table(pa.Table.from_pylist(batch, schema=schema))
            written += len(batch)
        if written == 0:
            writer.write_table(schema.empty_table())
    finally:
        writer.close()
    return path


def read_parquet_rows(path: Path) -> list[dict[str, object]]:
    """Read a small RefSpec reference table into dictionaries."""
    if not path.exists():
        return []
    return pq.read_table(path).to_pylist()
