"""Deterministic-arithmetic-checked discrepancy triage verifier with ``--replay`` artifacts.

Workflow:
1. **Evidence** (deterministic, no model): dated step-function comparison
   (``compare_dated_series`` with an ``as_of`` projection boundary) and
   structured discrepancy evidence bundle (``build_triage_evidence``).
2. **Request / Replay** (fail-closed): writes ``<out>/<slug>/request.json``;
   when ``--replay DIR`` is supplied, replays ``<replay>/<slug>/response.json``
   offline with strict JSON parsing. Without ``--replay`` or a caller-supplied
   responder, performs a dry run and sends nothing.
3. **Deterministic check** (no model): verifies the answer's ``cause`` is in the
   neutral taxonomy, ``confidence`` is finite in ``[0, 1]``, any GitHub code
   citations pin a 40-hex commit, and every classified (non-``unclassified``)
   answer carries plain arithmetic that evaluates to its stated ``equals``
   value AND matches an observed number at ``first_difference`` (local value,
   counterpart value, or their difference). Answers failing verification are
   recorded in ``check.json`` as ``rejected`` and NEVER proposed.

Adapted from the MIT-licensed ``axiom-mappings`` investigation & parameter
verification workflow.
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from refspec.crosswalk.arithmetic import (
    ArithmeticEvaluationError,
    evaluate_arithmetic,
    is_finite_number,
)
from refspec.crosswalk.dispositions import is_url, validate_pinned_code_url
from refspec.crosswalk.taxonomy import DisagreementTaxonomy, default_taxonomy, load_taxonomy
from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

TRIAGE_ARTIFACT_SCHEMA = "refspec.crosswalk.triage.v1"
DEFAULT_TRIAGE_MODEL = "deterministic-triage"
DEFAULT_TRIAGE_TOLERANCE = 0.005
MAX_CONFLICTS_PER_DATE = 16

SEVERITY_ORDER: tuple[str, ...] = (
    "disagree",
    "stale-local",
    "stale-counterpart",
    "uncovered-local",
    "uncovered-counterpart",
    "match",
    "no-overlap",
)
DISCREPANCY_VERDICTS: frozenset[str] = frozenset(
    {
        "disagree",
        "stale-local",
        "stale-counterpart",
        "uncovered-local",
        "uncovered-counterpart",
    }
)

SYSTEM_PROMPT = (
    "You investigate a disagreement between the local RefSpec encoding and an external "
    "counterpart for one mapped crosswalk item. Neither side is presumed right: the "
    "investigation may find the counterpart differs from law or primary source, the local "
    "encoding is wrong or out of date, the crosswalk mapping is wrong (wrong identifier, "
    "cell, unit, or period), or both state the same rule under different conventions. "
    "Read the evidence, choose one cause from the taxonomy, and show plain arithmetic "
    "reconciling the observed numbers. If the evidence does not settle it, answer "
    "`unclassified` and state what evidence is missing."
)

_ANSWER_REQUIRED_KEYS = frozenset({"cause", "confidence", "mechanism", "arithmetic", "citations", "next_action"})
_ARITHMETIC_KEYS = frozenset({"expression", "equals"})
_WRITABLE_ARTIFACT_NAMES: tuple[str, ...] = ("request.json", "response.json", "check.json", "proposal.json")


# ---------------------------------------------------------------------------
# Dated step-function series comparison (with as_of projection boundary)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DatedVersion:
    """One dated local value segment ``[start, end)`` from an identified source."""

    start: str
    end: str | None
    value: float
    source: str


def _runs(series: Sequence[tuple[str, float | None, str]]) -> list[tuple[str, float | None, str, str]]:
    out: list[tuple[str, float | None, str, str]] = []
    since: str | None = None
    last: object = object()
    for date_str, value, source in series:
        if value != last:
            since, last = date_str, value
        out.append((date_str, value, since or date_str, source))
    return out


def _local_timeline(versions: Sequence[DatedVersion]) -> list[tuple[str, float | None, str]]:
    if not versions:
        return []
    points = sorted({v.start for v in versions} | {v.end for v in versions if v.end is not None})
    start_rank = {d: idx for idx, d in enumerate(points)}
    ordered = sorted(enumerate(versions), key=lambda item: (item[1].start, item[0]))
    active_heap: list[tuple[int, int, DatedVersion]] = []
    pos = 0
    out: list[tuple[str, float | None, str]] = []
    for date_str in points:
        while pos < len(ordered) and ordered[pos][1].start <= date_str:
            orig_idx, ver = ordered[pos]
            heapq.heappush(active_heap, (-start_rank[ver.start], orig_idx, ver))
            pos += 1
        while active_heap and active_heap[0][2].end is not None and active_heap[0][2].end <= date_str:
            heapq.heappop(active_heap)
        latest = active_heap[0][2] if active_heap else None
        out.append((date_str, latest.value if latest is not None else None, latest.source if latest is not None else ""))
    return out


def _same_value(left: float, right: float, *, money: bool, tolerance: float) -> bool:
    return math.isclose(left, right, rel_tol=1e-9, abs_tol=tolerance if money else 1e-9)


def _advisory_hint(local_val: float | None, counterpart_val: float | None, *, money: bool) -> str | None:
    """Advisory arithmetic pattern hint for an investigator (never a verdict)."""
    if local_val is None or counterpart_val is None or local_val == counterpart_val:
        return None
    if counterpart_val != 0:
        ratio = local_val / counterpart_val
        for target_ratio, text in (
            (12.0, "ratio 12 (local larger): annual vs monthly?"),
            (1.0 / 12.0, "ratio 12 (counterpart larger): annual vs monthly?"),
            (100.0, "ratio 100 (local larger): percent vs fraction?"),
            (0.01, "ratio 100 (counterpart larger): percent vs fraction?"),
        ):
            if math.isclose(ratio, target_ratio, rel_tol=1e-6):
                return text
    if not money and abs(local_val - counterpart_val) < 1e-4:
        return "differs below 0.0001: rounded statement of same rate?"
    if money and abs(local_val - counterpart_val) < 1.0:
        return "differs by under 1.0: rounding convention?"
    return None


def _same_start_conflicts(
    start: str,
    group: Sequence[DatedVersion],
    *,
    money: bool,
    tolerance: float,
) -> list[str]:
    """Detect same-start-date local value conflicts in O(K) with bounded reporting per date."""
    if len(group) <= 1:
        return []
    min_ver: DatedVersion | None = None
    min_idx = -1
    max_ver: DatedVersion | None = None
    max_idx = -1
    has_nonfinite = False
    for idx, ver in enumerate(group):
        if not is_finite_number(ver.value):
            has_nonfinite = True
            continue
        val = float(ver.value)
        if min_ver is None or val < float(min_ver.value):
            min_ver, min_idx = ver, idx
        if max_ver is None or val > float(max_ver.value):
            max_ver, max_idx = ver, idx

    if (
        not has_nonfinite
        and min_ver is not None
        and max_ver is not None
        and _same_value(min_ver.value, max_ver.value, money=money, tolerance=tolerance)
    ):
        return []

    anchor = group[0]
    anchor_finite = is_finite_number(anchor.value)
    seen_labels: set[str] = set()
    reported: list[str] = []
    omitted = 0

    def _record(first: DatedVersion, second: DatedVersion) -> None:
        nonlocal omitted
        label = f"{start}: {first.source} vs {second.source}"
        if label in seen_labels:
            return
        if len(reported) < MAX_CONFLICTS_PER_DATE:
            seen_labels.add(label)
            reported.append(label)
        else:
            omitted += 1

    for ver in group[1:]:
        ver_finite = is_finite_number(ver.value)
        if not (
            anchor_finite
            and ver_finite
            and _same_value(anchor.value, ver.value, money=money, tolerance=tolerance)
        ):
            _record(anchor, ver)

    if not reported and min_ver is not None and max_ver is not None:
        if min_idx <= max_idx:
            _record(min_ver, max_ver)
        else:
            _record(max_ver, min_ver)

    reported.sort()
    if omitted:
        reported.append(f"{start}: ... ({omitted} additional conflicting source(s) omitted)")
    return reported


def compare_dated_series(
    target_id: str,
    local_versions: Sequence[DatedVersion],
    counterpart_series: Sequence[tuple[str, float | None]],
    *,
    as_of: str,
    money: bool = False,
    tolerance: float = DEFAULT_TRIAGE_TOLERANCE,
) -> dict[str, Any]:
    """Compare local and counterpart dated step functions with an ``as_of`` projection cutoff."""
    local_tl = _runs(_local_timeline(local_versions))
    counterpart_tl = _runs([(d, v, "") for d, v in sorted(counterpart_series, key=lambda item: item[0])])

    by_start: dict[str, list[DatedVersion]] = defaultdict(list)
    for ver in local_versions:
        by_start[ver.start].append(ver)
    conflicts: list[str] = []
    for start in sorted(by_start):
        conflicts.extend(_same_start_conflicts(start, by_start[start], money=money, tolerance=tolerance))

    points = sorted({d for d, *_ in local_tl} | {d for d, *_ in counterpart_tl})
    segments: list[dict[str, Any]] = []
    loc_idx = 0
    cp_idx = 0
    loc: float | None = None
    loc_since: str | None = None
    source: str | None = None
    cp: float | None = None
    cp_since: str | None = None

    for index, date_str in enumerate(points):
        while loc_idx < len(local_tl) and local_tl[loc_idx][0] <= date_str:
            _, loc, loc_since, source = local_tl[loc_idx]
            loc_idx += 1
        while cp_idx < len(counterpart_tl) and counterpart_tl[cp_idx][0] <= date_str:
            _, cp, cp_since, _ = counterpart_tl[cp_idx]
            cp_idx += 1
        if loc is None and cp is None:
            continue
        if loc is None:
            verdict = "uncovered-local"
        elif cp is None:
            verdict = "uncovered-counterpart"
        elif _same_value(loc, cp, money=money, tolerance=tolerance):
            verdict = "match"
        elif cp_since is not None and loc_since is not None and cp_since > loc_since:
            verdict = "stale-local"
        elif loc_since is not None and cp_since is not None and loc_since > cp_since:
            verdict = "stale-counterpart"
        else:
            verdict = "disagree"
        since_dates = [s for s in (loc_since, cp_since) if s is not None]
        projected = date_str > as_of or (bool(since_dates) and max(since_dates) > as_of)
        seg: dict[str, Any] = {
            "from": date_str,
            "to": points[index + 1] if index + 1 < len(points) else None,
            "verdict": verdict,
            "local": loc,
            "local_since": loc_since,
            "local_source": source or None,
            "counterpart": cp,
            "counterpart_since": cp_since,
            "projected": projected,
        }
        prev = segments[-1] if segments else None
        if (
            prev
            and prev["to"] == seg["from"]
            and all(prev[k] == seg[k] for k in ("verdict", "local", "counterpart", "projected", "local_source"))
        ):
            prev["to"] = seg["to"]
        else:
            segments.append(seg)

    for seg in segments:
        seg["hint"] = (
            _advisory_hint(seg["local"], seg["counterpart"], money=money) if seg["verdict"] != "match" else None
        )

    local_first = next((s["from"] for s in segments if s["local"] is not None), None)
    cp_first = next((s["from"] for s in segments if s["counterpart"] is not None), None)

    def _counts_for_present(seg: Mapping[str, Any]) -> bool:
        if seg["projected"]:
            return False
        if seg["verdict"] == "uncovered-local":
            return local_first is not None and seg["from"] > local_first
        if seg["verdict"] == "uncovered-counterpart":
            return cp_first is not None and seg["from"] > cp_first
        return True

    for seg in segments:
        seg["eligible"] = _counts_for_present(seg)

    current = [s for s in segments if s["eligible"]]
    worst = min((s["verdict"] for s in current), key=SEVERITY_ORDER.index, default="no-overlap")
    return {
        "target": target_id,
        "as_of": as_of,
        "verdict": worst,
        "money": money,
        "tolerance": tolerance,
        "conflicts": conflicts,
        "current": dict(Counter(s["verdict"] for s in current)),
        "projected": dict(Counter(s["verdict"] for s in segments if s["projected"])),
        "segments": segments,
    }


def first_difference(comparison: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the first verdict-eligible discrepancy segment matching the comparison's worst verdict."""
    verdict = comparison.get("verdict")
    if not isinstance(verdict, str) or verdict not in DISCREPANCY_VERDICTS:
        return None
    for seg in comparison.get("segments") or []:
        if not isinstance(seg, Mapping):
            continue
        if "eligible" in seg:
            if not seg.get("eligible"):
                continue
        elif seg.get("projected"):
            continue
        if seg.get("verdict") == verdict:
            return dict(seg)
    return None


