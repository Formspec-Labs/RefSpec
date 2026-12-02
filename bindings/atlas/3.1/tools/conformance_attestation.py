"""Standalone Atlas 3.1 execution attestation and monotonic conformance ratchet tool.

Deliberately imports no ``refspec`` package code: a consumer can copy
``bindings/atlas/3.1/`` and run this tool offline with only the Python standard
library (or alongside ``bindings/atlas/3.1/requirements.txt``).

Parity with ``refspec.atlas.attestation`` and ``refspec.atlas.ratchet`` is
pinned by ``tests/test_atlas_conformance_attestation.py`` across both clean
reports and a mutation battery.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from numbers import Number
from pathlib import Path
from typing import Any

EXECUTION_ATTESTATION_SCHEMA = "refspec.atlas.execution_attestation.v1"
RATCHET_SCHEMA = "refspec.atlas.conformance_ratchet.v1"
RATCHET_SUMMARY_SCHEMA = "refspec.atlas.ratchet_summary.v1"
SOURCE_FIDELITY_SUMMARY_PRODUCER = "refspec.atlas.summarize_source_fidelity_receipt"
EXECUTION_SUMMARY_PRODUCER = "refspec.atlas.attest_execution"
TRUSTED_SUMMARY_PRODUCERS = frozenset({SOURCE_FIDELITY_SUMMARY_PRODUCER, EXECUTION_SUMMARY_PRODUCER})
EVIDENCE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DEFAULT_SUBJECT_ENGINE = "atlas"
DEFAULT_ORACLE_ENGINE = "publisher"
SOURCE_FIDELITY_RECEIPT_TYPE = "AtlasSourceFidelityReceipt"
KNOWN_COMPARISON_KINDS = frozenset({"amount", "exact", "bool", "boolean"})
KNOWN_CONSTRUCTION_UNIT_STATUSES = frozenset(
    {
        "exact",
        "differences-found",
        "prerequisite-failed",
        "not-evaluated",
        "loadFailed",
        "not-evaluated-scoped-out",
        "uncovered",
    }
)

_FLAT_FAILURE_KEYS = ("failuresTotalCount", "failuresTruncated", "failuresDigest")
_FLAT_FINDING_KEYS = (
    "sourceFindingsTotalCount",
    "sourceFindingsTruncated",
    "sourceFindingsDigest",
    "sourceFindingsCountsByKind",
)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant {token!r} is forbidden")


def load_strict_json(path: str | Path) -> Any:
    """Parse a JSON file while rejecting duplicate keys and NaN/Infinity tokens."""
    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_nonfinite_constant,
    )


@dataclass(frozen=True, slots=True)
class OracleIdentity:
    """Declared identity of the counterpart/oracle an audit must run against."""

    engine: str
    #: Source/model/system identity: mismatch blocks attestation.
    source_id: str | None = None
    #: Pinned release/version: mismatch is recorded as drift, not blocking.
    release: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionAttestation:
    """Machine-checked, non-waivable evidence that one audit actually ran."""

    suite: str
    subject_engine: str
    oracle_engine: str
    stamped: bool
    executed: bool
    case_count: int
    comparison_count: int
    error_count: int
    engines: tuple[str, ...] = ()
    oracle_release_drift: str | None = None
    attested_outputs: frozenset[str] = frozenset()
    attested_record_pairs: int = 0
    outputs_complete: bool = False
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def eligible(self) -> bool:
        """True when the report satisfies every non-waivable execution invariant."""
        return not self.problems

    @property
    def outputs_recorded(self) -> bool:
        """True when at least one output carries paired finite non-null evidence."""
        return bool(self.attested_outputs)

    def binds(self, expected_outputs: Collection[str]) -> bool:
        """True when at least one registered output carries paired evidence."""
        return bool(self.attested_outputs & set(expected_outputs))

    def binds_all(self, expected_outputs: Collection[str]) -> bool:
        """True when every registered output carries paired evidence."""
        expected = set(expected_outputs)
        return bool(expected) and expected <= self.attested_outputs

    def binding_gap(self, expected_outputs: Collection[str]) -> str | None:
        """Distinguish wrong compared surface from unrecorded output bindings."""
        if self.binds(expected_outputs):
            return None
        if self.outputs_complete:
            return "compared_surface_differs"
        return "oracle_variable_not_recorded"

    def covers(self, expected_outputs: Collection[str] = ()) -> bool:
        """Non-waivable coverage predicate: eligible execution + paired output evidence."""
        if not self.eligible or self.attested_record_pairs <= 0:
            return False
        if expected_outputs:
            return self.binds(expected_outputs)
        return bool(self.attested_outputs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": EXECUTION_ATTESTATION_SCHEMA,
            "suite": self.suite,
            "subject_engine": self.subject_engine,
            "oracle_engine": self.oracle_engine,
            "stamped": self.stamped,
            "executed": self.executed,
            "eligible": self.eligible,
            "case_count": self.case_count,
            "comparison_count": self.comparison_count,
            "error_count": self.error_count,
            "engines": list(self.engines),
            "oracle_release_drift": self.oracle_release_drift,
            "attested_outputs": sorted(self.attested_outputs),
            "attested_record_pairs": self.attested_record_pairs,
            "outputs_complete": self.outputs_complete,
            "problems": list(self.problems),
        }


class TargetResolver:
    """Resolve a report concept id to its expected output variable(s) per engine."""

    def __init__(
        self,
        concept_targets: Mapping[str, Mapping[str, Collection[str]]] | None = None,
        output_types: Mapping[tuple[str, str], type] | None = None,
    ) -> None:
        self._concept_targets: dict[str, dict[str, frozenset[str]]] = {
            concept: {engine: frozenset(targets) for engine, targets in per_engine.items()}
            for concept, per_engine in (concept_targets or {}).items()
        }
        self._output_types: dict[tuple[str, str], type] = dict(output_types or {})

    def resolve(self, concept_id: str, engine: str) -> frozenset[str]:
        return self._concept_targets.get(concept_id, {}).get(engine, frozenset())

    def output_type(self, output: str, engine: str) -> type | None:
        """Authoritative declared type; report metadata cannot register a type."""
        return self._output_types.get((engine, output))


# ---------------------------------------------------------------------------
# Strict value and count predicates (fail closed)
# ---------------------------------------------------------------------------


def strict_nonneg_int(value: object) -> int | None:
    """Admit only non-negative Python ints; booleans, floats, and negatives fail."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def valid_record_id(record_id: object) -> bool:
    """A real record/case identifier: non-bool int or non-empty non-whitespace string."""
    if isinstance(record_id, bool):
        return False
    if isinstance(record_id, int):
        return True
    return isinstance(record_id, str) and bool(record_id.strip())


def is_valid_observed_value(
    value: object,
    *,
    declared_type: type | None = None,
    allow_bool: bool = True,
    allow_str: bool = False,
) -> bool:
    """Whether ``value`` is a finite, non-null returned observation.

    ``0`` and ``False`` (when ``allow_bool``) are valid observations. ``None``,
    ``NaN``, ``+inf``, and ``-inf`` are always refused. Non-numeric values
    require a matching ``declared_type`` (or ``allow_str=True`` for strings).
    """
    if value is None:
        return False
    if isinstance(value, bool):
        return allow_bool
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Number):
        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False
    if isinstance(value, str) and allow_str:
        return True
    return declared_type is not None and isinstance(value, declared_type)


def _as_names(value: object) -> frozenset[str]:
    if isinstance(value, str):
        return frozenset(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, (list, tuple, set, frozenset)) and all(
        isinstance(item, str) and item.strip() for item in value
    ):
        return frozenset(item.strip() for item in value)
    return frozenset()


def _contradiction(row: Mapping[str, Any]) -> bool:
    return bool(
        row.get("missing")
        or row.get("error")
        or row.get("errors")
        or row.get("skipped")
        or row.get("skip_reason")
        or ("executed" in row and row["executed"] is not True)
    )


def _comparison_stopped(row: Mapping[str, Any]) -> bool:
    return bool(
        row.get("error")
        or row.get("errors")
        or row.get("skipped")
        or row.get("skip_reason")
        or ("executed" in row and row["executed"] is not True)
    )


def _case_skipped(case: Mapping[str, Any]) -> bool:
    return bool(
        case.get("skipped")
        or case.get("skip_reason")
        or ("executed" in case and case["executed"] is not True)
    )


def _case_stopped(case: Mapping[str, Any]) -> bool:
    return bool(
        _comparison_stopped(case)
        or case.get("left_errors")
        or case.get("right_errors")
    )


def _error_field_count(value: object, label: str) -> tuple[int, list[str]]:
    if value is None:
        return 0, []
    if isinstance(value, list):
        return len(value), []
    if isinstance(value, int) and not isinstance(value, bool):
        return max(0, value), [f"{label} must be a list when present, got {value!r}"]
    return (1 if value else 0), [f"{label} must be a list when present, got {type(value).__name__}"]


def _missing_side(row: Mapping[str, Any], side: str | None) -> bool:
    if row.get("kind") == "missing_both" or (side is not None and row.get("kind") == f"missing_{side}"):
        return True
    return any(
        isinstance(row.get(key), int) and not isinstance(row.get(key), bool) and row[key] > 0
        for key in (f"missing_{side}_count", "missing_both_count")
    )


def _record_id_of(row: Mapping[str, Any]) -> object:
    if "case_id" in row:
        return row.get("case_id")
    return row.get("record_id")


def _variable_of(row: Mapping[str, Any]) -> str | None:
    value = row.get("variable") if "variable" in row else row.get("output")
    return value if isinstance(value, str) and value.strip() else None


def _is_singleton_target(targets: Collection[str], output: str) -> bool:
    """Return True iff ``targets`` contains exactly ``{output}`` in O(1) for sets/frozensets."""
    if isinstance(targets, set | frozenset):
        return len(targets) == 1 and output in targets
    it = iter(targets)
    first = next(it, None)
    if first is None or first != output:
        return False
    return all(item == output for item in it)


def _same_value(left: object, right: object) -> bool:
    return type(left) is type(right) and left == right


def _values_agree(left: object, right: object) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return left == right


