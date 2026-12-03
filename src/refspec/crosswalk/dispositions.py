"""Evidence-backed crosswalk discrepancy dispositions with expiry and commit/digest pinning.

Every disposition classifies one or more live crosswalk discrepancies under the
neutral disagreement taxonomy and MUST supply:

* ``evidence.mechanism`` plus at least one concrete proof artifact:
  reconcilable ``evidence.arithmetic``, ``evidence.row_arithmetic``, or
  pinned citations (``evidence.sources``, ``evidence.upstream_url``,
  ``linked_issue``).
* Strict 40-lowercase-hex commit SHAs on any GitHub code URL (branch/tag/short
  SHAs are refused) and strict 40-hex commit / ``sha256:<64-hex>`` digest
  formats on ``source_pins``.
* Explicit boolean ``expires_on_source_change``. When source pins drift, pinned
  values change, a ``selector_binding`` population digest changes, row
  arithmetic fails, or a ``expires_on_source_change: true`` entry matches zero
  live rows, the disposition expires and its discrepancies revert to
  ``unclassified`` (blocking).

Adapted from the MIT-licensed ``axiom-oracles`` disposition verification design.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refspec.crosswalk.arithmetic import (
    ArithmeticEvaluationError,
    evaluate_arithmetic,
    evaluate_row_arithmetic,
    is_finite_number,
    row_expression_variables,
)
from refspec.crosswalk.taxonomy import DisagreementTaxonomy, default_taxonomy
from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

DISPOSITIONS_SCHEMA = "refspec.crosswalk.dispositions.v1"

DEFAULT_ARITHMETIC_TOLERANCE = 0.005
DEFAULT_PIN_TOLERANCE = 0.005
MAX_CONSERVATION_CONFLICTS = 16
_PINNED_INDEX_THRESHOLD = 8

COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

_GITHUB_CODE_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[^/?#]+)/(?P<repo>[^/?#]+)/"
    r"(?:blob|tree|raw|blame|commits?)/(?P<ref>[^/?#]+)(?:[/?#]|$)",
    re.IGNORECASE,
)
_RAW_GITHUB_URL_RE = re.compile(
    r"^https?://raw\.githubusercontent\.com/(?P<owner>[^/?#]+)/"
    r"(?P<repo>[^/?#]+)/(?P<ref>[^/?#]+)(?:[/?#]|$)",
    re.IGNORECASE,
)

_ENTRY_KEYS = frozenset(
    {
        "id",
        "subject",
        "counterpart",
        "cause",
        "record_id",
        "record_ids",
        "subject_all",
        "evidence",
        "linked_issue",
        "expires_on_source_change",
        "source_pins",
        "pinned",
        "selector_binding",
        "note",
    }
)
_EVIDENCE_KEYS = frozenset({"mechanism", "arithmetic", "row_arithmetic", "upstream_url", "sources"})
_PINNED_KEYS = frozenset({"left", "right", "difference"})
_SELECTOR_BINDING_KEYS = frozenset({"units", "rows_sha256"})
_SOURCE_PIN_OBJECT_KEYS = frozenset({"commit", "digest"})


class DispositionValidationError(ValueError):
    """Raised when a dispositions document fails schema or evidence validation."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("invalid crosswalk dispositions:\n" + "\n".join(f"  - {err}" for err in self.errors))


class DispositionConservationError(DispositionValidationError):
    """Raised when one discrepancy row is claimed by more than one disposition entry."""


def is_commit_sha(value: object) -> bool:
    return isinstance(value, str) and COMMIT_SHA_RE.fullmatch(value) is not None


def is_sha256_digest(value: object) -> bool:
    return isinstance(value, str) and SHA256_DIGEST_RE.fullmatch(value) is not None


def is_pin_ref(value: object) -> bool:
    """True when ``value`` is a strict 40-hex commit SHA or ``sha256:<64-hex>`` digest."""
    return is_commit_sha(value) or is_sha256_digest(value)


def is_url(value: object) -> bool:
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def is_pinned_code_url(value: object) -> bool:
    """True when ``value`` is a GitHub code URL pinned to a full 40-lowercase-hex commit SHA."""
    if not isinstance(value, str):
        return False
    match = _GITHUB_CODE_URL_RE.match(value) or _RAW_GITHUB_URL_RE.match(value)
    return match is not None and COMMIT_SHA_RE.fullmatch(match["ref"]) is not None


def validate_pinned_code_url(value: object, label: str) -> str | None:
    """Require any GitHub code link to cite a full 40-lowercase-hex commit SHA."""
    if not isinstance(value, str):
        return None
    match = _GITHUB_CODE_URL_RE.match(value) or _RAW_GITHUB_URL_RE.match(value)
    if match is None:
        return None
    if COMMIT_SHA_RE.fullmatch(match["ref"]):
        return None
    return (
        f"{label} cites {match['owner']}/{match['repo']} at ref {match['ref']!r}; "
        f"cite a 40-hex lowercase commit SHA, not a branch, tag, or short SHA: {value}"
    )


def _normalize_pin_constraints(pin: object) -> dict[str, str] | None:
    if isinstance(pin, str):
        if is_commit_sha(pin):
            return {"commit": pin}
        if is_sha256_digest(pin):
            return {"digest": pin}
        return None
    if isinstance(pin, Mapping):
        out: dict[str, str] = {}
        if "commit" in pin and is_commit_sha(pin["commit"]):
            out["commit"] = pin["commit"]
        if "digest" in pin and is_sha256_digest(pin["digest"]):
            out["digest"] = pin["digest"]
        return out or None
    return None


