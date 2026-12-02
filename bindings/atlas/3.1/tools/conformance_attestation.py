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
import json
import math
import sys
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from numbers import Number
from pathlib import Path
from typing import Any

EXECUTION_ATTESTATION_SCHEMA = "refspec.atlas.execution_attestation.v1"
RATCHET_SCHEMA = "refspec.atlas.conformance_ratchet.v1"
DEFAULT_SUBJECT_ENGINE = "atlas"
DEFAULT_ORACLE_ENGINE = "publisher"
SOURCE_FIDELITY_RECEIPT_TYPE = "AtlasSourceFidelityReceipt"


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
    source_id: str | None = None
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
        return not self.problems

    @property
    def outputs_recorded(self) -> bool:
        return bool(self.attested_outputs)

    def binds(self, expected_outputs: Collection[str]) -> bool:
        return bool(self.attested_outputs & set(expected_outputs))

    def binds_all(self, expected_outputs: Collection[str]) -> bool:
        expected = set(expected_outputs)
        return bool(expected) and expected <= self.attested_outputs

    def binding_gap(self, expected_outputs: Collection[str]) -> str | None:
        if self.binds(expected_outputs):
            return None
        if self.outputs_complete:
            return "compared_surface_differs"
        return "oracle_variable_not_recorded"

    def covers(self, expected_outputs: Collection[str] = ()) -> bool:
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
        return self._output_types.get((engine, output))


def strict_nonneg_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def valid_record_id(record_id: object) -> bool:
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


def _missing_side(row: Mapping[str, Any], side: str | None) -> bool:
    if row.get("kind") == "missing_both" or (side is not None and row.get("kind") == f"missing_{side}"):
        return True
    return any(
        isinstance(row.get(key), int) and not isinstance(row.get(key), bool) and row[key] > 0
        for key in (f"missing_{side}_count", "missing_both_count")
    )


def _record_id_of(row: Mapping[str, Any]) -> object:
    return row.get("case_id") if "case_id" in row else row.get("record_id")


def _variable_of(row: Mapping[str, Any]) -> str | None:
    value = row.get("variable") if "variable" in row else row.get("output")
    return value if isinstance(value, str) and value.strip() else None


def _names_missing(missing: object, output: str) -> bool:
    if isinstance(missing, Mapping):
        return bool(missing.get(output))
    if isinstance(missing, str):
        return missing == output
    return isinstance(missing, (list, tuple, set, frozenset)) and output in missing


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
    if not isinstance(kind, str) or not kind:
        return None
    tol_num = _amount(tolerance)
    rel_num = _amount(relative_tolerance)
    if tol_num is None or tol_num < 0 or rel_num is None or rel_num < 0:
        return None
    return kind, tol_num, rel_num


def scalar_verdict(concept_decl: Mapping[str, Any] | None, left: object, right: object) -> bool | None:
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
    return bool(left) == bool(right)


def _scalar_row_valid(row: Mapping[str, Any], matched: bool, concept_decl: Mapping[str, Any] | None) -> bool:
    left, right = row.get("left"), row.get("right")
    difference = row.get("difference")
    if concept_decl is None:
        same = left is not None and right is not None and _values_agree(left, right)
        if matched is not same and (matched or same):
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


def _scored_member_valid(row: Mapping[str, Any], matched: bool) -> bool:
    tolerance = row.get("tolerance", 0)
    relative_tolerance = row.get("relative_tolerance", 0)
    if (
        _contradiction(row)
        or ("matches" in row and row["matches"] is not matched)
        or not is_valid_observed_value(row.get("difference"), allow_bool=False)
        or not is_valid_observed_value(row.get("left"), allow_bool=False)
        or not is_valid_observed_value(row.get("right"), allow_bool=False)
    ):
        return False
    tol_num = _amount(tolerance)
    rel_num = _amount(relative_tolerance)
    left_num = _amount(row.get("left"))
    right_num = _amount(row.get("right"))
    diff_num = _amount(row.get("difference"))
    if tol_num is None or tol_num < 0 or rel_num is None or rel_num < 0:
        return False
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
    row.update(case_id=record_id, engine=engine, concept=concept, variable=output, value=value)
    return row


