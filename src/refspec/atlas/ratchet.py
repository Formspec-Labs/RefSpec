"""Monotonic conformance ratchets for RefSpec Atlas validation and source-fidelity audits.

A ratchet document (schema ``refspec.atlas.conformance_ratchet.v1``) pins, per
audited scope, the best conformance metrics achieved so far:

* ``covered_min`` — FLOOR: attested coverage may only rise.
* ``unexplained_max`` — CEILING: unexplained failures/mismatches may only fall.
* ``local_encoding_open_max`` — CEILING: open local/RefSpec encoding gaps may only fall.
* ``bridge_artifacts_max`` — MANDATORY CEILING: explanatory/harness-boundary
  buckets (such as reading exceptions or input-boundary artifacts) may only
  fall. Because an explanatory bucket does not fail the conformance predicate on
  its own, omitting ``bridge_artifacts_max`` is REFUSED rather than silently
  skipped, preventing regressions from hiding inside an uncapped explanatory
  bucket.

Tightening a ratchet is strictly monotonic: it never lowers ``covered_min`` and
never raises any ceiling. Vanished pinned scopes and unpinned live scopes are
both refused fail-closed.

Adapted from the MIT-licensed ``axiom-oracles`` conformance ratchet design.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refspec.atlas.attestation import (
    EVIDENCE_DIGEST_RE,
    TRUSTED_SUMMARY_PRODUCERS,
    strict_nonneg_int,
    verify_summary_against_receipt,
)
from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

RATCHET_SCHEMA = "refspec.atlas.conformance_ratchet.v1"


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


def load_ratchet_file(path: str | Path) -> dict[str, Any]:
    payload = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_constant,
    )
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: ratchet document must be a JSON object")
    return payload


def write_ratchet_file(path: str | Path, document: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_ratchet_document(document), encoding="utf-8")