def _normalize_source_pins_map(pins: Mapping[str, Any] | None) -> dict[str, dict[str, str]]:
    """Pre-normalize a source_pins mapping once so per-entry reconciliation avoids O(E * P) copies."""
    if not isinstance(pins, Mapping):
        return {}
    out: dict[str, dict[str, str]] = {}
    for source_name, pin in pins.items():
        if isinstance(source_name, str) and source_name.strip():
            norm = _normalize_pin_constraints(pin)
            if norm is not None:
                out[source_name] = norm
    return out


def _find_source_pin_conflicts(
    doc_pins_norm: Mapping[str, Mapping[str, str]],
    entry_pins: Mapping[str, Any] | None,
    label: str,
) -> list[str]:
    """Detect conflicts between document-level and entry-level source_pins in O(len(entry_pins))."""
    if not doc_pins_norm or not isinstance(entry_pins, Mapping):
        return []
    errors: list[str] = []
    for source_name, entry_pin in entry_pins.items():
        doc_norm = doc_pins_norm.get(source_name)
        if doc_norm is None:
            continue
        entry_norm = _normalize_pin_constraints(entry_pin)
        if entry_norm is None:
            continue
        for field_key, val in entry_norm.items():
            if field_key in doc_norm and doc_norm[field_key] != val:
                errors.append(
                    f"{label}.source_pins.{source_name} conflicts with document source_pins.{source_name} "
                    f"on {field_key} ({val!r} != {doc_norm[field_key]!r})"
                )
    return errors


def validate_source_pins(pins: object, label: str) -> list[str]:
    """Validate a mapping of source names to 40-hex commit SHAs and/or sha256 digests."""
    if not isinstance(pins, Mapping) or not pins:
        return [f"{label} must be a non-empty mapping of source names to commit/digest pins"]
    errors: list[str] = []
    for source_name, pin in pins.items():
        pin_label = f"{label}.{source_name}"
        if not isinstance(source_name, str) or not source_name.strip():
            errors.append(f"{label} contains an empty source pin key")
            continue
        if isinstance(pin, str):
            if not is_pin_ref(pin):
                errors.append(
                    f"{pin_label} must be a 40-hex lowercase commit SHA or 'sha256:<64-hex>' digest, got {pin!r}"
                )
            continue
        if isinstance(pin, Mapping):
            unknown = set(pin) - _SOURCE_PIN_OBJECT_KEYS
            if unknown:
                errors.append(f"{pin_label} has unknown keys: {sorted(unknown)}")
            if not (set(pin) & _SOURCE_PIN_OBJECT_KEYS):
                errors.append(f"{pin_label} must specify `commit` and/or `digest`")
            if "commit" in pin and not is_commit_sha(pin["commit"]):
                errors.append(f"{pin_label}.commit must be a 40-hex lowercase commit SHA, got {pin['commit']!r}")
            if "digest" in pin and not is_sha256_digest(pin["digest"]):
                errors.append(f"{pin_label}.digest must be 'sha256:<64-hex>', got {pin['digest']!r}")
            continue
        errors.append(f"{pin_label} must be a commit/digest string or {{commit, digest}} object")
    return errors


def _valid_record_scalar(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and bool(value.strip())


def _canonical_row_signature(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "subject": row.get("subject"),
        "counterpart": row.get("counterpart"),
        "record_id": row.get("record_id"),
        "left": row.get("left"),
        "right": row.get("right"),
        "difference": row.get("difference"),
    }


def selected_rows_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """Canonical 64-hex SHA-256 over the selected discrepancy rows (identity + exact values)."""
    canonical_rows = sorted(
        json.dumps(_canonical_row_signature(row), sort_keys=True, separators=(",", ":"), allow_nan=False)
        for row in rows
    )
    payload = json.dumps(canonical_rows, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _validate_arithmetic(items: object, label: str) -> list[str]:
    if not isinstance(items, list) or not items:
        return [f"{label}: evidence.arithmetic must be a non-empty list"]
    errors: list[str] = []
    for index, item in enumerate(items):
        item_label = f"{label}: evidence.arithmetic[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{item_label} must be an object")
            continue
        unknown = set(item) - {"expression", "equals", "tolerance"}
        if unknown:
            errors.append(f"{item_label} has unknown keys: {sorted(unknown)}")
        expression = item.get("expression")
        equals = item.get("equals")
        tolerance = item.get("tolerance", DEFAULT_ARITHMETIC_TOLERANCE)
        if not isinstance(expression, str) or not expression.strip():
            errors.append(f"{item_label} needs a non-empty expression")
            continue
        if not is_finite_number(equals):
            errors.append(f"{item_label} needs a finite numeric `equals` value")
            continue
        if not is_finite_number(tolerance) or float(tolerance) < 0:  # type: ignore[arg-type]
            errors.append(f"{item_label} tolerance must be finite and >= 0")
            continue
        try:
            evaluated = evaluate_arithmetic(expression)
        except ArithmeticEvaluationError as exc:
            errors.append(f"{item_label}: {exc}")
            continue
        if not abs(evaluated - float(equals)) <= float(tolerance):  # type: ignore[arg-type]
            errors.append(
                f"{item_label} does not reconcile: {expression} = {evaluated:.6f}, "
                f"expected {equals} (tolerance {tolerance})"
            )
    return errors


def _validate_row_arithmetic(items: object, label: str) -> tuple[list[str], frozenset[str]]:
    if not isinstance(items, list) or not items:
        return [f"{label}: evidence.row_arithmetic must be a non-empty list"], frozenset()
    errors: list[str] = []
    referenced_vars: set[str] = set()
    for index, item in enumerate(items):
        item_label = f"{label}: evidence.row_arithmetic[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{item_label} must be an object")
            continue
        unknown = set(item) - {"expression", "equals", "tolerance"}
        if unknown:
            errors.append(f"{item_label} has unknown keys: {sorted(unknown)}")
        expression = item.get("expression")
        if not isinstance(expression, str) or not expression.strip():
            errors.append(f"{item_label} needs a non-empty expression")
        else:
            try:
                names = row_expression_variables(expression)
            except ArithmeticEvaluationError as exc:
                errors.append(f"{item_label}: {exc}")
            else:
                if not names:
                    errors.append(
                        f"{item_label} references no row variable (left, right, difference, facts.<name>); "
                        "constant claims belong in evidence.arithmetic"
                    )
                else:
                    referenced_vars.update(names)
        equals = item.get("equals")
        valid_equals = is_finite_number(equals) or (
            isinstance(equals, list) and bool(equals) and all(is_finite_number(v) for v in equals)
        )
        if not valid_equals:
            errors.append(f"{item_label} needs a finite numeric `equals` value or non-empty list of them")
        tolerance = item.get("tolerance", DEFAULT_ARITHMETIC_TOLERANCE)
        if not is_finite_number(tolerance) or float(tolerance) < 0:  # type: ignore[arg-type]
            errors.append(f"{item_label} tolerance must be finite and >= 0")
    return errors, frozenset() if errors else frozenset(referenced_vars)


