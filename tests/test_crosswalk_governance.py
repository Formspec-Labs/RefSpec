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
    DISCREPANCY_VERDICTS,
    DISPOSITIONS_SCHEMA,
    MAX_CONFLICTS_PER_DATE,
    MAX_CONSERVATION_CONFLICTS,
    RENAMES_SCHEMA,
    TAXONOMY_SCHEMA,
    UNRESOLVED_RATCHET_SCHEMA,
    ArithmeticEvaluationError,
    DatedVersion,
    DispositionConservationError,
    DispositionValidationError,
    RenameEntry,
    RenameResolver,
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
    triage_request_sha256,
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

    # Length, AST node count, live non-finite fact, and intermediate float overflow bounds.
    with pytest.raises(ArithmeticEvaluationError, match="maximum length"):
        evaluate_arithmetic("1 + " * 300 + "1")
    with pytest.raises(ArithmeticEvaluationError, match="maximum AST complexity"):
        evaluate_arithmetic(" + ".join(["1"] * 140))
    with pytest.raises(ArithmeticEvaluationError, match="non-finite"):
        evaluate_arithmetic("1e308 * 10")
    with pytest.raises(ArithmeticEvaluationError, match="not a finite number"):
        evaluate_row_arithmetic("left + facts.scale", {"left": 1.0, "facts": {"scale": float("nan")}})


# ---------------------------------------------------------------------------
# 3. Evidence-backed dispositions with expires_on_source_change & 40-hex pins
# ---------------------------------------------------------------------------


