"""Pure USLM/USC data-hygiene helpers shared by builders and DDK publishers.

Kept directly under :mod:`refspec` (mirroring :mod:`refspec.parquet_layout`) so
neither the Atlas ``source_module`` transitive import closures nor the
``src/refspec/registry`` audit inventory are perturbed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

import pyarrow as pa

# Match /us/usc/t<title>/s<section>/<sub_id> strictly, rejecting longer USLM
# structural prefixes (st, sch, spt, sd, subtitle, subch, subchapter, subpt,
# subpart, subd, subdivision) whose leading ``s`` collided with ``/s([^"/]+)``.
USLM_SUBSECTION_IDENTIFIER_RE = re.compile(
    rb'identifier="/us/usc/t(\d+)/s'
    rb"(?!(?:t|ch|pt|d|ubtitle|ubch(?:apter)?|ubpt|ubpart|ubd(?:ivision)?)(?:[A-Za-z0-9\-]|/))"
    rb'([^"/]+)/([a-zA-Z0-9]+)"'
)

_UNICODE_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−\x96\x97", "-"))

# Already-materialized oracle rows lack the source ``identifier`` string, so
# detect leaked structural coordinates by both truncated container prefix in
# ``section`` and child container prefix in ``sub``.
_LEAKED_STRUCTURAL_SECTION_RE = re.compile(
    r"^(?:t(?:[ivxlcdm]+|[0-9]+|[a-z]|-[a-z0-9]+)|ch[0-9a-z]+|pt[0-9a-z]+|d[0-9a-z]+)$",
    re.IGNORECASE,
)
_STRUCTURAL_CHILD_SUB_RE = re.compile(
    r"^(?:ch|pt|d|sch|spt|sd)[0-9ivxlcdma-z]*$|^s[0-9]+[a-z0-9\-]*$",
    re.IGNORECASE,
)

_MAX_USC_TITLE = 54
_RESERVED_USC_TITLES = frozenset({53})
_NUMERIC_USC_TITLE_RE = re.compile(r"^([1-9]\d?)$")
_APP_USC_TITLE_RE = re.compile(r"^([1-9]\d?)\s+App\.$", re.IGNORECASE)
_COMPACT_APP_USC_TITLE_RE = re.compile(r"^([1-9]\d?)A$", re.IGNORECASE)
_CROSS_REF_USC_TITLE_RE = re.compile(r"^see\s+\S", re.IGNORECASE)

_CURLY_APOSTROPHE_RE = re.compile(r"[’‘`]")
_TEX_QUOTED_SPAN_RE = re.compile(r"''([^'\n]+?)''")
_WRAPPED_PROPER_HYPHEN_RE = re.compile(
    r"(?<!\w)([A-Z][a-z]*)-[ \t]*\r?\n[ \t]*(?:(?:[1-9]|[12]\d|30)[ \t]+)?(?=[A-Z][a-z])"
)
_ACT_SUBTITLE_SEPARATOR_RE = re.compile(r"(?<=\bact)\s*:\s+(?=\S)", re.IGNORECASE)
_EDGE_NON_PAREN_LEFT_RE = re.compile(r'^[\s"\'“”]+')
_EDGE_NON_PAREN_RIGHT_RE = re.compile(r'[\s,;:."\'“”]+$')
_FOOTNOTE_TAIL_RE = re.compile(r'[\s,;:."\'“”]*(?:\[\d{1,4}\]|\[\[\d{1,4}\]\]|\\\d{1,4}\\)[\s,;:."\'“”]*$')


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
    """Return True when an oracle ``(section, sub)`` row came from a structural container."""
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


def _is_valid_usc_title_number(raw: str) -> bool:
    number = int(raw)
    return 1 <= number <= _MAX_USC_TITLE and number not in _RESERVED_USC_TITLES


def normalize_usc_title(title: str | None) -> tuple[str | None, str | None]:
    """Validate/normalize a Table III ``usc_title``, returning ``(title, reason)``.

    Enforces valid U.S. Code title bounds (1..54 excluding never-enacted 53).
    Canonicalizes case-insensitive ``"18 App."`` / ``"18 app."`` to ``"18 App."``,
    normalizes compact appendix notations such as ``"18A"`` / ``"18a"`` to
    ``"18 App."`` with reason ``"usc_title_appendix_normalized"``, and flags
    cross-reference placeholders such as ``"see 10"`` or unrecognized/out-of-range
    values so callers can quarantine rather than publish invalid title codes.
    """
    if title is None:
        return None, None
    cleaned = title.strip()
    if not cleaned:
        return None, None
    numeric = _NUMERIC_USC_TITLE_RE.fullmatch(cleaned)
    if numeric is not None:
        return (cleaned, None) if _is_valid_usc_title_number(numeric.group(1)) else (None, "usc_title_unrecognized")
    explicit_app = _APP_USC_TITLE_RE.fullmatch(cleaned)
    if explicit_app is not None:
        if not _is_valid_usc_title_number(explicit_app.group(1)):
            return None, "usc_title_unrecognized"
        return f"{explicit_app.group(1)} App.", None
    compact_app = _COMPACT_APP_USC_TITLE_RE.fullmatch(cleaned)
    if compact_app is not None:
        if not _is_valid_usc_title_number(compact_app.group(1)):
            return None, "usc_title_unrecognized"
        return f"{compact_app.group(1)} App.", "usc_title_appendix_normalized"
    if _CROSS_REF_USC_TITLE_RE.match(cleaned):
        return None, "usc_title_cross_reference"
    return None, "usc_title_unrecognized"


def _row_key(row: dict[str, Any], columns: Sequence[str]) -> tuple[str | None, ...]:
    return tuple(None if row.get(col) is None else str(row[col]) for col in columns)


def row_sort_key(row: dict[str, Any], columns: Sequence[str]) -> tuple[tuple[int, str], ...]:
    """Order rows deterministically, placing ``None`` strictly before ``""``."""
    return tuple((0, "") if row.get(col) is None else (1, str(row[col])) for col in columns)


def deduplicate_act_section_rows(
    rows: Sequence[dict[str, Any]],
    columns: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically remove exact full-row duplicates while preserving every distinct row."""
    ordered = sorted(rows, key=lambda row: row_sort_key(row, columns))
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