def _amount(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _residual(left: object, right: object) -> float | None:
    left_num, right_num = _amount(left), _amount(right)
    if left_num is None or right_num is None:
        return None
    diff = left_num - right_num
    return diff if math.isfinite(diff) else None


def _residual_matches(difference: object, residual: float | None) -> bool:
    if residual is None or not is_valid_observed_value(difference, allow_bool=False):
        return False
    diff_num = _amount(difference)
    if diff_num is None:
        return False
    return any(math.isclose(diff_num, candidate, rel_tol=1e-9, abs_tol=1e-9) for candidate in (residual, -residual))


def _authority(concept_decl: Mapping[str, Any]) -> tuple[str, float, float] | None:
    kind = concept_decl.get("comparison")
    tolerance = concept_decl.get("tolerance", 0)
    relative_tolerance = concept_decl.get("relative_tolerance", 0)
    if not isinstance(kind, str) or kind not in KNOWN_COMPARISON_KINDS:
        return None
    tol_num = _amount(tolerance)
    rel_num = _amount(relative_tolerance)
    if tol_num is None or tol_num < 0 or rel_num is None or rel_num < 0:
        return None
    return kind, tol_num, rel_num


def scalar_verdict(concept_decl: Mapping[str, Any] | None, left: object, right: object) -> bool | None:
    """Recompute the verdict for one scalar comparison from its values and declaration."""
    authority = _authority(concept_decl) if isinstance(concept_decl, Mapping) else None
    if authority is None:
        return None
    kind, tolerance, relative_tolerance = authority
    if left is None or right is None:
        return False
    if kind == "amount":
        left_num, right_num = _amount(left), _amount(right)
        if left_num is None or right_num is None:
            return None
        return math.isclose(left_num, right_num, abs_tol=tolerance, rel_tol=relative_tolerance)
    if kind == "exact":
        return _values_agree(left, right)
    if kind in {"bool", "boolean"}:
        if not isinstance(left, bool) or not isinstance(right, bool):
            return None
        return left is right
    return None


def _scalar_row_valid(row: Mapping[str, Any], matched: bool, concept_decl: Mapping[str, Any] | None) -> bool:
    if "matches" in row and row["matches"] is not matched:
        return False
    left, right = row.get("left"), row.get("right")
    difference = row.get("difference")
    if concept_decl is None:
        same = left is not None and right is not None and _values_agree(left, right)
        if matched is not same:
            return False
        numeric = (
            left is not None
            and right is not None
            and is_valid_observed_value(left, allow_bool=False)
            and is_valid_observed_value(right, allow_bool=False)
        )
        residual = _residual(left, right) if numeric else None
        if numeric and residual is None:
            return False
        return difference is None or _residual_matches(difference, residual)
    verdict = scalar_verdict(concept_decl, left, right)
    if verdict is not matched:
        return False
    authority = _authority(concept_decl)
    if authority is not None and authority[0] == "amount" and left is not None and right is not None:
        residual = _residual(left, right)
        return "difference" not in row or _residual_matches(difference, residual)
    return difference is None


def _canonical_json_sha256(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _member_authority(concept_decl: Mapping[str, Any] | None, variable: str) -> Mapping[str, Any] | None:
    """Resolve the authoritative rule for a named output (concept declaration or explicit member rule)."""
    if concept_decl is None:
        return None
    member_rules = concept_decl.get("member_tolerances")
    if isinstance(member_rules, Mapping) and variable in member_rules:
        candidate = member_rules[variable]
        return candidate if isinstance(candidate, Mapping) else None
    return concept_decl


def _row_tolerance_allowed(row: Mapping[str, Any], eff_decl: Mapping[str, Any] | None) -> bool:
    """Forbid a retained comparison row from widening or fabricating a tolerance beyond declared authority."""
    if "tolerance" not in row and "relative_tolerance" not in row:
        return True
    row_tol = _amount(row["tolerance"]) if "tolerance" in row else 0.0
    row_rel = _amount(row["relative_tolerance"]) if "relative_tolerance" in row else 0.0
    if row_tol is None or row_tol < 0 or row_rel is None or row_rel < 0:
        return False
    if eff_decl is None:
        return row_tol == 0.0 and row_rel == 0.0
    auth = _authority(eff_decl)
    if auth is None or auth[0] != "amount":
        return False
    return row_tol <= auth[1] and row_rel <= auth[2]


def _scored_member_valid(
    row: Mapping[str, Any],
    matched: bool,
    concept_decl: Mapping[str, Any] | None = None,
) -> bool:
    if (
        _contradiction(row)
        or ("matches" in row and row["matches"] is not matched)
        or not _row_tolerance_allowed(row, concept_decl)
    ):
        return False
    left, right = row.get("left"), row.get("right")
    if concept_decl is not None:
        auth = _authority(concept_decl)
        if auth is None:
            return False
        kind, tol_num, rel_num = auth
        if kind in {"exact", "bool", "boolean"}:
            if left is None or right is None or row.get("difference") is not None:
                return False
            if not (
                is_valid_observed_value(left, allow_str=True)
                and is_valid_observed_value(right, allow_str=True)
            ):
                return False
            return scalar_verdict(concept_decl, left, right) is matched
    else:
        tol_num, rel_num = 0.0, 0.0
    if (
        not is_valid_observed_value(row.get("difference"), allow_bool=False)
        or not is_valid_observed_value(left, allow_bool=False)
        or not is_valid_observed_value(right, allow_bool=False)
    ):
        return False
    left_num = _amount(left)
    right_num = _amount(right)
    diff_num = _amount(row.get("difference"))
    if left_num is None or right_num is None or diff_num is None:
        return False
    expected_diff = left_num - right_num
    return (
        math.isfinite(expected_diff)
        and math.isclose(diff_num, expected_diff, rel_tol=1e-9, abs_tol=1e-9)
        and math.isclose(left_num, right_num, abs_tol=tol_num, rel_tol=rel_num) == matched
    )


def _engine_names(mapping: Mapping[str, Any]) -> set[str]:
    engines = mapping.get("engines")
    if not isinstance(engines, Mapping):
        return set()
    identities = {key: value for key, value in engines.items() if key != "versions"}
    if set(identities) <= {"left", "right"}:
        return {value.strip() for value in identities.values() if isinstance(value, str) and value.strip()}
    return {str(key).strip() for key in identities if str(key).strip()}


def _engines_map_variables(report: Mapping[str, Any], engine: str) -> frozenset[str]:
    engines = report.get("engines")
    if not isinstance(engines, Mapping) or set(engines) <= {"left", "right", "versions"}:
        return frozenset()
    return _as_names(engines.get(engine))


def _actual_comparison(row: object, engines: Collection[str] = ()) -> bool:
    if not isinstance(row, Mapping):
        return False
    return (
        any(
            key in row
            for key in (
                "case_id",
                "record_id",
                "concept",
                "variable",
                "output",
                "left",
                "right",
                "value",
                "counterpart_value",
                "difference",
                "kind",
            )
        )
        or any(engine in row for engine in engines)
        or _contradiction(row)
    )


def _value_row(
    source: Mapping[str, Any],
    *,
    record_id: object,
    engine: str,
    concept: str,
    output: str,
    value: object,
) -> dict[str, Any]:
    row = {
        key: source[key]
        for key in ("missing", "error", "errors", "skipped", "skip_reason", "executed", "kind")
        if key in source
    }
    row.update(
        case_id=record_id,
        engine=engine,
        concept=concept,
        variable=output,
        value=value,
    )
    return row


def _case_concepts(case: Mapping[str, Any]) -> set[str]:
    if isinstance(case.get("concept"), str) and case["concept"].strip():
        return {case["concept"]}
    matches = case.get("matches") if isinstance(case.get("matches"), list) else ()
    mismatches = case.get("mismatches") if isinstance(case.get("mismatches"), list) else ()
    return {
        row["concept"]
        for row in (*matches, *mismatches)
        if isinstance(row, Mapping) and isinstance(row.get("concept"), str) and row["concept"].strip()
    }


def _count_covers(count: object, retained: int) -> bool:
    admitted = strict_nonneg_int(count)
    return admitted is not None and admitted >= retained


# ---------------------------------------------------------------------------
# Single-pass O(N) report observation index
# ---------------------------------------------------------------------------


class OutputEvidence:
    """Indexes returned values and verdicts for one report in O(N) time."""

    def __init__(self, report: Mapping[str, Any], *, subject_engine: str = DEFAULT_SUBJECT_ENGINE) -> None:
        self.report = report
        self.subject_engine = subject_engine
        self.container_problems: list[str] = []
        self.invalid_concept_declarations: set[str] = set()
        self.skipped_case_count = 0
        self.stopped_case_count = 0
        self.observed_by_output: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
        self.observed_by_case_output: dict[tuple[str, str, object], list[dict[str, Any]]] = defaultdict(list)
        self.ledger_targets: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.clean_ledger_targets: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.cases_by_id: dict[object, list[Mapping[str, Any]]] = defaultdict(list)
        self.actual_comparisons_by_case: dict[object, list[Mapping[str, Any]]] = defaultdict(list)
        self.actual_comparisons: list[tuple[object, Mapping[str, Any]]] = []
        self.comparisons_by_case_concept: dict[tuple[object, str], list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = (
            defaultdict(list)
        )
        self.unnamed_comparisons_by_case_concept: dict[
            tuple[object, str], list[tuple[Mapping[str, Any], Mapping[str, Any]]]
        ] = defaultdict(list)
        self.named_comparisons_by_case_concept_output: dict[
            tuple[object, str, str], list[tuple[Mapping[str, Any], Mapping[str, Any]]]
        ] = defaultdict(list)
        self.named_comparisons_by_engine_concept_output: dict[
            tuple[str, str, str], list[tuple[object, Mapping[str, Any], str]]
        ] = defaultdict(list)
        self.unnamed_comparisons_by_engine_concept: dict[
            tuple[str, str], list[tuple[object, Mapping[str, Any], str]]
        ] = defaultdict(list)
        self.mismatches_by_case_concept: dict[tuple[object, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.unnamed_mismatches_by_case_concept: dict[tuple[object, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.named_mismatches_by_case_concept_output: dict[tuple[object, str, str], list[Mapping[str, Any]]] = (
            defaultdict(list)
        )
        self.stopped_case_concepts: set[tuple[object, str]] = set()
        self.contradicted_named_rows: set[tuple[object, str, str]] = set()
        self.named_vars_by_case_concept: dict[tuple[object, str], set[str]] = defaultdict(set)
        self.missing_outputs_by_case_engine: dict[tuple[int, str], frozenset[str]] = {}
        self.explicit_comparisons_by_case_output: dict[
            tuple[str, str, object], list[tuple[Mapping[str, Any], str | None]]
        ] = defaultdict(list)
        self.scored_members: dict[tuple[str, str, object], list[tuple[Mapping[str, Any], bool]]] = defaultdict(list)
        self.aggregates_by_concept: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        self.grid_cases_by_engine_concept: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.sides_by_engine: dict[str, set[str]] = defaultdict(set)
        self._returned_rows: dict[tuple[str, str, str, bool, bool], list[dict[str, Any]]] = {}
        self._returned_by_case: dict[tuple[str, str, str, bool, bool], dict[object, list[dict[str, Any]]]] = {}
        self._observed_cache: dict[tuple[Any, ...], bool] = {}
        self._targets_cache: dict[tuple[int, str, str], frozenset[str]] = {}
        self._authorities: dict[str, Mapping[str, Any]] = {}

        raw_root_concept = report.get("concept")
        if raw_root_concept is not None and (not isinstance(raw_root_concept, str) or not raw_root_concept.strip()):
            self.container_problems.append("report.concept must be a non-empty string when present")
            self.root_concept: str | None = None
        else:
            self.root_concept = raw_root_concept

        engines = report.get("engines")
        if engines is not None and not isinstance(engines, Mapping):
            self.container_problems.append("report.engines must be an object when present")
        self.engines: Mapping[str, Any] = engines if isinstance(engines, Mapping) else {}
        self.grid_targets = {
            engine: _as_names(targets)
            for engine, targets in self.engines.items()
            if engine not in {"left", "right", "versions"}
        }
        for side in ("left", "right"):
            engine = self.engines.get(side)
            if isinstance(engine, str) and engine.strip():
                self.sides_by_engine[engine].add(side)
        grid_engines = (set(self.engines) - {"left", "right", "versions"}) | {
            self.engines[side]
            for side in ("left", "right")
            if isinstance(self.engines.get(side), str) and self.engines[side].strip()
        }

        raw_aggregates = report.get("aggregates")
        if raw_aggregates is not None and not isinstance(raw_aggregates, list):
            self.container_problems.append("report.aggregates must be a list when present")
            aggregates_list: list[Any] = []
        else:
            aggregates_list = raw_aggregates or []

        compared_concepts = {
            row["concept"]
            for row in aggregates_list
            if isinstance(row, Mapping)
            and isinstance(row.get("concept"), str)
            and row["concept"].strip()
            and (strict_nonneg_int(row.get("comparison_count")) or 0) > 0
        }
        if not compared_concepts and self.root_concept is not None:
            compared_concepts.add(self.root_concept)
        sole_concept = next(iter(compared_concepts)) if len(compared_concepts) == 1 else None
        self.compared_concepts = compared_concepts

        raw_observed = report.get("observed_outputs")
        if raw_observed is not None and not isinstance(raw_observed, list):
            self.container_problems.append("report.observed_outputs must be a list when present")
            observed_list: list[Any] = []
        else:
            observed_list = raw_observed or []

        for idx, row in enumerate(observed_list):
            if not isinstance(row, Mapping):
                self.container_problems.append(f"report.observed_outputs[{idx}] must be an object")
                continue
            if _case_skipped(row):
                self.skipped_case_count += 1
            if _comparison_stopped(row):
                self.stopped_case_count += 1
            engine = row.get("engine")
            variable = _variable_of(row)
            record_id = _record_id_of(row)
            concept = row.get("concept")
            row_dict = dict(row)
            if variable is not None:
                row_dict["variable"] = variable
            if record_id is not None:
                row_dict["case_id"] = record_id
            if isinstance(engine, str) and engine.strip() and variable is not None and valid_record_id(record_id):
                self.observed_by_case_output[(engine, variable, record_id)].append(row_dict)
            if isinstance(engine, str) and engine.strip() and isinstance(concept, str) and concept.strip() and variable:
                key = (engine, concept, variable)
                self.observed_by_output[key].append(row_dict)
                self.ledger_targets[(engine, concept)].add(variable)
                if not _contradiction(row_dict):
                    self.clean_ledger_targets[(engine, concept)].add(variable)

        cases_key = "cases" if "cases" in report else "records"
        raw_cases = report.get(cases_key)
        if raw_cases is not None and not isinstance(raw_cases, list):
            self.container_problems.append(f"report.{cases_key} must be a list when present")
            cases_list: list[Any] = []
        else:
            cases_list = raw_cases or []

        malformed_case_errors = False
        for idx, case in enumerate(cases_list):
            if not isinstance(case, Mapping):
                self.container_problems.append(f"report.{cases_key}[{idx}] must be an object")
                continue
            if _case_skipped(case):
                self.skipped_case_count += 1
            if _case_stopped(case):
                self.stopped_case_count += 1
            for err_key in ("left_errors", "right_errors", "errors"):
                err_val = case.get(err_key)
                if err_val is not None and not isinstance(err_val, list):
                    malformed_case_errors = True
            raw_matches = case.get("matches")
            if raw_matches is not None and not isinstance(raw_matches, list):
                self.container_problems.append(f"report.{cases_key}[{idx}].matches must be a list when present")
                case_matches: list[Any] = []
            else:
                case_matches = raw_matches or []
            raw_case_mismatches = case.get("mismatches")
            if raw_case_mismatches is not None and not isinstance(raw_case_mismatches, list):
                self.container_problems.append(f"report.{cases_key}[{idx}].mismatches must be a list when present")
                case_mismatches: list[Any] = []
            else:
                case_mismatches = raw_case_mismatches or []

            record_id = _record_id_of(case)
            retained = [
                (True, row)
                for row in case_matches
                if _actual_comparison(row, grid_engines)
            ] + [
                (False, row)
                for row in case_mismatches
                if _actual_comparison(row, grid_engines)
            ]
            self.actual_comparisons.extend((record_id, row) for _, row in retained if isinstance(row, Mapping))
            if not valid_record_id(record_id):
                continue
            self.cases_by_id[record_id].append(case)
            missing_map = case.get("missing_outputs")
            if isinstance(missing_map, Mapping):
                case_ident = id(case)
                for miss_engine, miss_val in missing_map.items():
                    if not isinstance(miss_engine, str):
                        continue
                    if isinstance(miss_val, Mapping):
                        names = frozenset(k for k, v in miss_val.items() if isinstance(k, str) and v)
                    elif isinstance(miss_val, str):
                        names = frozenset({miss_val})
                    elif isinstance(miss_val, (list, tuple, set, frozenset)):
                        names = frozenset(item for item in miss_val if isinstance(item, str))
                    else:
                        names = frozenset()
                    if names:
                        self.missing_outputs_by_case_engine[(case_ident, miss_engine)] = names
            concept = case.get("concept", sole_concept)
            if isinstance(concept, str) and concept.strip():
                for engine in grid_engines:
                    if engine in case or f"{engine}_components" in case:
                        self.grid_cases_by_engine_concept[(engine, concept)].append(case)
            for side in ("left", "right"):
                engine = case.get(f"{side}_engine", self.engines.get(side))
                if isinstance(engine, str) and engine.strip():
                    self.sides_by_engine[engine].add(side)
            for matched, row in retained:
                if not isinstance(row, Mapping):
                    continue
                self.actual_comparisons_by_case[record_id].append(row)
                row_concept = row.get("concept")
                variable = _variable_of(row)
                if isinstance(row_concept, str) and row_concept.strip():
                    self.comparisons_by_case_concept[(record_id, row_concept)].append((case, row))
                    if _comparison_stopped(row):
                        self.stopped_case_concepts.add((record_id, row_concept))
                    if variable is not None:
                        self.named_vars_by_case_concept[(record_id, row_concept)].add(variable)
                        self.named_comparisons_by_case_concept_output[(record_id, row_concept, variable)].append(
                            (case, row)
                        )
                        if _contradiction(row):
                            self.contradicted_named_rows.add((record_id, row_concept, variable))
                        self.scored_members[(row_concept, variable, record_id)].append((row, matched))
                    else:
                        self.unnamed_comparisons_by_case_concept[(record_id, row_concept)].append((case, row))
                for side in ("left", "right"):
                    engine = case.get(f"{side}_engine", self.engines.get(side))
                    if isinstance(engine, str) and engine.strip() and variable is not None:
                        self.explicit_comparisons_by_case_output[(engine, variable, record_id)].append((row, side))
                    if isinstance(engine, str) and engine.strip() and isinstance(row_concept, str) and side in row:
                        if variable is not None:
                            self.named_comparisons_by_engine_concept_output[(engine, row_concept, variable)].append(
                                (record_id, row, side)
                            )
                        else:
                            self.unnamed_comparisons_by_engine_concept[(engine, row_concept)].append(
                                (record_id, row, side)
                            )

        if len(grid_engines) == 2 and subject_engine in grid_engines:
            for engine in grid_engines:
                if not self.sides_by_engine.get(engine):
                    self.sides_by_engine[engine].add("left" if engine == subject_engine else "right")

        for record_id, cases in self.cases_by_id.items():
            for case in cases:
                c_matches = case.get("matches") if isinstance(case.get("matches"), list) else ()
                c_mismatches = case.get("mismatches") if isinstance(case.get("mismatches"), list) else ()
                for row in (*c_matches, *c_mismatches):
                    if not isinstance(row, Mapping):
                        continue
                    variable = _variable_of(row)
                    if variable is None:
                        continue
                    for engine in grid_engines:
                        side = self.side_for_engine(engine)
                        if side is None or case.get(f"{side}_engine", self.engines.get(side)) is not None:
                            continue
                        self.explicit_comparisons_by_case_output[(engine, variable, record_id)].append((row, side))
                        row_concept = row.get("concept")
                        if isinstance(row_concept, str) and side in row:
                            self.named_comparisons_by_engine_concept_output[(engine, row_concept, variable)].append(
                                (record_id, row, side)
                            )

        raw_mismatches = report.get("mismatches")
        if raw_mismatches is not None and not isinstance(raw_mismatches, list):
            self.container_problems.append("report.mismatches must be a list when present")
            mismatches_list: list[Any] = []
        else:
            mismatches_list = raw_mismatches or []

        for row in mismatches_list:
            if not _actual_comparison(row, grid_engines) or not isinstance(row, Mapping):
                continue
            record_id = _record_id_of(row)
            self.actual_comparisons.append((record_id, row))
            if not valid_record_id(record_id):
                continue
            self.actual_comparisons_by_case[record_id].append(row)
            row_concept = row.get("concept")
            variable = _variable_of(row)
            if isinstance(row_concept, str) and row_concept.strip():
                self.mismatches_by_case_concept[(record_id, row_concept)].append(row)
                if _comparison_stopped(row):
                    self.stopped_case_concepts.add((record_id, row_concept))
                if variable is not None:
                    self.named_vars_by_case_concept[(record_id, row_concept)].add(variable)
                    self.named_mismatches_by_case_concept_output[(record_id, row_concept, variable)].append(row)
                    if _contradiction(row):
                        self.contradicted_named_rows.add((record_id, row_concept, variable))
                    self.scored_members[(row_concept, variable, record_id)].append((row, False))
                else:
                    self.unnamed_mismatches_by_case_concept[(record_id, row_concept)].append(row)
            for engine in grid_engines:
                side = self.side_for_engine(engine)
                value_key = engine if engine in row else side
                if variable is not None:
                    self.explicit_comparisons_by_case_output[(engine, variable, record_id)].append((row, value_key))
                if isinstance(row_concept, str) and value_key and value_key in row:
                    if variable is not None:
                        self.named_comparisons_by_engine_concept_output[(engine, row_concept, variable)].append(
                            (record_id, row, value_key)
                        )
                    else:
                        self.unnamed_comparisons_by_engine_concept[(engine, row_concept)].append(
                            (record_id, row, value_key)
                        )

        for idx, row in enumerate(aggregates_list):
            if not isinstance(row, Mapping):
                self.container_problems.append(f"report.aggregates[{idx}] must be an object")
                continue
            if isinstance(row.get("concept"), str) and row["concept"].strip():
                self.aggregates_by_concept[row["concept"]].append(row)

        stamp = report.get("attestation")
        raw_summary = report.get("summary")
        summary: Mapping[str, Any] = raw_summary if isinstance(raw_summary, Mapping) else {}
        self.contradicted_scalar_comparisons: set[tuple[object, str]] = set()
        self.contradicted_named_comparisons: set[tuple[object, str, str]] = set()
        self.scalar_verdicts_reconciled = True
        self._reconcile_scalar_verdicts(report, summary, mismatches_list)

        self._scored_member_mismatch_total = sum(
            any(not matched for _, matched in rows) for rows in self.scored_members.values()
        )
        self._scored_member_valid_cases: dict[tuple[str, str], set[object]] = defaultdict(set)
        for (row_concept, variable, record_id), rows in self.scored_members.items():
            eff_decl = _member_authority(self._authorities.get(row_concept), variable)
            if (
                row_concept not in self.invalid_concept_declarations
                and all(_scored_member_valid(row, matched, eff_decl) for row, matched in rows)
            ):
                self._scored_member_valid_cases[(row_concept, variable)].add(record_id)

        identities = {
            (
                record_id,
                row.get("concept") if isinstance(row.get("concept"), str) else None,
                _variable_of(row),
            )
            for record_id, rows in self.actual_comparisons_by_case.items()
            for row in rows
        }
        comp_count = strict_nonneg_int(summary.get("comparison_count"))
        self.comparisons_complete = comp_count is not None and 0 < comp_count <= len(identities)
        self.unreconciled_cases = {
            record_id
            for record_id, rows in self.actual_comparisons_by_case.items()
            if compared_concepts
            and any(not isinstance(row.get("concept"), str) or row["concept"] not in compared_concepts for row in rows)
        }
        by_engine = summary.get("errors_by_engine")
        engine_errors = False
        if by_engine is not None:
            if isinstance(by_engine, Mapping):
                engine_errors = any(strict_nonneg_int(v) != 0 for v in by_engine.values())
            elif isinstance(by_engine, list):
                engine_errors = any(
                    not isinstance(row, Mapping) or strict_nonneg_int(row.get("count", 0)) != 0 for row in by_engine
                )
            else:
                engine_errors = True
        skipped_count = summary.get("skipped_count", 0)
        summary_error_count = summary.get("error_count", 0)
        self.execution_valid = (
            not self.container_problems
            and not malformed_case_errors
            and self.stopped_case_count == 0
            and (stamp is None or (isinstance(stamp, Mapping) and stamp.get("executed", True) is True and not _contradiction(stamp)))
            and not _contradiction(report)
            and not _contradiction(summary)
            and strict_nonneg_int(summary_error_count) == 0
            and strict_nonneg_int(skipped_count) == 0
            and not engine_errors
            and all(
                valid_record_id(record_id) and not _comparison_stopped(row)
                for record_id, row in self.actual_comparisons
            )
        )

    def _reconcile_scalar_verdicts(
        self,
        report: Mapping[str, Any],
        summary: Mapping[str, Any],
        mismatches_list: Sequence[Any],
    ) -> None:
        raw_concepts = report.get("concepts")
        if raw_concepts is not None and not isinstance(raw_concepts, list):
            self.container_problems.append("report.concepts must be a list when present")
            concepts_list: list[Any] = []
        else:
            concepts_list = raw_concepts or []

        declared: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for idx, row in enumerate(concepts_list):
            if not isinstance(row, Mapping):
                self.container_problems.append(f"report.concepts[{idx}] must be an object")
                continue
            if isinstance(row.get("id"), str) and row["id"].strip():
                declared[row["id"]].append(row)

        authorities: dict[str, Mapping[str, Any]] = {}
        for concept, rows in declared.items():
            if len(rows) == 1 and _authority(rows[0]) is not None:
                member_rules = rows[0].get("member_tolerances")
                member_rules_valid = member_rules is None or (
                    isinstance(member_rules, Mapping)
                    and all(
                        isinstance(m_key, str)
                        and m_key.strip()
                        and isinstance(m_rule, Mapping)
                        and _authority(m_rule) is not None
                        for m_key, m_rule in member_rules.items()
                    )
                )
                if member_rules_valid:
                    authorities[concept] = rows[0]
                else:
                    self.invalid_concept_declarations.add(concept)
            else:
                self.invalid_concept_declarations.add(concept)
        self._authorities = authorities

        left_engines = [eng for eng, sides in self.sides_by_engine.items() if sides == {"left"}]
        right_engines = [eng for eng, sides in self.sides_by_engine.items() if sides == {"right"}]
        sole_left = left_engines[0] if len(left_engines) == 1 else None
        sole_right = right_engines[0] if len(right_engines) == 1 else None

        def _row_for_verdict(row: Mapping[str, Any]) -> Mapping[str, Any] | None:
            if "left" in row or "right" in row:
                return row
            if sole_left and sole_right and (sole_left in row or sole_right in row):
                return {**row, "left": row.get(sole_left), "right": row.get(sole_right)}
            return None

        retained: list[tuple[object, Mapping[str, Any], bool]] = []
        for record_id, cases in self.cases_by_id.items():
            for case in cases:
                for matched, key in ((True, "matches"), (False, "mismatches")):
                    raw_rows = case.get(key)
                    if not isinstance(raw_rows, list):
                        continue
                    for row in raw_rows:
                        if isinstance(row, Mapping):
                            retained.append((record_id, row, matched))
        for row in mismatches_list:
            if isinstance(row, Mapping) and valid_record_id(_record_id_of(row)):
                retained.append((_record_id_of(row), row, False))

        unnamed_verdicts: dict[tuple[object, str], set[bool]] = defaultdict(set)
        named_verdicts: dict[tuple[object, str, str], set[bool]] = defaultdict(set)
        for record_id, row, matched in retained:
            row_concept = row.get("concept")
            if not isinstance(row_concept, str) or not row_concept.strip():
                continue
            eval_row = _row_for_verdict(row)
            if eval_row is None:
                continue
            variable = _variable_of(row)
            if variable is None:
                identity = (record_id, row_concept)
                unnamed_verdicts[identity].add(matched)
                eff_decl = authorities.get(row_concept)
                if (
                    row_concept in self.invalid_concept_declarations
                    or not _row_tolerance_allowed(row, eff_decl)
                    or not _scalar_row_valid(eval_row, matched, eff_decl)
                ):
                    self.contradicted_scalar_comparisons.add(identity)
            else:
                named_identity = (record_id, row_concept, variable)
                named_verdicts[named_identity].add(matched)
                if row_concept in self.invalid_concept_declarations:
                    self.contradicted_named_comparisons.add(named_identity)
                    continue
                eff_decl = _member_authority(authorities.get(row_concept), variable)
                if not _row_tolerance_allowed(row, eff_decl) or not _scalar_row_valid(eval_row, matched, eff_decl):
                    self.contradicted_named_comparisons.add(named_identity)

        for identity, retained_verdicts in unnamed_verdicts.items():
            if len(retained_verdicts) > 1:
                self.contradicted_scalar_comparisons.add(identity)
        for named_identity, retained_verdicts in named_verdicts.items():
            if len(retained_verdicts) > 1:
                self.contradicted_named_comparisons.add(named_identity)

        extra_member_verdicts = [
            {matched for _, matched in rows}
            for (row_concept, variable, record_id), rows in self.scored_members.items()
            if (record_id, row_concept, variable) not in named_verdicts
        ]
        all_verdicts = (*unnamed_verdicts.values(), *named_verdicts.values(), *extra_member_verdicts)
        mismatches = sum(False in found for found in all_verdicts)
        matches = sum(found == {True} for found in all_verdicts)
        mismatch_count = summary.get("mismatch_count", 0)
        match_count = summary.get("match_count")
        if mismatches and not _count_covers(mismatch_count, mismatches):
            self.scalar_verdicts_reconciled = False
        if matches and match_count is not None and not _count_covers(match_count, matches):
            self.scalar_verdicts_reconciled = False

    def side_for_engine(self, engine: str) -> str | None:
        sides = self.sides_by_engine.get(engine, ())
        return next(iter(sides)) if len(sides) == 1 else None

    def rows(
        self,
        *,
        engine: str,
        concept: str,
        output: str,
        targets: Collection[str] = (),
    ) -> list[dict[str, Any]]:
        scalar = _is_singleton_target(targets, output)
        output_in_targets = scalar or output in targets
        key = (engine, concept, output, scalar, output_in_targets)
        if key in self._returned_rows:
            return self._returned_rows[key]
        collected = list(self.observed_by_output.get((engine, concept, output), ()))
        for case in self.grid_cases_by_engine_concept.get((engine, concept), ()):
            record_id = _record_id_of(case)
            components = case.get(f"{engine}_components")
            if isinstance(components, Mapping) and output_in_targets and output in components:
                collected.append(
                    _value_row(
                        case,
                        record_id=record_id,
                        engine=engine,
                        concept=concept,
                        output=output,
                        value=components[output],
                    )
                )
            if (
                scalar
                and engine in case
                and (engine not in self.grid_targets or self.grid_targets[engine] == {output})
            ):
                collected.append(
                    _value_row(
                        case,
                        record_id=record_id,
                        engine=engine,
                        concept=concept,
                        output=output,
                        value=case[engine],
                    )
                )
        named_rows = self.named_comparisons_by_engine_concept_output.get((engine, concept, output), ())
        unnamed_rows = self.unnamed_comparisons_by_engine_concept.get((engine, concept), ()) if scalar else ()
        for record_id, row, side in (*named_rows, *unnamed_rows):
            collected.append(
                _value_row(
                    row,
                    record_id=record_id,
                    engine=engine,
                    concept=concept,
                    output=output,
                    value=row[side],
                )
            )
        by_case: dict[object, list[dict[str, Any]]] = defaultdict(list)
        for row in collected:
            rid = _record_id_of(row)
            if valid_record_id(rid):
                by_case[rid].append(row)
        self._returned_rows[key] = collected
        self._returned_by_case[key] = by_case
        return collected

    def rows_by_case(
        self,
        *,
        engine: str,
        concept: str,
        output: str,
        targets: Collection[str] = (),
    ) -> Mapping[object, list[dict[str, Any]]]:
        scalar = _is_singleton_target(targets, output)
        output_in_targets = scalar or output in targets
        self.rows(engine=engine, concept=concept, output=output, targets=targets)
        return self._returned_by_case[(engine, concept, output, scalar, output_in_targets)]

    def rows_for_case(
        self,
        *,
        record_id: object,
        engine: str,
        concept: str,
        output: str,
        targets: Collection[str] = (),
    ) -> Sequence[dict[str, Any]]:
        scalar = _is_singleton_target(targets, output)
        output_in_targets = scalar or output in targets
        self.rows(engine=engine, concept=concept, output=output, targets=targets)
        return self._returned_by_case[(engine, concept, output, scalar, output_in_targets)].get(record_id, ())

    def scored_member_cases(self, concept: str, output: str) -> set[object]:
        """Member comparison identities whose own verdict and residual are retained (O(1) lookup)."""
        raw_summary = self.report.get("summary")
        retained = raw_summary.get("mismatch_count", 0) if isinstance(raw_summary, Mapping) else 0
        admitted = strict_nonneg_int(retained)
        if admitted is None or admitted < self._scored_member_mismatch_total:
            return set()
        return set(self._scored_member_valid_cases.get((concept, output), ()))


def _observed_output_value_uncached(
    evidence: OutputEvidence,
    *,
    record_id: object,
    output: str,
    value: object,
    engine: str,
    concept: str,
    declared_type: type | None,
    targets: Collection[str],
    allow_str: bool,
) -> bool:
    if not evidence.execution_valid or not valid_record_id(record_id):
        return False
    if record_id in evidence.unreconciled_cases:
        return False
    if concept in evidence.invalid_concept_declarations:
        return False
    if (
        not evidence.scalar_verdicts_reconciled
        or (record_id, concept) in evidence.contradicted_scalar_comparisons
        or (record_id, concept, output) in evidence.contradicted_named_comparisons
    ):
        return False
    if (
        evidence.comparisons_complete
        and evidence.ledger_targets.get((engine, concept))
        and not evidence.comparisons_by_case_concept.get((record_id, concept))
        and not evidence.mismatches_by_case_concept.get((record_id, concept))
    ):
        return False
    cases = evidence.cases_by_id.get(record_id, ())
    if len(cases) > 1:
        concepts = [_case_concepts(case) for case in cases]
        if any(not names for names in concepts) or sum(concept in names for names in concepts) > 1:
            return False
    if not is_valid_observed_value(value, declared_type=declared_type, allow_str=allow_str):
        return False
    same_case = evidence.rows_for_case(
        record_id=record_id,
        engine=engine,
        concept=concept,
        output=output,
        targets=targets,
    )
    if not same_case or not any(_same_value(row.get("value"), value) for row in same_case):
        return False
    cross_concept = evidence.observed_by_case_output.get((engine, output, record_id), ())
    side = evidence.side_for_engine(engine)
    if any(
        not is_valid_observed_value(row.get("value"), declared_type=declared_type, allow_str=allow_str)
        or _contradiction(row)
        or _missing_side(row, side)
        or not _values_agree(row.get("value"), value)
        for row in (*same_case, *cross_concept)
    ):
        return False

    for case in cases:
        if side is not None and case.get(f"{side}_engine", engine) != engine:
            return False
        if _contradiction(case) or case.get("left_errors") or case.get("right_errors"):
            return False
        missing_for_engine = evidence.missing_outputs_by_case_engine.get((id(case), engine))
        if missing_for_engine and output in missing_for_engine:
            return False
        components = case.get(f"{engine}_components")
        if isinstance(components, Mapping) and output in components and (
            not is_valid_observed_value(components[output], declared_type=declared_type, allow_str=allow_str)
            or not _values_agree(components[output], value)
        ):
            return False

    for row, value_key in evidence.explicit_comparisons_by_case_output.get((engine, output, record_id), ()):
        row_side = value_key if value_key in ("left", "right") else side
        if _contradiction(row) or _missing_side(row, row_side):
            return False
        if value_key and value_key in row and (
            not is_valid_observed_value(row[value_key], declared_type=declared_type, allow_str=allow_str)
            or not _values_agree(row[value_key], value)
        ):
            return False

    if (record_id, concept) in evidence.stopped_case_concepts:
        return False
    if (record_id, concept, output) in evidence.contradicted_named_rows:
        return False

    scalar = _is_singleton_target(targets, output)
    if scalar:
        named_vars = evidence.named_vars_by_case_concept.get((record_id, concept))
        if (
            named_vars
            and engine != evidence.subject_engine
            and (len(named_vars) > 1 or output not in named_vars)
        ):
            return False
        for case, row in (
            *evidence.unnamed_comparisons_by_case_concept.get((record_id, concept), ()),
            *evidence.named_comparisons_by_case_concept_output.get((record_id, concept, output), ()),
        ):
            row_side = next(
                (s for s in ("left", "right") if case.get(f"{s}_engine", evidence.engines.get(s)) == engine),
                side,
            )
            if _missing_side(row, row_side):
                return False
            if row_side and row_side in row and (
                not is_valid_observed_value(row[row_side], declared_type=declared_type, allow_str=allow_str)
                or not _values_agree(row[row_side], value)
                or _contradiction(row)
            ):
                return False

        for row in (
            *evidence.unnamed_mismatches_by_case_concept.get((record_id, concept), ()),
            *evidence.named_mismatches_by_case_concept_output.get((record_id, concept, output), ()),
        ):
            if _missing_side(row, side):
                return False
            if side and side in row and (
                not is_valid_observed_value(row[side], declared_type=declared_type, allow_str=allow_str)
                or not _values_agree(row[side], value)
                or _contradiction(row)
            ):
                return False

        for row in evidence.aggregates_by_concept.get(concept, ()):
            compared = strict_nonneg_int(row.get("comparison_count"))
            if compared is None or compared <= 0:
                continue
            for key in (f"missing_{side}_count", f"missing_{engine}_count", "missing_both_count"):
                missing_count = strict_nonneg_int(row.get(key))
                if missing_count is not None and missing_count >= compared:
                    return False
    return True


def observed_output_value(
    report: Mapping[str, Any],
    *,
    record_id: object,
    output: str,
    value: object,
    engine: str,
    concept: str,
    declared_type: type | None = None,
    targets: Collection[str] = (),
    evidence: OutputEvidence | None = None,
    allow_str: bool = False,
) -> bool:
    """Whether an executed comparison returned this finite, non-null record/output value."""
    evidence = evidence if evidence is not None else OutputEvidence(report)
    if evidence.report is not report:
        raise ValueError("OutputEvidence belongs to another report")
    if not is_valid_observed_value(value, declared_type=declared_type, allow_str=allow_str):
        return False
    scalar = _is_singleton_target(targets, output)
    output_in_targets = scalar or output in targets
    cache_key: tuple[Any, ...] | None
    try:
        cache_key = (
            record_id,
            engine,
            concept,
            output,
            scalar,
            output_in_targets,
            declared_type,
            allow_str,
            type(value),
            value,
        )
        cached = evidence._observed_cache.get(cache_key)
    except TypeError:
        cache_key = None
        cached = None
    if cached is not None:
        return cached
    result = _observed_output_value_uncached(
        evidence,
        record_id=record_id,
        output=output,
        value=value,
        engine=engine,
        concept=concept,
        declared_type=declared_type,
        targets=targets,
        allow_str=allow_str,
    )
    if cache_key is not None:
        evidence._observed_cache[cache_key] = result
    return result


# ---------------------------------------------------------------------------
# Attestation core
# ---------------------------------------------------------------------------


def _targets(
    report: Mapping[str, Any],
    engine: str,
    concept: str,
    resolver: TargetResolver,
    value_evidence: OutputEvidence,
) -> frozenset[str]:
    cache_key = (id(resolver), engine, concept)
    cached = value_evidence._targets_cache.get(cache_key)
    if cached is not None:
        return cached
    declarations: list[frozenset[str]] = []
    output_bindings = report.get("output_bindings")
    concept_bindings = output_bindings.get(concept) if isinstance(output_bindings, Mapping) else None
    if isinstance(concept_bindings, Mapping) and engine in concept_bindings:
        declarations.append(_as_names(concept_bindings[engine]))
    engine_bindings = report.get("engine_bindings")
    recorded_engine = engine_bindings.get(engine) if isinstance(engine_bindings, Mapping) else None
    global_binding = (
        value_evidence.root_concept in {None, concept}
        or value_evidence.root_concept not in value_evidence.compared_concepts
    )
    if (
        global_binding
        and isinstance(recorded_engine, Mapping)
        and ("outputs" in recorded_engine or "output" in recorded_engine)
    ):
        declarations.append(_as_names(recorded_engine.get("outputs", recorded_engine.get("output"))))
    declared = _engines_map_variables(report, engine) if global_binding else frozenset()
    engines = report.get("engines")
    if global_binding and isinstance(engines, Mapping) and engine in engines and declared:
        declarations.append(declared)
    if declarations:
        targets = declarations[0]
        if isinstance(concept_bindings, Mapping):
            key = (engine, concept)
            recorded = value_evidence.clean_ledger_targets.get(key, set()) | (
                value_evidence.ledger_targets.get(key, set()) & resolver.resolve(concept, engine)
            )
            if not recorded <= targets:
                value_evidence._targets_cache[cache_key] = frozenset()
                return frozenset()
        result = targets if all(targets <= names for names in declarations[1:]) else frozenset()
        value_evidence._targets_cache[cache_key] = result
        return result
    resolved = resolver.resolve(concept, engine)
    if resolved:
        value_evidence._targets_cache[cache_key] = resolved
        return resolved
    recorded_vars = value_evidence.ledger_targets.get((engine, concept))
    if recorded_vars:
        result = frozenset(recorded_vars)
        value_evidence._targets_cache[cache_key] = result
        return result
    result = frozenset({concept}) if concept in value_evidence.compared_concepts else frozenset()
    value_evidence._targets_cache[cache_key] = result
    return result


def _observed_cases(
    report: Mapping[str, Any],
    engine: str,
    concept: str,
    output: str,
    resolver: TargetResolver,
    value_evidence: OutputEvidence,
    *,
    allow_str: bool = False,
) -> set[object]:
    targets = _targets(report, engine, concept, resolver, value_evidence)
    if output not in targets:
        return set()
    by_case = value_evidence.rows_by_case(engine=engine, concept=concept, output=output, targets=targets)
    declared_type = resolver.output_type(output, engine)
    return {
        record_id
        for record_id, rows in by_case.items()
        if rows
        and observed_output_value(
            report,
            record_id=record_id,
            output=output,
            value=rows[0].get("value"),
            engine=engine,
            concept=concept,
            targets=targets,
            declared_type=declared_type,
            evidence=value_evidence,
            allow_str=allow_str,
        )
    }


def _paired_cases(
    report: Mapping[str, Any],
    subject_engine: str,
    oracle_engine: str,
    concept: str,
    output: str,
    resolver: TargetResolver,
    value_evidence: OutputEvidence,
    *,
    allow_str: bool = False,
) -> set[object]:
    if (
        not isinstance(subject_engine, str)
        or not subject_engine.strip()
        or not isinstance(oracle_engine, str)
        or not oracle_engine.strip()
        or subject_engine == oracle_engine
    ):
        return set()
    subject_side = value_evidence.side_for_engine(subject_engine)
    oracle_side = value_evidence.side_for_engine(oracle_engine)
    if subject_side is None or oracle_side is None or subject_side == oracle_side:
        return set()
    oracle_targets = _targets(report, oracle_engine, concept, resolver, value_evidence)
    subject_targets = _targets(report, subject_engine, concept, resolver, value_evidence)
    if output in subject_targets:
        subject_output = output
    elif len(oracle_targets) == 1 and len(subject_targets) == 1:
        subject_output = next(iter(subject_targets))
    else:
        return set()
    paired = _observed_cases(
        report, oracle_engine, concept, output, resolver, value_evidence, allow_str=allow_str
    ) & _observed_cases(
        report, subject_engine, concept, subject_output, resolver, value_evidence, allow_str=allow_str
    )
    if len(oracle_targets) > 1 or len(subject_targets) > 1:
        paired &= value_evidence.scored_member_cases(concept, output)
    return paired


def _error_count(report: Mapping[str, Any], summary: Mapping[str, Any]) -> tuple[int, list[str]]:
    problems: list[str] = []
    counts: list[int] = []

    raw_summary_errors = summary.get("error_count", 0)
    summary_errors = strict_nonneg_int(raw_summary_errors)
    if summary_errors is None:
        problems.append(f"summary.error_count must be a non-negative integer, got {raw_summary_errors!r}")
    else:
        counts.append(summary_errors)

    raw_errors = report.get("errors")
    if raw_errors is not None:
        err_n, err_probs = _error_field_count(raw_errors, "report.errors")
        counts.append(err_n)
        problems.extend(err_probs)

    by_engine = summary.get("errors_by_engine")
    if by_engine is not None:
        if isinstance(by_engine, Mapping):
            total_by_engine = 0
            for key, value in by_engine.items():
                admitted = strict_nonneg_int(value)
                if admitted is None:
                    problems.append(f"summary.errors_by_engine[{key!r}] must be a non-negative integer")
                else:
                    total_by_engine += admitted
            counts.append(total_by_engine)
        elif isinstance(by_engine, list):
            total_by_engine = 0
            for idx, row in enumerate(by_engine):
                if not isinstance(row, Mapping):
                    problems.append(f"summary.errors_by_engine[{idx}] must be an object")
                    continue
                admitted = strict_nonneg_int(row.get("count", 0))
                if admitted is None:
                    problems.append(f"summary.errors_by_engine[{idx}].count must be a non-negative integer")
                else:
                    total_by_engine += admitted
            counts.append(total_by_engine)
        else:
            problems.append("summary.errors_by_engine must be a mapping or list")

    cases_key = "cases" if "cases" in report else "records"
    raw_cases = report.get(cases_key)
    case_errors = 0
    if isinstance(raw_cases, list):
        for idx, case in enumerate(raw_cases):
            if not isinstance(case, Mapping):
                continue
            for field_name in ("left_errors", "right_errors", "errors"):
                err_n, err_probs = _error_field_count(case.get(field_name), f"{cases_key}[{idx}].{field_name}")
                case_errors += err_n
                problems.extend(err_probs)
            if case.get("error"):
                case_errors += 1
    counts.append(case_errors)
    return max(counts, default=0), problems


def _identity_problems(
    report: Mapping[str, Any],
    oracle: OracleIdentity,
    suite: str,
) -> tuple[list[str], str | None]:
    raw_prov = report.get("provenance")
    provenance = raw_prov.get("oracle") if isinstance(raw_prov, Mapping) else None
    if not isinstance(provenance, Mapping) or not provenance:
        if oracle.source_id:
            return [
                f"{suite}: report omits provenance.oracle; cannot verify declared oracle identity {oracle.source_id!r}"
            ], None
        return [], None
    problems: list[str] = []
    drift: str | None = None
    recorded_source = provenance.get("source_id") or provenance.get("model") or provenance.get("system")
    if oracle.source_id:
        if not recorded_source:
            problems.append(
                f"{suite}: provenance.oracle omits source_id; cannot verify declared oracle identity {oracle.source_id!r}"
            )
        elif str(recorded_source) != oracle.source_id:
            problems.append(
                f"{suite}: report ran oracle identity {recorded_source!r}, but declared {oracle.source_id!r}"
            )
    recorded_release = provenance.get("release") or provenance.get("version")
    if oracle.release and recorded_release and str(recorded_release) != str(oracle.release):
        drift = str(recorded_release)
    return problems, drift


def _stamp_problems(
    stamp: Mapping[str, Any],
    report: Mapping[str, Any],
    case_count: int,
    comparison_count: int,
    error_count: int,
    resolver: TargetResolver,
    value_evidence: OutputEvidence,
    *,
    allow_str: bool = False,
) -> list[str]:
    problems: list[str] = []
    schema = stamp.get("schema_version") or stamp.get("schema")
    if schema and schema != EXECUTION_ATTESTATION_SCHEMA:
        problems.append(f"attestation schema {schema!r} is not {EXECUTION_ATTESTATION_SCHEMA!r}")
    if stamp.get("waived") is True or stamp.get("waiver") or stamp.get("waivers"):
        problems.append("execution attestation is non-waivable: waivers cannot authorize coverage")
    for key, body_value in (
        ("case_count", case_count),
        ("comparison_count", comparison_count),
        ("error_count", error_count),
    ):
        if key not in stamp:
            continue
        stamped_value = strict_nonneg_int(stamp.get(key))
        if stamped_value != body_value:
            problems.append(
                f"attestation {key}={stamp.get(key)!r} contradicts the report body ({body_value})"
            )
    engines = _engine_names(report)
    if "engines" in stamp and _engine_names(stamp) != engines:
        problems.append("attestation engines contradict the report body")

    raw_aggregates = report.get("aggregates")
    aggregates_list = raw_aggregates if isinstance(raw_aggregates, list) else ()
    aggregate_counts = {
        row["concept"]: strict_nonneg_int(row.get("comparison_count")) or 0
        for row in aggregates_list
        if isinstance(row, Mapping) and isinstance(row.get("concept"), str)
    }
    outputs = stamp.get("outputs")
    if outputs is None:
        return problems
    if not isinstance(outputs, list):
        return [*problems, "attestation outputs must be a list"]
    seen: set[tuple[str, str, str]] = set()
    for entry in outputs:
        if not isinstance(entry, Mapping):
            problems.append("attestation output must name a concept, engine and variable")
            continue
        concept = entry.get("concept")
        engine = entry.get("engine")
        variable = _variable_of(entry)
        if not (isinstance(concept, str) and concept.strip() and isinstance(engine, str) and engine.strip() and variable):
            problems.append("attestation output must explicitly name its concept, engine and variable")
            continue
        if engine not in engines:
            problems.append(f"attestation output engine {engine!r} is absent from the report body")
        count = strict_nonneg_int(entry.get("comparisons"))
        observed = _observed_cases(report, engine, concept, variable, resolver, value_evidence, allow_str=allow_str)
        agg_bound = aggregate_counts.get(concept, comparison_count) if aggregate_counts else comparison_count
        bound = min(agg_bound, comparison_count, len(observed))
        if count is None or not 0 < count <= bound:
            problems.append(
                f"attestation output {concept!r}/{variable!r} comparisons={entry.get('comparisons')!r} "
                f"contradicts positive report body evidence ({bound})"
            )
        key = (concept, engine, variable)
        if key in seen:
            problems.append(f"attestation repeats output evidence for {key!r}")
        seen.add(key)
    return problems


def _attested_outputs(
    report: Mapping[str, Any],
    subject_engine: str,
    oracle_engine: str,
    resolver: TargetResolver,
    stamp: Mapping[str, Any] | None,
    value_evidence: OutputEvidence,
    *,
    allow_str: bool = False,
) -> tuple[frozenset[str], int, bool]:
    if not value_evidence.execution_valid or subject_engine == oracle_engine:
        return frozenset(), 0, False
    candidates: set[tuple[str, str]] = set()
    complete = True
    if stamp is not None and isinstance(stamp.get("outputs"), list):
        for row in stamp["outputs"]:
            if not isinstance(row, Mapping) or row.get("engine") != oracle_engine:
                continue
            concept = row.get("concept")
            variable = _variable_of(row)
            if isinstance(concept, str) and concept.strip() and variable is not None:
                candidates.add((concept, variable))
        complete = stamp.get("outputs_complete", True) is not False

    raw_aggregates = report.get("aggregates")
    aggregates_list = raw_aggregates if isinstance(raw_aggregates, list) else ()
    concepts: set[str] = {
        row["concept"]
        for row in aggregates_list
        if isinstance(row, Mapping)
        and isinstance(row.get("concept"), str)
        and row["concept"].strip()
        and (strict_nonneg_int(row.get("comparison_count")) or 0) > 0
    }
    raw_summary = report.get("summary")
    summary_comp = strict_nonneg_int(raw_summary.get("comparison_count")) if isinstance(raw_summary, Mapping) else None
    top_comp = strict_nonneg_int(report.get("comparison_count"))
    if (summary_comp or top_comp or 0) > 0 and value_evidence.root_concept is not None:
        concepts.add(value_evidence.root_concept)
    if not concepts:
        for _, row in value_evidence.actual_comparisons:
            if isinstance(row.get("concept"), str) and row["concept"].strip():
                concepts.add(row["concept"])
        raw_observed = report.get("observed_outputs")
        if isinstance(raw_observed, list):
            for row in raw_observed:
                if isinstance(row, Mapping) and isinstance(row.get("concept"), str) and row["concept"].strip():
                    concepts.add(row["concept"])

    for concept in concepts:
        targets = _targets(report, oracle_engine, concept, resolver, value_evidence)
        if not targets:
            complete = False
        candidates.update((concept, target) for target in targets)

    attested: set[str] = set()
    paired_record_keys: set[tuple[str, str, object]] = set()
    for concept, output in candidates:
        paired = _paired_cases(
            report,
            subject_engine,
            oracle_engine,
            concept,
            output,
            resolver,
            value_evidence,
            allow_str=allow_str,
        )
        if paired:
            attested.add(output)
            paired_record_keys.update((concept, output, rid) for rid in paired)
    outputs_complete = bool(attested) and complete and all(output in attested for _, output in candidates)
    return frozenset(attested), len(paired_record_keys), outputs_complete


def attest_execution(
    report: Mapping[str, Any],
    *,
    oracle: str | OracleIdentity = DEFAULT_ORACLE_ENGINE,
    subject_engine: str = DEFAULT_SUBJECT_ENGINE,
    resolver: TargetResolver | None = None,
    expected_outputs: Collection[str] = (),
    allow_str_values: bool = False,
) -> ExecutionAttestation:
    """Build the non-waivable execution attestation for one comparison/audit report."""
    if not isinstance(report, Mapping):
        oracle_name = oracle if isinstance(oracle, str) else oracle.engine
        return ExecutionAttestation(
            suite="<invalid>",
            subject_engine=subject_engine,
            oracle_engine=oracle_name,
            stamped=False,
            executed=False,
            case_count=0,
            comparison_count=0,
            error_count=1,
            problems=("report must be a JSON object",),
        )

    resolver = resolver if resolver is not None else TargetResolver()
    suite = str(report.get("suite") or report.get("name") or "<unnamed>")
    oracle_engine = oracle if isinstance(oracle, str) else oracle.engine
    raw_summary = report.get("summary")
    summary: Mapping[str, Any] = raw_summary if isinstance(raw_summary, Mapping) else {}
    stamp = report.get("attestation")
    stamped = isinstance(stamp, Mapping)
    value_evidence = OutputEvidence(report, subject_engine=subject_engine)

    problems: list[str] = []
    if raw_summary is not None and not isinstance(raw_summary, Mapping):
        problems.append(f"{suite}: summary must be an object")
    problems.extend(f"{suite}: {item}" for item in value_evidence.container_problems)
    if value_evidence.invalid_concept_declarations:
        problems.append(
            f"{suite}: concept(s) {sorted(value_evidence.invalid_concept_declarations)} declare an unsupported "
            "or duplicate comparison rule"
        )

    if report.get("waived") is True or report.get("waiver") or report.get("waivers") or report.get("attestation_waivers"):
        problems.append(
            f"{suite}: execution attestation is non-waivable — waivers cannot bypass execution or paired-value evidence"
        )

    raw_cases_count = report.get("case_count") if "case_count" in report else report.get("record_count")
    case_count = strict_nonneg_int(raw_cases_count)
    if case_count is None:
        problems.append(f"{suite}: case_count must be a positive integer, got {raw_cases_count!r}")
        case_count = 0

    raw_comp_count = summary.get("comparison_count") if "comparison_count" in summary else report.get("comparison_count")
    comparison_count = strict_nonneg_int(raw_comp_count)
    if comparison_count is None:
        problems.append(f"{suite}: comparison_count must be a positive integer, got {raw_comp_count!r}")
        comparison_count = 0

    error_count, error_problems = _error_count(report, summary)
    problems.extend(f"{suite}: {item}" for item in error_problems)

    skipped_count = strict_nonneg_int(summary.get("skipped_count", 0))
    if skipped_count is None:
        problems.append(f"{suite}: summary.skipped_count must be a non-negative integer")
    elif skipped_count > 0:
        problems.append(f"{suite}: report carries {skipped_count} skipped comparison(s) — skipped runs cannot attest")
    if value_evidence.skipped_case_count > 0:
        problems.append(
            f"{suite}: {value_evidence.skipped_case_count} retained case(s) marked skipped/unexecuted "
            "— skipped runs cannot attest"
        )

    engines = _engine_names(report)
    executed = value_evidence.skipped_case_count == 0
    if stamped:
        problems.extend(
            _stamp_problems(
                stamp,
                report,
                case_count,
                comparison_count,
                error_count,
                resolver,
                value_evidence,
                allow_str=allow_str_values,
            )
        )
        if stamp.get("executed", True) is not True:
            executed = False
            claim = "false" if stamp.get("executed") is False else repr(stamp.get("executed"))
            problems.append(
                f"{suite}: attestation stamped executed={claim}"
                + (f" ({stamp.get('skip_reason')})" if stamp.get("skip_reason") else "")
            )
    elif stamp is not None:
        executed = False
        problems.append(f"{suite}: attestation must be an object when present")

    if _contradiction(report) or _contradiction(summary):
        executed = False
        problems.append(f"{suite}: report or summary carries missing/error/skipped/unexecuted markers")

    if case_count <= 0:
        executed = False
        problems.append(f"{suite}: report carries {case_count} cases — strictly positive case_count is required")
    if comparison_count <= 0:
        executed = False
        problems.append(
            f"{suite}: report carries {comparison_count} comparisons — strictly positive comparison_count is required"
        )
    if error_count > 0:
        problems.append(f"{suite}: report carries {error_count} error(s) — zero errors are required")

    if not isinstance(subject_engine, str) or not subject_engine.strip():
        problems.append(f"{suite}: subject_engine must be a non-empty string")
    if not isinstance(oracle_engine, str) or not oracle_engine.strip():
        problems.append(f"{suite}: oracle engine must be a non-empty string")
    if subject_engine == oracle_engine:
        problems.append(
            f"{suite}: subject engine {subject_engine!r} and declared oracle {oracle_engine!r} must be distinct engines"
        )
    if subject_engine not in engines:
        problems.append(f"{suite}: engines {sorted(engines)} do not include subject engine {subject_engine!r}")
    if oracle_engine not in engines:
        problems.append(f"{suite}: engines {sorted(engines)} do not include declared oracle {oracle_engine!r}")
    if len(engines) < 2:
        problems.append(f"{suite}: engines {sorted(engines)} name fewer than two distinct engines")
    subject_side = value_evidence.side_for_engine(subject_engine)
    oracle_side = value_evidence.side_for_engine(oracle_engine)
    if (
        subject_engine != oracle_engine
        and subject_side is not None
        and oracle_side is not None
        and subject_side == oracle_side
    ):
        problems.append(
            f"{suite}: subject engine {subject_engine!r} and declared oracle {oracle_engine!r} "
            f"resolve to the same comparison side {subject_side!r}"
        )

    release_drift: str | None = None
    if isinstance(oracle, OracleIdentity):
        id_problems, release_drift = _identity_problems(report, oracle, suite)
        problems.extend(id_problems)

    attested_outputs, paired_count, outputs_complete = _attested_outputs(
        report,
        subject_engine,
        oracle_engine,
        resolver,
        stamp if stamped else None,
        value_evidence,
        allow_str=allow_str_values,
    )

    if paired_count <= 0 or not attested_outputs:
        problems.append(
            f"{suite}: no finite non-null paired values observed on any real record/concept "
            f"between {subject_engine!r} and {oracle_engine!r}"
        )
    elif expected_outputs and not (attested_outputs & set(expected_outputs)):
        gap = "compared_surface_differs" if outputs_complete else "oracle_variable_not_recorded"
        problems.append(
            f"{suite}: none of the expected outputs {sorted(expected_outputs)} carries paired "
            f"record/concept evidence [{gap}]"
        )

    return ExecutionAttestation(
        suite=suite,
        subject_engine=subject_engine,
        oracle_engine=oracle_engine,
        stamped=stamped,
        executed=executed,
        case_count=case_count,
        comparison_count=comparison_count,
        error_count=error_count,
        engines=tuple(sorted(engines)),
        oracle_release_drift=release_drift,
        attested_outputs=attested_outputs,
        attested_record_pairs=paired_count,
        outputs_complete=outputs_complete,
        problems=tuple(problems),
    )


# ---------------------------------------------------------------------------
# RefSpec AtlasSourceFidelityReceipt attestation & scoreboard summary
# ---------------------------------------------------------------------------


def _capped_failure_info(result_row: Mapping[str, Any], label: str) -> tuple[int, list[str]]:
    problems: list[str] = []
    failures = result_row.get("failures")
    present_flat_keys = [key for key in _FLAT_FAILURE_KEYS if key in result_row]
    flat_total = strict_nonneg_int(result_row.get("failuresTotalCount")) if "failuresTotalCount" in result_row else None

    if isinstance(failures, Mapping):
        items = failures.get("items")
        if not isinstance(items, list):
            problems.append(f"{label}: failures.items must be a list")
            item_len = 0
        else:
            item_len = len(items)
        total = strict_nonneg_int(failures.get("totalCount"))
        if total is None:
            problems.append(f"{label}: failures.totalCount must be a non-negative integer")
            total = max(1, item_len)
        elif total < item_len:
            problems.append(f"{label}: failures.totalCount ({total}) < retained items ({item_len})")
            total = item_len
        if "truncated" in failures:
            trunc = failures.get("truncated")
            if not isinstance(trunc, bool):
                problems.append(f"{label}: failures.truncated must be a boolean")
            elif trunc != (total > item_len):
                problems.append(
                    f"{label}: failures.truncated={trunc!r} contradicts totalCount={total}, retained={item_len}"
                )
        if present_flat_keys:
            problems.append(
                f"{label}: cannot mix nested failures object with flat failure metadata {present_flat_keys}"
            )
            return max(total, flat_total or 0, 1), problems
        return total, problems

    if isinstance(failures, list):
        item_len = len(failures)
        if "failuresTotalCount" in result_row:
            if flat_total is None:
                problems.append(f"{label}: failuresTotalCount must be a non-negative integer")
                return max(1, item_len), problems
            total = flat_total
            if total < item_len:
                problems.append(f"{label}: failuresTotalCount ({total}) < retained failures ({item_len})")
                total = item_len
        else:
            total = item_len
        if "failuresTruncated" in result_row:
            trunc = result_row.get("failuresTruncated")
            if not isinstance(trunc, bool):
                problems.append(f"{label}: failuresTruncated must be a boolean")
            elif trunc != (total > item_len):
                problems.append(
                    f"{label}: failuresTruncated={trunc!r} contradicts failuresTotalCount={total}, retained={item_len}"
                )
        return total, problems

    if failures is None and "failures" not in result_row:
        if present_flat_keys:
            problems.append(f"{label}: orphaned flat failure metadata {present_flat_keys} without a failures list")
            return max(flat_total or 0, 1), problems
        return 0, problems

    problems.append(f"{label}: failures must be a list or capped-list object")
    return max(flat_total or 0, 1), problems


def _capped_failure_total(result_row: Mapping[str, Any]) -> int:
    total, _ = _capped_failure_info(result_row, str(result_row.get("check") or "<result>"))
    return total


def _conservative_flat_finding_bounds(result_row: Mapping[str, Any]) -> tuple[int, int]:
    flat_total = (
        strict_nonneg_int(result_row.get("sourceFindingsTotalCount"))
        if "sourceFindingsTotalCount" in result_row
        else None
    )
    kind_total = 0
    kind_model = 0
    counts = result_row.get("sourceFindingsCountsByKind")
    if isinstance(counts, Mapping):
        for val in counts.values():
            admitted = strict_nonneg_int(val)
            if admitted is not None:
                kind_total += admitted
        model_val = strict_nonneg_int(counts.get("model"))
        if model_val is not None:
            kind_model = model_val
    total_bound = max(flat_total or 0, kind_total)
    model_bound = max(kind_model, flat_total or 0, kind_total)
    return total_bound, model_bound


def _capped_source_findings_info(
    result_row: Mapping[str, Any],
    label: str,
) -> tuple[int, list[Mapping[str, Any]], int, list[str]]:
    problems: list[str] = []
    raw = result_row.get("sourceFindings")
    present_flat_keys = [key for key in _FLAT_FINDING_KEYS if key in result_row]
    counts_by_kind: object = None
    hybrid_conflict = False
    if isinstance(raw, Mapping):
        if present_flat_keys:
            hybrid_conflict = True
            problems.append(
                f"{label}: cannot mix nested sourceFindings object with flat finding metadata {present_flat_keys}"
            )
        raw_items = raw.get("items")
        if not isinstance(raw_items, list):
            problems.append(f"{label}: sourceFindings.items must be a list")
            items: list[Mapping[str, Any]] = []
            raw_len = 0
        else:
            items = [row for row in raw_items if isinstance(row, Mapping)]
            raw_len = len(raw_items)
        total = strict_nonneg_int(raw.get("totalCount"))
        if total is None:
            problems.append(f"{label}: sourceFindings.totalCount must be a non-negative integer")
            total = raw_len
        elif total < raw_len:
            problems.append(f"{label}: sourceFindings.totalCount ({total}) < retained items ({raw_len})")
            total = raw_len
        if "truncated" in raw:
            trunc = raw.get("truncated")
            if not isinstance(trunc, bool):
                problems.append(f"{label}: sourceFindings.truncated must be a boolean")
            elif trunc != (total > raw_len):
                problems.append(
                    f"{label}: sourceFindings.truncated={trunc!r} contradicts totalCount={total}, retained={raw_len}"
                )
        counts_by_kind = raw.get("countsByKind")
    elif isinstance(raw, list):
        items = [row for row in raw if isinstance(row, Mapping)]
        raw_len = len(raw)
        if "sourceFindingsTotalCount" in result_row:
            total = strict_nonneg_int(result_row.get("sourceFindingsTotalCount"))
            if total is None:
                problems.append(f"{label}: sourceFindingsTotalCount must be a non-negative integer")
                total = raw_len
            elif total < raw_len:
                problems.append(f"{label}: sourceFindingsTotalCount ({total}) < retained findings ({raw_len})")
                total = raw_len
        else:
            total = raw_len
        if "sourceFindingsTruncated" in result_row:
            trunc = result_row.get("sourceFindingsTruncated")
            if not isinstance(trunc, bool):
                problems.append(f"{label}: sourceFindingsTruncated must be a boolean")
            elif trunc != (total > raw_len):
                problems.append(
                    f"{label}: sourceFindingsTruncated={trunc!r} contradicts "
                    f"sourceFindingsTotalCount={total}, retained={raw_len}"
                )
        counts_by_kind = result_row.get("sourceFindingsCountsByKind")
    elif raw is None and "sourceFindings" not in result_row:
        if present_flat_keys:
            problems.append(
                f"{label}: orphaned flat sourceFindings metadata {present_flat_keys} without a sourceFindings list"
            )
            flat_total, flat_model = _conservative_flat_finding_bounds(result_row)
            return flat_total, [], flat_model, problems
        return 0, [], 0, problems
    else:
        problems.append(f"{label}: sourceFindings must be a list or capped-list object")
        flat_total, flat_model = _conservative_flat_finding_bounds(result_row)
        return flat_total, [], flat_model, problems

    retained_by_kind: dict[str, int] = defaultdict(int)
    for item in items:
        kind = item.get("kind")
        if isinstance(kind, str) and kind:
            retained_by_kind[kind] += 1
    retained_model = retained_by_kind.get("model", 0)
    omitted = max(0, total - raw_len)

    if counts_by_kind is not None:
        if not isinstance(counts_by_kind, Mapping):
            problems.append(f"{label}: sourceFindingsCountsByKind must be an object")
            model_count = retained_model + omitted
        else:
            valid_counts = True
            parsed_counts: dict[str, int] = {}
            for kind_key, kind_val in counts_by_kind.items():
                admitted = strict_nonneg_int(kind_val)
                if not isinstance(kind_key, str) or not kind_key or admitted is None:
                    valid_counts = False
                    break
                parsed_counts[kind_key] = admitted
            if not valid_counts or sum(parsed_counts.values()) != total:
                problems.append(
                    f"{label}: sourceFindingsCountsByKind must map non-empty kinds to non-negative ints summing to {total}"
                )
                model_count = retained_model + omitted
            elif any(parsed_counts.get(kind, 0) < count for kind, count in retained_by_kind.items()):
                problems.append(f"{label}: sourceFindingsCountsByKind is lower than retained finding kind counts")
                model_count = max(parsed_counts.get("model", 0), retained_model) + omitted
            else:
                model_count = parsed_counts.get("model", 0)
    else:
        # Fail closed when findings are truncated without kind breakdown: the
        # omitted tail could contain model findings that would violate ceilings.
        model_count = retained_model + omitted

    if hybrid_conflict:
        flat_total, flat_model = _conservative_flat_finding_bounds(result_row)
        total = max(total, flat_total)
        model_count = max(model_count, flat_model)

    return total, items, model_count, problems


def _capped_source_findings(result_row: Mapping[str, Any]) -> tuple[int, list[Mapping[str, Any]]]:
    total, items, _, _ = _capped_source_findings_info(result_row, str(result_row.get("check") or "<result>"))
    return total, items


def _attest_agency_comparison(
    agency: object,
    *,
    suite: str,
    name: str,
) -> tuple[int, int, list[str]]:
    """Validate real ``tools/atlas_independent_agency.py`` evidence and count paired observations.

    Counted paired populations for an agency audit are:
    1. ``sum(comparedRows.values())`` — every row compared between the dedicated
       agency registry view and independent evidence tables.
    2. ``rawRosterEndpointsChecked`` — independently verified raw roster endpoint
       records backing the agency candidates, reconciled against the retained
       ``rawRosterInputs`` entries (length match, valid ``resourceIri``, and
       ``match: true`` on every entry).

    ``rdfQuadCount`` must also be strictly positive so an empty agency RDF pack
    can never attest, and ``failures`` must be an empty list.
    """
    problems: list[str] = []
    errors = 0
    if not isinstance(agency, Mapping):
        return 0, 1, [f"{suite}: comparison {name!r} is missing independentAgencyComparison object"]
    if agency.get("status") != "passed":
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison status={agency.get('status')!r} is not 'passed'"
        )
        errors += 1
    failures = agency.get("failures")
    if not isinstance(failures, list):
        problems.append(f"{suite}: comparison {name!r} independentAgencyComparison.failures must be a list")
        errors += 1
    elif failures:
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison carries {len(failures)} failure(s)"
        )
        errors += len(failures)

    compared_rows = agency.get("comparedRows")
    compared_total = 0
    if not isinstance(compared_rows, Mapping) or not compared_rows:
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison.comparedRows must be a non-empty object"
        )
        errors += 1
    else:
        for table_name, count_val in compared_rows.items():
            admitted = strict_nonneg_int(count_val)
            if not isinstance(table_name, str) or not table_name.strip() or admitted is None:
                problems.append(
                    f"{suite}: comparison {name!r} independentAgencyComparison.comparedRows[{table_name!r}] "
                    "must be a non-negative integer"
                )
                errors += 1
            else:
                compared_total += admitted
        if compared_total <= 0:
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.comparedRows sums to 0"
            )
            errors += 1

    endpoints_checked = strict_nonneg_int(agency.get("rawRosterEndpointsChecked"))
    if endpoints_checked is None or endpoints_checked <= 0:
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison.rawRosterEndpointsChecked must be > 0, "
            f"got {agency.get('rawRosterEndpointsChecked')!r}"
        )
        errors += 1

    raw_roster_inputs = agency.get("rawRosterInputs")
    if not isinstance(raw_roster_inputs, list) or not raw_roster_inputs:
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison.rawRosterInputs must be a non-empty list"
        )
        errors += 1
    else:
        if endpoints_checked is not None and len(raw_roster_inputs) != endpoints_checked:
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.rawRosterInputs length "
                f"({len(raw_roster_inputs)}) contradicts rawRosterEndpointsChecked ({endpoints_checked})"
            )
            errors += 1
        seen_iris: set[str] = set()
        duplicate_iris: list[str] = []
        bad_endpoints: list[int] = []
        for idx, rec in enumerate(raw_roster_inputs):
            iri = rec.get("resourceIri") if isinstance(rec, Mapping) else None
            if (
                not isinstance(rec, Mapping)
                or not isinstance(iri, str)
                or not iri.strip()
                or rec.get("match") is not True
            ):
                bad_endpoints.append(idx)
                continue
            normalized_iri = iri.strip()
            if normalized_iri in seen_iris:
                duplicate_iris.append(normalized_iri)
            else:
                seen_iris.add(normalized_iri)
        if bad_endpoints:
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.rawRosterInputs has "
                f"{len(bad_endpoints)} unmatched or malformed endpoint record(s)"
            )
            errors += len(bad_endpoints)
        if duplicate_iris:
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.rawRosterInputs has "
                f"{len(duplicate_iris)} duplicate endpoint resourceIri(s): {sorted(set(duplicate_iris))[:5]}"
            )
            errors += len(duplicate_iris)

    quad_count = strict_nonneg_int(agency.get("rdfQuadCount"))
    if quad_count is None or quad_count <= 0:
        problems.append(
            f"{suite}: comparison {name!r} independentAgencyComparison.rdfQuadCount must be > 0, "
            f"got {agency.get('rdfQuadCount')!r}"
        )
        errors += 1

    alias_records = agency.get("aliasRecordsRead")
    if alias_records is not None:
        if not isinstance(alias_records, list):
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.aliasRecordsRead must be a list"
            )
            errors += 1
        elif any(not isinstance(rec, Mapping) or rec.get("match") is not True for rec in alias_records):
            problems.append(
                f"{suite}: comparison {name!r} independentAgencyComparison.aliasRecordsRead has unmatched record(s)"
            )
            errors += 1

    if problems:
        return 0, errors, problems
    assert endpoints_checked is not None
    return compared_total + endpoints_checked, 0, []


