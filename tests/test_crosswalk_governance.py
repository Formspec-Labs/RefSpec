"""Focused unit, mutation, and CLI --replay tests for crosswalk discrepancy & rename governance."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from refspec.crosswalk import (
    DISPOSITIONS_SCHEMA,
    RENAMES_SCHEMA,
    TAXONOMY_SCHEMA,
    UNRESOLVED_RATCHET_SCHEMA,
    ArithmeticEvaluationError,
    DatedVersion,
    DispositionConservationError,
    DispositionValidationError,
    TriageCallResult,
    UnresolvedEntry,
    apply_dispositions,
    blocking_findings,
    build_triage_evidence,
    build_triage_request,
    build_triage_schema,
    check_discrepancy_filing_ratchet,
    check_unresolved_ratchet,
    compare_dated_series,
    default_taxonomy,
    evaluate_arithmetic,
    evaluate_row_arithmetic,
    first_difference,
    load_taxonomy,
    parse_renames,
    parse_taxonomy,
    parse_unresolved_baseline,
    resolve_identifier,
    row_expression_variables,
    run_triage,
    selected_rows_sha256,
    shrink_unresolved_baseline,
    triage_slug,
    validate_dispositions,
    validate_pinned_code_url,
    validate_renames,
    validate_taxonomy,
    verify_triage_answer,
)

PIN_COMMIT_A = "a" * 40
PIN_COMMIT_B = "b" * 40
PIN_DIGEST_A = "sha256:" + "1" * 64
PIN_DIGEST_B = "sha256:" + "2" * 64
PINNED_GH_URL = f"https://github.com/example-org/example-repo/blob/{PIN_COMMIT_A}/src/rules.py#L12"


# ---------------------------------------------------------------------------
# 1. Neutral blocks: true disagreement taxonomy
# ---------------------------------------------------------------------------


def test_default_taxonomy_is_neutral_and_enforces_blocking_causes(tmp_path: Path) -> None:
    tax = default_taxonomy()
    assert tax.cause_ids == {
        "counterpart-differs-from-law",
        "source-differs",
        "convention",
        "local-encoding-wrong",
        "mapping-wrong",
        "unclassified",
    }
    assert tax.blocking_cause_ids == {"local-encoding-wrong", "mapping-wrong", "unclassified"}
    assert tax.is_blocking("unclassified") is True
    assert tax.is_blocking("local-encoding-wrong") is True
    assert tax.is_blocking("mapping-wrong") is True
    assert tax.is_blocking("counterpart-differs-from-law") is False
    assert tax.is_blocking("source-differs") is False
    assert tax.is_blocking("convention") is False
    # Unknown causes fail closed.
    assert tax.is_blocking("unregistered-cause") is True
    assert tax.is_blocking(None) is True
    with pytest.raises(ValueError, match="unknown disagreement cause"):
        tax.require("unregistered-cause")

    assert tax.map_external_code("oracle-disposition-kind", "upstream_engine_gap") == "counterpart-differs-from-law"
    assert tax.map_external_code("oracle-disposition-kind", "bridge_artifact") == "mapping-wrong"

    # Round-trip JSON load/parse.
    tax_path = tmp_path / "taxonomy.json"
    tax_path.write_text(json.dumps(tax.to_dict()), encoding="utf-8")
    loaded = load_taxonomy(tax_path)
    assert loaded.to_dict() == tax.to_dict()

    blocked = blocking_findings(
        [
            {"key": "a", "cause": "convention"},
            {"key": "b", "cause": "source-differs"},
            {"key": "c", "cause": "unclassified"},
            {"key": "d", "cause": "mapping-wrong"},
            {"key": "e", "cause": "unknown"},
        ],
        tax,
    )
    assert [row["key"] for row in blocked] == ["c", "d", "e"]


@pytest.mark.parametrize("target_cause", ["unclassified", "local-encoding-wrong", "mapping-wrong"])
def test_taxonomy_refuses_disabling_blocks_on_required_blocking_causes(target_cause: str) -> None:
    doc = default_taxonomy().to_dict()
    for row in doc["causes"]:
        if row["id"] == target_cause:
            row["blocks"] = False
    errors = validate_taxonomy(doc)
    assert any(target_cause in err and "blocks: true" in err for err in errors)
    with pytest.raises(ValueError, match="invalid disagreement taxonomy"):
        parse_taxonomy(doc)


def test_taxonomy_rejects_unknown_crosswalk_target_and_bad_schema() -> None:
    doc = default_taxonomy().to_dict()
    doc["schema"] = "wrong.schema.v0"
    doc["crosswalk"]["external"] = {"x": "nonexistent-cause"}
    errors = validate_taxonomy(doc)
    assert any(TAXONOMY_SCHEMA in err for err in errors)
    assert any("unknown cause" in err for err in errors)


# ---------------------------------------------------------------------------
# 2. Safe deterministic arithmetic evaluator
# ---------------------------------------------------------------------------


def test_deterministic_arithmetic_and_row_arithmetic_safety() -> None:
    assert evaluate_arithmetic("780 / 12") == pytest.approx(65.0)
    assert evaluate_arithmetic("(3398.52 - 3386.87)") == pytest.approx(11.65)
    assert evaluate_arithmetic("-4 + 10 * 2") == pytest.approx(16.0)

    for bad in ("", "   ", "1 / 0", "2 ** 100", "__import__('os')", "abs(-1)", "left + 1", "True + 1", "1e309"):
        with pytest.raises(ArithmeticEvaluationError):
            evaluate_arithmetic(bad)

    assert row_expression_variables("left - right + facts.scale") == frozenset({"left", "right", "facts.scale"})
    assert evaluate_row_arithmetic(
        "left - right * facts.months",
        {"left": 780, "right": 65, "difference": 715, "facts": {"months": 12}},
    ) == pytest.approx(0.0)

    for bad_row_expr in ("facts.__class__", "other_var + 1", "abs(left)", "left ** 2"):
        with pytest.raises(ArithmeticEvaluationError):
            row_expression_variables(bad_row_expr)


# ---------------------------------------------------------------------------
# 3. Evidence-backed dispositions with expires_on_source_change & 40-hex pins
# ---------------------------------------------------------------------------


def _valid_disposition_doc(
    *,
    expires: bool = True,
    source_pins: dict[str, Any] | None = None,
    pinned: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "fr-annual-vs-monthly",
        "subject": "urn:ref:concept:benefit-cap",
        "counterpart": "policyengine",
        "cause": "convention",
        "record_id": "case-1",
        "expires_on_source_change": expires,
        "evidence": {
            "mechanism": "Local encoding reports annual amount while counterpart stores monthly amount.",
            "arithmetic": [{"expression": "780 / 12", "equals": 65.0, "tolerance": 0.005}],
            "upstream_url": PINNED_GH_URL,
        },
    }
    if source_pins is not None:
        entry["source_pins"] = source_pins
    if pinned is not None:
        entry["pinned"] = pinned
    return {"schema": DISPOSITIONS_SCHEMA, "entries": [entry]}


def test_evidence_backed_disposition_classifies_and_validates_40_hex_pins() -> None:
    doc = _valid_disposition_doc(
        source_pins={"rulespec": PIN_COMMIT_A, "atlas_pack": PIN_DIGEST_A},
        pinned={"left": 780.0, "right": 65.0},
    )
    assert validate_dispositions(doc) == []

    rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "case-1",
            "left": 780.0,
            "right": 65.0,
            "difference": 715.0,
        }
    ]
    applied = apply_dispositions(
        rows,
        doc,
        current_source_pins={"rulespec": PIN_COMMIT_A, "atlas_pack": PIN_DIGEST_A},
    )
    assert applied.passed is True
    assert applied.blocking_count == 0
    assert applied.unclassified_count == 0
    assert applied.counts_by_cause["convention"] == 1
    assert applied.annotated_rows[0]["disposition"] == {"id": "fr-annual-vs-monthly", "cause": "convention"}


@pytest.mark.parametrize(
    ("bad_url", "expected"),
    [
        ("https://github.com/org/repo/blob/main/src/a.py", "40-hex"),
        ("https://github.com/org/repo/tree/v1.2.3/src", "40-hex"),
        ("https://github.com/org/repo/blob/abcdef1234/src/a.py", "40-hex"),
        ("https://raw.githubusercontent.com/org/repo/main/data.json", "40-hex"),
        (f"https://github.com/org/repo/blob/{'A' * 40}/src/a.py", "40-hex"),
    ],
)
def test_unpinned_github_urls_are_rejected(bad_url: str, expected: str) -> None:
    err = validate_pinned_code_url(bad_url, "upstream_url")
    assert err is not None and expected in err

    doc = _valid_disposition_doc()
    doc["entries"][0]["evidence"]["upstream_url"] = bad_url
    errors = validate_dispositions(doc)
    assert any("40-hex" in item for item in errors)


def test_dispositions_reject_missing_expiry_bad_arithmetic_bad_pins_and_unbounded_selectors() -> None:
    # Missing expires_on_source_change
    doc_no_exp = _valid_disposition_doc()
    del doc_no_exp["entries"][0]["expires_on_source_change"]
    assert any("expires_on_source_change" in e for e in validate_dispositions(doc_no_exp))
    with pytest.raises(DispositionValidationError, match="expires_on_source_change"):
        apply_dispositions([], doc_no_exp)

    # Non-reconciling arithmetic
    doc_bad_arith = _valid_disposition_doc()
    doc_bad_arith["entries"][0]["evidence"]["arithmetic"] = [{"expression": "780 / 12", "equals": 70.0}]
    assert any("does not reconcile" in e for e in validate_dispositions(doc_bad_arith))

    # Missing proof artifact (mechanism alone is insufficient)
    doc_no_proof = _valid_disposition_doc()
    doc_no_proof["entries"][0]["evidence"] = {"mechanism": "just an assertion"}
    assert any("at least one of" in e for e in validate_dispositions(doc_no_proof))

    # Invalid source pin formats (short SHA / missing sha256 prefix)
    doc_bad_pin = _valid_disposition_doc(source_pins={"rulespec": "abc1234", "pack": "0" * 64})
    pin_errors = validate_dispositions(doc_bad_pin)
    assert len(pin_errors) == 2

    # Unbounded subject_all without selector_binding
    doc_unbounded = _valid_disposition_doc()
    del doc_unbounded["entries"][0]["record_id"]
    doc_unbounded["entries"][0]["subject_all"] = True
    assert any("selector_binding" in e for e in validate_dispositions(doc_unbounded))


def test_dispositions_expire_on_source_change_pin_drift_selector_drift_and_conservation() -> None:
    rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "case-1",
            "left": 780.0,
            "right": 65.0,
            "difference": 715.0,
        }
    ]
    # 1. Source commit change expires entry and reverts row to unclassified (blocking).
    doc = _valid_disposition_doc(source_pins={"rulespec": PIN_COMMIT_A}, pinned={"left": 780.0, "right": 65.0})
    drifted = apply_dispositions(rows, doc, current_source_pins={"rulespec": PIN_COMMIT_B})
    assert drifted.passed is False
    assert drifted.expired_entries == ("fr-annual-vs-monthly",)
    assert drifted.expired_reasons["fr-annual-vs-monthly"] == "source_pin_changed"
    assert drifted.unclassified_count == 1
    assert drifted.blocking_count == 1
    assert drifted.annotated_rows[0]["cause"] == "unclassified"

    # 2. Pinned value change expires entry when expires_on_source_change=True.
    changed_rows = [{**rows[0], "right": 70.0, "difference": 710.0}]
    val_drifted = apply_dispositions(changed_rows, doc, current_source_pins={"rulespec": PIN_COMMIT_A})
    assert val_drifted.passed is False
    assert val_drifted.expired_reasons["fr-annual-vs-monthly"] == "pinned_values_changed"
    assert val_drifted.unclassified_count == 1

    # 3. Selector binding population digest drift expires entry.
    multi_rows = [
        rows[0],
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "case-2",
            "left": 780.0,
            "right": 65.0,
            "difference": 715.0,
        },
    ]
    digest = selected_rows_sha256(multi_rows)
    multi_doc = {
        "schema": DISPOSITIONS_SCHEMA,
        "entries": [
            {
                "id": "multi-entry",
                "subject": "urn:ref:concept:benefit-cap",
                "counterpart": "policyengine",
                "cause": "convention",
                "record_ids": ["case-1", "case-2"],
                "expires_on_source_change": True,
                "selector_binding": {"units": 2, "rows_sha256": digest},
                "evidence": {
                    "mechanism": "Annual vs monthly across both cases.",
                    "row_arithmetic": [{"expression": "left / 12 - right", "equals": 0.0}],
                },
            }
        ],
    }
    assert apply_dispositions(multi_rows, multi_doc).passed is True
    tampered_rows = [multi_rows[0], {**multi_rows[1], "right": 66.0}]
    sel_drifted = apply_dispositions(tampered_rows, multi_doc)
    assert sel_drifted.passed is False
    assert sel_drifted.expired_reasons["multi-entry"] == "selector_binding_violated"
    assert sel_drifted.unclassified_count == 2

    # 4. Conservation check forbids two entries claiming the same row.
    double_doc = _valid_disposition_doc()
    second = dict(double_doc["entries"][0], id="duplicate-claim")
    double_doc["entries"].append(second)
    with pytest.raises(DispositionConservationError, match="claimed by multiple entries"):
        apply_dispositions(rows, double_doc)

    # 5. Bool/unhashable record_id never raises TypeError or collides True == 1.
    int_doc = _valid_disposition_doc()
    int_doc["entries"][0]["record_id"] = 1
    weird_rows = [
        {"subject": "urn:ref:concept:benefit-cap", "counterpart": "policyengine", "record_id": True},
        {"subject": "urn:ref:concept:benefit-cap", "counterpart": "policyengine", "record_id": ["list"]},
    ]
    weird_res = apply_dispositions(weird_rows, int_doc)
    assert weird_res.unclassified_count == 2
    assert weird_res.expired_reasons["fr-annual-vs-monthly"] == "no_live_rows"


# ---------------------------------------------------------------------------
# 4. Bidirectional shrink-only unresolved ratchet & explicit renames
# ---------------------------------------------------------------------------


def test_bidirectional_shrink_only_unresolved_ratchet() -> None:
    baseline = parse_unresolved_baseline(
        {
            "schema": UNRESOLVED_RATCHET_SCHEMA,
            "ref": PIN_COMMIT_A,
            "unresolved": [
                {"id": "urn:ref:a", "table": "outputs", "status": "missing-target", "candidates": ["urn:ref:a_v2"]},
                {"id": "urn:ref:b", "table": "parameters", "status": "missing-source"},
            ],
        }
    )

    # Exact match: warnings only, zero errors.
    same = check_unresolved_ratchet(
        baseline,
        [
            UnresolvedEntry("urn:ref:a", "outputs", "missing-target", ("urn:ref:a_v2",)),
            UnresolvedEntry("urn:ref:b", "parameters", "missing-source"),
        ],
        live_ref=PIN_COMMIT_A,
    )
    assert [f for f in same if f.level == "error"] == []
    assert {f.code for f in same} == {"known-unresolved-entry"}

    # New miss AND stale resolved item BOTH fail with level="error".
    diverged = check_unresolved_ratchet(
        baseline,
        [
            UnresolvedEntry("urn:ref:a", "outputs", "missing-target"),
            UnresolvedEntry("urn:ref:c", "outputs", "missing-target"),
        ],
        live_ref=PIN_COMMIT_B,
    )
    errors = {f.code: f.where for f in diverged if f.level == "error"}
    assert errors == {
        "new-unresolved-entry": "outputs:urn:ref:c",
        "stale-unresolved-entry": "parameters:urn:ref:b",
    }
    assert any(f.code == "unresolved-baseline-ref-drift" and f.level == "warning" for f in diverged)

    # shrink_unresolved_baseline allows shrinking and refuses adding new misses.
    shrunk = shrink_unresolved_baseline(
        baseline,
        [UnresolvedEntry("urn:ref:a", "outputs", "missing-target")],
        live_ref=PIN_COMMIT_B,
    )
    assert [e.identifier for e in shrunk.entries] == ["urn:ref:a"]
    assert shrunk.ref == PIN_COMMIT_B
    with pytest.raises(ValueError, match="refuses new misses"):
        shrink_unresolved_baseline(
            baseline,
            [
                UnresolvedEntry("urn:ref:a", "outputs", "missing-target"),
                UnresolvedEntry("urn:ref:new", "outputs", "missing-target"),
            ],
        )

    # Discrepancy filing ratchet also fails bidirectionally.
    filing_findings = check_discrepancy_filing_ratchet(
        filed_keys={("snap", "old_resolved"), ("snap", "still_open")},
        live_difference_keys={("snap", "still_open"), ("snap", "new_diff")},
        checked_keys={("snap", "old_resolved"), ("snap", "still_open"), ("snap", "new_diff")},
    )
    assert {(f.code, f.where) for f in filing_findings} == {
        ("unfiled-discrepancy", "snap:new_diff"),
        ("resolved-discrepancy-finding", "snap:old_resolved"),
    }


def test_unresolved_baseline_rejects_mutable_branch_ref() -> None:
    with pytest.raises(ValueError, match="40-hex"):
        parse_unresolved_baseline({"schema": UNRESOLVED_RATCHET_SCHEMA, "ref": "main", "unresolved": []})


def test_explicit_evidence_backed_renames_prevent_silent_auto_aliasing() -> None:
    renames = parse_renames(
        {
            "schema": RENAMES_SCHEMA,
            "renames": [
                {
                    "from": "urn:ref:agency:old-code",
                    "to": "urn:ref:agency:new-code",
                    "table": "agencies",
                    "date": "2026-08-15",
                    "evidence": f"Publisher renamed identifier in release notes at {PINNED_GH_URL}.",
                    "source_commit": PIN_COMMIT_A,
                    "source_digest": PIN_DIGEST_A,
                }
            ],
        }
    )
    mapped = {"agencies": {"urn:ref:agency:new-code", "urn:ref:agency:other"}}
    assert validate_renames(renames, mapped) == []

    # Direct match resolves directly.
    direct = resolve_identifier("urn:ref:agency:new-code", table="agencies", mapped_ids=mapped["agencies"], renames=renames)
    assert direct.status == "direct" and direct.resolved_id == "urn:ref:agency:new-code"

    # Explicit validated rename resolves with full provenance entry.
    renamed = resolve_identifier("urn:ref:agency:old-code", table="agencies", mapped_ids=mapped["agencies"], renames=renames)
    assert renamed.status == "renamed"
    assert renamed.resolved_id == "urn:ref:agency:new-code"
    assert renamed.rename == renames[0]

    # Unrecorded alias (even exact casefold match or explicit candidate) NEVER auto-aliases.
    unrecorded = resolve_identifier(
        "URN:REF:AGENCY:NEW-CODE",
        table="agencies",
        mapped_ids=mapped["agencies"],
        renames=renames,
        candidates=("urn:ref:agency:new-code",),
    )
    assert unrecorded.status == "unresolved"
    assert unrecorded.resolved_id is None
    assert unrecorded.advisory_candidates == ("urn:ref:agency:new-code",)

    # Structural violations caught: target unmapped, source still mapped, chain/cycle.
    bad_findings = validate_renames(
        parse_renames(
            {
                "schema": RENAMES_SCHEMA,
                "renames": [
                    {
                        "from": "a",
                        "to": "b",
                        "table": "t",
                        "date": "2026-08-15",
                        "evidence": "First hop rename documented in source bulletin.",
                    },
                    {
                        "from": "b",
                        "to": "c",
                        "table": "t",
                        "date": "2026-08-15",
                        "evidence": "Second hop rename documented in source bulletin.",
                    },
                ],
            }
        ),
        {"t": {"a", "c"}},
    )
    codes = {f.code for f in bad_findings}
    assert {"rename-source-still-mapped", "rename-target-unmapped", "rename-chain-or-cycle"} <= codes

    # Bad schema inputs refused: short evidence, self-rename, invalid date, unpinned branch link.
    for bad_row in (
        {"from": "x", "to": "x", "table": "t", "date": "2026-08-15", "evidence": "A long enough self-rename explanation."},
        {"from": "x", "to": "y", "table": "t", "date": "2026-08-15", "evidence": "too short"},
        {"from": "x", "to": "y", "table": "t", "date": "2026-02-30", "evidence": "A long enough calendar explanation."},
        {
            "from": "x",
            "to": "y",
            "table": "t",
            "date": "2026-08-15",
            "evidence": "See https://github.com/org/repo/blob/main/file.py for details.",
        },
    ):
        with pytest.raises(ValueError, match="invalid renames document"):
            parse_renames({"schema": RENAMES_SCHEMA, "renames": [bad_row]})


# ---------------------------------------------------------------------------
# 5. Dated comparison & arithmetic-checked triage verifier with --replay
# ---------------------------------------------------------------------------


def test_dated_series_comparison_respects_as_of_projection_boundary_and_hints() -> None:
    comp = compare_dated_series(
        "gov.benefit.cap",
        local_versions=[
            DatedVersion("2025-01-01", "2026-01-01", 780.0, "local:v2025"),
            DatedVersion("2026-01-01", None, 780.0, "local:v2026"),
        ],
        counterpart_series=[
            ("2025-01-01", 65.0),
            ("2027-01-01", 999.0),  # projected past as_of
        ],
        as_of="2026-06-01",
        money=True,
    )
    assert comp["verdict"] == "disagree"
    assert comp["projected"] == {"stale-local": 1}
    first = first_difference(comp)
    assert first is not None
    assert first["local"] == 780.0
    assert first["counterpart"] == 65.0
    assert "ratio 12" in (first["hint"] or "")

    # Same-date conflicting local versions are surfaced explicitly.
    conflicting = compare_dated_series(
        "gov.rate",
        local_versions=[
            DatedVersion("2025-01-01", None, 0.1, "src:a"),
            DatedVersion("2025-01-01", None, 0.2, "src:b"),
        ],
        counterpart_series=[("2025-01-01", 0.2)],
        as_of="2026-01-01",
    )
    assert conflicting["conflicts"] == ["2025-01-01: src:a vs src:b"]


def _triage_answer(**overrides: Any) -> dict[str, Any]:
    ans: dict[str, Any] = {
        "cause": "mapping-wrong",
        "confidence": 0.9,
        "mechanism": "Local value is annual (780) while counterpart is monthly (65).",
        "arithmetic": {"expression": "780 / 12", "equals": 65.0},
        "citations": ["42 USC 1382a(b)(4)(A)", PINNED_GH_URL],
        "next_action": "Apply factor 12 period conversion in the crosswalk row.",
    }
    ans.update(overrides)
    return ans


def test_triage_verifier_enforces_deterministic_arithmetic_and_schema() -> None:
    tax = default_taxonomy()
    bundle = build_triage_evidence(
        {
            "key": "snap:benefit_cap",
            "cause": "unclassified",
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree"},
        }
    )
    req = build_triage_request(bundle, tax)
    assert "Neither side is presumed right" in req["system"]
    assert set(build_triage_schema(tax)["properties"]["cause"]["enum"]) == tax.cause_ids

    # Matches observed counterpart (65) or observed difference (715).
    assert verify_triage_answer(_triage_answer(), bundle, tax) == []
    assert verify_triage_answer(_triage_answer(arithmetic={"expression": "780 - 65", "equals": 715}), bundle, tax) == []

    # Unclassified answer is permitted without reconciling arithmetic.
    assert (
        verify_triage_answer(
            _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 0}),
            bundle,
            tax,
        )
        == []
    )

    # Wrong arithmetic result.
    assert any("not 70" in p for p in verify_triage_answer(_triage_answer(arithmetic={"expression": "780 / 12", "equals": 70}), bundle, tax))
    # Correct arithmetic but result matches NONE of the observed numbers.
    assert any(
        "none of the observed numbers" in p
        for p in verify_triage_answer(_triage_answer(arithmetic={"expression": "7 * 10", "equals": 70}), bundle, tax)
    )
    # Empty arithmetic on classified answer.
    assert any("needs non-empty arithmetic" in p for p in verify_triage_answer(_triage_answer(arithmetic={"expression": "", "equals": 0}), bundle, tax))
    # Invalid cause, bad confidence (bool / out of range / NaN), unpinned branch citation.
    assert any("taxonomy" in p for p in verify_triage_answer(_triage_answer(cause="counterpart-bad"), bundle, tax))
    assert any("confidence" in p for p in verify_triage_answer(_triage_answer(confidence=True), bundle, tax))
    assert any("confidence" in p for p in verify_triage_answer(_triage_answer(confidence=math.nan), bundle, tax))
    assert any(
        "40-hex" in p
        for p in verify_triage_answer(
            _triage_answer(citations=["https://github.com/org/repo/blob/main/file.py"]),
            bundle,
            tax,
        )
    )


def test_triage_dry_run_replay_and_cli_round_trip(tmp_path: Path) -> None:
    key = "snap:benefit_cap"
    finding = {
        "key": key,
        "cause": "unclassified",
        "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree"},
    }

    # 1. Dry-run writes request.json only, never response.json.
    dry_out = tmp_path / "dry"
    dry_rec = run_triage(key, finding, out_dir=dry_out)
    assert dry_rec["status"] == "dry-run"
    assert (dry_out / triage_slug(key) / "request.json").is_file()
    assert not (dry_out / triage_slug(key) / "response.json").exists()

    # 2. Replay valid artifact -> proposed.
    replay_good = tmp_path / "replay_good"
    good_dir = replay_good / triage_slug(key)
    good_dir.mkdir(parents=True)
    (good_dir / "response.json").write_text(json.dumps({"payload": _triage_answer(), "model": "test-model"}), encoding="utf-8")

    out_good = tmp_path / "run_good"
    rec_good = run_triage(key, finding, out_dir=out_good, replay_dir=replay_good)
    assert rec_good["status"] == "proposed"
    assert rec_good["blocks"] is True  # mapping-wrong blocks serving until fixed
    assert "proposal" in rec_good
    assert json.loads((out_good / triage_slug(key) / "check.json").read_text(encoding="utf-8"))["problems"] == []

    # 3. Replay invalid arithmetic -> rejected (NO proposal).
    replay_bad = tmp_path / "replay_bad"
    bad_dir = replay_bad / triage_slug(key)
    bad_dir.mkdir(parents=True)
    (bad_dir / "response.json").write_text(
        json.dumps({"payload": _triage_answer(arithmetic={"expression": "1 + 1", "equals": 3}), "model": "test-model"}),
        encoding="utf-8",
    )
    out_bad = tmp_path / "run_bad"
    rec_bad = run_triage(key, finding, out_dir=out_bad, replay_dir=replay_bad)
    assert rec_bad["status"] == "rejected"
    assert "proposal" not in rec_bad
    assert rec_bad["problems"]

    # 4. Responder failure fails closed.
    err_rec = run_triage(
        key,
        finding,
        out_dir=tmp_path / "run_err",
        responder=lambda _req: TriageCallResult(None, "test-model", stop_reason="refusal", error="declined"),
    )
    assert err_rec["status"] == "error"

    # 5. CLI --replay round-trip with --fail-on-rejected.
    findings_file = tmp_path / "findings.json"
    findings_file.write_text(json.dumps({"findings": [finding]}), encoding="utf-8")

    cli_ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "refspec.crosswalk.triage",
            "--findings",
            str(findings_file),
            "--unclassified",
            "--out",
            str(tmp_path / "cli_ok"),
            "--replay",
            str(replay_good),
            "--fail-on-rejected",
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert cli_ok.returncode == 0, cli_ok.stderr
    parsed_ok = json.loads(cli_ok.stdout)
    assert parsed_ok[0]["status"] == "proposed"

    cli_fail = subprocess.run(
        [
            sys.executable,
            "-m",
            "refspec.crosswalk.triage",
            "--findings",
            str(findings_file),
            "--unclassified",
            "--out",
            str(tmp_path / "cli_fail"),
            "--replay",
            str(replay_bad),
            "--fail-on-rejected",
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert cli_fail.returncode == 1
    parsed_fail = json.loads(cli_fail.stdout)
    assert parsed_fail[0]["status"] == "rejected"