def _case_concepts(case: Mapping[str, Any]) -> set[str]:
    if isinstance(case.get("concept"), str) and case["concept"].strip():
        return {case["concept"]}
    return {
        row["concept"]
        for row in [*(case.get("matches") or []), *(case.get("mismatches") or [])]
        if isinstance(row, Mapping) and isinstance(row.get("concept"), str) and row["concept"].strip()
    }


def _count_covers(count: object, retained: int) -> bool:
    admitted = strict_nonneg_int(count)
    return admitted is not None and admitted >= retained


class OutputEvidence:
    """Indexes returned values and verdicts for one report in O(N) time."""

    def __init__(self, report: Mapping[str, Any], *, subject_engine: str = DEFAULT_SUBJECT_ENGINE) -> None:
        self.report = report
        self.subject_engine = subject_engine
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
        self.comparisons_by_engine_concept: dict[
            tuple[str, str], list[tuple[object, Mapping[str, Any], str]]
        ] = defaultdict(list)
        self.top_mismatches_by_engine_concept: dict[
            tuple[str, str], list[tuple[object, Mapping[str, Any], str]]
        ] = defaultdict(list)
        self.mismatches_by_case_concept: dict[tuple[object, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.explicit_comparisons_by_case_output: dict[
            tuple[str, str, object], list[tuple[Mapping[str, Any], str | None]]
        ] = defaultdict(list)
        self.scored_members: dict[tuple[str, str, object], list[tuple[Mapping[str, Any], bool]]] = defaultdict(list)
        self.aggregates_by_concept: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        self.grid_cases_by_engine_concept: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.sides_by_engine: dict[str, set[str]] = defaultdict(set)
        self._returned_rows: dict[tuple[str, str, str, frozenset[str]], list[dict[str, Any]]] = {}
        self._returned_by_case: dict[tuple[str, str, str, frozenset[str]], dict[object, list[dict[str, Any]]]] = {}

        engines = report.get("engines")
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

        compared_concepts = {
            row["concept"]
            for row in report.get("aggregates") or []
            if isinstance(row, Mapping)
            and isinstance(row.get("concept"), str)
            and row["concept"].strip()
            and (strict_nonneg_int(row.get("comparison_count")) or 0) > 0
        }
        if not compared_concepts and isinstance(report.get("concept"), str) and report["concept"].strip():
            compared_concepts.add(report["concept"])
        sole_concept = next(iter(compared_concepts)) if len(compared_concepts) == 1 else None
        self.compared_concepts = compared_concepts

        for row in report.get("observed_outputs") or []:
            if not isinstance(row, Mapping):
                continue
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

        raw_cases = report.get("cases") if "cases" in report else report.get("records")
        for case in raw_cases or []:
            if not isinstance(case, Mapping):
                continue
            record_id = _record_id_of(case)
            retained = [
                (True, row) for row in case.get("matches") or [] if _actual_comparison(row, grid_engines)
            ] + [
                (False, row) for row in case.get("mismatches") or [] if _actual_comparison(row, grid_engines)
            ]
            self.actual_comparisons.extend((record_id, row) for _, row in retained if isinstance(row, Mapping))
            if not valid_record_id(record_id):
                continue
            self.cases_by_id[record_id].append(case)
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
                    if variable is not None:
                        self.scored_members[(row_concept, variable, record_id)].append((row, matched))
                for side in ("left", "right"):
                    engine = case.get(f"{side}_engine", self.engines.get(side))
                    if isinstance(engine, str) and engine.strip() and variable is not None:
                        self.explicit_comparisons_by_case_output[(engine, variable, record_id)].append((row, side))
                    if isinstance(engine, str) and engine.strip() and isinstance(row_concept, str) and side in row:
                        self.comparisons_by_engine_concept[(engine, row_concept)].append((record_id, row, side))

        if len(grid_engines) == 2 and subject_engine in grid_engines:
            for engine in grid_engines:
                if not self.sides_by_engine.get(engine):
                    self.sides_by_engine[engine].add("left" if engine == subject_engine else "right")

        for record_id, cases in self.cases_by_id.items():
            for case in cases:
                for row in [*(case.get("matches") or []), *(case.get("mismatches") or [])]:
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
                            self.comparisons_by_engine_concept[(engine, row_concept)].append((record_id, row, side))

        for row in report.get("mismatches") or []:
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
                if variable is not None:
                    self.scored_members[(row_concept, variable, record_id)].append((row, False))
            for engine in grid_engines:
                side = self.side_for_engine(engine)
                value_key = engine if engine in row else side
                if variable is not None:
                    self.explicit_comparisons_by_case_output[(engine, variable, record_id)].append((row, value_key))
                if isinstance(row_concept, str) and value_key and value_key in row:
                    self.top_mismatches_by_engine_concept[(engine, row_concept)].append((record_id, row, value_key))

        for row in report.get("aggregates") or []:
            if isinstance(row, Mapping) and isinstance(row.get("concept"), str) and row["concept"].strip():
                self.aggregates_by_concept[row["concept"]].append(row)

        stamp = report.get("attestation")
        raw_summary = report.get("summary")
        summary: Mapping[str, Any] = raw_summary if isinstance(raw_summary, Mapping) else {}
        self.contradicted_scalar_comparisons: set[tuple[object, str]] = set()
        self.scalar_verdicts_reconciled = True
        self._reconcile_scalar_verdicts(report, summary)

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
            (stamp is None or (isinstance(stamp, Mapping) and stamp.get("executed", True) is True and not _contradiction(stamp)))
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

    def _reconcile_scalar_verdicts(self, report: Mapping[str, Any], summary: Mapping[str, Any]) -> None:
        declared: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in report.get("concepts") or []:
            if isinstance(row, Mapping) and isinstance(row.get("id"), str) and row["id"].strip():
                declared[row["id"]].append(row)
        authorities = {
            concept: rows[0]
            for concept, rows in declared.items()
            if len(rows) == 1 and _authority(rows[0]) is not None
        }
        retained: list[tuple[object, Mapping[str, Any], bool]] = [
            (record_id, row, matched)
            for record_id, cases in self.cases_by_id.items()
            for case in cases
            for matched, key in ((True, "matches"), (False, "mismatches"))
            for row in case.get(key) or []
            if isinstance(row, Mapping)
        ] + [
            (_record_id_of(row), row, False)
            for row in report.get("mismatches") or []
            if isinstance(row, Mapping) and valid_record_id(_record_id_of(row))
        ]
        verdicts: dict[tuple[object, str], set[bool]] = defaultdict(set)
        for record_id, row, matched in retained:
            if (
                _variable_of(row) is not None
                or not isinstance(row.get("concept"), str)
                or not ("left" in row or "right" in row)
            ):
                continue
            identity = (record_id, row["concept"])
            verdicts[identity].add(matched)
            if not _scalar_row_valid(row, matched, authorities.get(row["concept"])):
                self.contradicted_scalar_comparisons.add(identity)
        for identity, retained_verdicts in verdicts.items():
            if len(retained_verdicts) > 1:
                self.contradicted_scalar_comparisons.add(identity)
        member_verdicts = [{matched for _, matched in rows} for rows in self.scored_members.values()]
        mismatches = sum(False in found for found in (*verdicts.values(), *member_verdicts))
        matches = sum(found == {True} for found in (*verdicts.values(), *member_verdicts))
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
        key = (engine, concept, output, frozenset(targets))
        if key in self._returned_rows:
            return self._returned_rows[key]
        collected = list(self.observed_by_output.get((engine, concept, output), ()))
        scalar = set(targets) == {output}
        for case in self.grid_cases_by_engine_concept.get((engine, concept), ()):
            record_id = _record_id_of(case)
            components = case.get(f"{engine}_components")
            if isinstance(components, Mapping) and output in targets and output in components:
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
        comparisons = self.comparisons_by_engine_concept.get((engine, concept), ())
        top_mismatches = self.top_mismatches_by_engine_concept.get((engine, concept), ())
        for record_id, row, side in (*comparisons, *top_mismatches):
            named = _variable_of(row)
            if (named == output or scalar) and (named is None or named == output):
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

    def rows_for_case(
        self,
        *,
        record_id: object,
        engine: str,
        concept: str,
        output: str,
        targets: Collection[str] = (),
    ) -> Sequence[dict[str, Any]]:
        self.rows(engine=engine, concept=concept, output=output, targets=targets)
        return self._returned_by_case[(engine, concept, output, frozenset(targets))].get(record_id, ())

    def scored_member_cases(self, concept: str, output: str) -> set[object]:
        mismatches = sum(any(not matched for _, matched in rows) for rows in self.scored_members.values())
        retained = (self.report.get("summary") or {}).get("mismatch_count", 0)
        admitted = strict_nonneg_int(retained)
        if admitted is None or admitted < mismatches:
            return set()
        return {
            record_id
            for (row_concept, variable, record_id), rows in self.scored_members.items()
            if row_concept == concept
            and variable == output
            and all(_scored_member_valid(row, matched) for row, matched in rows)
        }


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
    evidence = evidence if evidence is not None else OutputEvidence(report)
    if evidence.report is not report:
        raise ValueError("OutputEvidence belongs to another report")
    if not evidence.execution_valid or not valid_record_id(record_id):
        return False
    if record_id in evidence.unreconciled_cases:
        return False
    if not evidence.scalar_verdicts_reconciled or (record_id, concept) in evidence.contradicted_scalar_comparisons:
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
        missing = case.get("missing_outputs")
        if isinstance(missing, Mapping) and _names_missing(missing.get(engine), output):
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

    scalar = set(targets) == {output}
    for case, row in evidence.comparisons_by_case_concept.get((record_id, concept), ()):
        if _comparison_stopped(row):
            return False
        named = _variable_of(row)
        if named is not None and named != output:
            if scalar and engine != evidence.subject_engine:
                return False
            continue
        if named == output and _contradiction(row):
            return False
        if not scalar:
            continue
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

    for row in evidence.mismatches_by_case_concept.get((record_id, concept), ()):
        if _comparison_stopped(row):
            return False
        named = _variable_of(row)
        if named is not None and named != output:
            if scalar and engine != evidence.subject_engine:
                return False
            continue
        if named == output and _contradiction(row):
            return False
        if scalar and _missing_side(row, side):
            return False
        if scalar and side and side in row and (
            not is_valid_observed_value(row[side], declared_type=declared_type, allow_str=allow_str)
            or not _values_agree(row[side], value)
            or _contradiction(row)
        ):
            return False

    if scalar:
        for row in evidence.aggregates_by_concept.get(concept, ()):
            compared = strict_nonneg_int(row.get("comparison_count"))
            if compared is None or compared <= 0:
                continue
            for key in (f"missing_{side}_count", f"missing_{engine}_count", "missing_both_count"):
                missing_count = strict_nonneg_int(row.get(key))
                if missing_count is not None and missing_count >= compared:
                    return False
    return True


def _targets(
    report: Mapping[str, Any],
    engine: str,
    concept: str,
    resolver: TargetResolver,
    value_evidence: OutputEvidence,
) -> frozenset[str]:
    declarations: list[frozenset[str]] = []
    output_bindings = report.get("output_bindings")
    concept_bindings = output_bindings.get(concept) if isinstance(output_bindings, Mapping) else None
    if isinstance(concept_bindings, Mapping) and engine in concept_bindings:
        declarations.append(_as_names(concept_bindings[engine]))
    engine_bindings = report.get("engine_bindings")
    recorded_engine = engine_bindings.get(engine) if isinstance(engine_bindings, Mapping) else None
    global_binding = (
        report.get("concept") in {None, concept} or report.get("concept") not in value_evidence.compared_concepts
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
                return frozenset()
        return targets if all(targets <= names for names in declarations[1:]) else frozenset()
    resolved = resolver.resolve(concept, engine)
    if resolved:
        return resolved
    recorded_vars = {
        variable
        for row in report.get("observed_outputs") or []
        if isinstance(row, Mapping)
        and row.get("engine") == engine
        and row.get("concept") == concept
        and (variable := _variable_of(row)) is not None
    }
    if recorded_vars:
        return frozenset(recorded_vars)
    if concept in value_evidence.compared_concepts:
        return frozenset({concept})
    return frozenset()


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
    return {
        row["case_id"]
        for row in value_evidence.rows(engine=engine, concept=concept, output=output, targets=targets)
        if observed_output_value(
            report,
            record_id=row["case_id"],
            output=output,
            value=row.get("value"),
            engine=engine,
            concept=concept,
            targets=targets,
            declared_type=resolver.output_type(output, engine),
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
    oracle_targets = _targets(report, oracle_engine, concept, resolver, value_evidence)
    subject_targets = _targets(report, subject_engine, concept, resolver, value_evidence)
    if output in subject_targets:
        subject_output = output
    elif len(oracle_targets) == 1 and len(subject_targets) == 1:
        subject_output = next(iter(subject_targets))
    else:
        return set()
    if (
        value_evidence.side_for_engine(subject_engine) is None
        or value_evidence.side_for_engine(oracle_engine) is None
    ):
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
        if isinstance(raw_errors, list):
            counts.append(len(raw_errors))
        else:
            problems.append("report.errors must be a list when present")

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

    raw_cases = report.get("cases") if "cases" in report else report.get("records")
    case_errors = 0
    if isinstance(raw_cases, list):
        for case in raw_cases:
            if not isinstance(case, Mapping):
                continue
            case_errors += len(case.get("left_errors") or []) + len(case.get("right_errors") or [])
            if case.get("error"):
                case_errors += 1
            if isinstance(case.get("errors"), list):
                case_errors += len(case["errors"])
            elif case.get("errors"):
                case_errors += 1
    counts.append(case_errors)
    return max(counts, default=0), problems


def _identity_problems(
    report: Mapping[str, Any],
    oracle: OracleIdentity,
    suite: str,
) -> tuple[list[str], str | None]:
    provenance = (report.get("provenance") or {}).get("oracle") if isinstance(report.get("provenance"), Mapping) else None
    if not isinstance(provenance, Mapping) or not provenance:
        return [], None
    problems: list[str] = []
    drift: str | None = None
    recorded_source = provenance.get("source_id") or provenance.get("model") or provenance.get("system")
    if oracle.source_id and recorded_source and str(recorded_source) != oracle.source_id:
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
            problems.append(f"attestation {key}={stamp.get(key)!r} contradicts the report body ({body_value})")
    engines = _engine_names(report)
    if "engines" in stamp and _engine_names(stamp) != engines:
        problems.append("attestation engines contradict the report body")

    aggregate_counts = {
        row["concept"]: strict_nonneg_int(row.get("comparison_count")) or 0
        for row in report.get("aggregates") or []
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
    if not value_evidence.execution_valid:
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

    concepts: set[str] = {
        row["concept"]
        for row in report.get("aggregates") or []
        if isinstance(row, Mapping)
        and isinstance(row.get("concept"), str)
        and row["concept"].strip()
        and (strict_nonneg_int(row.get("comparison_count")) or 0) > 0
    }
    raw_summary = report.get("summary")
    summary_comp = strict_nonneg_int(raw_summary.get("comparison_count")) if isinstance(raw_summary, Mapping) else None
    top_comp = strict_nonneg_int(report.get("comparison_count"))
    if (summary_comp or top_comp or 0) > 0 and isinstance(report.get("concept"), str) and report["concept"].strip():
        concepts.add(report["concept"])
    if not concepts:
        for _, row in value_evidence.actual_comparisons:
            if isinstance(row.get("concept"), str) and row["concept"].strip():
                concepts.add(row["concept"])
        for row in report.get("observed_outputs") or []:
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

    engines = _engine_names(report)
    executed = True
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

    if subject_engine not in engines:
        problems.append(f"{suite}: engines {sorted(engines)} do not include subject engine {subject_engine!r}")
    if oracle_engine not in engines:
        problems.append(f"{suite}: engines {sorted(engines)} do not include declared oracle {oracle_engine!r}")
    if len(engines) < 2:
        problems.append(f"{suite}: engines {sorted(engines)} name fewer than two distinct engines")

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


def _capped_failure_total(result_row: Mapping[str, Any]) -> int:
    failures = result_row.get("failures")
    if isinstance(failures, Mapping):
        total = strict_nonneg_int(failures.get("totalCount"))
        items = failures.get("items")
        item_len = len(items) if isinstance(items, list) else 0
        if total is None:
            return max(1, item_len)
        return max(total, item_len)
    if isinstance(failures, list):
        return len(failures)
    return 1 if failures else 0


def _capped_source_findings(result_row: Mapping[str, Any]) -> tuple[int, list[Mapping[str, Any]]]:
    raw = result_row.get("sourceFindings")
    if isinstance(raw, Mapping):
        items = [row for row in raw.get("items") or [] if isinstance(row, Mapping)]
        total = strict_nonneg_int(raw.get("totalCount"))
        return max(total or 0, len(items)), items
    if isinstance(raw, list):
        items = [row for row in raw if isinstance(row, Mapping)]
        return len(items), items
    return 0, []


def attest_source_fidelity_receipt(
    receipt: Mapping[str, Any],
    *,
    required_comparisons: Collection[str] = (),
) -> ExecutionAttestation:
    """Attest an ``AtlasSourceFidelityReceipt`` offline."""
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

    results = receipt.get("results")
    error_count = 0
    if not isinstance(results, list) or not results:
        problems.append(f"{suite}: receipt must contain a non-empty results list")
        error_count += 1
    else:
        for row in results:
            if not isinstance(row, Mapping):
                problems.append(f"{suite}: receipt result entry must be an object")
                error_count += 1
                continue
            row_failures = _capped_failure_total(row)
            error_count += row_failures
            if row.get("passed") is not True or row_failures > 0:
                problems.append(f"{suite}: check {row.get('check')!r} did not pass (failures={row_failures})")

    lang_scope = receipt.get("languageScope")
    if isinstance(lang_scope, Mapping):
        scan_failures = lang_scope.get("atlasScanFailures") or []
        if scan_failures:
            error_count += len(scan_failures)
            problems.append(f"{suite}: languageScope carries {len(scan_failures)} atlasScanFailures")

    comparisons = receipt.get("comparisons")
    attested_comparisons: set[str] = set()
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
                        continue
                    src_n = strict_nonneg_int(fam.get("sourceClaimCount"))
                    atl_n = strict_nonneg_int(fam.get("atlasClaimCount"))
                    if src_n is None or atl_n is None:
                        problems.append(
                            f"{suite}: comparison {name!r} family {fam.get('name')!r} has non-integer claim counts"
                        )
                        error_count += 1
                        continue
                    if fam.get("status") == "exact" and src_n > 0 and atl_n > 0 and src_n == atl_n:
                        comp_pairs += src_n
            if comp.get("kind") == "agency":
                agency = claim_scope.get("independentAgencyComparison")
                if isinstance(agency, Mapping) and agency.get("status") == "passed":
                    agency_checked = strict_nonneg_int(
                        agency.get("checkedCount", agency.get("comparedCount", agency.get("entityCount")))
                    )
                    if agency_checked is not None and agency_checked > 0:
                        comp_pairs += agency_checked
            if comp_pairs > 0:
                loaded_case_count += 1
                paired_claim_total += comp_pairs
                attested_comparisons.add(name)
            else:
                problems.append(f"{suite}: comparison {name!r} produced 0 paired publisher/Atlas claim observations")

    coverage = receipt.get("coverage")
    if isinstance(coverage, Mapping):
        covered_units = strict_nonneg_int(coverage.get("coveredUnitCount"))
        if covered_units is None or covered_units <= 0:
            problems.append(f"{suite}: coverage.coveredUnitCount must be > 0, got {coverage.get('coveredUnitCount')!r}")

    if loaded_case_count <= 0:
        problems.append(f"{suite}: strictly positive attested comparison case_count is required (got 0)")
    if paired_claim_total <= 0:
        problems.append(f"{suite}: strictly positive paired comparison_count is required (got 0)")

    missing_required = sorted(set(required_comparisons) - attested_comparisons)
    if missing_required:
        problems.append(f"{suite}: required comparison(s) not attested: {missing_required}")

    executed = loaded_case_count > 0 and paired_claim_total > 0 and passed is True
    all_names = {
        comp["name"]
        for comp in (comparisons if isinstance(comparisons, list) else ())
        if isinstance(comp, Mapping) and isinstance(comp.get("name"), str)
    }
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


def summarize_source_fidelity_receipt(
    receipt: Mapping[str, Any],
    *,
    scope: str = "atlas-source-fidelity",
    required_comparisons: Collection[str] = (),
) -> dict[str, Any]:
    attestation = attest_source_fidelity_receipt(receipt, required_comparisons=required_comparisons)
    coverage = receipt.get("coverage") if isinstance(receipt.get("coverage"), Mapping) else {}
    items_in_scope = strict_nonneg_int(coverage.get("constructionUnitCount")) or 0
    uncovered_units = coverage.get("uncoveredUnits") if isinstance(coverage.get("uncoveredUnits"), list) else []

    attested_units: set[str] = set()
    bridge_artifacts = 0
    comparisons = receipt.get("comparisons") if isinstance(receipt.get("comparisons"), list) else []
    for comp in comparisons:
        if not isinstance(comp, Mapping):
            continue
        exceptions = comp.get("readingExceptions")
        if isinstance(exceptions, list):
            bridge_artifacts += len(exceptions)
        if attestation.eligible and comp.get("name") in attestation.attested_outputs:
            for key in comp.get("releaseKeys") or ():
                if isinstance(key, str) and key.strip():
                    attested_units.add(key)

    covered = len(attested_units) if attestation.eligible else 0
    if attestation.eligible and covered == 0:
        covered = strict_nonneg_int(coverage.get("exactUnitCount")) or 0

    pipeline_failures = 0
    model_findings = 0
    results = receipt.get("results") if isinstance(receipt.get("results"), list) else []
    for row in results:
        if not isinstance(row, Mapping):
            pipeline_failures += 1
            continue
        pipeline_failures += _capped_failure_total(row)
        _, findings = _capped_source_findings(row)
        model_findings += sum(1 for item in findings if item.get("kind") == "model")

    unexplained_total = pipeline_failures + len(uncovered_units) + (0 if attestation.eligible else len(attestation.problems))
    return {
        "scope": scope,
        "covered": covered,
        "unexplained_total": unexplained_total,
        "local_encoding_open": pipeline_failures + model_findings,
        "bridge_artifacts": bridge_artifacts,
        "items_in_scope": items_in_scope,
        "attested": attestation.eligible,
    }


# ---------------------------------------------------------------------------
# Monotonic conformance ratchet
# ---------------------------------------------------------------------------


def _require_nonempty_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string, got {value!r}")
    return value.strip()


def _require_count(value: object, label: str) -> int:
    admitted = strict_nonneg_int(value)
    if admitted is None:
        raise ValueError(f"{label} must be a non-negative integer, got {value!r}")
    return admitted


@dataclass(frozen=True, slots=True)
class RatchetInvariant:
    """Pinned monotonic floor and ceilings for one audited Atlas scope."""

    scope: str
    covered_min: int
    unexplained_max: int
    bridge_artifacts_max: int | None = None
    local_encoding_open_max: int = 0
    items_in_scope: int = 0

    def to_row(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "covered_min": self.covered_min,
            "unexplained_max": self.unexplained_max,
            "local_encoding_open_max": self.local_encoding_open_max,
            "bridge_artifacts_max": self.bridge_artifacts_max,
            "items_in_scope": self.items_in_scope,
        }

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
        return cls(
            scope=scope,
            covered_min=covered_min,
            unexplained_max=unexplained_max,
            bridge_artifacts_max=bridge_max,
            local_encoding_open_max=local_open_max,
            items_in_scope=items_in_scope,
        )

    @classmethod
    def from_summary(cls, summary: Mapping[str, Any]) -> RatchetInvariant:
        if not isinstance(summary, Mapping):
            raise ValueError(f"summary must be an object, got {type(summary).__name__}")
        raw_scope = summary["scope"] if "scope" in summary else summary.get("jurisdiction")
        scope = _require_nonempty_str(raw_scope, "summary.scope")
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
        return cls(
            scope=scope,
            covered_min=covered,
            unexplained_max=unexplained,
            bridge_artifacts_max=bridge,
            local_encoding_open_max=local_open,
            items_in_scope=items_in_scope,
        )


def check_regressions(ratchet: RatchetInvariant, summary: Mapping[str, Any]) -> list[str]:
    violations: list[str] = []
    if not isinstance(summary, Mapping):
        return [f"[{ratchet.scope}] RATCHET invalid: live summary must be an object"]

    if summary.get("attested") is False:
        violations.append(
            f"[{ratchet.scope}] RATCHET unattested: live summary failed non-waivable execution "
            "attestation and cannot satisfy conformance invariants."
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


def tighten_ratchet(existing: RatchetInvariant, summary: Mapping[str, Any]) -> RatchetInvariant:
    candidate = RatchetInvariant.from_summary(summary)
    if candidate.scope != existing.scope:
        raise ValueError(f"cannot tighten ratchet for {existing.scope!r} with summary for {candidate.scope!r}")
    assert candidate.bridge_artifacts_max is not None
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
    )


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
) -> list[str]:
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
            violations.append(f"[{scope}] RATCHET missing: live scope is not pinned in the ratchet document.")
            continue
        violations.extend(check_regressions(ratchet, live[scope]))
    return violations


def build_ratchet_document(ratchets: Mapping[str, RatchetInvariant]) -> dict[str, Any]:
    return {
        "schema": RATCHET_SCHEMA,
        "ratchets": [ratchets[scope].to_row() for scope in sorted(ratchets)],
    }


def tighten_ratchet_document(
    existing_document: Mapping[str, Any] | None,
    summaries: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
    *,
    init_only: bool = False,
) -> dict[str, Any]:
    live = _normalize_summaries(summaries)
    ratchets = parse_ratchet_document(existing_document) if existing_document is not None else {}
    vanished = sorted(set(ratchets) - set(live))
    if vanished:
        raise ValueError(f"pinned scope(s) vanished from live summaries: {vanished}")
    updated: dict[str, RatchetInvariant] = dict(ratchets)
    for scope, summary in sorted(live.items()):
        if scope not in updated:
            updated[scope] = RatchetInvariant.from_summary(summary)
        elif not init_only:
            updated[scope] = tighten_ratchet(updated[scope], summary)
    return build_ratchet_document(updated)


def serialize_ratchet_document(document: Mapping[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=False, ensure_ascii=False) + "\n"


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
    ratchet_p.add_argument("--summary", type=Path, required=True)
    mode = ratchet_p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Fail closed on any regression or missing ceiling.")
    mode.add_argument("--init", action="store_true", help="Seed missing scopes without loosening existing rows.")
    mode.add_argument("--tighten", action="store_true", help="Monotonically tighten pinned scopes from summary.")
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
        summary = load_strict_json(args.summary)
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