def _validate_sources(sources: object, label: str, repo_root: Path | None) -> list[str]:
    if not isinstance(sources, list) or not sources:
        return [f"{label}: evidence.sources must be a non-empty list"]
    errors: list[str] = []
    for index, source in enumerate(sources):
        source_label = f"{label}: evidence.sources[{index}]"
        if not isinstance(source, str) or not source.strip():
            errors.append(f"{source_label} must be a non-empty string")
            continue
        if is_url(source):
            pin_error = validate_pinned_code_url(source, source_label)
            if pin_error:
                errors.append(pin_error)
            continue
        relative = source.split("#", 1)[0]
        rel_path = Path(relative)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            errors.append(f"{source_label} must be a safe repo-relative path or URL: {source!r}")
            continue
        if repo_root is not None:
            resolved = (repo_root / rel_path).resolve()
            if not resolved.is_relative_to(repo_root.resolve()) or not resolved.exists():
                errors.append(f"{source_label} cites a missing or escaped file: {relative}")
    return errors


def _validate_evidence(
    evidence: object,
    linked_issue: object,
    label: str,
    repo_root: Path | None,
) -> tuple[list[str], frozenset[str]]:
    if not isinstance(evidence, Mapping):
        return [f"{label} needs an `evidence` object with mechanism and verifiable proof"], frozenset()
    errors: list[str] = []
    row_arith_vars: frozenset[str] = frozenset()
    unknown = set(evidence) - _EVIDENCE_KEYS
    if unknown:
        errors.append(f"{label}: evidence has unknown keys: {sorted(unknown)}")
    mechanism = evidence.get("mechanism")
    if not isinstance(mechanism, str) or not mechanism.strip():
        errors.append(f"{label}: evidence.mechanism must be a non-empty string")

    has_proof = False
    if "arithmetic" in evidence:
        has_proof = True
        errors.extend(_validate_arithmetic(evidence["arithmetic"], label))
    if "row_arithmetic" in evidence:
        has_proof = True
        row_arith_errors, row_arith_vars = _validate_row_arithmetic(evidence["row_arithmetic"], label)
        errors.extend(row_arith_errors)
    if "sources" in evidence:
        has_proof = True
        errors.extend(_validate_sources(evidence["sources"], label, repo_root))
    if "upstream_url" in evidence:
        has_proof = True
        upstream_url = evidence["upstream_url"]
        if not is_url(upstream_url):
            errors.append(f"{label}: evidence.upstream_url must be an http(s) URL")
        else:
            pin_error = validate_pinned_code_url(upstream_url, f"{label}: evidence.upstream_url")
            if pin_error:
                errors.append(pin_error)
    if linked_issue is not None:
        has_proof = True
        if not is_url(linked_issue):
            errors.append(f"{label}: linked_issue must be an http(s) URL")
        else:
            pin_error = validate_pinned_code_url(linked_issue, f"{label}: linked_issue")
            if pin_error:
                errors.append(pin_error)

    if not has_proof:
        errors.append(
            f"{label}: evidence must include at least one of arithmetic, row_arithmetic, "
            "sources, upstream_url, or linked_issue"
        )
    return errors, row_arith_vars


