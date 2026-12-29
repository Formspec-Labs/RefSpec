"""Derive navigation for a single edition of the NAICS code list."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

NAICS_DERIVATION_RULE = "derived:naics-code-prefix-hierarchy-v1"
_CODE = re.compile(r"[0-9]{2,6}|[0-9]{2}-[0-9]{2}")
_LEVELS = ("sector", "subsector", "industryGroup", "naicsIndustry", "nationalIndustry")


@dataclass(frozen=True)
class NaicsHierarchyRow:
    code: str
    label: str
    level: str
    parent_code: str | None
    sector_code: str
    depth: int
    edition: str
    derivation_rule: str
    source_sha256: str


def derive_naics_hierarchy(
    codes: Sequence[tuple[str, str]], *, edition: str = "2022", source_sha256: str
) -> tuple[NaicsHierarchyRow, ...]:
    """Resolve each code to its immediate parent and its sector, using only the supplied edition."""
    labels: dict[str, str] = {}
    sectors: dict[str, str] = {}
    levels: dict[str, int] = {}
    for code, label in codes:
        if not _CODE.fullmatch(code):
            raise ValueError(f"Invalid NAICS code: {code!r}")
        if code in labels:
            raise ValueError(f"Duplicate NAICS code: {code}")
        labels[code] = label
        start, dash, end = code.partition("-")
        levels[code] = 0 if dash else len(code) - 2
        if levels[code] == 0:
            if dash and start >= end:
                raise ValueError(f"Inverted or empty NAICS sector range: {code}")
            for number in range(int(start), int(end or start) + 1):
                prefix = f"{number:02d}"
                if prefix in sectors:
                    raise ValueError(f"Overlapping NAICS sectors: {sectors[prefix]} and {code}")
                sectors[prefix] = code

    parents = {}
    for code, level in levels.items():
        parent = code[:-1] if level else None
        if level == 1:
            parent = sectors.get(code[:2], code[:2])
        if parent is not None and parent not in labels:
            raise ValueError(f"Orphan NAICS code {code}: missing parent {parent}")
        parents[code] = parent

    rows = []
    for code, label in sorted(labels.items()):
        sector, depth = code, 0
        visited = {code}
        while (parent := parents[sector]) is not None:
            if parent in visited:
                raise ValueError(f"Cycle in NAICS hierarchy at {parent}")
            visited.add(parent)
            sector, depth = parent, depth + 1
        if depth != levels[code]:
            raise ValueError(f"Unexpected NAICS hierarchy depth for {code}: {depth}")
        rows.append(NaicsHierarchyRow(
            code, label, _LEVELS[depth], parents[code], sector, depth, edition, NAICS_DERIVATION_RULE, source_sha256
        ))
    return tuple(rows)
