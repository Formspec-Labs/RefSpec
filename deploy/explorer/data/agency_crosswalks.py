"""Load verified SAM.gov (sam-org) and OPM (opm-agency) crosswalks into agency identity links.

Pure stdlib module (no MLX/DuckDB/network dependencies). Exports ``CROSSWALK_FILES``
so ``build.py`` can include the evidence TSVs in its content-addressed build stamp.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

__all__ = [
    "BASIS_SOURCES",
    "CROSSWALK_DIR",
    "CROSSWALK_FILES",
    "OPM_AGENCY_MATCHES",
    "REQUIRED_COLUMNS",
    "REVIEWED",
    "SAM_ORG_MATCHES",
    "UNMATCHED_AUDIT",
    "audit_crosswalk_rows",
    "read_agency_crosswalks",
    "read_crosswalk",
]

ROOT = Path(__file__).resolve().parents[3]
CROSSWALK_DIR = ROOT / "research/evidence/agency-crosswalks-2026-12-28"
SAM_ORG_MATCHES = CROSSWALK_DIR / "sam-org-matches.tsv"
OPM_AGENCY_MATCHES = CROSSWALK_DIR / "opm-agency-matches.tsv"
UNMATCHED_AUDIT = CROSSWALK_DIR / "unmatched-audit.tsv"
CROSSWALK_FILES: tuple[Path, ...] = (SAM_ORG_MATCHES, OPM_AGENCY_MATCHES)
REVIEWED = "2026-12-28"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "source_key",
    "source_name",
    "agency_key",
    "agency_name",
    "basis",
    "evidence_note",
)

BASIS_SOURCES: Mapping[str, tuple[str, str, str]] = {
    "unique_fiscal_code_and_name": (
        "rule",
        "Unique USAspending FPDS/CGAC/FREC fiscal code and matching official agency name.",
        REVIEWED,
    ),
    "unique_fiscal_code_and_verified_alias": (
        "review",
        "RefSpec (fiscal code + verified registry alias)",
        REVIEWED,
    ),
    "unique_fiscal_code_and_parent_context": (
        "review",
        "RefSpec (fiscal code + parent agency)",
        REVIEWED,
    ),
    "unique_fiscal_code_and_reviewed_variant": (
        "review",
        "RefSpec (fiscal code + reviewed name variant)",
        REVIEWED,
    ),
    "exact_official_name": (
        "rule",
        "Exact or normalized official agency name match.",
        REVIEWED,
    ),
    "verified_alias": (
        "review",
        "RefSpec (verified registry alias)",
        REVIEWED,
    ),
    "verified_alias_with_parent": (
        "review",
        "RefSpec (verified registry alias + parent agency)",
        REVIEWED,
    ),
    "parent_disambiguated_name": (
        "review",
        "RefSpec (parent-disambiguated name)",
        REVIEWED,
    ),
    "reviewed_publisher_variant": (
        "review",
        "RefSpec (reviewed name variant)",
        REVIEWED,
    ),
}


def read_crosswalk(path: Path) -> list[dict[str, str]]:
    """Read a crosswalk TSV, requiring the exact canonical header and non-empty fields."""
    with path.open(encoding="utf8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if tuple(reader.fieldnames or ()) != REQUIRED_COLUMNS:
            raise SystemExit(
                f"{path} header {tuple(reader.fieldnames or ())} does not match {REQUIRED_COLUMNS}"
            )
        rows = list(reader)
    for idx, row in enumerate(rows, start=2):
        for col in REQUIRED_COLUMNS:
            if row.get(col) is None or not row[col].strip():
                raise SystemExit(f"{path}:{idx} has empty required field {col!r}")
    return rows


def audit_crosswalk_rows(
    rows: Iterable[Mapping[str, str]],
    *,
    source_list: str,
    blocked_pairs: Iterable[tuple[str, str]] = (),
    blocked_agencies: Iterable[str] = (),
    blocked_sources: Iterable[str] = (),
    parent_of_source: Mapping[str, str] | None = None,
    source_to_agency: Mapping[str, str] | None = None,
) -> list[Mapping[str, str]]:
    """Fail closed on duplicate keys, non-emissions, unknown bases, or sub-bureau parent conflation."""
    blocked_pair_set = set(blocked_pairs)
    blocked_agency_set = set(blocked_agencies)
    blocked_source_set = set(blocked_sources)
    prefix = f"{source_list}/"
    seen: dict[str, str] = {}
    checked: list[Mapping[str, str]] = []
    for row in rows:
        source_key = row["source_key"]
        agency_key = row["agency_key"]
        basis = row["basis"]
        if not source_key.startswith(prefix):
            raise SystemExit(f"Expected {prefix}* source_key, got {source_key!r}")
        if not agency_key.startswith("agency/"):
            raise SystemExit(f"Expected agency/* agency_key, got {agency_key!r}")
        if source_key in seen:
            raise SystemExit(
                f"Duplicate source_key {source_key!r} (maps to {seen[source_key]!r} and {agency_key!r})"
            )
        if basis not in BASIS_SOURCES:
            raise SystemExit(f"Unknown crosswalk basis {basis!r} for {source_key!r}")
        if not row.get("evidence_note", "").strip():
            raise SystemExit(f"Empty evidence_note for {source_key!r}")
        if (agency_key, source_key) in blocked_pair_set:
            raise SystemExit(f"Blocked non-emission pair ({agency_key!r}, {source_key!r})")
        if agency_key in blocked_agency_set:
            raise SystemExit(f"Blocked non-emission agency {agency_key!r} referenced by {source_key!r}")
        if source_key in blocked_source_set:
            raise SystemExit(f"Blocked non-emission source {source_key!r}")
        seen[source_key] = agency_key
        checked.append(row)

    if parent_of_source:
        resolved = {**(source_to_agency or {}), **seen}
        for row in checked:
            source_key = row["source_key"]
            agency_key = row["agency_key"]
            parent_key = parent_of_source.get(source_key)
            if parent_key and resolved.get(parent_key) == agency_key:
                raise SystemExit(
                    f"Sub-bureau {source_key!r} cannot be marked same as parent cabinet/agency {agency_key!r} "
                    f"(via {parent_key!r})"
                )
    return checked


def read_agency_crosswalks(
    records,
    sources,
    *,
    paths: Mapping[str, Path] | None = None,
) -> int:
    """Emit verified ``same`` edges before ``link_agencies()`` runs.

    Skips gracefully when ``agency``, ``sam-org``, or ``opm-agency`` is omitted
    via ``--without``. Fails closed on drifted labels, missing keys, duplicate
    source keys, or conflicts with an existing ``same`` edge.
    """
    if not any(key.startswith("agency/") for key in records.keys):
        return 0

    targets = (
        paths
        if paths is not None
        else {"sam-org": SAM_ORG_MATCHES, "opm-agency": OPM_AGENCY_MATCHES}
    )
    rows = records.rows
    existing_agencies: dict[int, set[int]] = defaultdict(set)
    for a, b, group, _, _ in records.edges:
        if group != "same":
            continue
        if rows[b]["list"] == "agency" and rows[a]["list"] in targets:
            existing_agencies[a].add(b)
        elif rows[a]["list"] == "agency" and rows[b]["list"] in targets:
            existing_agencies[b].add(a)

    added = 0
    for source_list, path in targets.items():
        if not any(key.startswith(f"{source_list}/") for key in records.keys):
            continue
        entries = audit_crosswalk_rows(read_crosswalk(path), source_list=source_list)
        for entry in entries:
            source_key = entry["source_key"]
            agency_key = entry["agency_key"]
            source_row = records.at(source_key)
            if source_row is None or source_row["label"] != entry["source_name"]:
                actual = None if source_row is None else source_row["label"]
                raise SystemExit(
                    f"{source_key} is {actual!r}, expected {entry['source_name']!r}. Review the crosswalk again."
                )
            agency_row = records.at(agency_key)
            if agency_row is None or agency_row["label"] != entry["agency_name"]:
                actual = None if agency_row is None else agency_row["label"]
                raise SystemExit(
                    f"{agency_key} is {actual!r}, expected {entry['agency_name']!r}. Review the crosswalk again."
                )
            src_idx = records.keys[source_key]
            ag_idx = records.keys[agency_key]
            already = existing_agencies.get(src_idx, set())
            if ag_idx in already:
                continue
            if already:
                other = ", ".join(sorted(f"agency/{rows[i]['local']}" for i in already))
                raise SystemExit(
                    f"{source_key} already links to {other}, conflicting with {agency_key}"
                )
            source = sources[BASIS_SOURCES[entry["basis"]]]
            records.edges.append((src_idx, ag_idx, "same", "same", source))
            existing_agencies[src_idx].add(ag_idx)
            added += 1
    if added:
        print(f"  {added:,} verified sam-org/opm-agency crosswalk links added")
    return added