def validate_dispositions(
    document: Mapping[str, Any],
    *,
    taxonomy: DisagreementTaxonomy | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    """Validate a crosswalk dispositions document fail-closed (empty list means valid)."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    if not isinstance(document, Mapping):
        return ["dispositions document must be a JSON object"]

    errors: list[str] = []
    unknown_top = set(document) - {"schema", "source_pins", "entries"}
    if unknown_top:
        errors.append(f"dispositions document has unknown top-level keys: {sorted(unknown_top)}")
    if document.get("schema") != DISPOSITIONS_SCHEMA:
        errors.append(f"dispositions schema must be {DISPOSITIONS_SCHEMA!r}, got {document.get('schema')!r}")
    doc_pins = document.get("source_pins") if isinstance(document.get("source_pins"), Mapping) else None
    if "source_pins" in document and document["source_pins"] is not None:
        errors.extend(validate_source_pins(document["source_pins"], "source_pins"))
    doc_pins_norm = _normalize_source_pins_map(doc_pins)

    entries = document.get("entries")
    if not isinstance(entries, list):
        return [*errors, "dispositions `entries` must be a list"]

    cause_ids = tax.cause_ids
    sorted_cause_ids = sorted(cause_ids)
    blocking_cause_ids = tax.blocking_cause_ids
    seen_ids: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"entries[{index}]"
        if not isinstance(entry, Mapping):
            errors.append(f"{label} must be an object")
            continue
        entry_id = entry.get("id")
        if isinstance(entry_id, str) and entry_id.strip():
            label = f"entries[{index}] ({entry_id})"
        unknown = set(entry) - _ENTRY_KEYS
        if unknown:
            errors.append(f"{label} has unknown keys: {sorted(unknown)}")
        if not isinstance(entry_id, str) or not entry_id.strip():
            errors.append(f"{label} needs a non-empty string `id`")
        elif entry_id in seen_ids:
            errors.append(f"{label} duplicates entry id {entry_id!r}")
        else:
            seen_ids.add(entry_id)

        for req_str in ("subject", "counterpart"):
            val = entry.get(req_str)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{label} needs a non-empty string `{req_str}`")

        cause = entry.get("cause")
        if not isinstance(cause, str) or cause not in cause_ids:
            errors.append(f"{label} cause must be one of {sorted_cause_ids}; got {cause!r}")

        expires = entry.get("expires_on_source_change")
        if not isinstance(expires, bool):
            errors.append(f"{label} requires boolean `expires_on_source_change`")

        has_record_id = entry.get("record_id") is not None
        has_record_ids = entry.get("record_ids") is not None
        has_subject_all = entry.get("subject_all") is not None
        if sum((has_record_id, has_record_ids, has_subject_all)) != 1:
            errors.append(f"{label} needs exactly one selector: `record_id`, `record_ids`, or `subject_all`")

        if has_record_id and not _valid_record_scalar(entry["record_id"]):
            errors.append(f"{label} `record_id` must be a non-empty string or integer")
        if has_record_ids:
            rids = entry["record_ids"]
            if not isinstance(rids, list) or not rids or not all(_valid_record_scalar(v) for v in rids):
                errors.append(f"{label} `record_ids` must be a non-empty list of non-empty strings or integers")
            elif len(set(rids)) != len(rids):
                errors.append(f"{label} `record_ids` must not contain duplicates")
        if has_subject_all and entry["subject_all"] is not True:
            errors.append(f"{label} `subject_all` may only be `true`")

        entry_pins = entry.get("source_pins") if isinstance(entry.get("source_pins"), Mapping) else None
        if "source_pins" in entry and entry["source_pins"] is not None:
            errors.extend(validate_source_pins(entry["source_pins"], f"{label}.source_pins"))
        errors.extend(_find_source_pin_conflicts(doc_pins_norm, entry_pins, label))

        pinned = entry.get("pinned")
        pinned_sides: set[str] = set()
        if pinned is not None:
            pinned_err_start = len(errors)
            if not has_record_id:
                errors.append(f"{label} `pinned` values require a single `record_id` selector")
            if not isinstance(pinned, Mapping) or not pinned:
                errors.append(f"{label} `pinned` must be a non-empty object")
            else:
                unknown_pin = set(pinned) - _PINNED_KEYS
                if unknown_pin:
                    errors.append(f"{label} pinned has unknown keys: {sorted(unknown_pin)}")
                for key, value in pinned.items():
                    if key in _PINNED_KEYS and not (
                        value is None or isinstance(value, bool) or is_finite_number(value) or isinstance(value, str)
                    ):
                        errors.append(f"{label} pinned.{key} must be finite numeric, boolean, string, or null")
                if len(errors) == pinned_err_start:
                    pinned_sides = {key for key in ("left", "right") if key in pinned}

        binding = entry.get("selector_binding")
        selector_binding_valid = False
        if has_subject_all and binding is None:
            errors.append(f"{label} `subject_all: true` requires a `selector_binding` (no unbounded selectors)")
        if binding is not None:
            binding_err_start = len(errors)
            if has_record_id:
                errors.append(f"{label} `selector_binding` requires `record_ids` or `subject_all`")
            if not isinstance(binding, Mapping) or set(binding) != _SELECTOR_BINDING_KEYS:
                errors.append(f"{label} `selector_binding` must contain exactly `units` and `rows_sha256`")
            else:
                units = binding["units"]
                if isinstance(units, bool) or not isinstance(units, int) or units < 1:
                    errors.append(f"{label} selector_binding.units must be a positive integer")
                digest = binding["rows_sha256"]
                if not isinstance(digest, str) or HEX64_RE.fullmatch(digest) is None:
                    errors.append(f"{label} selector_binding.rows_sha256 must be a 64-char lowercase hex sha256")
            if len(errors) == binding_err_start:
                selector_binding_valid = True

        evidence = entry.get("evidence")
        ev_errors, _ = _validate_evidence(evidence, entry.get("linked_issue"), label, repo_root)
        errors.extend(ev_errors)

        if expires is True and isinstance(cause, str) and cause in cause_ids and cause not in blocking_cause_ids:
            has_complete_live_binding = selector_binding_valid or pinned_sides == {"left", "right"}
            if not has_complete_live_binding:
                errors.append(
                    f"{label}: expiring non-blocking disposition (cause={cause!r}, expires_on_source_change=true) "
                    "requires a complete two-sided live evidence binding (`pinned` covering both `left` and `right`, "
                    "or `selector_binding` hashing selected rows); `evidence.row_arithmetic` is corroborating "
                    "evidence and cannot substitute for pinning an unpinned side"
                )

    return errors


def _pin_matches_live(pinned_pin: object, current_pin: object) -> bool:
    if isinstance(pinned_pin, str):
        if isinstance(current_pin, str):
            return pinned_pin == current_pin
        if isinstance(current_pin, Mapping):
            return pinned_pin in (current_pin.get("commit"), current_pin.get("digest"))
        return False
    if isinstance(pinned_pin, Mapping):
        if isinstance(current_pin, Mapping):
            return all(current_pin.get(k) == v for k, v in pinned_pin.items())
        if isinstance(current_pin, str) and len(pinned_pin) == 1:
            return next(iter(pinned_pin.values())) == current_pin
        return False
    return False


def _source_pins_hold(
    required_pins: Mapping[str, Any] | None,
    current_pins: Mapping[str, Any] | None,
) -> str | None:
    if not required_pins:
        return None
    if not isinstance(current_pins, Mapping):
        return "source_pin_unrecorded"
    for name, expected in required_pins.items():
        if name not in current_pins:
            return "source_pin_missing"
        if not _pin_matches_live(expected, current_pins[name]):
            return "source_pin_changed"
    return None


def _pinned_values_hold(pinned: Mapping[str, Any], row: Mapping[str, Any], tolerance: float) -> bool:
    for key, expected in pinned.items():
        actual = row.get(key)
        if expected is None:
            if actual is not None:
                return False
            continue
        if isinstance(expected, bool) or isinstance(actual, bool):
            if type(expected) is not type(actual) or expected != actual:
                return False
            continue
        if is_finite_number(expected) and is_finite_number(actual):
            if not math.isclose(float(expected), float(actual), abs_tol=tolerance, rel_tol=1e-9):  # type: ignore[arg-type]
                return False
            continue
        if expected != actual:
            return False
    return True


def _row_arithmetic_holds(checks: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> bool:
    for row in rows:
        left, right = row.get("left"), row.get("right")
        diff = row.get("difference")
        if diff is None and is_finite_number(left) and is_finite_number(right):
            diff = float(left) - float(right)  # type: ignore[arg-type]
        variables: dict[str, Any] = {
            "left": left,
            "right": right,
            "difference": diff,
            "facts": row.get("facts") if isinstance(row.get("facts"), Mapping) else {},
        }
        for spec in checks:
            try:
                value = evaluate_row_arithmetic(spec["expression"], variables)
            except ArithmeticEvaluationError:
                return False
            tolerance = float(spec.get("tolerance", DEFAULT_ARITHMETIC_TOLERANCE))
            targets = spec["equals"] if isinstance(spec["equals"], list) else [spec["equals"]]
            if not any(abs(value - float(target)) <= tolerance for target in targets):
                return False
    return True


@dataclass(frozen=True, slots=True)
class DispositionApplication:
    """Result of applying validated dispositions to live crosswalk discrepancies."""

    annotated_rows: tuple[dict[str, Any], ...]
    counts_by_cause: Mapping[str, int]
    blocking_count: int
    unclassified_count: int
    expired_entries: tuple[str, ...]
    expired_reasons: Mapping[str, str]
    orphaned_entries: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """True only when zero blocking discrepancies, zero expiries, and zero orphans remain."""
        return self.blocking_count == 0 and not self.expired_entries and not self.orphaned_entries


def _tolerance_margin(value: float, tolerance: float) -> float:
    """Provably safe superset window for ``math.isclose(expected, value, abs_tol=tolerance, rel_tol=1e-9)``."""
    return max(tolerance, 1.000001e-9 * abs(value)) + 1e-12


class _Numeric1DIndex:
    """Sorted 1D bisect index over finite numeric values."""

    __slots__ = ("_entries", "_keys")

    def __init__(self, pairs: Sequence[tuple[float, int, Mapping[str, Any]]]) -> None:
        ordered = sorted(pairs, key=lambda item: (item[0], item[1]))
        self._keys = [item[0] for item in ordered]
        self._entries = [item[2] for item in ordered]

    def match_up_to_two(
        self,
        row: Mapping[str, Any],
        target_val: float,
        tolerance: float,
        matched_ids: list[str],
    ) -> None:
        margin = _tolerance_margin(target_val, tolerance)
        lo = bisect.bisect_left(self._keys, target_val - margin)
        hi = bisect.bisect_right(self._keys, target_val + margin)
        for idx in range(lo, hi):
            entry = self._entries[idx]
            if _pinned_values_hold(entry["pinned"], row, tolerance):
                matched_ids.append(entry["id"])
                if len(matched_ids) >= 2:
                    return


class _Numeric2DRangeTree:
    """Iterative 2D range tree over finite numeric ``(left, right)`` pins (O(E log E) build, O(log^2 E) query)."""

    __slots__ = ("_left_keys", "_nodes", "_size")

    def __init__(self, items: Sequence[tuple[float, float, int, Mapping[str, Any]]]) -> None:
        ordered = sorted(items, key=lambda item: (item[0], item[1], item[2]))
        n = len(ordered)
        self._left_keys = [item[0] for item in ordered]
        size = 1 << (n - 1).bit_length() if n else 1
        self._size = size
        nodes: list[tuple[list[float], list[Mapping[str, Any]]]] = [([], []) for _ in range(2 * size)]
        for idx, (_, right_val, _, entry) in enumerate(ordered):
            nodes[size + idx] = ([right_val], [entry])
        for parent in range(size - 1, 0, -1):
            lk, le = nodes[2 * parent]
            rk, re_list = nodes[2 * parent + 1]
            if not rk:
                nodes[parent] = (lk, le)
                continue
            if not lk:
                nodes[parent] = (rk, re_list)
                continue
            mk: list[float] = []
            me: list[Mapping[str, Any]] = []
            i = j = 0
            ln, rn = len(lk), len(rk)
            while i < ln and j < rn:
                if lk[i] <= rk[j]:
                    mk.append(lk[i])
                    me.append(le[i])
                    i += 1
                else:
                    mk.append(rk[j])
                    me.append(re_list[j])
                    j += 1
            if i < ln:
                mk.extend(lk[i:])
                me.extend(le[i:])
            elif j < rn:
                mk.extend(rk[j:])
                me.extend(re_list[j:])
            nodes[parent] = (mk, me)
        self._nodes = nodes

    def match_up_to_two(
        self,
        row: Mapping[str, Any],
        left_num: float,
        right_num: float,
        tolerance: float,
        matched_ids: list[str],
    ) -> None:
        if not self._left_keys:
            return
        left_margin = _tolerance_margin(left_num, tolerance)
        right_margin = _tolerance_margin(right_num, tolerance)
        lo = bisect.bisect_left(self._left_keys, left_num - left_margin) + self._size
        hi = bisect.bisect_right(self._left_keys, left_num + left_margin) + self._size
        r_lo_val = right_num - right_margin
        r_hi_val = right_num + right_margin
        nodes = self._nodes
        while lo < hi:
            if lo & 1:
                rkeys, entries = nodes[lo]
                if rkeys:
                    a = bisect.bisect_left(rkeys, r_lo_val)
                    b = bisect.bisect_right(rkeys, r_hi_val)
                    for idx in range(a, b):
                        entry = entries[idx]
                        if _pinned_values_hold(entry["pinned"], row, tolerance):
                            matched_ids.append(entry["id"])
                            if len(matched_ids) >= 2:
                                return
                lo += 1
            if hi & 1:
                hi -= 1
                rkeys, entries = nodes[hi]
                if rkeys:
                    a = bisect.bisect_left(rkeys, r_lo_val)
                    b = bisect.bisect_right(rkeys, r_hi_val)
                    for idx in range(a, b):
                        entry = entries[idx]
                        if _pinned_values_hold(entry["pinned"], row, tolerance):
                            matched_ids.append(entry["id"])
                            if len(matched_ids) >= 2:
                                return
            lo >>= 1
            hi >>= 1


class _PinnedBucketIndex:
    """Two-sided range + exact lookup index over large same-record_id pinned buckets."""

    __slots__ = (
        "_both_numeric",
        "_both_other",
        "_left_num_right_other",
        "_left_other_right_num",
        "_partial_left_num",
        "_partial_left_other",
        "_partial_neither",
        "_partial_right_num",
        "_partial_right_other",
    )

    def __init__(self, entries: Sequence[Mapping[str, Any]]) -> None:
        both_numeric: list[tuple[float, float, int, Mapping[str, Any]]] = []
        left_num_right_other_raw: dict[tuple[type, Any], list[tuple[float, int, Mapping[str, Any]]]] = defaultdict(list)
        left_other_right_num_raw: dict[tuple[type, Any], list[tuple[float, int, Mapping[str, Any]]]] = defaultdict(list)
        both_other: dict[tuple[tuple[type, Any], tuple[type, Any]], list[Mapping[str, Any]]] = defaultdict(list)
        partial_left_num_raw: list[tuple[float, int, Mapping[str, Any]]] = []
        partial_left_other: dict[tuple[type, Any], list[Mapping[str, Any]]] = defaultdict(list)
        partial_right_num_raw: list[tuple[float, int, Mapping[str, Any]]] = []
        partial_right_other: dict[tuple[type, Any], list[Mapping[str, Any]]] = defaultdict(list)
        partial_neither: list[Mapping[str, Any]] = []

        for idx, entry in enumerate(entries):
            pinned = entry["pinned"]
            has_l = "left" in pinned
            has_r = "right" in pinned
            if has_l and has_r:
                lv, rv = pinned["left"], pinned["right"]
                l_num, r_num = is_finite_number(lv), is_finite_number(rv)
                if l_num and r_num:
                    both_numeric.append((float(lv), float(rv), idx, entry))
                elif l_num:
                    left_num_right_other_raw[(type(rv), rv)].append((float(lv), idx, entry))
                elif r_num:
                    left_other_right_num_raw[(type(lv), lv)].append((float(rv), idx, entry))
                else:
                    both_other[((type(lv), lv), (type(rv), rv))].append(entry)
            elif has_l:
                lv = pinned["left"]
                if is_finite_number(lv):
                    partial_left_num_raw.append((float(lv), idx, entry))
                else:
                    partial_left_other[(type(lv), lv)].append(entry)
            elif has_r:
                rv = pinned["right"]
                if is_finite_number(rv):
                    partial_right_num_raw.append((float(rv), idx, entry))
                else:
                    partial_right_other[(type(rv), rv)].append(entry)
            else:
                partial_neither.append(entry)

        self._both_numeric = _Numeric2DRangeTree(both_numeric) if both_numeric else None
        self._left_num_right_other = {k: _Numeric1DIndex(v) for k, v in left_num_right_other_raw.items()}
        self._left_other_right_num = {k: _Numeric1DIndex(v) for k, v in left_other_right_num_raw.items()}
        self._both_other = dict(both_other)
        self._partial_left_num = _Numeric1DIndex(partial_left_num_raw) if partial_left_num_raw else None
        self._partial_left_other = dict(partial_left_other)
        self._partial_right_num = _Numeric1DIndex(partial_right_num_raw) if partial_right_num_raw else None
        self._partial_right_other = dict(partial_right_other)
        self._partial_neither = partial_neither

    def match_up_to_two(
        self,
        row: Mapping[str, Any],
        tolerance: float,
        matched_ids: list[str],
    ) -> None:
        row_left = row.get("left")
        row_right = row.get("right")
        l_num = is_finite_number(row_left)
        r_num = is_finite_number(row_right)
        l_scalar = row_left is None or isinstance(row_left, bool | str)
        r_scalar = row_right is None or isinstance(row_right, bool | str)

        if l_num and r_num and self._both_numeric is not None:
            self._both_numeric.match_up_to_two(
                row,
                float(row_left),  # type: ignore[arg-type]
                float(row_right),  # type: ignore[arg-type]
                tolerance,
                matched_ids,
            )
            if len(matched_ids) >= 2:
                return
        elif l_num and r_scalar:
            idx_1d = self._left_num_right_other.get((type(row_right), row_right))
            if idx_1d is not None:
                idx_1d.match_up_to_two(row, float(row_left), tolerance, matched_ids)  # type: ignore[arg-type]
                if len(matched_ids) >= 2:
                    return
        elif l_scalar and r_num:
            idx_1d = self._left_other_right_num.get((type(row_left), row_left))
            if idx_1d is not None:
                idx_1d.match_up_to_two(row, float(row_right), tolerance, matched_ids)  # type: ignore[arg-type]
                if len(matched_ids) >= 2:
                    return
        elif l_scalar and r_scalar:
            for entry in self._both_other.get(((type(row_left), row_left), (type(row_right), row_right)), ()):
                if _pinned_values_hold(entry["pinned"], row, tolerance):
                    matched_ids.append(entry["id"])
                    if len(matched_ids) >= 2:
                        return

        if l_num and self._partial_left_num is not None:
            self._partial_left_num.match_up_to_two(row, float(row_left), tolerance, matched_ids)  # type: ignore[arg-type]
            if len(matched_ids) >= 2:
                return
        elif l_scalar and self._partial_left_other:
            for entry in self._partial_left_other.get((type(row_left), row_left), ()):
                if _pinned_values_hold(entry["pinned"], row, tolerance):
                    matched_ids.append(entry["id"])
                    if len(matched_ids) >= 2:
                        return

        if r_num and self._partial_right_num is not None:
            self._partial_right_num.match_up_to_two(row, float(row_right), tolerance, matched_ids)  # type: ignore[arg-type]
            if len(matched_ids) >= 2:
                return
        elif r_scalar and self._partial_right_other:
            for entry in self._partial_right_other.get((type(row_right), row_right), ()):
                if _pinned_values_hold(entry["pinned"], row, tolerance):
                    matched_ids.append(entry["id"])
                    if len(matched_ids) >= 2:
                        return

        for entry in self._partial_neither:
            if _pinned_values_hold(entry["pinned"], row, tolerance):
                matched_ids.append(entry["id"])
                if len(matched_ids) >= 2:
                    return


def apply_dispositions(
    discrepancies: Sequence[Mapping[str, Any]],
    dispositions_doc: Mapping[str, Any],
    *,
    current_source_pins: Mapping[str, Any] | None = None,
    taxonomy: DisagreementTaxonomy | None = None,
    repo_root: Path | None = None,
    pin_tolerance: float = DEFAULT_PIN_TOLERANCE,
) -> DispositionApplication:
    """Validate and apply dispositions to live discrepancies; expired rows revert to ``unclassified``."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    if not is_finite_number(pin_tolerance) or float(pin_tolerance) < 0:
        raise ValueError(f"pin_tolerance must be a finite number >= 0, got {pin_tolerance!r}")
    errors = validate_dispositions(dispositions_doc, taxonomy=tax, repo_root=repo_root)
    if errors:
        raise DispositionValidationError(errors)

    doc_pins = dispositions_doc.get("source_pins") if isinstance(dispositions_doc.get("source_pins"), Mapping) else None
    entries = list(dispositions_doc["entries"])
    entry_by_id = {entry["id"]: entry for entry in entries}

    # Pre-index selectors split by unpinned vs pinned so overlapping unpinned buckets resolve in O(1)
    # and large pinned buckets use O(log K) range lookup instead of O(R * E) scans.
    by_exact_rid_unpinned: dict[tuple[str, str, type, Any], list[Mapping[str, Any]]] = defaultdict(list)
    by_exact_rid_pinned: dict[tuple[str, str, type, Any], list[Mapping[str, Any]]] = defaultdict(list)
    by_subject_all: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for entry in entries:
        subject = entry["subject"]
        counterpart = entry["counterpart"]
        if entry.get("record_id") is not None:
            rid = entry["record_id"]
            exact_key = (subject, counterpart, type(rid), rid)
            if entry.get("pinned") is not None:
                by_exact_rid_pinned[exact_key].append(entry)
            else:
                by_exact_rid_unpinned[exact_key].append(entry)
        elif entry.get("record_ids") is not None:
            for rid in entry["record_ids"]:
                by_exact_rid_unpinned[(subject, counterpart, type(rid), rid)].append(entry)
        elif entry.get("subject_all") is True:
            by_subject_all[(subject, counterpart)].append(entry)

    pinned_indexes: dict[tuple[str, str, type, Any], _PinnedBucketIndex] = {}

    # Pass 1: tentative match + strict conservation check (one row -> at most one entry)
    row_winner: list[str | None] = [None] * len(discrepancies)
    entry_rows: dict[str, list[Mapping[str, Any]]] = {entry["id"]: [] for entry in entries}
    seen_exact_keys: set[tuple[str, str, type, Any]] = set()
    conflicts: list[str] = []

    for idx, row in enumerate(discrepancies):
        if not isinstance(row, Mapping):
            raise DispositionValidationError([f"discrepancies[{idx}] must be an object"])
        subject = row.get("subject")
        counterpart = row.get("counterpart")
        row_rid = row.get("record_id")
        if not (isinstance(subject, str) and isinstance(counterpart, str) and _valid_record_scalar(row_rid)):
            continue
        exact_key = (subject, counterpart, type(row_rid), row_rid)
        seen_exact_keys.add(exact_key)

        matched_ids: list[str] = []
        for entry in by_exact_rid_unpinned.get(exact_key, ()):
            matched_ids.append(entry["id"])
            if len(matched_ids) >= 2:
                break
        if len(matched_ids) < 2:
            for entry in by_subject_all.get((subject, counterpart), ()):
                matched_ids.append(entry["id"])
                if len(matched_ids) >= 2:
                    break
        if len(matched_ids) < 2:
            pinned_bucket = by_exact_rid_pinned.get(exact_key)
            if pinned_bucket:
                if len(pinned_bucket) <= _PINNED_INDEX_THRESHOLD:
                    for entry in pinned_bucket:
                        if _pinned_values_hold(entry["pinned"], row, pin_tolerance):
                            matched_ids.append(entry["id"])
                            if len(matched_ids) >= 2:
                                break
                else:
                    bucket_index = pinned_indexes.get(exact_key)
                    if bucket_index is None:
                        bucket_index = _PinnedBucketIndex(pinned_bucket)
                        pinned_indexes[exact_key] = bucket_index
                    bucket_index.match_up_to_two(row, pin_tolerance, matched_ids)

        if len(matched_ids) > 1:
            conflicts.append(
                f"discrepancies[{idx}] ({subject}:{row_rid}) claimed by multiple entries: {matched_ids[:2]}"
            )
            if len(conflicts) >= MAX_CONSERVATION_CONFLICTS:
                raise DispositionConservationError(conflicts)
        elif len(matched_ids) == 1:
            winner = matched_ids[0]
            row_winner[idx] = winner
            entry_rows[winner].append(row)

    if conflicts:
        raise DispositionConservationError(conflicts)

    # Pass 2: verify document source pins ONCE (O(P)), then per-entry pins, selector bindings, and row arithmetic.
    doc_pin_reason = _source_pins_hold(doc_pins, current_source_pins)
    invalid: dict[str, str] = {}
    for entry in entries:
        entry_id = entry["id"]
        rows = entry_rows[entry_id]
        entry_pins = entry.get("source_pins") if isinstance(entry.get("source_pins"), Mapping) else None
        if entry["expires_on_source_change"] or entry_pins:
            pin_reason = doc_pin_reason or _source_pins_hold(entry_pins, current_source_pins)
            if pin_reason is not None:
                invalid[entry_id] = pin_reason
                continue
        if not rows:
            continue
        binding = entry.get("selector_binding")
        if binding is not None and (
            len(rows) != binding["units"] or selected_rows_sha256(rows) != binding["rows_sha256"]
        ):
            invalid[entry_id] = "selector_binding_violated"
            continue
        row_arith = entry["evidence"].get("row_arithmetic")
        if row_arith and not _row_arithmetic_holds(row_arith, rows):
            invalid[entry_id] = "row_arithmetic_failed"

    # Pass 3: annotate; expired or unmatched rows stay/revert to unclassified (blocking)
    cause_ids = tax.cause_ids
    blocking_cause_ids = tax.blocking_cause_ids
    counts_by_cause: dict[str, int] = dict.fromkeys(sorted(cause_ids), 0)
    annotated: list[dict[str, Any]] = []
    blocking_count = 0
    for row, winner in zip(discrepancies, row_winner, strict=True):
        out_row = dict(row)
        out_row.pop("disposition", None)
        if winner is not None and winner not in invalid:
            entry = entry_by_id[winner]
            cause = entry["cause"]
            out_row["cause"] = cause
            out_row["disposition"] = {"id": winner, "cause": cause}
        else:
            cause = "unclassified"
            out_row["cause"] = cause
        counts_by_cause[cause] = counts_by_cause.get(cause, 0) + 1
        if cause not in cause_ids or cause in blocking_cause_ids:
            blocking_count += 1
        annotated.append(out_row)

    expired: list[str] = []
    expired_reasons: dict[str, str] = {}
    orphaned: list[str] = []
    for entry in entries:
        entry_id = entry["id"]
        if entry_id in invalid:
            expired.append(entry_id)
            expired_reasons[entry_id] = invalid[entry_id]
            continue
        if entry_rows[entry_id]:
            continue
        if entry["expires_on_source_change"]:
            expired.append(entry_id)
            if entry.get("pinned") is not None:
                rid = entry["record_id"]
                exact_key = (entry["subject"], entry["counterpart"], type(rid), rid)
                expired_reasons[entry_id] = "pinned_values_changed" if exact_key in seen_exact_keys else "no_live_rows"
            else:
                expired_reasons[entry_id] = "no_live_rows"
        else:
            orphaned.append(entry_id)

    return DispositionApplication(
        annotated_rows=tuple(annotated),
        counts_by_cause=counts_by_cause,
        blocking_count=blocking_count,
        unclassified_count=counts_by_cause.get("unclassified", 0),
        expired_entries=tuple(expired),
        expired_reasons=expired_reasons,
        orphaned_entries=tuple(orphaned),
    )


def load_dispositions(path: str | Path) -> dict[str, Any]:
    payload = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: dispositions document must be a JSON object")
    return payload
