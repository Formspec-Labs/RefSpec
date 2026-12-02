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
import json
import math
import re
import sys
from collections import Counter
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

SEVERITY_ORDER: tuple[str, ...] = (
    "disagree",
    "stale-local",
    "stale-counterpart",
    "uncovered-local",
    "uncovered-counterpart",
    "match",
    "no-overlap",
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
    points = sorted({v.start for v in versions} | {v.end for v in versions if v.end is not None})
    out: list[tuple[str, float | None, str]] = []
    for date_str in points:
        active = [v for v in versions if v.start <= date_str and (v.end is None or date_str < v.end)]
        latest = max(active, key=lambda v: v.start, default=None)
        out.append((date_str, latest.value if latest is not None else None, latest.source if latest is not None else ""))
    return out


def _at_date(
    timeline: Sequence[tuple[str, float | None, str, str]],
    date_str: str,
) -> tuple[float | None, str | None, str | None]:
    current: tuple[float | None, str | None, str | None] = (None, None, None)
    for d, value, since, source in timeline:
        if d > date_str:
            break
        current = (value, since, source)
    return current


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
    conflicts = sorted(
        {
            f"{a.start}: {a.source} vs {b.source}"
            for i, a in enumerate(local_versions)
            for b in local_versions[i + 1 :]
            if a.start == b.start and not _same_value(a.value, b.value, money=money, tolerance=tolerance)
        }
    )
    points = sorted({d for d, *_ in local_tl} | {d for d, *_ in counterpart_tl})
    segments: list[dict[str, Any]] = []
    for index, date_str in enumerate(points):
        loc, loc_since, source = _at_date(local_tl, date_str)
        cp, cp_since, _ = _at_date(counterpart_tl, date_str)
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
        if prev and all(prev[k] == seg[k] for k in ("verdict", "local", "counterpart", "projected", "local_source")):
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

    current = [s for s in segments if _counts_for_present(s)]
    worst = min((s["verdict"] for s in current), key=SEVERITY_ORDER.index, default="no-overlap")
    return {
        "target": target_id,
        "as_of": as_of,
        "verdict": worst,
        "conflicts": conflicts,
        "current": dict(Counter(s["verdict"] for s in current)),
        "projected": dict(Counter(s["verdict"] for s in segments if s["projected"])),
        "segments": segments,
    }


def first_difference(comparison: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the first non-projected segment matching the comparison's worst verdict."""
    verdict = comparison.get("verdict")
    for seg in comparison.get("segments") or []:
        if isinstance(seg, Mapping) and not seg.get("projected") and seg.get("verdict") == verdict:
            return dict(seg)
    return None


# ---------------------------------------------------------------------------
# Triage evidence, schema, request, deterministic check, and replay
# ---------------------------------------------------------------------------


def triage_slug(key: str) -> str:
    """Filesystem-safe deterministic artifact slug for one finding key."""
    if not isinstance(key, str) or not key.strip():
        raise ValueError("finding key must be a non-empty string")
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", key.strip())[:150].strip("._")
    if not cleaned:
        raise ValueError(f"finding key {key!r} does not produce a usable artifact slug")
    return cleaned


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
    return {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "model": model,
        "system": SYSTEM_PROMPT,
        "user": user,
        "response_schema": build_triage_schema(tax),
    }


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

    if cause == "unclassified":
        return problems

    arithmetic = answer.get("arithmetic")
    if not isinstance(arithmetic, Mapping):
        problems.append("a classified answer needs an `arithmetic` object with `expression` and `equals`")
        return problems
    unknown_arith = set(arithmetic) - _ARITHMETIC_KEYS
    if unknown_arith:
        problems.append(f"arithmetic has unknown keys: {sorted(unknown_arith)}")

    expression = arithmetic.get("expression")
    equals = arithmetic.get("equals")
    if not isinstance(expression, str) or not expression.strip():
        problems.append("a classified answer needs non-empty arithmetic that evaluates")
        return problems
    if not is_finite_number(equals):
        problems.append(f"arithmetic.equals must be a finite number, got {equals!r}")
        return problems
    try:
        evaluated = evaluate_arithmetic(expression)
    except ArithmeticEvaluationError as exc:
        problems.append(f"a classified answer needs arithmetic that evaluates ({exc})")
        return problems

    equals_num = float(equals)  # type: ignore[arg-type]
    if not math.isclose(evaluated, equals_num, abs_tol=tolerance, rel_tol=1e-9):
        problems.append(f"arithmetic mismatch: {expression} = {evaluated}, not {equals}")

    first = bundle.get("first_difference")
    if isinstance(first, Mapping):
        observed = _observed_numbers(first)
        if observed and not any(math.isclose(equals_num, obs, abs_tol=tolerance, rel_tol=1e-9) for obs in observed):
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


def _load_replay_response(replay_dir: Path, slug_name: str, default_model: str) -> TriageCallResult:
    response_path = replay_dir / slug_name / "response.json"
    if not response_path.is_file():
        return TriageCallResult(None, default_model, error=f"missing replay artifact: {response_path}")
    try:
        recorded = _load_strict_json(response_path)
    except (OSError, ValueError) as exc:
        return TriageCallResult(None, default_model, error=f"invalid replay JSON ({response_path}): {exc}")
    if not isinstance(recorded, Mapping):
        return TriageCallResult(None, default_model, error="replay response.json must be a JSON object")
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
    artifact_dir = Path(out_dir) / slug_name
    artifact_dir.mkdir(parents=True, exist_ok=True)

    bundle = build_triage_evidence(finding, comparison=comparison, extra_evidence=extra_evidence)
    req = build_triage_request(bundle, tax, model=model)
    request_path = artifact_dir / "request.json"
    request_path.write_text(json.dumps(req, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")

    if replay_dir is not None:
        call_result = _load_replay_response(Path(replay_dir), slug_name, model)
    elif responder is not None:
        try:
            call_result = responder(req)
        except Exception as exc:  # noqa: BLE001 - fail-closed responder boundary
            call_result = TriageCallResult(None, model, error=f"{type(exc).__name__}: {exc}")
    else:
        return {"key": key, "status": "dry-run", "request": str(request_path)}

    response_doc = {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "payload": call_result.payload,
        "model": call_result.model,
        "raw_text": call_result.raw_text,
        "stop_reason": call_result.stop_reason,
        "usage": dict(call_result.usage),
        "error": call_result.error,
        "date": datetime.now(UTC).date().isoformat(),
    }
    response_path = artifact_dir / "response.json"
    response_path.write_text(json.dumps(response_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    check_path = artifact_dir / "check.json"
    if call_result.error or call_result.payload is None:
        err_msg = call_result.error or "empty triage payload"
        check_doc = {"schema": TRIAGE_ARTIFACT_SCHEMA, "key": key, "status": "error", "problems": [err_msg], "blocks": True}
        check_path.write_text(json.dumps(check_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return {"key": key, "status": "error", "error": err_msg, "check": str(check_path)}

    problems = verify_triage_answer(call_result.payload, bundle, tax, tolerance=tolerance)
    status = "rejected" if problems else "proposed"
    blocks = True if problems else tax.is_blocking(call_result.payload.get("cause"))
    check_doc = {
        "schema": TRIAGE_ARTIFACT_SCHEMA,
        "key": key,
        "status": status,
        "problems": problems,
        "blocks": blocks,
    }
    check_path.write_text(json.dumps(check_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    record: dict[str, Any] = {
        "key": key,
        "status": status,
        "problems": problems,
        "blocks": blocks,
        "answer": call_result.payload,
        "model": call_result.model,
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
        taxonomy = load_taxonomy(args.taxonomy) if args.taxonomy is not None else default_taxonomy()
        findings = _load_findings_file(args.findings)
        by_key: dict[str, dict[str, Any]] = {}
        for row in findings:
            key = _finding_key(row)
            if key in by_key:
                raise ValueError(f"duplicate finding key {key!r} in {args.findings}")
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