# ---------------------------------------------------------------------------
# Triage evidence, schema, request, deterministic check, and replay
# ---------------------------------------------------------------------------


def triage_slug(key: str) -> str:
    """Collision-resistant filesystem-safe deterministic artifact slug for one finding key."""
    if not isinstance(key, str) or not key.strip():
        raise ValueError("finding key must be a non-empty string")
    normalized = key.strip()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", normalized)[:120].strip("._") or "finding"
    return f"{prefix}-{digest}"


def triage_request_sha256(request: Mapping[str, Any]) -> str:
    """Canonical ``sha256:<64-hex>`` digest binding a triage request to its replay response."""
    canonical = {
        key: request[key]
        for key in ("schema", "finding_key", "model", "system", "user", "response_schema")
        if key in request
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_triage_evidence(
    finding: Mapping[str, Any],
    *,
    comparison: Mapping[str, Any] | None = None,
    extra_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the deterministic evidence bundle fed to triage verification."""
    first = first_difference(comparison) if comparison is not None else finding.get("first_difference")
    bundle: dict[str, Any] = {
        "finding": dict(finding),
        "verdict": comparison.get("verdict") if comparison is not None else finding.get("verdict"),
        "first_difference": dict(first) if isinstance(first, Mapping) else None,
    }
    if comparison is not None:
        bundle["recent_segments"] = [
            seg for seg in comparison.get("segments") or [] if isinstance(seg, Mapping) and not seg.get("projected")
        ][-8:]
        bundle["as_of"] = comparison.get("as_of")
        if "money" in comparison:
            bundle["money"] = comparison["money"]
        if "tolerance" in comparison:
            bundle["tolerance"] = comparison["tolerance"]
    else:
        if "as_of" in finding:
            bundle["as_of"] = finding["as_of"]
        if "money" in finding:
            bundle["money"] = finding["money"]
        if "tolerance" in finding:
            bundle["tolerance"] = finding["tolerance"]
    if extra_evidence:
        bundle["extra"] = dict(extra_evidence)
    return bundle


def build_triage_schema(taxonomy: DisagreementTaxonomy | None = None) -> dict[str, Any]:
    """Return the strict JSON Schema constraining structured triage responses."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    return {
        "type": "object",
        "additionalProperties": False,
        "required": sorted(_ANSWER_REQUIRED_KEYS),
        "properties": {
            "cause": {"type": "string", "enum": sorted(tax.cause_ids)},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "mechanism": {"type": "string", "minLength": 1},
            "arithmetic": {
                "type": "object",
                "additionalProperties": False,
                "required": ["expression", "equals"],
                "properties": {
                    "expression": {"type": "string"},
                    "equals": {"type": "number"},
                },
            },
            "citations": {"type": "array", "items": {"type": "string"}},
            "next_action": {"type": "string", "minLength": 1},
        },
    }


def build_triage_request(
    bundle: Mapping[str, Any],
    taxonomy: DisagreementTaxonomy | None = None,
    *,
    model: str = DEFAULT_TRIAGE_MODEL,
    finding_key: str | None = None,
) -> dict[str, Any]:
    """Construct the deterministic triage request payload written to ``request.json``."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    causes_prompt = [{"id": c.id, "meaning": c.meaning, "blocks": c.blocks} for c in tax.causes]
    user = (
        "Causes (pick one):\n"
        + json.dumps(causes_prompt, indent=1)
        + "\n\nArithmetic: an expression of finite numbers and + - * / that evaluates to `equals`, "
        "where `equals` matches one of the observed numbers at `first_difference` "
        "(local value, counterpart value, or their difference). Use an empty expression and 0 only "
        "when answering `unclassified`.\n\nEvidence:\n"
        + json.dumps(bundle, indent=1, default=str, sort_keys=True)
    )
    resolved_key = finding_key
    if resolved_key is None and isinstance(bundle.get("finding"), Mapping):
        raw_key = bundle["finding"].get("key")
        if isinstance(raw_key, str) and raw_key.strip():
            resolved_key = raw_key.strip()
    request: dict[str, Any] = {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "finding_key": resolved_key,
        "model": model,
        "system": SYSTEM_PROMPT,
        "user": user,
        "response_schema": build_triage_schema(tax),
    }
    request["request_sha256"] = triage_request_sha256(request)
    return request


def _observed_numbers(first: Mapping[str, Any]) -> list[float]:
    local_raw = first["local"] if "local" in first else first.get("axiom")
    cp_raw = first["counterpart"] if "counterpart" in first else first.get("pe")
    loc = float(local_raw) if is_finite_number(local_raw) else None  # type: ignore[arg-type]
    cp = float(cp_raw) if is_finite_number(cp_raw) else None  # type: ignore[arg-type]
    observed: list[float] = []
    if loc is not None:
        observed.append(loc)
    if cp is not None:
        observed.append(cp)
    if loc is not None and cp is not None:
        observed.append(abs(loc - cp))
        signed = loc - cp
        if not any(math.isclose(signed, existing, abs_tol=1e-12) for existing in observed):
            observed.append(signed)
    return observed


def verify_triage_answer(
    answer: object,
    bundle: Mapping[str, Any],
    taxonomy: DisagreementTaxonomy | None = None,
    *,
    tolerance: float = DEFAULT_TRIAGE_TOLERANCE,
) -> list[str]:
    """Deterministically verify a triage answer (empty list means eligible for proposal)."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    if not isinstance(answer, Mapping):
        return ["triage answer must be a JSON object"]

    problems: list[str] = []
    unknown = set(answer) - _ANSWER_REQUIRED_KEYS
    if unknown:
        problems.append(f"triage answer has unknown keys: {sorted(unknown)}")
    missing = sorted(_ANSWER_REQUIRED_KEYS - set(answer))
    if missing:
        problems.append(f"triage answer is missing required keys: {missing}")

    cause = answer.get("cause")
    if not isinstance(cause, str) or cause not in tax.cause_ids:
        problems.append(f"cause {cause!r} is not in the taxonomy ({sorted(tax.cause_ids)})")

    confidence = answer.get("confidence")
    if not is_finite_number(confidence) or not 0.0 <= float(confidence) <= 1.0:  # type: ignore[arg-type]
        problems.append(f"confidence must be a finite number between 0 and 1, got {confidence!r}")

    for field_name in ("mechanism", "next_action"):
        val = answer.get(field_name)
        if not isinstance(val, str) or not val.strip():
            problems.append(f"{field_name} must be a non-empty string")

    citations = answer.get("citations")
    if not isinstance(citations, list) or not all(isinstance(c, str) and c.strip() for c in citations):
        problems.append("citations must be a list of non-empty strings")
    else:
        for index, citation in enumerate(citations):
            if is_url(citation):
                pin_err = validate_pinned_code_url(citation, f"citations[{index}]")
                if pin_err:
                    problems.append(pin_err)

    # Validate the arithmetic object schema BEFORE branching on `unclassified`.
    arithmetic = answer.get("arithmetic")
    arith_valid_shape = False
    expression: object = None
    equals: object = None
    if not isinstance(arithmetic, Mapping):
        problems.append("triage answer requires an `arithmetic` object with `expression` and `equals`")
    else:
        unknown_arith = set(arithmetic) - _ARITHMETIC_KEYS
        if unknown_arith:
            problems.append(f"arithmetic has unknown keys: {sorted(unknown_arith)}")
        missing_arith = sorted(_ARITHMETIC_KEYS - set(arithmetic))
        if missing_arith:
            problems.append(f"arithmetic is missing required keys: {missing_arith}")
        expression = arithmetic.get("expression")
        equals = arithmetic.get("equals")
        if not isinstance(expression, str):
            problems.append("arithmetic.expression must be a string")
        if not is_finite_number(equals):
            problems.append(f"arithmetic.equals must be a finite number, got {equals!r}")
        arith_valid_shape = (
            not unknown_arith
            and not missing_arith
            and isinstance(expression, str)
            and is_finite_number(equals)
        )

    if cause == "unclassified":
        if arith_valid_shape:
            assert isinstance(expression, str)
            equals_num = float(equals)  # type: ignore[arg-type]
            if expression.strip():
                try:
                    evaluated = evaluate_arithmetic(expression)
                except ArithmeticEvaluationError as exc:
                    problems.append(f"unclassified arithmetic expression must be empty or evaluate ({exc})")
                else:
                    if not math.isclose(evaluated, equals_num, abs_tol=tolerance, rel_tol=1e-9):
                        problems.append(f"arithmetic mismatch: {expression} = {evaluated}, not {equals}")
            elif not math.isclose(equals_num, 0.0, abs_tol=1e-12, rel_tol=0.0):
                problems.append(f"unclassified empty arithmetic must set equals=0, got {equals!r}")
        return problems

    if not arith_valid_shape:
        return problems

    assert isinstance(expression, str)
    if not expression.strip():
        problems.append("a classified answer needs non-empty arithmetic that evaluates")
        return problems
    try:
        evaluated = evaluate_arithmetic(expression)
    except ArithmeticEvaluationError as exc:
        problems.append(f"a classified answer needs arithmetic that evaluates ({exc})")
        return problems

    equals_num = float(equals)  # type: ignore[arg-type]
    if not math.isclose(evaluated, equals_num, abs_tol=tolerance, rel_tol=1e-9):
        problems.append(f"arithmetic mismatch: {expression} = {evaluated}, not {equals}")

    bundle_verdict = bundle.get("verdict")
    if bundle_verdict is not None and (
        not isinstance(bundle_verdict, str) or bundle_verdict not in DISCREPANCY_VERDICTS
    ):
        problems.append(
            f"a classified answer requires a discrepancy verdict ({sorted(DISCREPANCY_VERDICTS)}), "
            f"not {bundle_verdict!r}"
        )
        return problems

    first = bundle.get("first_difference")
    if not isinstance(first, Mapping):
        problems.append(
            "a classified answer requires a `first_difference` observation with at least one finite numeric value"
        )
        return problems
    if first.get("projected") is True or first.get("eligible") is False:
        problems.append("a classified answer cannot rely on a projected or verdict-excluded `first_difference`")
        return problems
    seg_verdict = first.get("verdict")
    if seg_verdict is not None and (not isinstance(seg_verdict, str) or seg_verdict not in DISCREPANCY_VERDICTS):
        problems.append(
            f"a classified answer cannot rely on a non-discrepancy `first_difference` verdict ({seg_verdict!r})"
        )
        return problems
    if bundle_verdict is not None and seg_verdict is not None and bundle_verdict != seg_verdict:
        problems.append(
            f"bundle verdict ({bundle_verdict!r}) contradicts `first_difference` verdict ({seg_verdict!r})"
        )
        return problems

    effective_verdict = seg_verdict if seg_verdict is not None else bundle_verdict
    local_raw = first["local"] if "local" in first else first.get("axiom")
    cp_raw = first["counterpart"] if "counterpart" in first else first.get("pe")
    has_loc = is_finite_number(local_raw)
    has_cp = is_finite_number(cp_raw)

    raw_comp_tol = bundle.get("tolerance")
    comp_tol = float(raw_comp_tol) if is_finite_number(raw_comp_tol) and float(raw_comp_tol) >= 0 else tolerance  # type: ignore[arg-type]
    abs_tol = comp_tol if bundle.get("money") is not False else 1e-9

    if has_loc and has_cp:
        if effective_verdict in {"uncovered-local", "uncovered-counterpart"}:
            problems.append(
                f"both local and counterpart values are present, contradicting verdict {effective_verdict!r}"
            )
            return problems
        if math.isclose(float(local_raw), float(cp_raw), abs_tol=abs_tol, rel_tol=1e-9):  # type: ignore[arg-type]
            problems.append(
                "a classified answer requires an actual discrepancy at `first_difference` "
                "(local and counterpart values are equal within tolerance)"
            )
            return problems
    elif effective_verdict == "uncovered-local":
        if local_raw is not None or not has_cp:
            problems.append(
                "verdict 'uncovered-local' requires missing local value and finite counterpart value at `first_difference`"
            )
            return problems
    elif effective_verdict == "uncovered-counterpart":
        if cp_raw is not None or not has_loc:
            problems.append(
                "verdict 'uncovered-counterpart' requires finite local value and missing counterpart value at `first_difference`"
            )
            return problems
    elif effective_verdict in {"disagree", "stale-local", "stale-counterpart"}:
        problems.append(
            f"verdict {effective_verdict!r} requires finite numeric values on both sides at `first_difference`"
        )
        return problems

    as_of = bundle.get("as_of")
    loc_since = first.get("local_since")
    cp_since = first.get("counterpart_since")
    if isinstance(as_of, str) and as_of.strip():
        for date_field, date_val in (
            ("from", first.get("from")),
            ("local_since", loc_since),
            ("counterpart_since", cp_since),
        ):
            if isinstance(date_val, str) and date_val.strip() and date_val > as_of:
                problems.append(
                    f"`first_difference.{date_field}` ({date_val!r}) exceeds as_of cutoff ({as_of!r})"
                )
                return problems
    if isinstance(loc_since, str) and loc_since.strip() and isinstance(cp_since, str) and cp_since.strip():
        if effective_verdict == "stale-local" and not (cp_since > loc_since):
            problems.append(
                f"verdict 'stale-local' contradicts dates (local_since={loc_since!r}, counterpart_since={cp_since!r})"
            )
            return problems
        if effective_verdict == "stale-counterpart" and not (loc_since > cp_since):
            problems.append(
                f"verdict 'stale-counterpart' contradicts dates (local_since={loc_since!r}, counterpart_since={cp_since!r})"
            )
            return problems
        if effective_verdict == "disagree" and loc_since != cp_since:
            problems.append(
                f"verdict 'disagree' contradicts unequal dates (local_since={loc_since!r}, counterpart_since={cp_since!r})"
            )
            return problems

    observed = _observed_numbers(first)
    if not observed:
        problems.append(
            "a classified answer requires at least one finite observed number at `first_difference` "
            "(cannot clear blocking status without numeric observation)"
        )
        return problems
    if not any(math.isclose(equals_num, obs, abs_tol=tolerance, rel_tol=1e-9) for obs in observed):
        problems.append(f"the arithmetic's result {equals} is none of the observed numbers {observed}")

    return problems


@dataclass(frozen=True, slots=True)
class TriageCallResult:
    """Outcome of a replay or pluggable responder call (fail-closed)."""

    payload: dict[str, Any] | None
    model: str
    raw_text: str | None = None
    stop_reason: str | None = None
    usage: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None


def _load_strict_json(path: Path) -> Any:
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )


