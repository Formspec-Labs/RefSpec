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


def _reconcile_source_pins(
    doc_pins: Mapping[str, Any] | None,
    entry_pins: Mapping[str, Any] | None,
    label: str,
) -> tuple[dict[str, Any], list[str]]:
    """Combine document-level and entry-level source_pins while refusing conflicting pins."""
    merged: dict[str, Any] = dict(doc_pins) if isinstance(doc_pins, Mapping) else {}
    errors: list[str] = []
    if not isinstance(entry_pins, Mapping):
        return merged, errors
    for source_name, entry_pin in entry_pins.items():
        if source_name not in merged:
            merged[source_name] = entry_pin
            continue
        doc_norm = _normalize_pin_constraints(merged[source_name])
        entry_norm = _normalize_pin_constraints(entry_pin)
        if doc_norm is None or entry_norm is None:
            continue
        combined = dict(doc_norm)
        conflict = False
        for field_key, val in entry_norm.items():
            if field_key in combined and combined[field_key] != val:
                errors.append(
                    f"{label}.source_pins.{source_name} conflicts with document source_pins.{source_name} "
                    f"on {field_key} ({val!r} != {combined[field_key]!r})"
                )
                conflict = True
            else:
                combined[field_key] = val
        if not conflict:
            merged[source_name] = next(iter(combined.values())) if len(combined) == 1 else combined
    return merged, errors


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