def _is_string_type(arrow_type: pa.DataType) -> bool:
    return pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type) or pa.types.is_string_view(arrow_type)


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
        col: pa.array(
            [
                None
                if r.get(col) is None
                else (str(r[col]) if _is_string_type(table.schema.field(col).type) else r[col])
                for r in unique
            ],
            type=table.schema.field(col).type,
        )
        for col in columns
    }
    return pa.table(arrays, schema=table.schema), stats


def _matched_paren_pairs(text: str) -> dict[int, int]:
    stack: list[int] = []
    pairs: dict[int, int] = {}
    for idx, ch in enumerate(text):
        if ch == "(":
            stack.append(idx)
        elif ch == ")" and stack:
            opener = stack.pop()
            pairs[opener] = idx
            pairs[idx] = opener
    return pairs


def _strip_edge_non_paren_and_footnotes(text: str) -> str:
    while text:
        updated = _EDGE_NON_PAREN_LEFT_RE.sub("", text)
        updated = _FOOTNOTE_TAIL_RE.sub("", updated)
        updated = _EDGE_NON_PAREN_RIGHT_RE.sub("", updated)
        if updated == text:
            return updated
        text = updated
    return text


def _strip_unmatched_and_wrapping_parens(text: str) -> str:
    while text:
        prev = text
        text = _strip_edge_non_paren_and_footnotes(text)
        if not text:
            break
        pair_of = _matched_paren_pairs(text)
        left = 0
        while left < len(text) and text[left] in "()" and left not in pair_of:
            left += 1
        right = len(text)
        while right > left and text[right - 1] in "()" and (right - 1) not in pair_of:
            right -= 1
        if left > 0 or right < len(text):
            text = text[left:right]
            continue
        if text[0] == "(" and pair_of.get(0) == len(text) - 1:
            text = text[1:-1]
            continue
        if text == prev:
            break
    return text