def _valid_disposition_doc(
    *,
    expires: bool = True,
    source_pins: dict[str, Any] | None = None,
    pinned: dict[str, Any] | None = None,
    include_default_pin: bool = True,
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
    elif include_default_pin and expires:
        entry["pinned"] = {"left": 780.0, "right": 65.0}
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
    doc_unbounded = _valid_disposition_doc(include_default_pin=False)
    del doc_unbounded["entries"][0]["record_id"]
    doc_unbounded["entries"][0]["subject_all"] = True
    assert any("selector_binding" in e for e in validate_dispositions(doc_unbounded))

    # Expiring non-blocking disposition without ANY live evidence binding (no source_pins/pinned/selector_binding/row_arithmetic) is rejected.
    doc_unbound_expiring = _valid_disposition_doc(expires=True, include_default_pin=False)
    unbound_errors = validate_dispositions(doc_unbound_expiring)
    assert any("live evidence binding" in e for e in unbound_errors), unbound_errors
    with pytest.raises(DispositionValidationError, match="live evidence binding"):
        apply_dispositions([], doc_unbound_expiring)

    # Conflicting document-level and entry-level source_pins for the same source are rejected.
    doc_conflict_pins = _valid_disposition_doc(source_pins={"rulespec": PIN_COMMIT_B})
    doc_conflict_pins["source_pins"] = {"rulespec": PIN_COMMIT_A}
    conflict_errors = validate_dispositions(doc_conflict_pins)
    assert any("conflicts with document source_pins.rulespec" in e for e in conflict_errors), conflict_errors

    # Complementary document-level commit + entry-level digest for the same source are both enforced.
    doc_comp_pins = _valid_disposition_doc(source_pins={"rulespec": PIN_DIGEST_A})
    doc_comp_pins["source_pins"] = {"rulespec": PIN_COMMIT_A}
    assert validate_dispositions(doc_comp_pins) == []
    sample_row = {
        "subject": "urn:ref:concept:benefit-cap",
        "counterpart": "policyengine",
        "record_id": "case-1",
        "left": 780.0,
        "right": 65.0,
    }
    assert (
        apply_dispositions(
            [sample_row],
            doc_comp_pins,
            current_source_pins={"rulespec": {"commit": PIN_COMMIT_A, "digest": PIN_DIGEST_A}},
        ).passed
        is True
    )
    assert (
        apply_dispositions(
            [sample_row],
            doc_comp_pins,
            current_source_pins={"rulespec": {"commit": PIN_COMMIT_A, "digest": PIN_DIGEST_B}},
        ).expired_reasons["fr-annual-vs-monthly"]
        == "source_pin_changed"
    )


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

    # 4. Live row_arithmetic failure expires a pinned entry even when left/right remain pinned.
    row_arith_doc = {
        "schema": DISPOSITIONS_SCHEMA,
        "entries": [
            {
                "id": "live-row-arith",
                "subject": "urn:ref:concept:benefit-cap",
                "counterpart": "policyengine",
                "cause": "convention",
                "record_id": "case-1",
                "expires_on_source_change": True,
                "pinned": {"left": 780.0, "right": 65.0},
                "evidence": {
                    "mechanism": "Annual local value equals facts.months * monthly counterpart value.",
                    "row_arithmetic": [{"expression": "left / facts.months - right", "equals": 0.0}],
                },
            }
        ],
    }
    rows_with_fact = [{**rows[0], "facts": {"months": 12}}]
    assert apply_dispositions(rows_with_fact, row_arith_doc).passed is True
    rows_bad_fact = [{**rows[0], "facts": {"months": 10}}]
    row_arith_failed = apply_dispositions(rows_bad_fact, row_arith_doc)
    assert row_arith_failed.passed is False
    assert row_arith_failed.expired_reasons["live-row-arith"] == "row_arithmetic_failed"
    assert row_arith_failed.unclassified_count == 1
    assert row_arith_failed.blocking_count == 1

    # 5. Conservation check forbids two entries claiming the same row.
    double_doc = _valid_disposition_doc()
    second = dict(double_doc["entries"][0], id="duplicate-claim")
    double_doc["entries"].append(second)
    with pytest.raises(DispositionConservationError, match="claimed by multiple entries"):
        apply_dispositions(rows, double_doc)

    # 6. Bool/unhashable record_id never raises TypeError or collides True == 1.
    int_doc = _valid_disposition_doc()
    int_doc["entries"][0]["record_id"] = 1
    weird_rows = [
        {"subject": "urn:ref:concept:benefit-cap", "counterpart": "policyengine", "record_id": True},
        {"subject": "urn:ref:concept:benefit-cap", "counterpart": "policyengine", "record_id": ["list"]},
    ]
    weird_res = apply_dispositions(weird_rows, int_doc)
    assert weird_res.unclassified_count == 2
    assert weird_res.expired_reasons["fr-annual-vs-monthly"] == "no_live_rows"


def test_expiring_disposition_requires_two_sided_live_value_binding() -> None:
    rows_changed_right = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "case-1",
            "left": 780.0,
            "right": 70.0,
            "difference": 710.0,
        }
    ]

    # One-sided pinned (`left` only, `right` only, `difference` only, or `left` + `difference`) MUST be rejected,
    # even when `source_pins` is also supplied, so a changed counterpart value cannot stay non-blocking.
    for partial_pinned in (
        {"left": 780.0},
        {"right": 65.0},
        {"difference": 715.0},
        {"left": 780.0, "difference": 715.0},
    ):
        doc_partial = _valid_disposition_doc(pinned=partial_pinned)
        errs = validate_dispositions(doc_partial)
        assert any("two-sided live evidence binding" in e for e in errs), (partial_pinned, errs)
        with pytest.raises(DispositionValidationError, match="two-sided live evidence binding"):
            apply_dispositions(rows_changed_right, doc_partial)

        doc_partial_with_src = _valid_disposition_doc(
            source_pins={"rulespec": PIN_COMMIT_A},
            pinned=partial_pinned,
        )
        errs_src = validate_dispositions(doc_partial_with_src)
        assert any("two-sided live evidence binding" in e for e in errs_src), (partial_pinned, errs_src)
        with pytest.raises(DispositionValidationError, match="two-sided live evidence binding"):
            apply_dispositions(
                rows_changed_right,
                doc_partial_with_src,
                current_source_pins={"rulespec": PIN_COMMIT_A},
            )

    # source_pins alone without live row-value binding cannot keep an expiring non-blocking entry alive.
    doc_src_only = _valid_disposition_doc(source_pins={"rulespec": PIN_COMMIT_A}, include_default_pin=False)
    assert any("two-sided live evidence binding" in e for e in validate_dispositions(doc_src_only))
    with pytest.raises(DispositionValidationError, match="two-sided live evidence binding"):
        apply_dispositions(rows_changed_right, doc_src_only, current_source_pins={"rulespec": PIN_COMMIT_A})

    # Row arithmetic (even naming both sides or cancelling a side like `left - 780 + (right - right)`)
    # is corroborating evidence ONLY and CANNOT substitute for pinning both sides or `selector_binding`.
    for unpinned_expr in (
        "left - 780",
        "right - 65",
        "difference - 715",
        "left / 12 - right",
        "left - 780 + (right - right)",
    ):
        doc_arith_only = _valid_disposition_doc(include_default_pin=False)
        doc_arith_only["entries"][0]["evidence"]["row_arithmetic"] = [{"expression": unpinned_expr, "equals": 0.0}]
        errs = validate_dispositions(doc_arith_only)
        assert any("two-sided live evidence binding" in e for e in errs), (unpinned_expr, errs)
        with pytest.raises(DispositionValidationError, match="two-sided live evidence binding"):
            apply_dispositions(rows_changed_right, doc_arith_only)

    # Partial left pin + unconstrained-right expression `left - 780 + (right - right)` (or `right - 65`)
    # MUST be refused so an unpinned right side cannot survive a counterpart change.
    for split_expr in ("left - 780 + (right - right)", "right - 65"):
        doc_split = _valid_disposition_doc(pinned={"left": 780.0})
        doc_split["entries"][0]["evidence"]["row_arithmetic"] = [{"expression": split_expr, "equals": 0.0}]
        split_errs = validate_dispositions(doc_split)
        assert any("two-sided live evidence binding" in e for e in split_errs), (split_expr, split_errs)
        with pytest.raises(DispositionValidationError, match="two-sided live evidence binding"):
            apply_dispositions(rows_changed_right, doc_split)

    # Complete two-sided pin + corroborating row_arithmetic passes when unchanged and expires on EITHER side drifting.
    doc_both = _valid_disposition_doc(pinned={"left": 780.0, "right": 65.0})
    doc_both["entries"][0]["evidence"]["row_arithmetic"] = [{"expression": "left / 12 - right", "equals": 0.0}]
    assert validate_dispositions(doc_both) == []
    good_row = {
        "subject": "urn:ref:concept:benefit-cap",
        "counterpart": "policyengine",
        "record_id": "case-1",
        "left": 780.0,
        "right": 65.0,
        "difference": 715.0,
    }
    assert apply_dispositions([good_row], doc_both).passed is True
    right_drift = apply_dispositions(rows_changed_right, doc_both)
    assert right_drift.passed is False
    assert right_drift.expired_reasons["fr-annual-vs-monthly"] == "pinned_values_changed"
    assert right_drift.unclassified_count == 1
    left_drift = apply_dispositions([{**good_row, "left": 800.0}], doc_both)
    assert left_drift.passed is False
    assert left_drift.expired_reasons["fr-annual-vs-monthly"] == "pinned_values_changed"
    assert left_drift.unclassified_count == 1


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
    chained_renames = parse_renames(
        {
            "schema": RENAMES_SCHEMA,
            "renames": [
                {
                    "from": "a",
                    "to": "b",
                    "table": "t",
                    "date": "2026-08-15",
                    "evidence": "First hop rename documented in pinned source release.",
                    "source_commit": PIN_COMMIT_A,
                },
                {
                    "from": "b",
                    "to": "c",
                    "table": "t",
                    "date": "2026-08-15",
                    "evidence": "Second hop rename documented in pinned source release.",
                    "source_commit": PIN_COMMIT_A,
                },
            ],
        }
    )
    bad_findings = validate_renames(chained_renames, {"t": {"a", "c"}})
    codes = {f.code for f in bad_findings}
    assert {"rename-source-still-mapped", "rename-target-unmapped", "rename-chain-or-cycle"} <= codes

    # Hand-constructed unpinned RenameEntry or chained RenameEntry MUST NOT resolve via resolve_identifier.
    unpinned_entry = RenameEntry(
        from_id="urn:ref:agency:unpinned-old",
        to_id="urn:ref:agency:new-code",
        table="agencies",
        date="2026-08-15",
        evidence="Prose assertion with more than twenty characters but no immutable pin.",
    )
    assert any(
        f.code == "invalid-rename-evidence"
        for f in validate_renames([unpinned_entry], {"agencies": mapped["agencies"]})
    )
    unpinned_res = resolve_identifier(
        "urn:ref:agency:unpinned-old",
        table="agencies",
        mapped_ids=mapped["agencies"],
        renames=[unpinned_entry],
    )
    assert unpinned_res.status == "unresolved" and unpinned_res.resolved_id is None

    chain_res = resolve_identifier("a", table="t", mapped_ids={"b", "c"}, renames=chained_renames)
    assert chain_res.status == "unresolved" and chain_res.resolved_id is None

    # Bad schema inputs refused: short evidence, prose-only without pin, self-rename, invalid date, unpinned branch link.
    for bad_row in (
        {
            "from": "x",
            "to": "x",
            "table": "t",
            "date": "2026-08-15",
            "evidence": "A long enough self-rename explanation.",
            "source_commit": PIN_COMMIT_A,
        },
        {
            "from": "x",
            "to": "y",
            "table": "t",
            "date": "2026-08-15",
            "evidence": "too short",
            "source_commit": PIN_COMMIT_A,
        },
        {
            "from": "x",
            "to": "y",
            "table": "t",
            "date": "2026-08-15",
            "evidence": "Prose-only rename explanation without any commit, digest, or pinned URL.",
        },
        {
            "from": "x",
            "to": "y",
            "table": "t",
            "date": "2026-02-30",
            "evidence": "A long enough calendar explanation.",
            "source_commit": PIN_COMMIT_A,
        },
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

    # Leading gap before local coverage begins is excluded; first_difference MUST select the eligible post-coverage gap.
    leading_gap = compare_dated_series(
        "gov.leading_gap",
        local_versions=[DatedVersion("2020-01-01", "2022-01-01", 100.0, "local:2020")],
        counterpart_series=[("2019-01-01", 100.0), ("2022-01-01", 120.0)],
        as_of="2026-01-01",
    )
    assert leading_gap["verdict"] == "uncovered-local"
    first_elig = first_difference(leading_gap)
    assert first_elig is not None
    assert first_elig["from"] == "2022-01-01"
    assert first_elig["counterpart"] == 120.0
    assert first_elig["eligible"] is True

    # Internal gap where both sides are None must NOT merge surrounding equal segments.
    internal_gap = compare_dated_series(
        "gov.internal_gap",
        local_versions=[
            DatedVersion("2020-01-01", "2021-01-01", 50.0, "local:2020"),
            DatedVersion("2022-01-01", None, 50.0, "local:2020"),
        ],
        counterpart_series=[
            ("2020-01-01", 50.0),
            ("2021-01-01", None),
            ("2022-01-01", 50.0),
        ],
        as_of="2026-01-01",
    )
    assert [(s["from"], s["to"]) for s in internal_gap["segments"]] == [
        ("2020-01-01", "2021-01-01"),
        ("2022-01-01", None),
    ]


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

    # Unclassified answer is permitted with empty expression + 0, but still enforces arithmetic schema.
    assert (
        verify_triage_answer(
            _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 0}),
            bundle,
            tax,
        )
        == []
    )
    assert any(
        "arithmetic" in p
        for p in verify_triage_answer(_triage_answer(cause="unclassified", arithmetic="bad"), bundle, tax)
    )
    assert any(
        "unknown keys" in p
        for p in verify_triage_answer(
            _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 0, "extra": 1}),
            bundle,
            tax,
        )
    )
    assert any(
        "equals=0" in p
        for p in verify_triage_answer(
            _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 5}),
            bundle,
            tax,
        )
    )

    # Classified answer WITHOUT a finite observed number (missing/null/excluded first_difference) MUST be rejected.
    for empty_bundle in (
        build_triage_evidence({"key": "k", "cause": "unclassified"}),
        build_triage_evidence({"key": "k", "cause": "unclassified", "first_difference": {"local": None, "counterpart": None}}),
        build_triage_evidence(
            {
                "key": "k",
                "cause": "unclassified",
                "first_difference": {"local": 780.0, "counterpart": 65.0, "eligible": False},
            }
        ),
    ):
        no_obs_probs = verify_triage_answer(
            _triage_answer(cause="convention", arithmetic={"expression": "1 + 1", "equals": 2}),
            empty_bundle,
            tax,
        )
        assert no_obs_probs, empty_bundle
        assert (
            verify_triage_answer(
                _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 0}),
                empty_bundle,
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

    # 0. Distinct keys differing only in punctuation produce distinct collision-resistant slugs.
    assert triage_slug("a:b") != triage_slug("a/b")

    # 1. Dry-run writes request.json only, never response.json.
    dry_out = tmp_path / "dry"
    dry_rec = run_triage(key, finding, out_dir=dry_out)
    assert dry_rec["status"] == "dry-run"
    req_path = dry_out / triage_slug(key) / "request.json"
    assert req_path.is_file()
    assert not (dry_out / triage_slug(key) / "response.json").exists()
    req_doc = json.loads(req_path.read_text(encoding="utf-8"))
    req_digest = req_doc["request_sha256"]
    assert req_digest == triage_request_sha256(req_doc)
    assert req_doc["finding_key"] == key

    # 2. Replay valid artifact bound to finding_key + request_sha256 -> proposed.
    replay_good = tmp_path / "replay_good"
    good_dir = replay_good / triage_slug(key)
    good_dir.mkdir(parents=True)
    (good_dir / "response.json").write_text(
        json.dumps(
            {
                "finding_key": key,
                "request_sha256": req_digest,
                "payload": _triage_answer(),
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )

    out_good = tmp_path / "run_good"
    rec_good = run_triage(key, finding, out_dir=out_good, replay_dir=replay_good)
    assert rec_good["status"] == "proposed"
    assert rec_good["blocks"] is True  # mapping-wrong blocks serving until fixed
    assert "proposal" in rec_good
    assert json.loads((out_good / triage_slug(key) / "check.json").read_text(encoding="utf-8"))["problems"] == []

    # Repeat dry-run in an existing directory removes stale response.json and check.json.
    dry_again = run_triage(key, finding, out_dir=out_good)
    assert dry_again["status"] == "dry-run"
    assert (out_good / triage_slug(key) / "request.json").is_file()
    assert not (out_good / triage_slug(key) / "response.json").exists()
    assert not (out_good / triage_slug(key) / "check.json").exists()

    # 3. Replay with mismatched finding_key or stale request_sha256 fails closed with status="error".
    replay_wrong_digest = tmp_path / "replay_wrong_digest"
    wrong_dir = replay_wrong_digest / triage_slug(key)
    wrong_dir.mkdir(parents=True)
    (wrong_dir / "response.json").write_text(
        json.dumps(
            {
                "finding_key": key,
                "request_sha256": "sha256:" + "0" * 64,
                "payload": _triage_answer(cause="convention"),
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )
    stale_rec = run_triage(key, finding, out_dir=tmp_path / "run_stale", replay_dir=replay_wrong_digest)
    assert stale_rec["status"] == "error"
    assert stale_rec["blocks"] is True
    assert "request_sha256 mismatch" in stale_rec["error"]

    # 4. Replay of observation-free finding proposing `convention` MUST be rejected (blocks stays True).
    no_obs_finding = {"key": "snap:missing_obs", "cause": "unclassified"}
    no_obs_req = build_triage_request(build_triage_evidence(no_obs_finding), finding_key="snap:missing_obs")
    replay_no_obs = tmp_path / "replay_no_obs"
    no_obs_dir = replay_no_obs / triage_slug("snap:missing_obs")
    no_obs_dir.mkdir(parents=True)
    (no_obs_dir / "response.json").write_text(
        json.dumps(
            {
                "finding_key": "snap:missing_obs",
                "request_sha256": no_obs_req["request_sha256"],
                "payload": _triage_answer(cause="convention", arithmetic={"expression": "1 + 1", "equals": 2}),
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )
    rec_no_obs = run_triage("snap:missing_obs", no_obs_finding, out_dir=tmp_path / "run_no_obs", replay_dir=replay_no_obs)
    assert rec_no_obs["status"] == "rejected"
    assert rec_no_obs["blocks"] is True
    assert "proposal" not in rec_no_obs

    # 5. Replay invalid arithmetic -> rejected (NO proposal).
    replay_bad = tmp_path / "replay_bad"
    bad_dir = replay_bad / triage_slug(key)
    bad_dir.mkdir(parents=True)
    (bad_dir / "response.json").write_text(
        json.dumps(
            {
                "finding_key": key,
                "request_sha256": req_digest,
                "payload": _triage_answer(arithmetic={"expression": "1 + 1", "equals": 3}),
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )
    out_bad = tmp_path / "run_bad"
    rec_bad = run_triage(key, finding, out_dir=out_bad, replay_dir=replay_bad)
    assert rec_bad["status"] == "rejected"
    assert "proposal" not in rec_bad
    assert rec_bad["problems"]

    # 6. Responder failure fails closed.
    err_rec = run_triage(
        key,
        finding,
        out_dir=tmp_path / "run_err",
        responder=lambda _req: TriageCallResult(None, "test-model", stop_reason="refusal", error="declined"),
    )
    assert err_rec["status"] == "error"

    # 7. CLI --replay round-trip with --fail-on-rejected, plus non-colliding `a:b` & `a/b` batch.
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

    pair_findings = tmp_path / "pair_findings.json"
    pair_findings.write_text(
        json.dumps(
            {
                "findings": [
                    {"key": "a:b", "cause": "unclassified", "first_difference": {"local": 10, "counterpart": 5}},
                    {"key": "a/b", "cause": "unclassified", "first_difference": {"local": 20, "counterpart": 5}},
                ]
            }
        ),
        encoding="utf-8",
    )
    pair_out = tmp_path / "pair_out"
    cli_pair = subprocess.run(
        [
            sys.executable,
            "-m",
            "refspec.crosswalk.triage",
            "--findings",
            str(pair_findings),
            "--unclassified",
            "--out",
            str(pair_out),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert cli_pair.returncode == 0, cli_pair.stderr
    pair_recs = json.loads(cli_pair.stdout)
    assert len({r["request"] for r in pair_recs}) == 2


def test_triage_in_place_replay_refused_and_preserves_recorded_artifacts(tmp_path: Path) -> None:
    key = "snap:benefit_cap"
    finding = {
        "key": key,
        "cause": "unclassified",
        "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree"},
    }
    req_digest = build_triage_request(build_triage_evidence(finding), finding_key=key)["request_sha256"]

    # 1. Stale in-place replay (out_dir == replay_dir) refuses before modifying/deleting response.json.
    stale_dir = tmp_path / "replay_stale_inplace"
    stale_slug_dir = stale_dir / triage_slug(key)
    stale_slug_dir.mkdir(parents=True)
    stale_response_path = stale_slug_dir / "response.json"
    original_stale_bytes = json.dumps(
        {
            "finding_key": key,
            "request_sha256": "sha256:" + "0" * 64,
            "payload": _triage_answer(cause="convention"),
            "model": "test-model",
        },
        sort_keys=True,
    )
    stale_response_path.write_text(original_stale_bytes, encoding="utf-8")

    with pytest.raises(ValueError, match="must not overlap replay_dir"):
        run_triage(key, finding, out_dir=stale_dir, replay_dir=stale_dir)
    assert stale_response_path.read_text(encoding="utf-8") == original_stale_bytes
    assert not (stale_slug_dir / "request.json").exists()
    assert not (stale_slug_dir / "check.json").exists()

    # 2. Matching-digest in-place replay AND symlinked alias also refuse without touching recorded input.
    good_dir = tmp_path / "replay_good_inplace"
    good_slug_dir = good_dir / triage_slug(key)
    good_slug_dir.mkdir(parents=True)
    good_response_path = good_slug_dir / "response.json"
    original_good_bytes = json.dumps(
        {
            "finding_key": key,
            "request_sha256": req_digest,
            "payload": _triage_answer(),
            "model": "test-model",
        },
        sort_keys=True,
    )
    good_response_path.write_text(original_good_bytes, encoding="utf-8")
    with pytest.raises(ValueError, match="must not overlap replay_dir"):
        run_triage(key, finding, out_dir=good_dir, replay_dir=good_dir)
    assert good_response_path.read_text(encoding="utf-8") == original_good_bytes

    symlink_out = tmp_path / "replay_symlink"
    symlink_out.symlink_to(stale_dir)
    with pytest.raises(ValueError, match="must not overlap replay_dir"):
        run_triage(key, finding, out_dir=symlink_out, replay_dir=stale_dir)
    assert stale_response_path.read_text(encoding="utf-8") == original_stale_bytes

    # 2b. Aliased writable artifact files (e.g. request.json or check.json symlinked to recorded replay response.json)
    # MUST be refused before the first write, preserving recorded replay bytes verbatim.
    for aliased_name in ("request.json", "check.json"):
        alias_root = tmp_path / f"alias_{aliased_name.replace('.', '_')}"
        alias_slug_dir = alias_root / triage_slug(key)
        alias_slug_dir.mkdir(parents=True)
        (alias_slug_dir / aliased_name).symlink_to(stale_response_path)
        with pytest.raises(ValueError, match="must not overlap replay_dir"):
            run_triage(key, finding, out_dir=alias_root, replay_dir=stale_dir)
        assert stale_response_path.read_text(encoding="utf-8") == original_stale_bytes

    # 2c. Atomic replacement writes replace an existing symlink at request.json without mutating its target.
    canary = tmp_path / "canary.txt"
    canary.write_text("DO_NOT_OVERWRITE", encoding="utf-8")
    atomic_out = tmp_path / "atomic_out"
    atomic_slug = atomic_out / triage_slug(key)
    atomic_slug.mkdir(parents=True)
    (atomic_slug / "request.json").symlink_to(canary)
    dry_atomic = run_triage(key, finding, out_dir=atomic_out)
    assert dry_atomic["status"] == "dry-run"
    assert canary.read_text(encoding="utf-8") == "DO_NOT_OVERWRITE"
    assert not (atomic_slug / "request.json").is_symlink()

    # 3. CLI `--out <replay> --replay <replay>` exits non-zero and preserves recorded response.json verbatim.
    findings_file = tmp_path / "inplace_findings.json"
    findings_file.write_text(json.dumps({"findings": [finding]}), encoding="utf-8")
    cli_inplace = subprocess.run(
        [
            sys.executable,
            "-m",
            "refspec.crosswalk.triage",
            "--findings",
            str(findings_file),
            "--unclassified",
            "--out",
            str(stale_dir),
            "--replay",
            str(stale_dir),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert cli_inplace.returncode == 1
    assert "must not overlap replay_dir" in cli_inplace.stderr
    assert stale_response_path.read_text(encoding="utf-8") == original_stale_bytes
    assert not (stale_slug_dir / "check.json").exists()


def test_triage_rejects_matched_only_series_as_discrepancy_evidence(tmp_path: Path) -> None:
    tax = default_taxonomy()
    matched_comp = compare_dated_series(
        "gov.matched.cap",
        local_versions=[DatedVersion("2025-01-01", None, 100.0, "local:v2025")],
        counterpart_series=[("2025-01-01", 100.0)],
        as_of="2026-06-01",
        money=True,
    )
    assert matched_comp["verdict"] == "match"
    assert "match" not in DISCREPANCY_VERDICTS
    assert first_difference(matched_comp) is None

    finding = {"key": "gov:matched_cap", "cause": "unclassified"}
    matched_bundle = build_triage_evidence(finding, comparison=matched_comp)
    assert matched_bundle["verdict"] == "match"
    assert matched_bundle["first_difference"] is None

    convention_ans = _triage_answer(
        cause="convention",
        arithmetic={"expression": "100 / 1", "equals": 100.0},
    )
    probs = verify_triage_answer(convention_ans, matched_bundle, tax)
    assert any("discrepancy verdict" in p for p in probs), probs

    # Replay through run_triage MUST reject the classified answer and preserve blocks=True.
    req = build_triage_request(matched_bundle, tax, finding_key="gov:matched_cap")
    replay_dir = tmp_path / "replay_matched"
    slug_dir = replay_dir / triage_slug("gov:matched_cap")
    slug_dir.mkdir(parents=True)
    (slug_dir / "response.json").write_text(
        json.dumps(
            {
                "finding_key": "gov:matched_cap",
                "request_sha256": req["request_sha256"],
                "payload": convention_ans,
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )
    rec = run_triage(
        "gov:matched_cap",
        finding,
        comparison=matched_comp,
        out_dir=tmp_path / "out_matched",
        replay_dir=replay_dir,
        taxonomy=tax,
    )
    assert rec["status"] == "rejected"
    assert rec["blocks"] is True
    assert "proposal" not in rec

    # Unclassified answer on matched bundle remains structurally valid (and still blocks).
    assert (
        verify_triage_answer(
            _triage_answer(cause="unclassified", arithmetic={"expression": "", "equals": 0}),
            matched_bundle,
            tax,
        )
        == []
    )

    # Hand-crafted match segment, equal values with contradictory `disagree` verdict, mismatched bundle/segment verdicts,
    # contradictory dates, uncovered-verdict with both sides present, or unhashable verdict MUST all be rejected.
    assert first_difference({"verdict": [], "segments": []}) is None
    for forged_bundle in (
        {
            "finding": finding,
            "verdict": None,
            "first_difference": {"local": 100.0, "counterpart": 100.0, "verdict": "match", "eligible": True},
        },
        {
            "finding": finding,
            "verdict": None,
            "first_difference": {"local": 100.0, "counterpart": 100.0},
        },
        {
            "finding": finding,
            "verdict": "disagree",
            "first_difference": {"local": 100.0, "counterpart": 100.0, "verdict": "disagree", "eligible": True},
        },
        {
            "finding": finding,
            "verdict": "disagree",
            "money": True,
            "tolerance": 0.005,
            "first_difference": {"local": 100.0, "counterpart": 100.004, "verdict": "disagree"},
        },
        {
            "finding": finding,
            "verdict": "stale-local",
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree"},
        },
        {
            "finding": finding,
            "verdict": "stale-local",
            "first_difference": {
                "local": 780.0,
                "counterpart": 65.0,
                "verdict": "stale-local",
                "local_since": "2026-01-01",
                "counterpart_since": "2025-01-01",
            },
        },
        {
            "finding": finding,
            "verdict": "uncovered-local",
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "uncovered-local"},
        },
        {
            "finding": finding,
            "verdict": "disagree",
            "as_of": "2026-06-01",
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree", "from": "2027-01-01"},
        },
        {
            "finding": finding,
            "verdict": [],
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": "disagree"},
        },
        {
            "finding": finding,
            "verdict": None,
            "first_difference": {"local": 780.0, "counterpart": 65.0, "verdict": []},
        },
    ):
        forged_probs = verify_triage_answer(convention_ans, forged_bundle, tax)
        assert forged_probs, forged_bundle

    # File-backed finding with equal values explicitly labeled `disagree` MUST be rejected through run_triage too.
    contradictory_finding = {
        "key": "gov:equal_labeled_disagree",
        "cause": "unclassified",
        "verdict": "disagree",
        "first_difference": {"local": 100.0, "counterpart": 100.0, "verdict": "disagree"},
    }
    contra_req = build_triage_request(
        build_triage_evidence(contradictory_finding), tax, finding_key="gov:equal_labeled_disagree"
    )
    replay_contra = tmp_path / "replay_contra"
    contra_slug = replay_contra / triage_slug("gov:equal_labeled_disagree")
    contra_slug.mkdir(parents=True)
    (contra_slug / "response.json").write_text(
        json.dumps(
            {
                "finding_key": "gov:equal_labeled_disagree",
                "request_sha256": contra_req["request_sha256"],
                "payload": convention_ans,
                "model": "test-model",
            }
        ),
        encoding="utf-8",
    )
    contra_rec = run_triage(
        "gov:equal_labeled_disagree",
        contradictory_finding,
        out_dir=tmp_path / "out_contra",
        replay_dir=replay_contra,
        taxonomy=tax,
    )
    assert contra_rec["status"] == "rejected"
    assert contra_rec["blocks"] is True
    assert "proposal" not in contra_rec

    # Projected-only comparison yields no-overlap and no first_difference.
    no_overlap_comp = compare_dated_series(
        "gov.future.only",
        local_versions=[DatedVersion("2027-01-01", None, 100.0, "local:future")],
        counterpart_series=[("2027-01-01", 200.0)],
        as_of="2026-06-01",
    )
    assert no_overlap_comp["verdict"] == "no-overlap"
    assert first_difference(no_overlap_comp) is None
    assert verify_triage_answer(convention_ans, build_triage_evidence(finding, comparison=no_overlap_comp), tax)


def test_crosswalk_linear_and_bounded_scaling(monkeypatch: pytest.MonkeyPatch) -> None:
    import refspec.crosswalk.dispositions as disp_mod

    # 1. Dated triage: 2,000 equal same-start versions (O(K), 0 conflicts) and 2,000 conflicting versions (bounded).
    equal_versions = [DatedVersion("2025-01-01", None, 100.0, f"src:{i}") for i in range(2000)]
    equal_comp = compare_dated_series(
        "gov.many.equal",
        local_versions=equal_versions,
        counterpart_series=[("2025-01-01", 100.0)],
        as_of="2026-01-01",
    )
    assert equal_comp["verdict"] == "match"
    assert equal_comp["conflicts"] == []

    conflicting_versions = [DatedVersion("2025-01-01", None, float(i), f"src:{i}") for i in range(2000)]
    conflict_comp = compare_dated_series(
        "gov.many.conflicts",
        local_versions=conflicting_versions,
        counterpart_series=[("2025-01-01", 0.0)],
        as_of="2026-01-01",
    )
    assert len(conflict_comp["conflicts"]) == MAX_CONFLICTS_PER_DATE + 1
    assert "omitted" in conflict_comp["conflicts"][-1]

    # Midpoint anchor within tolerance of both extremes still reports min vs max conflict.
    midpoint_comp = compare_dated_series(
        "gov.midpoint",
        local_versions=[
            DatedVersion("2025-01-01", None, 10.004, "src:mid"),
            DatedVersion("2025-01-01", None, 10.000, "src:low"),
            DatedVersion("2025-01-01", None, 10.008, "src:high"),
        ],
        counterpart_series=[("2025-01-01", 10.004)],
        as_of="2026-01-01",
        money=True,
        tolerance=0.005,
    )
    assert midpoint_comp["conflicts"] == ["2025-01-01: src:low vs src:high"]

    # 2. Dispositions: 200 document pins x 500 entries (O(E + P)), plus bounded overlapping conservation check.
    doc_pins = {f"src_{i}": PIN_COMMIT_A for i in range(200)}
    live_pins = dict(doc_pins)
    scale_entries = [
        {
            "id": f"entry-{i}",
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "cause": "convention",
            "record_id": f"case-{i}",
            "expires_on_source_change": True,
            "pinned": {"left": float(12 * (i + 1)), "right": float(i + 1)},
            "evidence": {
                "mechanism": "Annual vs monthly.",
                "arithmetic": [{"expression": "12 / 12", "equals": 1.0}],
            },
        }
        for i in range(500)
    ]
    scale_rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": f"case-{i}",
            "left": float(12 * (i + 1)),
            "right": float(i + 1),
            "difference": float(11 * (i + 1)),
        }
        for i in range(500)
    ]
    scale_doc = {"schema": DISPOSITIONS_SCHEMA, "source_pins": doc_pins, "entries": scale_entries}
    applied_scale = apply_dispositions(scale_rows, scale_doc, current_source_pins=live_pins)
    assert applied_scale.passed is True
    assert applied_scale.counts_by_cause["convention"] == 500

    drifted_pins = {**live_pins, "src_199": PIN_COMMIT_B}
    drifted_scale = apply_dispositions(scale_rows, scale_doc, current_source_pins=drifted_pins)
    assert drifted_scale.passed is False
    assert drifted_scale.unclassified_count == 500
    assert len(drifted_scale.expired_entries) == 500

    # Overlapping unpinned selector bucket (500 entries x 500 rows) aborts with bounded conflicts.
    overlap_rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "shared-case",
            "left": 780.0,
            "right": 65.0,
        }
        for _ in range(500)
    ]
    overlap_digest = selected_rows_sha256(overlap_rows)
    overlap_entries = [
        {
            "id": f"overlap-{i}",
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "cause": "convention",
            "record_ids": ["shared-case"],
            "expires_on_source_change": True,
            "selector_binding": {"units": len(overlap_rows), "rows_sha256": overlap_digest},
            "evidence": {
                "mechanism": "Annual vs monthly.",
                "row_arithmetic": [{"expression": "left / 12 - right", "equals": 0.0}],
            },
        }
        for i in range(500)
    ]
    with pytest.raises(DispositionConservationError) as overlap_exc:
        apply_dispositions(overlap_rows, {"schema": DISPOSITIONS_SCHEMA, "entries": overlap_entries})
    assert len(overlap_exc.value.errors) == MAX_CONSERVATION_CONFLICTS
    assert "['overlap-0', 'overlap-1']" in overlap_exc.value.errors[0]

    # Crowded two-sided pinned bucket (250 entries sharing left=780 + 250 entries sharing right=65) queried by
    # 500 zero-match rows at (780, 65) MUST execute ZERO _pinned_values_hold calls via the 2D range tree.
    crowded_entries = [
        {
            "id": f"pin-l-{i}",
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "cause": "convention",
            "record_id": "shared-pin",
            "expires_on_source_change": True,
            "pinned": {"left": 780.0, "right": float(i + 1)},
            "evidence": {
                "mechanism": "Scaled convention.",
                "arithmetic": [{"expression": "10 / 10", "equals": 1.0}],
            },
        }
        for i in range(250)
        if i + 1 != 65
    ] + [
        {
            "id": f"pin-r-{i}",
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "cause": "convention",
            "record_id": "shared-pin",
            "expires_on_source_change": True,
            "pinned": {"left": float(i + 1), "right": 65.0},
            "evidence": {
                "mechanism": "Scaled convention.",
                "arithmetic": [{"expression": "10 / 10", "equals": 1.0}],
            },
        }
        for i in range(250)
    ]
    zero_match_rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "shared-pin",
            "left": 780.0,
            "right": 65.0,
        }
        for _ in range(500)
    ]
    orig_pin_hold = disp_mod._pinned_values_hold
    pin_calls = {"count": 0}

    def _counted_pin_hold(*args: Any, **kwargs: Any) -> bool:
        pin_calls["count"] += 1
        return orig_pin_hold(*args, **kwargs)

    monkeypatch.setattr(disp_mod, "_pinned_values_hold", _counted_pin_hold)
    crowded_zero_res = apply_dispositions(
        zero_match_rows,
        {"schema": DISPOSITIONS_SCHEMA, "entries": crowded_entries},
    )
    assert pin_calls["count"] == 0, pin_calls
    assert crowded_zero_res.unclassified_count == 500
    assert crowded_zero_res.expired_reasons["pin-l-0"] == "pinned_values_changed"

    # Exact match inside the same crowded 2D bucket + unhashable row left still work cleanly.
    pin_calls["count"] = 0
    crowded_hit_rows = [
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "shared-pin",
            "left": 780.0,
            "right": 42.0,
        },
        {
            "subject": "urn:ref:concept:benefit-cap",
            "counterpart": "policyengine",
            "record_id": "shared-pin",
            "left": ["unhashable"],
            "right": 0.0,
        },
    ]
    crowded_hit_res = apply_dispositions(
        crowded_hit_rows,
        {"schema": DISPOSITIONS_SCHEMA, "entries": crowded_entries},
    )
    assert pin_calls["count"] == 1, pin_calls
    assert crowded_hit_res.annotated_rows[0]["disposition"] == {"id": "pin-l-41", "cause": "convention"}
    assert crowded_hit_res.annotated_rows[1]["cause"] == "unclassified"
    monkeypatch.setattr(disp_mod, "_pinned_values_hold", orig_pin_hold)

    # 3. RenameResolver: validate once for O(1) bulk lookups with exact parity against resolve_identifier.
    mapped_bulk = {f"new-{i}" for i in range(1000)}
    bulk_renames = [
        RenameEntry(
            from_id=f"old-{i}",
            to_id=f"new-{i}",
            table="t",
            date="2026-08-15",
            evidence="Pinned release rename verified from upstream source.",
            source_commit=PIN_COMMIT_A,
        )
        for i in range(500)
    ]
    # Add edge-case invalid renames: chain, duplicate source, unpinned prose, unmapped target.
    bulk_renames.extend(
        [
            RenameEntry("chain-a", "chain-b", "t", "2026-08-15", "Chain hop one with pinned commit.", PIN_COMMIT_A),
            RenameEntry("chain-b", "new-0", "t", "2026-08-15", "Chain hop two with pinned commit.", PIN_COMMIT_A),
            RenameEntry("dup-src", "new-1", "t", "2026-08-15", "Duplicate source first entry pinned.", PIN_COMMIT_A),
            RenameEntry("dup-src", "new-2", "t", "2026-08-15", "Duplicate source second entry pinned.", PIN_COMMIT_A),
            RenameEntry("unpinned", "new-3", "t", "2026-08-15", "Unpinned prose without commit or digest."),
            RenameEntry("dead-target", "missing-id", "t", "2026-08-15", "Points to unmapped target with pin.", PIN_COMMIT_A),
        ]
    )
    mapped_bulk.add("chain-b")

    resolver = RenameResolver.from_tables({"t": mapped_bulk}, bulk_renames)
    assert resolver.findings  # captures chain/dup/unpinned/unmapped findings once

    # Bulk resolve 2,000 identifiers through the reusable O(1) resolver.
    direct_hits = sum(resolver.resolve(f"new-{i}", table="t").status == "direct" for i in range(1000))
    rename_hits = sum(resolver.resolve(f"old-{i}", table="t").resolved_id == f"new-{i}" for i in range(500))
    miss_hits = sum(resolver.resolve(f"unknown-{i}", table="t").status == "unresolved" for i in range(500))
    assert (direct_hits, rename_hits, miss_hits) == (1000, 500, 500)

    # Exact parity between RenameResolver.resolve and standalone resolve_identifier across all edge cases.
    for probe in ("new-0", "old-0", "old-499", "chain-a", "chain-b", "dup-src", "unpinned", "dead-target", "missing"):
        via_resolver = resolver.resolve(probe, table="t", candidates=("new-0",))
        via_fn = resolve_identifier(probe, table="t", mapped_ids=mapped_bulk, renames=bulk_renames, candidates=("new-0",))
        assert via_resolver == via_fn, (probe, via_resolver, via_fn)
    assert resolver.resolve("chain-a", table="t").status == "unresolved"
    assert resolver.resolve("dup-src", table="t").status == "unresolved"
    assert resolver.resolve("unpinned", table="t").status == "unresolved"
    assert resolver.resolve("dead-target", table="t").status == "unresolved"
    assert RenameResolver.for_table("t", mapped_bulk, bulk_renames).resolve("old-7", table="t").resolved_id == "new-7"

    # Mutating caller-owned mapped_bulk set after RenameResolver construction MUST NOT desync the snapshot.
    mapped_bulk.remove("new-0")
    mapped_bulk.add("old-1")
    assert resolver.resolve("new-0", table="t").status == "direct"
    assert resolver.resolve("old-0", table="t").resolved_id == "new-0"
    assert resolver.resolve("old-1", table="t").resolved_id == "new-1"
    # Fresh resolver built from mutated set matches live resolve_identifier exactly.
    refreshed = RenameResolver.from_tables({"t": mapped_bulk}, bulk_renames)
    for mutated_probe in ("new-0", "old-0", "old-1"):
        assert refreshed.resolve(mutated_probe, table="t") == resolve_identifier(
            mutated_probe, table="t", mapped_ids=mapped_bulk, renames=bulk_renames
        )
    assert refreshed.resolve("old-0", table="t").status == "unresolved"
    assert refreshed.resolve("old-1", table="t").status == "direct"