def _parse_construction_units_ledger(
    coverage: Mapping[str, Any],
    suite: str,
) -> tuple[dict[str, str] | None, list[str]]:
    """Parse ``coverage.constructionUnits`` into ``{key: status}`` with strict status vocabulary."""
    if "constructionUnits" not in coverage:
        return None, []
    raw_units = coverage.get("constructionUnits")
    if not isinstance(raw_units, list):
        return {}, [f"{suite}: coverage.constructionUnits must be a list"]
    ledger: dict[str, str] = {}
    problems: list[str] = []
    for idx, entry in enumerate(raw_units):
        if not isinstance(entry, Mapping):
            problems.append(f"{suite}: coverage.constructionUnits[{idx}] must be an object")
            continue
        key = entry.get("key")
        status = entry.get("status")
        if not isinstance(key, str) or not key.strip():
            problems.append(f"{suite}: coverage.constructionUnits[{idx}] is missing a valid key")
            continue
        if key in ledger:
            problems.append(f"{suite}: coverage.constructionUnits duplicates key {key!r}")
            continue
        if not isinstance(status, str) or status not in KNOWN_CONSTRUCTION_UNIT_STATUSES:
            problems.append(
                f"{suite}: coverage.constructionUnits[{key!r}] has unsupported status {status!r}; "
                f"expected one of {sorted(KNOWN_CONSTRUCTION_UNIT_STATUSES)}"
            )
            continue
        ledger[key] = status
    return ledger, problems


