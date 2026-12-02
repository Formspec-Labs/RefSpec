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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refspec.atlas.attestation import strict_nonneg_int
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
        """Pin a ratchet row at one scope's current verified scoreboard summary."""
        if not isinstance(summary, Mapping):
            raise ValueError(f"summary must be an object, got {type(summary).__name__}")
        raw_scope = summary["scope"] if "scope" in summary else summary.get("jurisdiction")
        scope = _require_nonempty_str(raw_scope, "summary.scope")
        if summary.get("attested") is not True:
            raise ValueError(
                f"[{scope}] summary must carry explicit `attested: true` from verified execution attestation "
                f"(got {summary.get('attested')!r})"
            )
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
    """Return actionable violations for every monotonic invariant that regressed or is unpinned."""
    violations: list[str] = []
    if not isinstance(summary, Mapping):
        return [f"[{ratchet.scope}] RATCHET invalid: live summary must be an object"]

    if summary.get("attested") is not True:
        violations.append(
            f"[{ratchet.scope}] RATCHET unattested: live summary must carry explicit `attested: true` "
            f"from non-waivable execution attestation (got {summary.get('attested')!r})."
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
    """Return a ratchet monotonically tightened toward ``summary`` (never loosened)."""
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
        violations.extend(check_regressions(ratchet, live[scope]))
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
) -> dict[str, Any]:
    """Seed or monotonically tighten a ratchet document from live summaries."""
    live = _normalize_summaries(summaries)
    ratchets = parse_ratchet_document(existing_document) if existing_document is not None else {}
    vanished = sorted(set(ratchets) - set(live))
    if vanished:
        raise ValueError(f"pinned scope(s) vanished from live summaries: {vanished}")
    updated: dict[str, RatchetInvariant] = dict(ratchets)
    for scope, summary in sorted(live.items()):
        candidate = RatchetInvariant.from_summary(summary)
        if scope not in updated:
            updated[scope] = candidate
        elif not init_only:
            updated[scope] = tighten_ratchet(updated[scope], summary)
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
