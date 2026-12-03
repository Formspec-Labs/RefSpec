"""Bidirectional shrink-only ``unresolved`` ratchet and explicit evidence-backed ``renames``.

Two core crosswalk identity invariants:

1. **Bidirectional shrink-only ``unresolved`` ratchet** (schema
   ``refspec.crosswalk.unresolved.v1``): pins every identifier known not to
   resolve at an immutable 40-hex commit SHA or ``sha256:<64-hex>`` digest.
   Checking fails closed in BOTH directions:
   - a newly unresolved identifier is an error (``new-unresolved-entry``), AND
   - a listed identifier that now resolves or is no longer mapped is an error
     (``stale-unresolved-entry``), so the list can ONLY shrink.

2. **Explicit evidence-backed ``renames``** (schema
   ``refspec.crosswalk.renames.v1``): a rename is a semantic claim about
   identity, so silent auto-aliasing (case-folding, prefix heuristics, or
   auto-applying resolver ``candidates``) is forbidden. Every rename requires a
   distinct ``from`` -> ``to`` pair, a real ISO calendar date, substantive
   evidence (>= 20 chars) with commit-pinned GitHub code links, ``to`` present
   in current mapped IDs, and ``from`` absent from current mapped IDs.

Adapted from the MIT-licensed ``axiom-mappings`` identity & rename governance.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from refspec.crosswalk.dispositions import (
    is_commit_sha,
    is_pin_ref,
    is_pinned_code_url,
    is_sha256_digest,
    is_url,
    validate_pinned_code_url,
)
from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

UNRESOLVED_RATCHET_SCHEMA = "refspec.crosswalk.unresolved.v1"
RENAMES_SCHEMA = "refspec.crosswalk.renames.v1"

MIN_RENAME_EVIDENCE_LENGTH = 20

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

UNRESOLVED_STATUSES: frozenset[str] = frozenset(
    {
        "missing-source",
        "missing-target",
        "missing-scheme",
        "missing-module",
        "missing-rule",
        "missing-prefix",
        "ambiguous",
    }
)


@dataclass(frozen=True, slots=True)
class GovernanceFinding:
    """One deterministic validation finding from crosswalk identity or rename checks."""

    level: Literal["error", "warning"]
    code: str
    where: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "level": self.level,
            "code": self.code,
            "where": self.where,
            "message": self.message,
        }


# ---------------------------------------------------------------------------
# Bidirectional shrink-only unresolved ratchet
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UnresolvedEntry:
    """One identifier known not to resolve at a pinned ref."""

    identifier: str
    table: str
    status: str
    candidates: tuple[str, ...] = ()
    note: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.table, self.identifier)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": self.identifier,
            "table": self.table,
            "status": self.status,
        }
        if self.candidates:
            row["candidates"] = list(self.candidates)
        if self.note:
            row["note"] = self.note
        return row


@dataclass(frozen=True, slots=True)
class UnresolvedBaseline:
    """Committed shrink-only baseline of known unresolved identifiers at ``ref``."""

    ref: str
    entries: tuple[UnresolvedEntry, ...]

    @property
    def by_key(self) -> dict[tuple[str, str], UnresolvedEntry]:
        return {entry.key: entry for entry in self.entries}

    def to_dict(self) -> dict[str, Any]:
        ordered = sorted(self.entries, key=lambda e: (e.table, e.identifier))
        return {
            "schema": UNRESOLVED_RATCHET_SCHEMA,
            "ref": self.ref,
            "unresolved": [entry.to_dict() for entry in ordered],
        }


def _parse_unresolved_row(row: object, label: str) -> UnresolvedEntry:
    if not isinstance(row, Mapping):
        raise ValueError(f"{label} must be an object")
    allowed = {"id", "axiom", "table", "status", "candidates", "note"}
    unknown = set(row) - allowed
    if unknown:
        raise ValueError(f"{label} has unknown keys: {sorted(unknown)}")
    raw_id = row["id"] if "id" in row else row.get("axiom")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise ValueError(f"{label} needs a non-empty string `id`")
    table = row.get("table")
    if not isinstance(table, str) or not table.strip():
        raise ValueError(f"{label} needs a non-empty string `table`")
    status = row.get("status")
    if not isinstance(status, str) or status not in UNRESOLVED_STATUSES:
        raise ValueError(f"{label} status must be one of {sorted(UNRESOLVED_STATUSES)}; got {status!r}")
    raw_candidates = row.get("candidates", [])
    if not isinstance(raw_candidates, list) or not all(isinstance(c, str) and c.strip() for c in raw_candidates):
        raise ValueError(f"{label}.candidates must be a list of non-empty strings")
    note = row.get("note")
    if note is not None and (not isinstance(note, str) or not note.strip()):
        raise ValueError(f"{label}.note must be a non-empty string when present")
    return UnresolvedEntry(
        identifier=raw_id.strip(),
        table=table.strip(),
        status=status,
        candidates=tuple(c.strip() for c in raw_candidates),
        note=note.strip() if isinstance(note, str) else None,
    )


def parse_unresolved_baseline(document: Mapping[str, Any]) -> UnresolvedBaseline:
    """Validate and parse a shrink-only unresolved ratchet document."""
    if not isinstance(document, Mapping):
        raise ValueError("unresolved baseline document must be a JSON object")
    unknown_top = set(document) - {"schema", "ref", "unresolved"}
    if unknown_top:
        raise ValueError(f"unresolved baseline has unknown keys: {sorted(unknown_top)}")
    if document.get("schema") != UNRESOLVED_RATCHET_SCHEMA:
        raise ValueError(
            f"expected unresolved schema {UNRESOLVED_RATCHET_SCHEMA!r}, got {document.get('schema')!r}"
        )
    ref = document.get("ref")
    if not is_pin_ref(ref):
        raise ValueError(f"unresolved baseline `ref` must be a 40-hex commit SHA or sha256:<64-hex> digest, got {ref!r}")
    raw_entries = document.get("unresolved")
    if not isinstance(raw_entries, list):
        raise ValueError("unresolved baseline `unresolved` must be a list")
    entries: list[UnresolvedEntry] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(raw_entries):
        entry = _parse_unresolved_row(row, f"unresolved[{index}]")
        if entry.key in seen:
            raise ValueError(f"duplicate unresolved baseline entry {entry.table}:{entry.identifier}")
        seen.add(entry.key)
        entries.append(entry)
    return UnresolvedBaseline(ref=ref, entries=tuple(entries))


def _coerce_live_unresolved(
    live_unresolved: Sequence[UnresolvedEntry | Mapping[str, Any]],
) -> dict[tuple[str, str], UnresolvedEntry]:
    result: dict[tuple[str, str], UnresolvedEntry] = {}
    for index, item in enumerate(live_unresolved):
        entry = item if isinstance(item, UnresolvedEntry) else _parse_unresolved_row(item, f"live_unresolved[{index}]")
        if entry.key in result:
            raise ValueError(f"duplicate live unresolved entry {entry.table}:{entry.identifier}")
        result[entry.key] = entry
    return result


def check_unresolved_ratchet(
    baseline: UnresolvedBaseline,
    live_unresolved: Sequence[UnresolvedEntry | Mapping[str, Any]],
    *,
    live_ref: str | None = None,
) -> list[GovernanceFinding]:
    """Enforce the bidirectional shrink-only ``unresolved`` ratchet.

    Fails with ``level="error"`` on BOTH:
    * any newly unresolved identifier absent from ``baseline`` (``new-unresolved-entry``)
    * any ``baseline`` entry absent from ``live_unresolved`` because it now
      resolves or was removed (``stale-unresolved-entry``)
    """
    if live_ref is not None and not is_pin_ref(live_ref):
        raise ValueError(f"live_ref must be a 40-hex commit SHA or sha256:<64-hex> digest, got {live_ref!r}")

    findings: list[GovernanceFinding] = []
    pinned = baseline.by_key
    live = _coerce_live_unresolved(live_unresolved)

    for key in sorted(live):
        entry = live[key]
        where = f"{entry.table}:{entry.identifier}"
        hint = f"; advisory candidates: {', '.join(entry.candidates)}" if entry.candidates else ""
        if key in pinned:
            findings.append(
                GovernanceFinding(
                    "warning",
                    "known-unresolved-entry",
                    where,
                    f"{entry.status} (tracked in unresolved baseline){hint}",
                )
            )
        else:
            ref_label = live_ref or baseline.ref
            findings.append(
                GovernanceFinding(
                    "error",
                    "new-unresolved-entry",
                    where,
                    f"newly unresolved ({entry.status}) at {ref_label}; "
                    f"fix the mapping or add an explicit evidence-backed rename{hint}",
                )
            )

    for key in sorted(pinned):
        if key not in live:
            entry = pinned[key]
            findings.append(
                GovernanceFinding(
                    "error",
                    "stale-unresolved-entry",
                    f"{entry.table}:{entry.identifier}",
                    "listed in unresolved baseline but now resolves (or is no longer mapped): "
                    "remove it so the shrink-only ratchet advances",
                )
            )

    if live_ref is not None and live_ref != baseline.ref:
        findings.append(
            GovernanceFinding(
                "warning",
                "unresolved-baseline-ref-drift",
                "unresolved.ref",
                f"baseline pinned at {baseline.ref[:16]}, checked at {live_ref[:16]}",
            )
        )

    return findings


def shrink_unresolved_baseline(
    baseline: UnresolvedBaseline,
    live_unresolved: Sequence[UnresolvedEntry | Mapping[str, Any]],
    *,
    live_ref: str | None = None,
) -> UnresolvedBaseline:
    """Return a strictly shrunk baseline; refuses any newly introduced unresolved entry."""
    if live_ref is not None and not is_pin_ref(live_ref):
        raise ValueError(f"live_ref must be a 40-hex commit SHA or sha256:<64-hex> digest, got {live_ref!r}")
    pinned = baseline.by_key
    live = _coerce_live_unresolved(live_unresolved)
    new_keys = sorted(set(live) - set(pinned))
    if new_keys:
        formatted = ", ".join(f"{t}:{i}" for t, i in new_keys)
        raise ValueError(f"shrink-only unresolved baseline refuses new misses: {formatted}")
    remaining = tuple(live[key] for key in sorted(live))
    return UnresolvedBaseline(ref=live_ref or baseline.ref, entries=remaining)


def check_discrepancy_filing_ratchet(
    filed_keys: Collection[tuple[str, str]],
    live_difference_keys: Collection[tuple[str, str]],
    checked_keys: Collection[tuple[str, str]],
) -> list[GovernanceFinding]:
    """Bidirectional filing ratchet: every live difference must be filed; resolved filings must be removed."""
    filed = set(filed_keys)
    live = set(live_difference_keys)
    checked = set(checked_keys)
    findings: list[GovernanceFinding] = []
    for scope, target in sorted(live - filed):
        findings.append(
            GovernanceFinding(
                "error",
                "unfiled-discrepancy",
                f"{scope}:{target}",
                "live discrepancy is not filed in findings; file it as `unclassified` before proceeding",
            )
        )
    for scope, target in sorted(filed & checked - live):
        findings.append(
            GovernanceFinding(
                "error",
                "resolved-discrepancy-finding",
                f"{scope}:{target}",
                "filed discrepancy no longer differs: remove the stale finding",
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Explicit evidence-backed renames (no silent auto-aliasing)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RenameEntry:
    """One reviewed, evidence-backed identifier rename."""

    from_id: str
    to_id: str
    table: str
    date: str
    evidence: str
    source_commit: str | None = None
    source_digest: str | None = None
    evidence_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "from": self.from_id,
            "to": self.to_id,
            "table": self.table,
            "date": self.date,
            "evidence": self.evidence,
        }
        if self.source_commit is not None:
            row["source_commit"] = self.source_commit
        if self.source_digest is not None:
            row["source_digest"] = self.source_digest
        if self.evidence_url is not None:
            row["evidence_url"] = self.evidence_url
        return row


@dataclass(frozen=True, slots=True)
class IdentifierResolution:
    """Outcome of resolving one crosswalk identifier without silent auto-aliasing."""

    status: Literal["direct", "renamed", "unresolved"]
    resolved_id: str | None
    rename: RenameEntry | None = None
    advisory_candidates: tuple[str, ...] = ()


def _validate_iso_date(value: object, label: str) -> str:
    if not isinstance(value, str) or ISO_DATE_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be an ISO YYYY-MM-DD date, got {value!r}")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid calendar date: {value!r}") from exc
    return value


def _extract_urls(text: str) -> list[str]:
    return [token.rstrip(".,;:") for token in re.findall(r"https?://[^\s)\]>\"']+", text)]


def _check_embedded_urls(text: str, label: str) -> list[str]:
    errors: list[str] = []
    for cleaned in _extract_urls(text):
        pin_err = validate_pinned_code_url(cleaned, label)
        if pin_err:
            errors.append(pin_err)
    return errors


def _has_immutable_rename_pin(
    *,
    evidence: str,
    source_commit: object,
    source_digest: object,
    evidence_url: object,
) -> bool:
    return (
        is_commit_sha(source_commit)
        or is_sha256_digest(source_digest)
        or is_pinned_code_url(evidence_url)
        or any(is_pinned_code_url(url) for url in _extract_urls(evidence))
    )


def _validate_rename_fields(
    *,
    from_id: object,
    to_id: object,
    table: object,
    date_val: object,
    evidence: object,
    source_commit: object,
    source_digest: object,
    evidence_url: object,
    label: str,
) -> tuple[str, list[str]]:
    errors: list[str] = []
    if not isinstance(from_id, str) or not from_id.strip():
        errors.append(f"{label}.from must be a non-empty string")
    if not isinstance(to_id, str) or not to_id.strip():
        errors.append(f"{label}.to must be a non-empty string")
    if isinstance(from_id, str) and isinstance(to_id, str) and from_id.strip() == to_id.strip():
        errors.append(f"{label} cannot rename an identifier to itself ({from_id!r})")
    if not isinstance(table, str) or not table.strip():
        errors.append(f"{label}.table must be a non-empty string")
    try:
        date_str = _validate_iso_date(date_val, f"{label}.date")
    except ValueError as exc:
        errors.append(str(exc))
        date_str = ""
    if not isinstance(evidence, str) or len(evidence.strip()) < MIN_RENAME_EVIDENCE_LENGTH:
        errors.append(
            f"{label}.evidence must be at least {MIN_RENAME_EVIDENCE_LENGTH} non-whitespace characters "
            "documenting why the two identifiers denote the same concept"
        )
    else:
        errors.extend(_check_embedded_urls(evidence, f"{label}.evidence"))

    if source_commit is not None and not is_commit_sha(source_commit):
        errors.append(f"{label}.source_commit must be a 40-hex lowercase commit SHA, got {source_commit!r}")
    if source_digest is not None and not is_sha256_digest(source_digest):
        errors.append(f"{label}.source_digest must be 'sha256:<64-hex>', got {source_digest!r}")
    if evidence_url is not None:
        if not is_url(evidence_url):
            errors.append(f"{label}.evidence_url must be an http(s) URL")
        else:
            pin_err = validate_pinned_code_url(evidence_url, f"{label}.evidence_url")
            if pin_err:
                errors.append(pin_err)

    if isinstance(evidence, str) and not _has_immutable_rename_pin(
        evidence=evidence,
        source_commit=source_commit,
        source_digest=source_digest,
        evidence_url=evidence_url,
    ):
        errors.append(
            f"{label} requires at least one immutable pinned evidence reference "
            "(source_commit, source_digest, or a 40-hex commit-pinned GitHub code URL)"
        )
    return date_str, errors


def parse_renames(document: Mapping[str, Any]) -> tuple[RenameEntry, ...]:
    """Validate and parse an explicit evidence-backed renames document."""
    if not isinstance(document, Mapping):
        raise ValueError("renames document must be a JSON object")
    unknown_top = set(document) - {"schema", "renames"}
    if unknown_top:
        raise ValueError(f"renames document has unknown top-level keys: {sorted(unknown_top)}")
    if document.get("schema") != RENAMES_SCHEMA:
        raise ValueError(f"expected renames schema {RENAMES_SCHEMA!r}, got {document.get('schema')!r}")
    raw_rows = document.get("renames")
    if not isinstance(raw_rows, list):
        raise ValueError("renames document `renames` must be a list")

    allowed_row = {"from", "to", "table", "date", "evidence", "source_commit", "source_digest", "evidence_url"}
    errors: list[str] = []
    entries: list[RenameEntry] = []

    for index, row in enumerate(raw_rows):
        label = f"renames[{index}]"
        if not isinstance(row, Mapping):
            errors.append(f"{label} must be an object")
            continue
        unknown = set(row) - allowed_row
        if unknown:
            errors.append(f"{label} has unknown keys: {sorted(unknown)}")
        from_id = row.get("from")
        to_id = row.get("to")
        table = row.get("table")
        evidence = row.get("evidence")
        source_commit = row.get("source_commit")
        source_digest = row.get("source_digest")
        evidence_url = row.get("evidence_url")

        date_str, row_errors = _validate_rename_fields(
            from_id=from_id,
            to_id=to_id,
            table=table,
            date_val=row.get("date"),
            evidence=evidence,
            source_commit=source_commit,
            source_digest=source_digest,
            evidence_url=evidence_url,
            label=label,
        )
        errors.extend(row_errors)

        if (
            not errors
            and isinstance(from_id, str)
            and isinstance(to_id, str)
            and isinstance(table, str)
            and isinstance(evidence, str)
        ):
            entries.append(
                RenameEntry(
                    from_id=from_id.strip(),
                    to_id=to_id.strip(),
                    table=table.strip(),
                    date=date_str,
                    evidence=evidence.strip(),
                    source_commit=source_commit,
                    source_digest=source_digest,
                    evidence_url=evidence_url,
                )
            )

    if errors:
        raise ValueError("invalid renames document: " + "; ".join(errors))
    return tuple(entries)


def validate_renames(
    renames: Sequence[RenameEntry],
    mapped_ids_by_table: Mapping[str, Collection[str]],
) -> list[GovernanceFinding]:
    """Validate rename entries for pinned evidence AND topology (target mapped, source unmapped, no chains/cycles)."""
    findings: list[GovernanceFinding] = []
    by_table: dict[str, dict[str, RenameEntry]] = {}
    mapped_cache: dict[str, set[str] | frozenset[str]] = {}

    for entry in renames:
        where = f"{entry.table}:{entry.from_id}"
        _, ev_errors = _validate_rename_fields(
            from_id=entry.from_id,
            to_id=entry.to_id,
            table=entry.table,
            date_val=entry.date,
            evidence=entry.evidence,
            source_commit=entry.source_commit,
            source_digest=entry.source_digest,
            evidence_url=entry.evidence_url,
            label=where,
        )
        for ev_err in ev_errors:
            findings.append(GovernanceFinding("error", "invalid-rename-evidence", where, ev_err))

        if entry.table not in mapped_ids_by_table:
            findings.append(
                GovernanceFinding(
                    "error",
                    "unknown-rename-table",
                    where,
                    f"rename references unknown table {entry.table!r}",
                )
            )
            continue
        table_renames = by_table.setdefault(entry.table, {})
        if entry.from_id in table_renames:
            findings.append(
                GovernanceFinding(
                    "error",
                    "duplicate-rename-source",
                    where,
                    f"{entry.from_id!r} appears as rename source more than once in {entry.table!r}",
                )
            )
            continue
        table_renames[entry.from_id] = entry

        mapped = mapped_cache.get(entry.table)
        if mapped is None:
            raw_mapped = mapped_ids_by_table[entry.table]
            mapped = raw_mapped if isinstance(raw_mapped, (set, frozenset)) else set(raw_mapped)
            mapped_cache[entry.table] = mapped
        if entry.to_id not in mapped:
            findings.append(
                GovernanceFinding(
                    "error",
                    "rename-target-unmapped",
                    f"{entry.table}:{entry.to_id}",
                    f"renamed from {entry.from_id!r} but target is not present in {entry.table!r}",
                )
            )
        if entry.from_id in mapped:
            findings.append(
                GovernanceFinding(
                    "error",
                    "rename-source-still-mapped",
                    where,
                    f"renamed to {entry.to_id!r} but old identifier is still present in {entry.table!r}",
                )
            )

    for table, table_renames in sorted(by_table.items()):
        for from_id, entry in sorted(table_renames.items()):
            if entry.to_id in table_renames:
                findings.append(
                    GovernanceFinding(
                        "error",
                        "rename-chain-or-cycle",
                        f"{table}:{from_id}",
                        f"rename target {entry.to_id!r} is itself renamed; collapse chains to the live target",
                    )
                )
    return findings


class RenameResolver:
    """Reusable validated rename index for O(1) bulk identifier resolution without silent auto-aliasing.

    Snapshots ``mapped_ids_by_table`` as immutable ``frozenset`` objects at
    construction so subsequent mutations to caller-owned sets cannot desync
    cached rename decisions.
    """

    __slots__ = ("_findings", "_mapped_by_table", "_valid_by_table")

    def __init__(
        self,
        mapped_ids_by_table: Mapping[str, Collection[str]],
        renames: Sequence[RenameEntry] = (),
    ) -> None:
        self._mapped_by_table: dict[str, frozenset[str]] = {
            table: ids if isinstance(ids, frozenset) else frozenset(ids)
            for table, ids in mapped_ids_by_table.items()
        }
        findings = validate_renames(renames, self._mapped_by_table)
        self._findings: tuple[GovernanceFinding, ...] = tuple(findings)
        error_wheres = {f.where for f in findings if f.level == "error"}
        source_counts: Counter[tuple[str, str]] = Counter((entry.table, entry.from_id) for entry in renames)

        valid_by_table: dict[str, dict[str, RenameEntry]] = {}
        for entry in renames:
            mapped = self._mapped_by_table.get(entry.table)
            if mapped is None or source_counts[(entry.table, entry.from_id)] != 1:
                continue
            if f"{entry.table}:{entry.from_id}" in error_wheres or f"{entry.table}:{entry.to_id}" in error_wheres:
                continue
            if entry.to_id in mapped and entry.from_id not in mapped:
                valid_by_table.setdefault(entry.table, {})[entry.from_id] = entry
        self._valid_by_table = valid_by_table

    @classmethod
    def from_tables(
        cls,
        mapped_ids_by_table: Mapping[str, Collection[str]],
        renames: Sequence[RenameEntry] = (),
    ) -> RenameResolver:
        """Build a reusable resolver over multiple mapped tables in O(M + R log R)."""
        return cls(mapped_ids_by_table, renames)

    @classmethod
    def for_table(
        cls,
        table: str,
        mapped_ids: Collection[str],
        renames: Sequence[RenameEntry] = (),
    ) -> RenameResolver:
        """Build a reusable resolver scoped to one table."""
        return cls({table: mapped_ids}, [entry for entry in renames if entry.table == table])

    @property
    def findings(self) -> tuple[GovernanceFinding, ...]:
        """Validation findings captured once when constructing this resolver."""
        return self._findings

    def resolve(
        self,
        identifier: object,
        *,
        table: str,
        candidates: Sequence[str] = (),
    ) -> IdentifierResolution:
        """Resolve one identifier in O(1) via direct match or pre-validated rename."""
        advisory = tuple(dict.fromkeys(c for c in candidates if isinstance(c, str) and c.strip()))
        if not isinstance(identifier, str) or not identifier.strip():
            return IdentifierResolution(status="unresolved", resolved_id=None, rename=None, advisory_candidates=advisory)
        mapped = self._mapped_by_table.get(table)
        if mapped is not None and identifier in mapped:
            return IdentifierResolution(status="direct", resolved_id=identifier)
        entry = self._valid_by_table.get(table, {}).get(identifier)
        if entry is not None:
            return IdentifierResolution(status="renamed", resolved_id=entry.to_id, rename=entry)
        return IdentifierResolution(status="unresolved", resolved_id=None, rename=None, advisory_candidates=advisory)


def resolve_identifier(
    identifier: object,
    *,
    table: str,
    mapped_ids: Collection[str],
    renames: Sequence[RenameEntry] = (),
    candidates: Sequence[str] = (),
) -> IdentifierResolution:
    """Resolve an identifier strictly via direct match or explicit validated rename (zero silent auto-aliasing).

    Refuses any rename entry that fails pinned-evidence or topology validation
    (unpinned prose, duplicate source, unmapped target, still-mapped source, or
    chain/cycle). ``candidates`` are returned strictly as advisory review
    suggestions when the identifier is unresolved and are NEVER applied
    automatically. For bulk resolution across many identifiers, construct a
    reusable :class:`RenameResolver` once for O(1) lookups.
    """
    advisory = tuple(dict.fromkeys(c for c in candidates if isinstance(c, str) and c.strip()))
    if not isinstance(identifier, str) or not identifier.strip():
        return IdentifierResolution(status="unresolved", resolved_id=None, rename=None, advisory_candidates=advisory)
    mapped = mapped_ids if isinstance(mapped_ids, set | frozenset) else set(mapped_ids)
    if identifier in mapped:
        return IdentifierResolution(status="direct", resolved_id=identifier)

    matched: RenameEntry | None = None
    for entry in renames:
        if entry.table == table and entry.from_id == identifier:
            if matched is not None:
                return IdentifierResolution(
                    status="unresolved", resolved_id=None, rename=None, advisory_candidates=advisory
                )
            matched = entry

    if matched is not None and matched.to_id in mapped and matched.from_id not in mapped:
        _, ev_errors = _validate_rename_fields(
            from_id=matched.from_id,
            to_id=matched.to_id,
            table=matched.table,
            date_val=matched.date,
            evidence=matched.evidence,
            source_commit=matched.source_commit,
            source_digest=matched.source_digest,
            evidence_url=matched.evidence_url,
            label=f"{table}:{matched.from_id}",
        )
        if not ev_errors and not any(other.table == table and other.from_id == matched.to_id for other in renames):
            return IdentifierResolution(status="renamed", resolved_id=matched.to_id, rename=matched)

    return IdentifierResolution(status="unresolved", resolved_id=None, rename=None, advisory_candidates=advisory)


def load_unresolved_baseline(path: str | Path) -> UnresolvedBaseline:
    payload = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )
    return parse_unresolved_baseline(payload)


def load_renames(path: str | Path) -> tuple[RenameEntry, ...]:
    payload = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )
    return parse_renames(payload)
