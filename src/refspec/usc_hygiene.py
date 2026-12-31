"""Pure USLM/USC data-hygiene helpers shared by builders and DDK publishers.

Kept directly under :mod:`refspec` (mirroring :mod:`refspec.parquet_layout`) so
neither the Atlas ``source_module`` transitive import closures nor the
``src/refspec/registry`` audit inventory are perturbed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import pyarrow as pa

# Match /us/usc/t<title>/s<section>/<sub_id> strictly, rejecting longer USLM
# structural prefixes (st, sch, spt, sd, subtitle, subch, subpt, subd) whose
# leading ``s`` collided with the old ``/s([^"/]+)`` regex.
USLM_SUBSECTION_IDENTIFIER_RE = re.compile(
    rb'identifier="/us/usc/t(\d+)/s(?!(?:t|ch|pt|d|ubtitle|ubch|ubpt|ubd)(?=[A-Za-z0-9]))([^"/]+)/([a-zA-Z0-9]+)"'
)

_UNICODE_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−\x96\x97", "-"))

# Already-materialized oracle rows lack the source ``identifier`` string, so
# detect leaked structural coordinates by both truncated container prefix in
# ``section`` and child container prefix in ``sub``.
_LEAKED_STRUCTURAL_SECTION_RE = re.compile(
    r"^(?:t(?:[ivxlcdm]+|[a-z])|ch[0-9a-z]+|pt[0-9a-z]+|d[0-9a-z]+)$",
    re.IGNORECASE,
)
_STRUCTURAL_CHILD_SUB_RE = re.compile(
    r"^(?:ch|pt|d|sch|spt|sd)[0-9ivxlcdma-z]*$",
    re.IGNORECASE,
)

_NUMERIC_USC_TITLE_RE = re.compile(r"^[1-9]\d?$")
_APP_USC_TITLE_RE = re.compile(r"^[1-9]\d? App\.$")
_COMPACT_APP_USC_TITLE_RE = re.compile(r"^([1-9]\d?)A$")
_CROSS_REF_USC_TITLE_RE = re.compile(r"^see\s+\S", re.IGNORECASE)

_EDGE_NON_PAREN_LEFT = re.compile(r'^[\s"\'“”]+')
_EDGE_NON_PAREN_RIGHT = re.compile(r'[\s,;:."\'“”]+$')


def extract_uslm_subsections(data: bytes) -> set[tuple[int, str, str]]:
    """Extract ``(title, section, sub)`` tuples using the strict USLM section grammar."""
    return {
        (
            int(match.group(1)),
            match.group(2).decode("utf-8").translate(_UNICODE_DASHES).lower(),
            match.group(3).decode("utf-8").lower(),
        )
        for match in USLM_SUBSECTION_IDENTIFIER_RE.finditer(data)
    }


def is_uslm_structural_prefix_leak(section: str | None, sub: str | None) -> bool:
    """Return True when an oracle ``(section, sub)`` row came from a subtitle/subchapter/subpart."""
    if not section or not sub:
        return False
    return bool(_LEAKED_STRUCTURAL_SECTION_RE.fullmatch(section) and _STRUCTURAL_CHILD_SUB_RE.fullmatch(sub))


def filter_subsection_oracle_table(table: pa.Table) -> tuple[pa.Table, int]:
    """Drop leaked USLM structural-prefix rows from ``usc-oracle-subsections``."""
    sections = table.column("section").to_pylist()
    subs = table.column("sub").to_pylist()
    keep = [not is_uslm_structural_prefix_leak(section, sub) for section, sub in zip(sections, subs, strict=True)]
    dropped = len(keep) - sum(keep)
    if dropped == 0:
        return table, 0
    return table.filter(pa.array(keep, type=pa.bool_())), dropped


def normalize_usc_title(title: str | None) -> tuple[str | None, str | None]:
    """Validate/normalize a Table III ``usc_title``, returning ``(title, reason)``.

    Compact appendix notations such as ``"18A"`` normalize to ``"18 App."`` with
    reason ``"usc_title_appendix_normalized"``. Cross-reference placeholders such
    as ``"see 10"`` and other non-title strings return ``(None, reason)`` so
    callers can quarantine rather than publish invalid title codes.
    """
    if title is None:
        return None, None
    cleaned = title.strip()
    if not cleaned:
        return None, None
    if _NUMERIC_USC_TITLE_RE.fullmatch(cleaned) or _APP_USC_TITLE_RE.fullmatch(cleaned):
        return cleaned, None
    compact_app = _COMPACT_APP_USC_TITLE_RE.fullmatch(cleaned)
    if compact_app is not None:
        return f"{compact_app.group(1)} App.", "usc_title_appendix_normalized"
    if _CROSS_REF_USC_TITLE_RE.match(cleaned):
        return None, "usc_title_cross_reference"
    return None, "usc_title_unrecognized"


def _row_key(row: dict[str, Any], columns: Sequence[str]) -> tuple[str | None, ...]:
    return tuple(None if row.get(col) is None else str(row[col]) for col in columns)


def _row_sort_key(row: dict[str, Any], columns: Sequence[str]) -> tuple[str, ...]:
    return tuple("" if row.get(col) is None else str(row[col]) for col in columns)


def deduplicate_act_section_rows(
    rows: Sequence[dict[str, Any]],
    columns: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically remove exact full-row duplicates while preserving every distinct row."""
    ordered = sorted(rows, key=lambda row: _row_sort_key(row, columns))
    unique: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    seen: set[tuple[str | None, ...]] = set()
    for row in ordered:
        key = _row_key(row, columns)
        if key in seen:
            duplicates.append(row)
        else:
            seen.add(key)
            unique.append(row)
    return unique, duplicates