def _validate_row_arithmetic(items: object, label: str) -> list[str]:
    if not isinstance(items, list) or not items:
        return [f"{label}: evidence.row_arithmetic must be a non-empty list"]
    errors: list[str] = []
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
        equals = item.get("equals")
        valid_equals = is_finite_number(equals) or (
            isinstance(equals, list) and bool(equals) and all(is_finite_number(v) for v in equals)
        )
        if not valid_equals:
            errors.append(f"{item_label} needs a finite numeric `equals` value or non-empty list of them")
        tolerance = item.get("tolerance", DEFAULT_ARITHMETIC_TOLERANCE)
        if not is_finite_number(tolerance) or float(tolerance) < 0:  # type: ignore[arg-type]
            errors.append(f"{item_label} tolerance must be finite and >= 0")
    return errors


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
) -> list[str]:
    if not isinstance(evidence, Mapping):
        return [f"{label} needs an `evidence` object with mechanism and verifiable proof"]
    errors: list[str] = []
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
        errors.extend(_validate_row_arithmetic(evidence["row_arithmetic"], label))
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
    return errors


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

    entries = document.get("entries")
    if not isinstance(entries, list):
        return [*errors, "dispositions `entries` must be a list"]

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
        if not isinstance(cause, str) or cause not in tax.cause_ids:
            errors.append(f"{label} cause must be one of {sorted(tax.cause_ids)}; got {cause!r}")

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
        merged_pins, pin_conflicts = _reconcile_source_pins(doc_pins, entry_pins, label)
        errors.extend(pin_conflicts)

        pinned = entry.get("pinned")
        if pinned is not None:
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

        binding = entry.get("selector_binding")
        if has_subject_all and binding is None:
            errors.append(f"{label} `subject_all: true` requires a `selector_binding` (no unbounded selectors)")
        if binding is not None:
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

        evidence = entry.get("evidence")
        errors.extend(_validate_evidence(evidence, entry.get("linked_issue"), label, repo_root))

        if expires is True and isinstance(cause, str) and cause in tax.cause_ids and not tax.is_blocking(cause):
            has_live_binding = (
                bool(merged_pins)
                or (isinstance(pinned, Mapping) and bool(pinned))
                or (isinstance(binding, Mapping) and bool(binding))
                or (
                    isinstance(evidence, Mapping)
                    and isinstance(evidence.get("row_arithmetic"), list)
                    and bool(evidence["row_arithmetic"])
                )
            )
            if not has_live_binding:
                errors.append(
                    f"{label}: expiring non-blocking disposition (cause={cause!r}, expires_on_source_change=true) "
                    "requires at least one live evidence binding (source_pins, pinned, selector_binding, or "
                    "evidence.row_arithmetic)"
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
    errors = validate_dispositions(dispositions_doc, taxonomy=tax, repo_root=repo_root)
    if errors:
        raise DispositionValidationError(errors)

    doc_pins = dispositions_doc.get("source_pins") if isinstance(dispositions_doc.get("source_pins"), Mapping) else None
    entries = list(dispositions_doc["entries"])
    entry_by_id = {entry["id"]: entry for entry in entries}

    # Pre-index selectors by (subject, counterpart, type(rid), rid) and (subject, counterpart)
    # so matching scales in O(rows + total_selector_items) instead of O(rows * entries * selector_size).
    by_exact_rid: dict[tuple[str, str, type, Any], list[Mapping[str, Any]]] = defaultdict(list)
    by_subject_all: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for entry in entries:
        subject = entry["subject"]
        counterpart = entry["counterpart"]
        if entry.get("record_id") is not None:
            rid = entry["record_id"]
            by_exact_rid[(subject, counterpart, type(rid), rid)].append(entry)
        elif entry.get("record_ids") is not None:
            for rid in entry["record_ids"]:
                by_exact_rid[(subject, counterpart, type(rid), rid)].append(entry)
        elif entry.get("subject_all") is True:
            by_subject_all[(subject, counterpart)].append(entry)

    # Pass 1: tentative match + strict conservation check (one row -> at most one entry)
    row_winner: list[str | None] = [None] * len(discrepancies)
    entry_rows: dict[str, list[Mapping[str, Any]]] = {entry["id"]: [] for entry in entries}
    pin_failed: dict[str, bool] = {entry["id"]: False for entry in entries}
    conflicts: list[str] = []

    for idx, row in enumerate(discrepancies):
        if not isinstance(row, Mapping):
            raise DispositionValidationError([f"discrepancies[{idx}] must be an object"])
        subject = row.get("subject")
        counterpart = row.get("counterpart")
        row_rid = row.get("record_id")
        if (
            isinstance(subject, str)
            and isinstance(counterpart, str)
            and _valid_record_scalar(row_rid)
        ):
            candidates: tuple[Mapping[str, Any], ...] = (
                *by_exact_rid.get((subject, counterpart, type(row_rid), row_rid), ()),
                *by_subject_all.get((subject, counterpart), ()),
            )
        else:
            candidates = ()
        matched_ids: list[str] = []
        for entry in candidates:
            pinned = entry.get("pinned")
            if pinned is not None and not _pinned_values_hold(pinned, row, pin_tolerance):
                pin_failed[entry["id"]] = True
                continue
            matched_ids.append(entry["id"])
        if len(matched_ids) > 1:
            conflicts.append(
                f"discrepancies[{idx}] ({row.get('subject')}:{row.get('record_id')}) claimed by multiple entries: "
                f"{matched_ids}"
            )
        elif len(matched_ids) == 1:
            winner = matched_ids[0]
            row_winner[idx] = winner
            entry_rows[winner].append(row)

    if conflicts:
        raise DispositionConservationError(conflicts)

    # Pass 2: verify source pins, selector bindings, and row arithmetic; expire on any drift
    invalid: dict[str, str] = {}
    for entry in entries:
        entry_id = entry["id"]
        rows = entry_rows[entry_id]
        entry_pins = entry.get("source_pins") if isinstance(entry.get("source_pins"), Mapping) else None
        merged_pins, pin_conflicts = _reconcile_source_pins(doc_pins, entry_pins, entry_id)
        if pin_conflicts:
            invalid[entry_id] = "source_pin_conflict"
            continue
        pin_reason = _source_pins_hold(merged_pins or None, current_source_pins)
        if pin_reason is not None and (entry["expires_on_source_change"] or entry.get("source_pins")):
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
    counts_by_cause: dict[str, int] = dict.fromkeys(sorted(tax.cause_ids), 0)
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
        if tax.is_blocking(cause):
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
            expired_reasons[entry_id] = "pinned_values_changed" if pin_failed[entry_id] else "no_live_rows"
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