def _normalize_popular_name_local(name: object) -> str:
    text = _CURLY_APOSTROPHE_RE.sub("'", str(name or "").translate(_UNICODE_DASHES))
    text = _WRAPPED_PROPER_HYPHEN_RE.sub(r"\1-", text)
    text = _TEX_QUOTED_SPAN_RE.sub(r"\1", text)
    text = _strip_unmatched_and_wrapping_parens(text)
    text = _ACT_SUBTITLE_SEPARATOR_RE.sub(", ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _select_popular_name_normalizer() -> Callable[[object], str]:
    from spicy_docs.interpretation import citation_grammar as _sd_grammar

    upstream = _sd_grammar.normalize_popular_name
    # Counting parentheses can discard the matched year when a stray
    # closing parenthesis precedes it. Require the pair to survive in place.
    if (
        upstream("Foo Act (1990)") == "foo act (1990)"
        and upstream(")Foo Act (1990)") == "foo act (1990)"
        and upstream("``SPARS'' Act") == "spars act"
    ):
        return upstream
    return _normalize_popular_name_local


def normalize_popular_name_balanced(name: object) -> str:
    """Normalize a popular name while preserving balanced interior parentheses.

    Delegates directly to ``spicy_docs.interpretation.citation_grammar.normalize_popular_name``
    when it preserves matched pairs even after a stray closing parenthesis
    and unwraps TeX quotes. Otherwise use the local stack-based normalizer.
    """
    return _select_popular_name_normalizer()(name)


# The House index at 119-102 spells these pointers differently from their entries.
# Keep the exceptions narrow. Dropping qualifiers or years generally can merge laws.
_SEE_ALSO_VARIANTS = {
    "miner's labor lien act": "miner's labor lien act (alaska)",
    "pomerene bills of lading act": "pomerene bills of lading act (interstate commerce)",
    "employee retirement income security act": "employee retirement income security act of 1974",
    "webb-pomerene act": "webb-pomerene act (export trade)",
    "frazier-lemke farm mortgage act": "frazier-lemke farm-mortgage act",
    "norris-laguardia act": "norris-laguardia act (labor disputes)",
    "norris-la guardia act": "norris-laguardia act (labor disputes)",
    "valuation act (interstate commerce)": "valuation act",
    "reclassification act of 1925": "reclassification act of 1925 (postal salaries)",
    "steagall r.f.c. relief obligations act": "steagall r. f. c. relief obligations act",
    "labor-management relations act, 1947": "labor management relations act, 1947",
}


def _see_also_key(target: str | None, names: set[str]) -> str | None:
    """Prefer the stated entry. Never turn a typo, a list or a Code citation into a guessed name."""
    if not target or target in names:
        return target or None
    candidate = _SEE_ALSO_VARIANTS.get(target, target.removeprefix("the "))
    return candidate if candidate in names else None


def clean_popular_names_table(table: pa.Table) -> tuple[pa.Table, dict[str, int]]:
    """Repair both lookup keys, then publish each distinct full row once in a stable order."""
    normalizer = _select_popular_name_normalizer()
    stats = {}
    for column in ("name", "see_also"):
        key = f"{column}_key"
        values = [normalizer(value) if value is not None else None for value in table[column].to_pylist()]
        if column == "see_also":
            names = set(table["name_key"].drop_null().to_pylist())
            values = [_see_also_key(value, names) for value in values]
        changed = sum(old != new for old, new in zip(table[key].to_pylist(), values, strict=True))
        stats[f"{key}s_fixed"] = changed
        if changed:
            field = table.schema.field(key)
            table = table.set_column(table.schema.get_field_index(key), field, pa.array(values, type=field.type))

    # PACT and READ each name two laws. Only their exported also-known-as rows coincide.
    distinct = table.group_by(table.column_names).aggregate([])
    stats["exact_duplicate_rows_dropped"] = table.num_rows - distinct.num_rows
    ordered = distinct.sort_by([(column, "ascending") for column in table.column_names])
    return ordered.replace_schema_metadata(table.schema.metadata), stats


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
    "row_sort_key",
]