def clean_act_sections_table(table: pa.Table) -> tuple[pa.Table, dict[str, int]]:
    """Normalize appendix titles, drop non-title placeholders, and dedup exact rows."""
    columns = tuple(table.column_names)
    kept: list[dict[str, Any]] = []
    stats = {
        "appendix_titles_normalized": 0,
        "usc_title_cross_reference_dropped": 0,
        "usc_title_unrecognized_dropped": 0,
        "exact_duplicate_rows_dropped": 0,
    }
    for row in table.to_pylist():
        normalized_title, issue = normalize_usc_title(row.get("usc_title"))
        if issue == "usc_title_appendix_normalized":
            stats["appendix_titles_normalized"] += 1
            row = {**row, "usc_title": normalized_title}
        elif issue == "usc_title_cross_reference":
            stats["usc_title_cross_reference_dropped"] += 1
            continue
        elif issue == "usc_title_unrecognized":
            stats["usc_title_unrecognized_dropped"] += 1
            continue
        else:
            row = {**row, "usc_title": normalized_title}
        kept.append(row)
    unique, duplicates = deduplicate_act_section_rows(kept, columns)
    stats["exact_duplicate_rows_dropped"] = len(duplicates)
    arrays = {
        col: pa.array([None if r.get(col) is None else str(r[col]) for r in unique], type=table.schema.field(col).type)
        for col in columns
    }
    return pa.table(arrays, schema=table.schema), stats


def _strip_edge_punctuation_preserving_balanced_parens(text: str) -> str:
    text = _EDGE_NON_PAREN_LEFT.sub("", _EDGE_NON_PAREN_RIGHT.sub("", text))
    while text.endswith(")") and text.count(")") > text.count("("):
        text = _EDGE_NON_PAREN_RIGHT.sub("", text[:-1])
    while text.startswith("(") and text.count("(") > text.count(")"):
        text = _EDGE_NON_PAREN_LEFT.sub("", text[1:])
    return text


def normalize_popular_name_balanced(name: object) -> str:
    """Normalize a popular name without stripping balanced trailing/leading parentheses.

    Works around the upstream edge-strip regex in
    ``spicy_docs_citations.grammars.act_relative._NAME_EDGE`` which drops a
    closing ``)`` even when paired with an interior ``(``.
    """
    from spicy_docs.interpretation import citation_grammar as _sd_grammar

    ns = _sd_grammar.normalize_popular_name.__globals__
    text = ns["_CURLY_APOSTROPHE"].sub("'", ns["_normalize_dashes"](str(name or "")))
    wrapped = ns.get("_PROPER_NAME_WITH_WRAPPED_HYPHEN")
    if wrapped is not None:
        text = wrapped.sub(r"\1-", text)
    text = _strip_edge_punctuation_preserving_balanced_parens(text)
    subtitle = ns.get("_ACT_SUBTITLE_SEPARATOR")
    if subtitle is not None:
        text = subtitle.sub(", ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def clean_popular_names_table(table: pa.Table) -> tuple[pa.Table, dict[str, int]]:
    """Recompute ``name_key`` and ``see_also_key`` from raw names preserving balanced parens."""
    names = table.column("name").to_pylist()
    old_name_keys = table.column("name_key").to_pylist()
    see_alsos = table.column("see_also").to_pylist()
    old_see_also_keys = table.column("see_also_key").to_pylist()

    new_name_keys = [normalize_popular_name_balanced(name) if name is not None else None for name in names]
    new_see_also_keys = [normalize_popular_name_balanced(val) if val is not None else None for val in see_alsos]

    name_keys_fixed = sum(1 for old, new in zip(old_name_keys, new_name_keys, strict=True) if old != new)
    see_also_keys_fixed = sum(1 for old, new in zip(old_see_also_keys, new_see_also_keys, strict=True) if old != new)

    updated = table
    if name_keys_fixed:
        idx = updated.schema.get_field_index("name_key")
        updated = updated.set_column(
            idx,
            updated.schema.field(idx),
            pa.array(new_name_keys, type=updated.schema.field(idx).type),
        )
    if see_also_keys_fixed:
        idx = updated.schema.get_field_index("see_also_key")
        updated = updated.set_column(
            idx,
            updated.schema.field(idx),
            pa.array(new_see_also_keys, type=updated.schema.field(idx).type),
        )
    return updated, {
        "name_keys_fixed": name_keys_fixed,
        "see_also_keys_fixed": see_also_keys_fixed,
    }


__all__ = [
    "USLM_SUBSECTION_IDENTIFIER_RE",
    "clean_act_sections_table",
    "clean_popular_names_table",
    "deduplicate_act_section_rows",
    "extract_uslm_subsections",
    "filter_subsection_oracle_table",
    "is_uslm_structural_prefix_leak",
    "normalize_popular_name_balanced",
    "normalize_usc_title",
]