def _load_replay_response(
    replay_dir: Path,
    slug_name: str,
    default_model: str,
    *,
    expected_key: str,
    expected_request_sha256: str,
) -> TriageCallResult:
    response_path = replay_dir / slug_name / "response.json"
    if not response_path.is_file():
        return TriageCallResult(None, default_model, error=f"missing replay artifact: {response_path}")
    try:
        recorded = _load_strict_json(response_path)
    except (OSError, ValueError) as exc:
        return TriageCallResult(None, default_model, error=f"invalid replay JSON ({response_path}): {exc}")
    if not isinstance(recorded, Mapping):
        return TriageCallResult(None, default_model, error="replay response.json must be a JSON object")

    recorded_key = recorded.get("finding_key")
    if recorded_key != expected_key:
        return TriageCallResult(
            None,
            default_model,
            error=f"replay response finding_key mismatch: expected {expected_key!r}, got {recorded_key!r}",
        )
    recorded_digest = recorded.get("request_sha256")
    if recorded_digest != expected_request_sha256:
        return TriageCallResult(
            None,
            default_model,
            error=(
                "replay response request_sha256 mismatch: "
                f"expected {expected_request_sha256!r}, got {recorded_digest!r}"
            ),
        )

    stop_reason = recorded.get("stop_reason")
    error = recorded.get("error")
    model = str(recorded.get("model") or default_model)
    raw_text = recorded.get("raw_text") if isinstance(recorded.get("raw_text"), str) else None
    usage = recorded.get("usage") if isinstance(recorded.get("usage"), Mapping) else {}
    if stop_reason == "refusal":
        return TriageCallResult(None, model, raw_text, "refusal", usage, error=str(error or "the responder declined"))
    if error:
        return TriageCallResult(None, model, raw_text, str(stop_reason) if stop_reason else None, usage, error=str(error))
    payload = recorded.get("payload")
    if payload is None and raw_text is not None:
        try:
            payload = json.loads(
                raw_text,
                object_pairs_hook=reject_duplicate_keys,
                parse_constant=reject_nonfinite_constant,
            )
        except ValueError as exc:
            return TriageCallResult(None, model, raw_text, str(stop_reason) if stop_reason else None, usage, error=f"not JSON: {exc}")
    if not isinstance(payload, dict):
        return TriageCallResult(None, model, raw_text, str(stop_reason) if stop_reason else None, usage, error="replay payload must be a JSON object")
    return TriageCallResult(payload, model, raw_text, str(stop_reason) if stop_reason else None, usage, error=None)


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` via temp-file + ``os.replace`` so destination symlinks are never followed."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _paths_overlap(out_root: Path, replay_root: Path, slug_name: str) -> bool:
    out_root_res = out_root.resolve()
    replay_root_res = replay_root.resolve()
    out_dir = out_root / slug_name
    replay_dir = replay_root / slug_name
    out_dir_res = out_dir.resolve()
    replay_dir_res = replay_dir.resolve()
    replay_response_res = (replay_dir / "response.json").resolve()
    if (
        out_root_res == replay_root_res
        or out_dir_res == replay_dir_res
        or replay_response_res.is_relative_to(out_dir_res)
    ):
        return True
    protected = {replay_root_res, replay_dir_res, replay_response_res}
    for artifact_name in _WRITABLE_ARTIFACT_NAMES:
        dest_res = (out_dir / artifact_name).resolve()
        if dest_res in protected:
            return True
    return False


def run_triage(
    key: str,
    finding: Mapping[str, Any],
    *,
    out_dir: str | Path,
    taxonomy: DisagreementTaxonomy | None = None,
    comparison: Mapping[str, Any] | None = None,
    replay_dir: str | Path | None = None,
    responder: Callable[[Mapping[str, Any]], TriageCallResult] | None = None,
    model: str = DEFAULT_TRIAGE_MODEL,
    extra_evidence: Mapping[str, Any] | None = None,
    tolerance: float = DEFAULT_TRIAGE_TOLERANCE,
) -> dict[str, Any]:
    """Gather deterministic evidence, optionally replay/call responder, check arithmetic, and write artifacts."""
    tax = taxonomy if taxonomy is not None else default_taxonomy()
    slug_name = triage_slug(key)
    out_root = Path(out_dir)
    replay_root = Path(replay_dir) if replay_dir is not None else None
    if replay_root is not None and _paths_overlap(out_root, replay_root, slug_name):
        raise ValueError(
            "out_dir must not overlap replay_dir: refusing to overwrite recorded replay artifacts in place "
            f"(replay={replay_dir}, out={out_dir})"
        )

    artifact_dir = out_root / slug_name
    artifact_dir.mkdir(parents=True, exist_ok=True)

    bundle = build_triage_evidence(finding, comparison=comparison, extra_evidence=extra_evidence)
    req = build_triage_request(bundle, tax, model=model, finding_key=key)
    req_digest = req["request_sha256"]

    request_path = artifact_dir / "request.json"
    response_path = artifact_dir / "response.json"
    check_path = artifact_dir / "check.json"

    # Load replay input from the distinct replay directory before refreshing output artifacts.
    call_result: TriageCallResult | None = None
    if replay_root is not None:
        call_result = _load_replay_response(
            replay_root,
            slug_name,
            model,
            expected_key=key,
            expected_request_sha256=req_digest,
        )

    # Clear stale prior-run outputs before emitting current artifacts so reruns and dry-runs
    # never leave old response.json / check.json beside a fresh request.json.
    for stale_path in (response_path, check_path):
        if stale_path.exists() or stale_path.is_symlink():
            stale_path.unlink()

    _atomic_write_text(request_path, json.dumps(req, indent=2, sort_keys=True, default=str) + "\n")

    if replay_dir is not None:
        assert call_result is not None
    elif responder is not None:
        try:
            call_result = responder(req)
        except Exception as exc:  # noqa: BLE001 - fail-closed responder boundary
            call_result = TriageCallResult(None, model, error=f"{type(exc).__name__}: {exc}")
    else:
        return {"key": key, "status": "dry-run", "request": str(request_path), "request_sha256": req_digest}

    response_doc = {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "finding_key": key,
        "request_sha256": req_digest,
        "payload": call_result.payload,
        "model": call_result.model,
        "raw_text": call_result.raw_text,
        "stop_reason": call_result.stop_reason,
        "usage": dict(call_result.usage),
        "error": call_result.error,
        "date": datetime.now(UTC).date().isoformat(),
    }
    _atomic_write_text(response_path, json.dumps(response_doc, indent=2, sort_keys=True) + "\n")

    if call_result.error or call_result.payload is None:
        err_msg = call_result.error or "empty triage payload"
        check_doc = {
            "schema": TRIAGE_ARTIFACT_SCHEMA,
            "key": key,
            "request_sha256": req_digest,
            "status": "error",
            "problems": [err_msg],
            "blocks": True,
        }
        _atomic_write_text(check_path, json.dumps(check_doc, indent=2, sort_keys=True) + "\n")
        return {"key": key, "status": "error", "error": err_msg, "blocks": True, "check": str(check_path)}

    problems = verify_triage_answer(call_result.payload, bundle, tax, tolerance=tolerance)
    status = "rejected" if problems else "proposed"
    blocks = True if problems else tax.is_blocking(call_result.payload.get("cause"))
    check_doc = {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "key": key,
        "request_sha256": req_digest,
        "status": status,
        "problems": problems,
        "blocks": blocks,
    }
    _atomic_write_text(check_path, json.dumps(check_doc, indent=2, sort_keys=True) + "\n")

    record: dict[str, Any] = {
        "key": key,
        "status": status,
        "problems": problems,
        "blocks": blocks,
        "answer": call_result.payload,
        "model": call_result.model,
        "request_sha256": req_digest,
        "artifact_dir": str(artifact_dir),
    }
    if not problems:
        record["proposal"] = {
            "key": key,
            "current_cause": finding.get("cause", "unclassified"),
            "candidate": {
                "cause": call_result.payload["cause"],
                "mechanism": call_result.payload["mechanism"],
                "arithmetic": call_result.payload["arithmetic"],
                "citations": call_result.payload["citations"],
                "confidence": call_result.payload["confidence"],
                "next_action": call_result.payload["next_action"],
                "model": call_result.model,
            },
            "accept": None,
        }
    return record


def _finding_key(finding: Mapping[str, Any]) -> str:
    if isinstance(finding.get("key"), str) and finding["key"].strip():
        return finding["key"].strip()
    subject = finding.get("subject") or finding.get("program")
    record = finding.get("record_id") or finding.get("variable")
    if isinstance(subject, str) and subject.strip() and record is not None and str(record).strip():
        return f"{subject.strip()}:{str(record).strip()}"
    raise ValueError("each finding must define `key` or (`subject`/`program` and `record_id`/`variable`)")


def _load_findings_file(path: Path) -> list[dict[str, Any]]:
    payload = _load_strict_json(path)
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, Mapping) and isinstance(payload.get("findings"), list):
        rows = payload["findings"]
    else:
        raise ValueError(f"{path}: expected a JSON list or an object with a `findings` list")
    if not all(isinstance(row, Mapping) for row in rows):
        raise ValueError(f"{path}: every finding entry must be a JSON object")
    return [dict(row) for row in rows]


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="refspec.crosswalk.triage", description=__doc__)
    parser.add_argument("--findings", type=Path, required=True, help="JSON file of discrepancy findings")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--finding", action="append", help="Specific finding key (repeatable)")
    selection.add_argument("--unclassified", action="store_true", help="Select every unclassified finding")
    parser.add_argument("--taxonomy", type=Path, default=None, help="Optional taxonomy JSON file")
    parser.add_argument("--out", type=Path, required=True, help="Directory to write triage artifacts")
    parser.add_argument("--replay", type=Path, default=None, help="Directory of recorded responses for offline replay")
    parser.add_argument("--model", default=DEFAULT_TRIAGE_MODEL)
    parser.add_argument("--fail-on-rejected", action="store_true", help="Exit 1 if any finding is rejected or errored")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON records")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.replay is not None and args.out.resolve() == args.replay.resolve():
            raise ValueError(
                "out_dir must not overlap replay_dir: refusing to overwrite recorded replay artifacts in place "
                f"(replay={args.replay}, out={args.out})"
            )
        taxonomy = load_taxonomy(args.taxonomy) if args.taxonomy is not None else default_taxonomy()
        findings = _load_findings_file(args.findings)
        by_key: dict[str, dict[str, Any]] = {}
        seen_slugs: dict[str, str] = {}
        for row in findings:
            key = _finding_key(row)
            if key in by_key:
                raise ValueError(f"duplicate finding key {key!r} in {args.findings}")
            slug = triage_slug(key)
            if slug in seen_slugs:
                raise ValueError(
                    f"finding keys {seen_slugs[slug]!r} and {key!r} collide on artifact slug {slug!r}"
                )
            seen_slugs[slug] = key
            by_key[key] = row
        if args.finding:
            missing = [k for k in args.finding if k not in by_key]
            if missing:
                raise KeyError(f"finding(s) not found in {args.findings}: {missing}")
            selected_keys = list(args.finding)
        else:
            selected_keys = [
                _finding_key(row) for row in findings if row.get("cause", "unclassified") == "unclassified"
            ]
        records = [
            run_triage(
                key,
                by_key[key],
                out_dir=args.out,
                taxonomy=taxonomy,
                replay_dir=args.replay,
                model=args.model,
            )
            for key in selected_keys
        ]
    except (OSError, ValueError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(records, indent=2, sort_keys=True))
    else:
        for rec in records:
            detail = ""
            if rec["status"] == "error":
                detail = f"  {rec.get('error', '')}"
            elif rec["status"] == "rejected":
                detail = f"  {'; '.join(rec.get('problems', ()))}"
            print(f"{rec['status']:9} {rec['key']}{detail}")

    if args.fail_on_rejected and any(rec["status"] in ("rejected", "error") for rec in records):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