def _parse_unique_string_list(value: object, label: str) -> tuple[set[str] | None, list[str]]:
    if not isinstance(value, list):
        return None, [f"{label} must be a list of strings"]
    seen: set[str] = set()
    problems: list[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            problems.append(f"{label}[{idx}] must be a non-empty string")
        elif item in seen:
            problems.append(f"{label} duplicates {item!r}")
        else:
            seen.add(item)
    return seen, problems


def _check_receipt_scope_completeness(
    receipt: Mapping[str, Any],
    ledger: Mapping[str, str] | None,
    suite: str,
    *,
    comparison_names: Collection[str] | None = None,
    ledger_problems: Sequence[str] = (),
) -> tuple[bool, list[str]]:
    """Verify the receipt represents an unscoped, internally complete audit population."""
    problems: list[str] = list(ledger_problems)
    scope_obj = receipt.get("scope")
    if not isinstance(scope_obj, Mapping):
        problems.append(f"{suite}: receipt is missing `scope` object required for full-scope verification")
        return False, problems
    if scope_obj.get("complete") is not True:
        problems.append(
            f"{suite}: receipt scope.complete={scope_obj.get('complete')!r} — partial/scoped audit cannot "
            "satisfy a full-scope attestation or ratchet"
        )
    scoped_out_comps = scope_obj.get("scopedOutComparisons")
    if not isinstance(scoped_out_comps, list):
        problems.append(f"{suite}: receipt scope.scopedOutComparisons must be a list")
    elif scoped_out_comps:
        problems.append(
            f"{suite}: receipt omits {len(scoped_out_comps)} scoped-out comparison(s): {scoped_out_comps}"
        )
    scoped_out_units = scope_obj.get("scopedOutUnits")
    if not isinstance(scoped_out_units, list):
        problems.append(f"{suite}: receipt scope.scopedOutUnits must be a list")
    elif scoped_out_units:
        problems.append(
            f"{suite}: receipt omits {len(scoped_out_units)} scoped-out unit(s): {scoped_out_units}"
        )
    eval_set, eval_probs = _parse_unique_string_list(
        scope_obj.get("evaluatedComparisons"), f"{suite}: scope.evaluatedComparisons"
    )
    problems.extend(eval_probs)
    if eval_set is not None and comparison_names is not None and eval_set != set(comparison_names):
        problems.append(
            f"{suite}: scope.evaluatedComparisons ({sorted(eval_set)}) contradicts "
            f"receipt comparisons ({sorted(comparison_names)})"
        )
    if ledger is None or not ledger:
        problems.append(
            f"{suite}: complete scope requires a non-empty coverage.constructionUnits ledger"
        )
    else:
        ledger_scoped_out = sorted(key for key, st in ledger.items() if st == "not-evaluated-scoped-out")
        if ledger_scoped_out:
            problems.append(
                f"{suite}: coverage.constructionUnits carries not-evaluated-scoped-out unit(s): {ledger_scoped_out}"
            )
        non_exact_units = sorted(
            f"{key}={st}" for key, st in ledger.items() if st not in {"exact", "not-evaluated-scoped-out"}
        )
        if non_exact_units:
            problems.append(
                f"{suite}: complete scope requires every constructionUnits entry to be 'exact'; "
                f"found non-exact unit(s): {non_exact_units}"
            )
    coverage = receipt.get("coverage")
    if isinstance(coverage, Mapping) and "uncoveredUnits" in coverage:
        uncov_set, uncov_probs = _parse_unique_string_list(
            coverage.get("uncoveredUnits"), f"{suite}: coverage.uncoveredUnits"
        )
        problems.extend(uncov_probs)
        if uncov_set:
            problems.append(f"{suite}: complete scope forbids coverage.uncoveredUnits: {sorted(uncov_set)}")
    return not problems, problems


def attest_source_fidelity_receipt(
    receipt: Mapping[str, Any],
    *,
    required_comparisons: Collection[str] = (),
    require_complete_scope: bool = True,
) -> ExecutionAttestation:
    """Attest an ``AtlasSourceFidelityReceipt`` emitted by ``tools/verify_atlas_source_fidelity.py``.

    Refuses empty/scoped-out/errored receipts and requires strictly positive
    paired publisher/Atlas claim observations on real loaded comparisons,
    explicit bridge inventories (``readingExceptions``), consistent capped
    failure/finding totals, passing persisted gates (when present), a complete
    ``scope`` (unless ``require_complete_scope=False``), and a reconciled exact
    ``coverage.constructionUnits`` ledger.
    """
    if not isinstance(receipt, Mapping):
        return ExecutionAttestation(
            suite="atlas-source-fidelity",
            subject_engine=DEFAULT_SUBJECT_ENGINE,
            oracle_engine=DEFAULT_ORACLE_ENGINE,
            stamped=False,
            executed=False,
            case_count=0,
            comparison_count=0,
            error_count=1,
            problems=("source-fidelity receipt must be a JSON object",),
        )

    problems: list[str] = []
    suite = str(receipt.get("verifier") or "atlas-source-fidelity")
    if receipt.get("type") != SOURCE_FIDELITY_RECEIPT_TYPE:
        problems.append(f"{suite}: receipt type must be {SOURCE_FIDELITY_RECEIPT_TYPE!r}, got {receipt.get('type')!r}")

    if receipt.get("waived") is True or receipt.get("waiver") or receipt.get("waivers"):
        problems.append(f"{suite}: source-fidelity execution attestation is non-waivable")

    passed = receipt.get("passed")
    if passed is not True:
        problems.append(f"{suite}: receipt passed={passed!r} — only passed=true runs may attest")
    if "auditPassed" in receipt and receipt.get("auditPassed") is not True:
        problems.append(f"{suite}: receipt auditPassed={receipt.get('auditPassed')!r} is not true")

    results = receipt.get("results")
    error_count = 0
    if not isinstance(results, list) or not results:
        problems.append(f"{suite}: receipt must contain a non-empty results list")
        error_count += 1
    else:
        for idx, row in enumerate(results):
            if not isinstance(row, Mapping):
                problems.append(f"{suite}: receipt result entry [{idx}] must be an object")
                error_count += 1
                continue
            label = f"{suite}: check {row.get('check')!r}"
            row_failures, fail_probs = _capped_failure_info(row, label)
            problems.extend(fail_probs)
            _, _, _, find_probs = _capped_source_findings_info(row, label)
            problems.extend(find_probs)
            error_count += row_failures
            if row.get("passed") is not True or row_failures > 0:
                if row_failures == 0:
                    error_count += 1
                problems.append(f"{label} did not pass (failures={row_failures})")

    if "gates" in receipt:
        gates = receipt.get("gates")
        if not isinstance(gates, list):
            problems.append(f"{suite}: receipt gates must be a list when present")
            error_count += 1
        else:
            for idx, gate in enumerate(gates):
                if not isinstance(gate, Mapping):
                    problems.append(f"{suite}: receipt gate entry [{idx}] must be an object")
                    error_count += 1
                    continue
                label = f"{suite}: gate {gate.get('check')!r}"
                gate_failures, gate_fail_probs = _capped_failure_info(gate, label)
                problems.extend(gate_fail_probs)
                if gate.get("passed") is not True or gate_failures > 0:
                    error_count += max(1, gate_failures)
                    problems.append(f"{label} did not pass (failures={gate_failures})")

    lang_scope = receipt.get("languageScope")
    if isinstance(lang_scope, Mapping):
        scan_failures = lang_scope.get("atlasScanFailures")
        if scan_failures is not None and not isinstance(scan_failures, list):
            error_count += 1
            problems.append(f"{suite}: languageScope.atlasScanFailures must be a list")
        elif scan_failures:
            error_count += len(scan_failures)
            problems.append(f"{suite}: languageScope carries {len(scan_failures)} atlasScanFailures")

    comparisons = receipt.get("comparisons")
    attested_comparisons: set[str] = set()
    attested_release_keys: set[str] = set()
    paired_claim_total = 0
    loaded_case_count = 0

    if not isinstance(comparisons, list) or not comparisons:
        problems.append(f"{suite}: receipt carries 0 comparisons — strictly positive case_count is required")
    else:
        for comp in comparisons:
            if not isinstance(comp, Mapping):
                problems.append(f"{suite}: comparison row must be an object")
                error_count += 1
                continue
            name = comp.get("name")
            if not isinstance(name, str) or not name.strip():
                problems.append(f"{suite}: comparison row is missing a valid name")
                error_count += 1
                continue

            comp_valid = True
            if "readingExceptions" not in comp or not isinstance(comp.get("readingExceptions"), list):
                problems.append(
                    f"{suite}: comparison {name!r} must declare readingExceptions as a list "
                    "(cannot invent 0 bridge artifacts)"
                )
                error_count += 1
                comp_valid = False

            status = comp.get("fidelityStatus")
            pub_loaded = comp.get("publisherLoaded") is True
            atlas_loaded = comp.get("atlasLoaded") is True
            if not (pub_loaded and atlas_loaded):
                problems.append(
                    f"{suite}: comparison {name!r} did not load both sides "
                    f"(publisherLoaded={comp.get('publisherLoaded')!r}, atlasLoaded={comp.get('atlasLoaded')!r})"
                )
                error_count += 1
                continue
            if status != "exact":
                problems.append(f"{suite}: comparison {name!r} fidelityStatus={status!r} is not 'exact'")
                error_count += 1
                continue

            claim_scope = comp.get("claimScope")
            if not isinstance(claim_scope, Mapping) or claim_scope.get("status") != "exact":
                problems.append(f"{suite}: comparison {name!r} claimScope is missing or not 'exact'")
                error_count += 1
                continue

            families = claim_scope.get("claimFamilies")
            comp_pairs = 0
            if isinstance(families, list):
                for fam in families:
                    if not isinstance(fam, Mapping):
                        problems.append(f"{suite}: comparison {name!r} claimFamilies entry must be an object")
                        error_count += 1
                        comp_valid = False
                        continue
                    src_n = strict_nonneg_int(fam.get("sourceClaimCount"))
                    atl_n = strict_nonneg_int(fam.get("atlasClaimCount"))
                    if src_n is None or atl_n is None:
                        problems.append(
                            f"{suite}: comparison {name!r} family {fam.get('name')!r} has non-integer claim counts"
                        )
                        error_count += 1
                        comp_valid = False
                        continue
                    if fam.get("status") == "exact" and src_n > 0 and atl_n > 0 and src_n == atl_n:
                        comp_pairs += src_n
            elif families is not None:
                problems.append(f"{suite}: comparison {name!r} claimFamilies must be a list")
                error_count += 1
                comp_valid = False

            if comp.get("kind") == "agency":
                agency_pairs, agency_errors, agency_problems = _attest_agency_comparison(
                    claim_scope.get("independentAgencyComparison"),
                    suite=suite,
                    name=name,
                )
                if agency_problems:
                    problems.extend(agency_problems)
                    error_count += agency_errors
                    comp_valid = False
                else:
                    comp_pairs += agency_pairs

            if comp_pairs > 0 and comp_valid:
                loaded_case_count += 1
                paired_claim_total += comp_pairs
                attested_comparisons.add(name)
                raw_keys = comp.get("releaseKeys")
                if isinstance(raw_keys, list):
                    for key in raw_keys:
                        if isinstance(key, str) and key.strip():
                            attested_release_keys.add(key)
            elif comp_pairs <= 0:
                problems.append(
                    f"{suite}: comparison {name!r} produced 0 paired publisher/Atlas claim observations"
                )

    all_names = {
        comp["name"]
        for comp in (comparisons if isinstance(comparisons, list) else ())
        if isinstance(comp, Mapping) and isinstance(comp.get("name"), str) and comp["name"].strip()
    }

    coverage = receipt.get("coverage")
    ledger: dict[str, str] | None = None
    ledger_problems: list[str] = []
    if not isinstance(coverage, Mapping):
        problems.append(f"{suite}: receipt is missing coverage object")
    else:
        covered_units_count = strict_nonneg_int(coverage.get("coveredUnitCount"))
        if covered_units_count is None or covered_units_count <= 0:
            problems.append(f"{suite}: coverage.coveredUnitCount must be > 0, got {coverage.get('coveredUnitCount')!r}")
        ledger, ledger_problems = _parse_construction_units_ledger(coverage, suite)
        problems.extend(ledger_problems)
        if ledger is None or not ledger:
            problems.append(
                f"{suite}: coverage.constructionUnits must be a non-empty ledger of exact construction units"
            )
        else:
            exact_ledger_keys = {key for key, unit_status in ledger.items() if unit_status == "exact"}
            expected_covered_keys = {
                key
                for key, unit_status in ledger.items()
                if unit_status not in {"loadFailed", "not-evaluated-scoped-out", "uncovered"}
            }
            ledger_uncovered_keys = {key for key, unit_status in ledger.items() if unit_status == "uncovered"}
            ledger_scoped_out_keys = {
                key for key, unit_status in ledger.items() if unit_status == "not-evaluated-scoped-out"
            }
            non_exact_claimed = sorted(key for key in attested_release_keys if key in ledger and ledger[key] != "exact")
            if non_exact_claimed:
                problems.append(
                    f"{suite}: attested comparison releaseKeys contradict constructionUnits status: {non_exact_claimed}"
                )
            unowned_exact = sorted(exact_ledger_keys - attested_release_keys)
            if unowned_exact:
                problems.append(
                    f"{suite}: coverage.constructionUnits marks exact unit(s) without an attested comparison: "
                    f"{unowned_exact}"
                )
            if covered_units_count is not None and covered_units_count != len(expected_covered_keys):
                problems.append(
                    f"{suite}: coverage.coveredUnitCount ({covered_units_count}) contradicts "
                    f"constructionUnits covered count ({len(expected_covered_keys)})"
                )
            if "coveredUnits" in coverage:
                cov_set, cov_probs = _parse_unique_string_list(
                    coverage.get("coveredUnits"), f"{suite}: coverage.coveredUnits"
                )
                problems.extend(cov_probs)
                if cov_set is not None and cov_set != expected_covered_keys:
                    problems.append(
                        f"{suite}: coverage.coveredUnits ({sorted(cov_set)}) contradicts "
                        f"constructionUnits covered units ({sorted(expected_covered_keys)})"
                    )
            if "uncoveredUnits" in coverage:
                uncov_set, uncov_probs = _parse_unique_string_list(
                    coverage.get("uncoveredUnits"), f"{suite}: coverage.uncoveredUnits"
                )
                problems.extend(uncov_probs)
                if uncov_set is not None and uncov_set != ledger_uncovered_keys:
                    problems.append(
                        f"{suite}: coverage.uncoveredUnits ({sorted(uncov_set)}) contradicts "
                        f"constructionUnits uncovered units ({sorted(ledger_uncovered_keys)})"
                    )
            scoped_out_unit_count = strict_nonneg_int(coverage.get("notEvaluatedScopedOutUnitCount"))
            if "notEvaluatedScopedOutUnitCount" in coverage and scoped_out_unit_count != len(ledger_scoped_out_keys):
                problems.append(
                    f"{suite}: coverage.notEvaluatedScopedOutUnitCount ({coverage.get('notEvaluatedScopedOutUnitCount')!r}) "
                    f"contradicts constructionUnits not-evaluated-scoped-out count ({len(ledger_scoped_out_keys)})"
                )
            exact_unit_count = strict_nonneg_int(coverage.get("exactUnitCount"))
            if exact_unit_count is not None and exact_unit_count != len(exact_ledger_keys):
                problems.append(
                    f"{suite}: coverage.exactUnitCount ({exact_unit_count}) contradicts "
                    f"constructionUnits exact count ({len(exact_ledger_keys)})"
                )
            total_unit_count = strict_nonneg_int(coverage.get("constructionUnitCount"))
            if total_unit_count is not None and total_unit_count != len(ledger):
                problems.append(
                    f"{suite}: coverage.constructionUnitCount ({total_unit_count}) contradicts "
                    f"constructionUnits length ({len(ledger)})"
                )
            if not (attested_release_keys & exact_ledger_keys):
                problems.append(f"{suite}: no attested releaseKey matches any exact construction unit")

    if require_complete_scope:
        _, scope_problems = _check_receipt_scope_completeness(
            receipt,
            ledger,
            suite,
            comparison_names=all_names,
            ledger_problems=ledger_problems,
        )
        problems.extend(p for p in scope_problems if p not in problems)

    if loaded_case_count <= 0:
        problems.append(f"{suite}: strictly positive attested comparison case_count is required (got 0)")
    if paired_claim_total <= 0:
        problems.append(f"{suite}: strictly positive paired comparison_count is required (got 0)")

    missing_required = sorted(set(required_comparisons) - attested_comparisons)
    if missing_required:
        problems.append(f"{suite}: required comparison(s) not attested: {missing_required}")

    executed = loaded_case_count > 0 and paired_claim_total > 0 and passed is True
    return ExecutionAttestation(
        suite=suite,
        subject_engine=DEFAULT_SUBJECT_ENGINE,
        oracle_engine=DEFAULT_ORACLE_ENGINE,
        stamped=True,
        executed=executed,
        case_count=loaded_case_count,
        comparison_count=paired_claim_total,
        error_count=error_count,
        engines=(DEFAULT_SUBJECT_ENGINE, DEFAULT_ORACLE_ENGINE),
        attested_outputs=frozenset(attested_comparisons),
        attested_record_pairs=paired_claim_total,
        outputs_complete=bool(attested_comparisons) and attested_comparisons == all_names,
        problems=tuple(problems),
    )


def build_attested_summary(
    *,
    scope: str,
    covered: int,
    unexplained_total: int,
    bridge_artifacts: int | None,
    evidence_sha256: str,
    local_encoding_open: int = 0,
    items_in_scope: int = 0,
    attested: bool = True,
    scope_complete: bool = True,
    producer: str = EXECUTION_SUMMARY_PRODUCER,
    attested_comparisons: Collection[str] = (),
) -> dict[str, Any]:
    """Construct an in-process producer-tagged conformance summary bound to an evidence digest.

    Note: file-based CLI ratchet gates (``conformance_attestation.py ratchet`` and
    ``validate.py --check-ratchet``) never trust self-declared summary files alone;
    they recompute metrics directly from an audited ``AtlasSourceFidelityReceipt`` or
    verify a supplied summary against its receipt via :func:`verify_summary_against_receipt`.
    """
    return {
        "schema": RATCHET_SUMMARY_SCHEMA,
        "producer": producer,
        "evidence_sha256": evidence_sha256,
        "scope": scope,
        "scope_complete": scope_complete,
        "covered": covered,
        "unexplained_total": unexplained_total,
        "local_encoding_open": local_encoding_open,
        "bridge_artifacts": bridge_artifacts,
        "items_in_scope": items_in_scope,
        "attested": attested,
        "attested_comparisons": sorted(attested_comparisons),
    }


def summarize_source_fidelity_receipt(
    receipt: Mapping[str, Any],
    *,
    scope: str = "atlas-source-fidelity",
    required_comparisons: Collection[str] = (),
    require_complete_scope: bool = True,
) -> dict[str, Any]:
    """Derive a monotonic-ratchet summary from an ``AtlasSourceFidelityReceipt``.

    Coverage is granted ONLY to exact ``coverage.constructionUnits`` entries
    backed by an eligible execution attestation (never falling back to an
    unverified ``exactUnitCount``). Scope completeness and uncovered counts are
    derived directly from the validated ledger and comparison ownership. Missing
    or malformed ``readingExceptions`` emit ``bridge_artifacts: None`` so ratchet
    checks fail closed.
    """
    attestation = attest_source_fidelity_receipt(
        receipt,
        required_comparisons=required_comparisons,
        require_complete_scope=require_complete_scope,
    )
    coverage = receipt.get("coverage") if isinstance(receipt.get("coverage"), Mapping) else {}
    raw_uncovered = coverage.get("uncoveredUnits") if isinstance(coverage.get("uncoveredUnits"), list) else []
    uncovered_strings = {item for item in raw_uncovered if isinstance(item, str) and item.strip()}

    attested_units: set[str] = set()
    comparison_names: set[str] = set()
    bridge_artifacts = 0
    bridge_inventory_complete = True
    comparisons = receipt.get("comparisons") if isinstance(receipt.get("comparisons"), list) else []
    if not comparisons:
        bridge_inventory_complete = False
    for comp in comparisons:
        if not isinstance(comp, Mapping):
            bridge_inventory_complete = False
            continue
        if isinstance(comp.get("name"), str) and comp["name"].strip():
            comparison_names.add(comp["name"])
        if "readingExceptions" not in comp or not isinstance(comp.get("readingExceptions"), list):
            bridge_inventory_complete = False
        else:
            bridge_artifacts += len(comp["readingExceptions"])
        if attestation.eligible and comp.get("name") in attestation.attested_outputs:
            for key in comp.get("releaseKeys") or ():
                if isinstance(key, str) and key.strip():
                    attested_units.add(key)

    ledger, ledger_problems = _parse_construction_units_ledger(coverage, scope)
    items_in_scope = len(ledger) if ledger else (strict_nonneg_int(coverage.get("constructionUnitCount")) or 0)
    non_exact_ledger_keys = (
        {key for key, unit_status in ledger.items() if unit_status != "exact"} if ledger is not None else set()
    )
    if not attestation.eligible or ledger is None or not ledger or ledger_problems:
        covered = 0
    else:
        exact_ledger_keys = {key for key, unit_status in ledger.items() if unit_status == "exact"}
        covered = len(attested_units & exact_ledger_keys)

    scope_complete, _ = _check_receipt_scope_completeness(
        receipt,
        ledger,
        scope,
        comparison_names=comparison_names,
        ledger_problems=ledger_problems,
    )

    pipeline_failures = 0
    model_findings = 0
    results = receipt.get("results") if isinstance(receipt.get("results"), list) else []
    for row in results:
        if not isinstance(row, Mapping):
            pipeline_failures += 1
            continue
        row_failures, _ = _capped_failure_info(row, str(row.get("check") or "<result>"))
        pipeline_failures += row_failures
        _, _, row_model_findings, _ = _capped_source_findings_info(row, str(row.get("check") or "<result>"))
        model_findings += row_model_findings

    effective_uncovered_count = len(non_exact_ledger_keys | uncovered_strings)
    unexplained_total = (
        pipeline_failures + effective_uncovered_count + (0 if attestation.eligible else len(attestation.problems))
    )
    return build_attested_summary(
        scope=scope,
        covered=covered,
        unexplained_total=unexplained_total,
        local_encoding_open=pipeline_failures + model_findings,
        bridge_artifacts=bridge_artifacts if bridge_inventory_complete else None,
        items_in_scope=items_in_scope,
        attested=attestation.eligible,
        scope_complete=scope_complete,
        producer=SOURCE_FIDELITY_SUMMARY_PRODUCER,
        evidence_sha256=_canonical_json_sha256(receipt),
        attested_comparisons=attestation.attested_outputs,
    )


def verify_summary_against_receipt(
    summary: Mapping[str, Any],
    receipt: Mapping[str, Any],
    *,
    scope: str | None = None,
    required_comparisons: Collection[str] = (),
    require_complete_scope: bool = True,
) -> list[str]:
    """Recompute receipt-derived metrics and reject any summary whose fields diverge from the receipt."""
    if not isinstance(summary, Mapping):
        return ["summary must be a JSON object"]
    if not isinstance(receipt, Mapping) or receipt.get("type") != SOURCE_FIDELITY_RECEIPT_TYPE:
        return [f"receipt must be an {SOURCE_FIDELITY_RECEIPT_TYPE!r} JSON object"]
    raw_scope = (
        scope
        or (summary.get("scope") if isinstance(summary.get("scope"), str) and summary["scope"].strip() else None)
        or "atlas-source-fidelity"
    )
    expected = summarize_source_fidelity_receipt(
        receipt,
        scope=raw_scope,
        required_comparisons=required_comparisons,
        require_complete_scope=require_complete_scope,
    )
    problems: list[str] = []
    for field_name in (
        "schema",
        "producer",
        "evidence_sha256",
        "scope",
        "scope_complete",
        "covered",
        "unexplained_total",
        "local_encoding_open",
        "bridge_artifacts",
        "items_in_scope",
        "attested",
        "attested_comparisons",
    ):
        actual = summary.get(field_name)
        want = expected.get(field_name)
        if type(actual) is not type(want) or actual != want:
            problems.append(
                f"[{raw_scope}] summary.{field_name}={actual!r} contradicts verified receipt-derived value {want!r}"
            )
    return problems


def _require_nonempty_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string, got {value!r}")
    return value.strip()


def _require_count(value: object, label: str) -> int:
    admitted = strict_nonneg_int(value)
    if admitted is None:
        raise ValueError(f"{label} must be a non-negative integer, got {value!r}")
    return admitted


def _parse_expected_comparisons(value: object, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"{label} must be a list of non-empty strings")
    return tuple(sorted(dict.fromkeys(item.strip() for item in value)))


def _summary_trust_problems(
    summary: Mapping[str, Any],
    scope: str,
    *,
    require_complete_scope: bool = True,
    trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
) -> list[str]:
    """Validate that a raw summary originates from a trusted attester bound to an evidence digest."""
    problems: list[str] = []
    if summary.get("attested") is not True:
        problems.append(
            f"[{scope}] RATCHET unattested: live summary must carry explicit `attested: true` "
            f"from non-waivable execution attestation (got {summary.get('attested')!r})."
        )
    producer = summary.get("producer")
    if not isinstance(producer, str) or producer not in trusted_producers:
        problems.append(
            f"[{scope}] RATCHET untrusted producer: raw summary `producer` must be one of "
            f"{sorted(trusted_producers)} (got {producer!r}); pass the audited receipt directly or "
            "emit the summary through a trusted RefSpec attester."
        )
    evidence_sha256 = summary.get("evidence_sha256")
    if not isinstance(evidence_sha256, str) or EVIDENCE_DIGEST_RE.fullmatch(evidence_sha256) is None:
        problems.append(
            f"[{scope}] RATCHET unbound summary: live summary requires `evidence_sha256` matching "
            f"'sha256:<64-hex>' binding it to an audited receipt/report (got {evidence_sha256!r})."
        )
    if require_complete_scope and summary.get("scope_complete") is not True:
        problems.append(
            f"[{scope}] RATCHET incomplete scope: full-scope ratchet requires `scope_complete: true` "
            f"(got {summary.get('scope_complete')!r}); scoped/partial audits cannot satisfy a full-scope baseline."
        )
    return problems


@dataclass(frozen=True, slots=True)
class RatchetInvariant:
    """Pinned monotonic floor and ceilings for one audited Atlas scope."""

    scope: str
    #: Attested coverage may only rise (FLOOR).
    covered_min: int
    #: Unexplained discrepancies/failures may only fall (CEILING).
    unexplained_max: int
    #: Explanatory/bridge-artifact bucket may only fall (MANDATORY CEILING).
    #: ``None`` means the row omits the ceiling; ``check_regressions`` refuses it.
    bridge_artifacts_max: int | None = None
    #: Open local-encoding gaps may only fall (CEILING).
    local_encoding_open_max: int = 0
    #: Recorded denominator for context (may grow as new sources enter scope).
    items_in_scope: int = 0
    #: Optional pinned comparison names that MUST be attested in this scope.
    expected_comparisons: tuple[str, ...] = ()
    #: Whether this scope requires an unscoped complete audit population.
    require_complete_scope: bool = True

    def to_row(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "scope": self.scope,
            "covered_min": self.covered_min,
            "unexplained_max": self.unexplained_max,
            "local_encoding_open_max": self.local_encoding_open_max,
            "bridge_artifacts_max": self.bridge_artifacts_max,
            "items_in_scope": self.items_in_scope,
        }
        if self.expected_comparisons:
            row["expected_comparisons"] = list(self.expected_comparisons)
        if not self.require_complete_scope:
            row["require_complete_scope"] = False
        return row

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> RatchetInvariant:
        if not isinstance(row, Mapping):
            raise ValueError(f"ratchet row must be an object, got {type(row).__name__}")
        raw_scope = row["scope"] if "scope" in row else row.get("jurisdiction")
        scope = _require_nonempty_str(raw_scope, "ratchet.scope")
        covered_min = _require_count(row.get("covered_min"), f"[{scope}] covered_min")
        unexplained_max = _require_count(row.get("unexplained_max"), f"[{scope}] unexplained_max")
        raw_local = (
            row["local_encoding_open_max"]
            if "local_encoding_open_max" in row
            else row.get("axiom_attributed_open_max", 0)
        )
        local_open_max = _require_count(raw_local, f"[{scope}] local_encoding_open_max")
        raw_items = row["items_in_scope"] if "items_in_scope" in row else row.get("policies_in_scope", 0)
        items_in_scope = _require_count(raw_items, f"[{scope}] items_in_scope")
        raw_bridge = row.get("bridge_artifacts_max")
        bridge_max = None if raw_bridge is None else _require_count(raw_bridge, f"[{scope}] bridge_artifacts_max")
        expected_comparisons = _parse_expected_comparisons(
            row.get("expected_comparisons"),
            f"[{scope}] expected_comparisons",
        )
        raw_complete = row.get("require_complete_scope", True)
        if not isinstance(raw_complete, bool):
            raise ValueError(f"[{scope}] require_complete_scope must be a boolean, got {raw_complete!r}")
        return cls(
            scope=scope,
            covered_min=covered_min,
            unexplained_max=unexplained_max,
            bridge_artifacts_max=bridge_max,
            local_encoding_open_max=local_open_max,
            items_in_scope=items_in_scope,
            expected_comparisons=expected_comparisons,
            require_complete_scope=raw_complete,
        )

    @classmethod
    def from_summary(
        cls,
        summary: Mapping[str, Any],
        *,
        require_complete_scope: bool = True,
        trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
    ) -> RatchetInvariant:
        """Pin a ratchet row at one scope's current verified scoreboard summary."""
        if not isinstance(summary, Mapping):
            raise ValueError(f"summary must be an object, got {type(summary).__name__}")
        raw_scope = summary["scope"] if "scope" in summary else summary.get("jurisdiction")
        scope = _require_nonempty_str(raw_scope, "summary.scope")
        trust_problems = _summary_trust_problems(
            summary,
            scope,
            require_complete_scope=require_complete_scope,
            trusted_producers=trusted_producers,
        )
        if trust_problems:
            raise ValueError("; ".join(trust_problems))
        covered = _require_count(summary.get("covered"), f"[{scope}] summary.covered")
        unexplained = _require_count(summary.get("unexplained_total"), f"[{scope}] summary.unexplained_total")
        if "bridge_artifacts" not in summary:
            raise ValueError(f"[{scope}] summary is missing required `bridge_artifacts` count")
        bridge = _require_count(summary.get("bridge_artifacts"), f"[{scope}] summary.bridge_artifacts")
        raw_local = (
            summary["local_encoding_open"]
            if "local_encoding_open" in summary
            else summary.get("axiom_attributed_open", 0)
        )
        local_open = _require_count(raw_local, f"[{scope}] summary.local_encoding_open")
        raw_items = summary["items_in_scope"] if "items_in_scope" in summary else summary.get("policies_in_scope", 0)
        items_in_scope = _require_count(raw_items, f"[{scope}] summary.items_in_scope")
        expected_comparisons = _parse_expected_comparisons(
            summary.get("attested_comparisons"),
            f"[{scope}] summary.attested_comparisons",
        )
        return cls(
            scope=scope,
            covered_min=covered,
            unexplained_max=unexplained,
            bridge_artifacts_max=bridge,
            local_encoding_open_max=local_open,
            items_in_scope=items_in_scope,
            expected_comparisons=expected_comparisons,
            require_complete_scope=require_complete_scope,
        )


def check_regressions(
    ratchet: RatchetInvariant,
    summary: Mapping[str, Any],
    *,
    trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
    receipt: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return actionable violations for every monotonic invariant that regressed or is unpinned."""
    violations: list[str] = []
    if not isinstance(summary, Mapping):
        return [f"[{ratchet.scope}] RATCHET invalid: live summary must be an object"]

    if receipt is not None:
        receipt_mismatches = verify_summary_against_receipt(
            summary,
            receipt,
            scope=ratchet.scope,
            require_complete_scope=ratchet.require_complete_scope,
        )
        violations.extend(f"[{ratchet.scope}] RATCHET unverified summary: {msg}" for msg in receipt_mismatches)

    violations.extend(
        _summary_trust_problems(
            summary,
            ratchet.scope,
            require_complete_scope=ratchet.require_complete_scope,
            trusted_producers=trusted_producers,
        )
    )

    if ratchet.expected_comparisons:
        raw_attested = summary.get("attested_comparisons")
        if not isinstance(raw_attested, list) or not all(isinstance(item, str) for item in raw_attested):
            violations.append(
                f"[{ratchet.scope}] RATCHET invalid: live summary must list `attested_comparisons` "
                f"to satisfy pinned scope population {list(ratchet.expected_comparisons)}."
            )
        else:
            missing = sorted(set(ratchet.expected_comparisons) - set(raw_attested))
            if missing:
                violations.append(
                    f"[{ratchet.scope}] RATCHET incomplete population: pinned comparison(s) missing from "
                    f"attested_comparisons: {missing}."
                )

    covered = strict_nonneg_int(summary.get("covered"))
    if covered is None:
        violations.append(
            f"[{ratchet.scope}] RATCHET invalid: live summary `covered` must be a non-negative integer "
            f"(got {summary.get('covered')!r})."
        )
    elif covered < ratchet.covered_min:
        violations.append(
            f"[{ratchet.scope}] RATCHET regressed: `covered` fell from {ratchet.covered_min} to "
            f"{covered}. Coverage may only rise — restore the lost attested audit/suite before re-pinning."
        )

    unexplained = strict_nonneg_int(summary.get("unexplained_total"))
    if unexplained is None:
        violations.append(
            f"[{ratchet.scope}] RATCHET invalid: live summary `unexplained_total` must be a non-negative integer "
            f"(got {summary.get('unexplained_total')!r})."
        )
    elif unexplained > ratchet.unexplained_max:
        violations.append(
            f"[{ratchet.scope}] RATCHET regressed: `unexplained_total` rose from {ratchet.unexplained_max} to "
            f"{unexplained}. Unexplained failures/mismatches may only fall."
        )

    raw_local = (
        summary["local_encoding_open"]
        if "local_encoding_open" in summary
        else summary.get("axiom_attributed_open", 0)
    )
    local_open = strict_nonneg_int(raw_local)
    if local_open is None:
        violations.append(
            f"[{ratchet.scope}] RATCHET invalid: live summary `local_encoding_open` must be a non-negative integer "
            f"(got {raw_local!r})."
        )
    elif local_open > ratchet.local_encoding_open_max:
        violations.append(
            f"[{ratchet.scope}] RATCHET regressed: `local_encoding_open` rose from "
            f"{ratchet.local_encoding_open_max} to {local_open}. Open local encoding gaps may only fall."
        )

    if ratchet.bridge_artifacts_max is None:
        violations.append(
            f"[{ratchet.scope}] RATCHET incomplete: no `bridge_artifacts_max` ceiling is pinned. "
            "An explanatory bucket does not block conformance on its own, so omitting its ceiling "
            "allows unbounded residuals to hide silently. Pin `bridge_artifacts_max` before checking."
        )
    elif "bridge_artifacts" not in summary:
        violations.append(
            f"[{ratchet.scope}] RATCHET invalid: live summary is missing required `bridge_artifacts` count."
        )
    else:
        bridge = strict_nonneg_int(summary.get("bridge_artifacts"))
        if bridge is None:
            violations.append(
                f"[{ratchet.scope}] RATCHET invalid: live summary `bridge_artifacts` must be a non-negative integer "
                f"(got {summary.get('bridge_artifacts')!r})."
            )
        elif bridge > ratchet.bridge_artifacts_max:
            violations.append(
                f"[{ratchet.scope}] RATCHET regressed: `bridge_artifacts` rose from "
                f"{ratchet.bridge_artifacts_max} to {bridge}. Explanatory/bridge-artifact buckets may only fall — "
                "repair the bridge or reduce residuals rather than raising the ceiling."
            )

    return violations


def _merge_ratchet(existing: RatchetInvariant, candidate: RatchetInvariant) -> RatchetInvariant:
    if candidate.scope != existing.scope:
        raise ValueError(f"cannot tighten ratchet for {existing.scope!r} with summary for {candidate.scope!r}")
    assert candidate.bridge_artifacts_max is not None
    expected_comparisons = tuple(sorted(set(existing.expected_comparisons) | set(candidate.expected_comparisons)))
    return RatchetInvariant(
        scope=existing.scope,
        covered_min=max(existing.covered_min, candidate.covered_min),
        unexplained_max=min(existing.unexplained_max, candidate.unexplained_max),
        local_encoding_open_max=min(existing.local_encoding_open_max, candidate.local_encoding_open_max),
        bridge_artifacts_max=(
            candidate.bridge_artifacts_max
            if existing.bridge_artifacts_max is None
            else min(existing.bridge_artifacts_max, candidate.bridge_artifacts_max)
        ),
        items_in_scope=candidate.items_in_scope,
        expected_comparisons=expected_comparisons,
        require_complete_scope=existing.require_complete_scope,
    )


def tighten_ratchet(
    existing: RatchetInvariant,
    summary: Mapping[str, Any],
    *,
    trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
) -> RatchetInvariant:
    """Return a ratchet monotonically tightened toward ``summary`` (never loosened)."""
    candidate = RatchetInvariant.from_summary(
        summary,
        require_complete_scope=existing.require_complete_scope,
        trusted_producers=trusted_producers,
    )
    return _merge_ratchet(existing, candidate)


def _normalize_summaries(
    summaries: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
) -> dict[str, Mapping[str, Any]]:
    if isinstance(summaries, Mapping):
        if "scope" in summaries or "jurisdiction" in summaries:
            scope = _require_nonempty_str(
                summaries["scope"] if "scope" in summaries else summaries.get("jurisdiction"),
                "summary.scope",
            )
            return {scope: summaries}
        if "scopes" in summaries and isinstance(summaries["scopes"], list):
            summaries = summaries["scopes"]
        else:
            out: dict[str, Mapping[str, Any]] = {}
            for key, value in summaries.items():
                if not isinstance(value, Mapping):
                    raise ValueError(f"summary for {key!r} must be an object")
                out[_require_nonempty_str(key, "summary key")] = {"scope": key, **value}
            return out
    out = {}
    for idx, row in enumerate(summaries):
        if not isinstance(row, Mapping):
            raise ValueError(f"summaries[{idx}] must be an object")
        raw_scope = row["scope"] if "scope" in row else row.get("jurisdiction")
        scope = _require_nonempty_str(raw_scope, f"summaries[{idx}].scope")
        if scope in out:
            raise ValueError(f"duplicate live summary scope {scope!r}")
        out[scope] = row
    return out


def parse_ratchet_document(document: Mapping[str, Any]) -> dict[str, RatchetInvariant]:
    """Validate and parse a ratchet JSON document into ``{scope: RatchetInvariant}``."""
    if not isinstance(document, Mapping):
        raise ValueError("ratchet document must be a JSON object")
    schema = document.get("schema")
    if schema != RATCHET_SCHEMA:
        raise ValueError(f"expected ratchet schema {RATCHET_SCHEMA!r}, got {schema!r}")
    rows = document.get("ratchets")
    if not isinstance(rows, list):
        raise ValueError("ratchet document `ratchets` must be a list")
    ratchets: dict[str, RatchetInvariant] = {}
    for row in rows:
        inv = RatchetInvariant.from_row(row)
        if inv.scope in ratchets:
            raise ValueError(f"duplicate ratchet row for scope {inv.scope!r}")
        ratchets[inv.scope] = inv
    return ratchets


def check_ratchet_document(
    document: Mapping[str, Any],
    summaries: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
    *,
    trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
    receipts: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    """Check all live scope summaries against a pinned ratchet document (fail closed)."""
    try:
        ratchets = parse_ratchet_document(document)
    except ValueError as exc:
        return [f"RATCHET invalid: {exc}"]
    if not ratchets:
        return ["RATCHET empty: ratchet document pins zero scopes"]
    try:
        live = _normalize_summaries(summaries)
    except ValueError as exc:
        return [f"RATCHET invalid: {exc}"]

    violations: list[str] = []
    for vanished in sorted(set(ratchets) - set(live)):
        violations.append(
            f"[{vanished}] RATCHET vanished: pinned scope has no live summary row; "
            "retiring a scope requires explicitly deleting its ratchet row."
        )
    for scope in sorted(live):
        ratchet = ratchets.get(scope)
        if ratchet is None:
            violations.append(
                f"[{scope}] RATCHET missing: live scope is not pinned in the ratchet document."
            )
            continue
        scope_receipt = receipts.get(scope) if receipts is not None else None
        if receipts is not None and scope_receipt is None:
            violations.append(
                f"[{scope}] RATCHET unverified summary: missing audited receipt for scope {scope!r}."
            )
        violations.extend(
            check_regressions(
                ratchet,
                live[scope],
                trusted_producers=trusted_producers,
                receipt=scope_receipt,
            )
        )
    return violations


def build_ratchet_document(
    ratchets: Mapping[str, RatchetInvariant],
) -> dict[str, Any]:
    return {
        "schema": RATCHET_SCHEMA,
        "ratchets": [ratchets[scope].to_row() for scope in sorted(ratchets)],
    }


def tighten_ratchet_document(
    existing_document: Mapping[str, Any] | None,
    summaries: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
    *,
    init_only: bool = False,
    trusted_producers: Collection[str] = TRUSTED_SUMMARY_PRODUCERS,
) -> dict[str, Any]:
    """Seed or monotonically tighten a ratchet document from live summaries (parsing each summary once)."""
    live = _normalize_summaries(summaries)
    ratchets = parse_ratchet_document(existing_document) if existing_document is not None else {}
    vanished = sorted(set(ratchets) - set(live))
    if vanished:
        raise ValueError(f"pinned scope(s) vanished from live summaries: {vanished}")
    updated: dict[str, RatchetInvariant] = dict(ratchets)
    for scope, summary in sorted(live.items()):
        existing_row = updated.get(scope)
        require_complete = existing_row.require_complete_scope if existing_row is not None else True
        candidate = RatchetInvariant.from_summary(
            summary,
            require_complete_scope=require_complete,
            trusted_producers=trusted_producers,
        )
        if existing_row is None:
            updated[scope] = candidate
        elif not init_only:
            updated[scope] = _merge_ratchet(existing_row, candidate)
    return build_ratchet_document(updated)


def serialize_ratchet_document(document: Mapping[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=False, ensure_ascii=False) + "\n"


def _resolve_cli_ratchet_summary(
    *,
    receipt_path: Path | None,
    summary_path: Path | None,
    scope: str,
) -> dict[str, Any]:
    """Derive or verify ratchet summary metrics strictly from an audited receipt (fail closed)."""
    if receipt_path is None and summary_path is None:
        raise ValueError("ratchet requires --receipt <AtlasSourceFidelityReceipt.json> (or --summary paired with --receipt)")
    if receipt_path is not None:
        receipt_payload = load_strict_json(receipt_path)
        if not isinstance(receipt_payload, Mapping) or receipt_payload.get("type") != SOURCE_FIDELITY_RECEIPT_TYPE:
            raise ValueError(f"--receipt must be an {SOURCE_FIDELITY_RECEIPT_TYPE!r} JSON object")
        if summary_path is not None:
            summary_payload = load_strict_json(summary_path)
            mismatches = verify_summary_against_receipt(summary_payload, receipt_payload, scope=scope)
            if mismatches:
                raise ValueError("; ".join(mismatches))
        return summarize_source_fidelity_receipt(receipt_payload, scope=scope)
    assert summary_path is not None
    summary_payload = load_strict_json(summary_path)
    if isinstance(summary_payload, Mapping) and summary_payload.get("type") == SOURCE_FIDELITY_RECEIPT_TYPE:
        return summarize_source_fidelity_receipt(summary_payload, scope=scope)
    raise ValueError(
        "raw summary JSON cannot self-attest at file-based ratchet gates: pass an "
        f"{SOURCE_FIDELITY_RECEIPT_TYPE} JSON directly via --receipt (or pair --summary with --receipt "
        "for metric verification)"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    attest_p = subparsers.add_parser("attest", help="Verify non-waivable execution attestation on a report JSON.")
    attest_p.add_argument("--report", type=Path, required=True)
    attest_p.add_argument("--subject-engine", default=DEFAULT_SUBJECT_ENGINE)
    attest_p.add_argument("--oracle", default=DEFAULT_ORACLE_ENGINE)
    attest_p.add_argument("--expected-output", action="append", default=[])
    attest_p.add_argument("--allow-str-values", action="store_true")

    fidelity_p = subparsers.add_parser(
        "attest-fidelity",
        help="Verify non-waivable execution attestation on an AtlasSourceFidelityReceipt JSON.",
    )
    fidelity_p.add_argument("--receipt", type=Path, required=True)
    fidelity_p.add_argument("--required-comparison", action="append", default=[])

    ratchet_p = subparsers.add_parser("ratchet", help="Check or monotonically tighten a conformance ratchet JSON.")
    ratchet_p.add_argument("--ratchet", type=Path, required=True)
    ratchet_p.add_argument(
        "--receipt",
        type=Path,
        default=None,
        help="Audited AtlasSourceFidelityReceipt JSON from which metrics are derived/verified.",
    )
    ratchet_p.add_argument(
        "--summary",
        type=Path,
        default=None,
        help="AtlasSourceFidelityReceipt JSON, or summary JSON paired with --receipt for metric verification.",
    )
    ratchet_p.add_argument("--scope", default="atlas-source-fidelity")
    mode = ratchet_p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Fail closed on any regression or missing ceiling.")
    mode.add_argument("--init", action="store_true", help="Seed missing scopes without loosening existing rows.")
    mode.add_argument("--tighten", action="store_true", help="Monotonically tighten pinned scopes from receipt.")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "attest":
            payload = load_strict_json(args.report)
            result = attest_execution(
                payload,
                oracle=args.oracle,
                subject_engine=args.subject_engine,
                expected_outputs=args.expected_output,
                allow_str_values=args.allow_str_values,
            )
            print(json.dumps(result.to_dict(), sort_keys=True))
            return 0 if result.eligible else 1
        if args.command == "attest-fidelity":
            payload = load_strict_json(args.receipt)
            result = attest_source_fidelity_receipt(
                payload,
                required_comparisons=args.required_comparison,
            )
            print(json.dumps(result.to_dict(), sort_keys=True))
            return 0 if result.eligible else 1
        summary = _resolve_cli_ratchet_summary(
            receipt_path=args.receipt,
            summary_path=args.summary,
            scope=args.scope,
        )
        if args.check:
            doc = load_strict_json(args.ratchet)
            violations = check_ratchet_document(doc, summary)
            print(json.dumps({"passed": not violations, "violations": violations}, sort_keys=True))
            return 0 if not violations else 1
        existing = load_strict_json(args.ratchet) if args.ratchet.is_file() else None
        updated = tighten_ratchet_document(existing, summary, init_only=args.init)
        args.ratchet.parent.mkdir(parents=True, exist_ok=True)
        args.ratchet.write_text(serialize_ratchet_document(updated), encoding="utf-8")
        print(json.dumps(updated, sort_keys=True))
        return 0
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
