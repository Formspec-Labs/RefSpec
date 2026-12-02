"""Focused unit, mutation, CLI, and package-vs-binding parity tests for Atlas execution attestation and ratchets."""

from __future__ import annotations

import copy
import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from refspec.atlas import (
    EXECUTION_ATTESTATION_SCHEMA,
    RATCHET_SCHEMA,
    ExecutionAttestation,
    OracleIdentity,
    OutputEvidence,
    RatchetInvariant,
    TargetResolver,
    attest_execution,
    attest_source_fidelity_receipt,
    build_ratchet_document,
    check_ratchet_document,
    check_regressions,
    is_valid_observed_value,
    load_ratchet_file,
    observed_output_value,
    summarize_source_fidelity_receipt,
    tighten_ratchet,
    tighten_ratchet_document,
    write_ratchet_file,
)

ROOT = Path(__file__).resolve().parents[1]
BINDING_TOOLS = ROOT / "bindings" / "atlas" / "3.1" / "tools"


def _load_binding_tool(name: str):
    if str(BINDING_TOOLS) not in sys.path:
        sys.path.insert(0, str(BINDING_TOOLS))
    spec = importlib.util.spec_from_file_location(f"_binding_{name}", BINDING_TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _valid_report(**overrides: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "suite": "eurovoc-label-counts",
        "case_count": 2,
        "engines": {"left": "atlas", "right": "publisher"},
        "concepts": [
            {"id": "urn:ref:concept:label-count", "comparison": "amount", "tolerance": 0.0},
        ],
        "aggregates": [
            {"concept": "urn:ref:concept:label-count", "comparison_count": 2},
        ],
        "summary": {
            "comparison_count": 2,
            "match_count": 2,
            "mismatch_count": 0,
            "error_count": 0,
            "skipped_count": 0,
        },
        "cases": [
            {
                "case_id": "http://eurovoc.europa.eu/100",
                "matches": [
                    {
                        "concept": "urn:ref:concept:label-count",
                        "left": 3,
                        "right": 3,
                        "difference": 0,
                    }
                ],
                "mismatches": [],
            },
            {
                "case_id": "http://eurovoc.europa.eu/101",
                "matches": [
                    {
                        "concept": "urn:ref:concept:label-count",
                        "left": 0,
                        "right": 0,
                        "difference": 0,
                    }
                ],
                "mismatches": [],
            },
        ],
        "output_bindings": {
            "urn:ref:concept:label-count": {
                "atlas": "pref_label_count",
                "publisher": "pref_label_count",
            }
        },
        "attestation": {
            "schema_version": EXECUTION_ATTESTATION_SCHEMA,
            "executed": True,
            "case_count": 2,
            "comparison_count": 2,
            "error_count": 0,
            "engines": {"left": "atlas", "right": "publisher"},
            "outputs": [
                {
                    "concept": "urn:ref:concept:label-count",
                    "engine": "publisher",
                    "variable": "pref_label_count",
                    "comparisons": 2,
                }
            ],
        },
    }
    report.update(overrides)
    return report


def _valid_fidelity_receipt(**overrides: Any) -> dict[str, Any]:
    receipt: dict[str, Any] = {
        "type": "AtlasSourceFidelityReceipt",
        "verifier": "atlas-source-fidelity/16",
        "passed": True,
        "languageScope": {"atlasScanFailures": []},
        "coverage": {
            "constructionUnitCount": 2,
            "coveredUnitCount": 2,
            "exactUnitCount": 2,
            "uncoveredUnits": [],
        },
        "comparisons": [
            {
                "name": "eurovoc",
                "kind": "vocabulary",
                "releaseKeys": ["eurovoc-4.24", "eurovoc-domains-4.24"],
                "publisherLoaded": True,
                "atlasLoaded": True,
                "fidelityStatus": "exact",
                "readingExceptions": [],
                "claimScope": {
                    "status": "exact",
                    "claimFamilies": [
                        {
                            "name": "preferredLabels",
                            "sourceClaimCount": 14,
                            "atlasClaimCount": 14,
                            "status": "exact",
                            "checkedBy": "label-fidelity",
                        }
                    ],
                },
            }
        ],
        "results": [
            {
                "check": "label-fidelity",
                "passed": True,
                "summary": "exact",
                "failures": {"totalCount": 0, "truncated": False, "items": []},
                "sourceFindings": {"totalCount": 0, "truncated": False, "items": []},
            }
        ],
    }
    receipt.update(overrides)
    return receipt


# ---------------------------------------------------------------------------
# Execution attestation: positive + non-waivable negative mutation battery
# ---------------------------------------------------------------------------


def test_valid_report_attests_execution_and_binds_output() -> None:
    att = attest_execution(_valid_report(), expected_outputs=("pref_label_count",))
    assert isinstance(att, ExecutionAttestation)
    assert att.eligible is True
    assert att.executed is True
    assert att.case_count == 2
    assert att.comparison_count == 2
    assert att.error_count == 0
    assert att.attested_outputs == frozenset({"pref_label_count"})
    assert att.attested_record_pairs == 2
    assert att.outputs_complete is True
    assert att.binds(("pref_label_count",)) is True
    assert att.binding_gap(("pref_label_count",)) is None
    assert att.covers(("pref_label_count",)) is True


@pytest.mark.parametrize(
    ("mutator", "expected_fragment"),
    [
        (lambda r: r.update({"case_count": 0}), "case_count"),
        (lambda r: r.update({"case_count": True}), "case_count"),
        (lambda r: r["summary"].update({"comparison_count": 0}), "comparison_count"),
        (lambda r: r["summary"].update({"comparison_count": False}), "comparison_count"),
        (lambda r: r["summary"].update({"error_count": 1}), "error"),
        (lambda r: r.update({"errors": ["boom"]}), "error"),
        (lambda r: r["summary"].update({"errors_by_engine": {"publisher": 1}}), "error"),
        (lambda r: r["summary"].update({"skipped_count": 1}), "skipped"),
        (lambda r: r["cases"][0].update({"left_errors": ["parse error"]}), "error"),
        (lambda r: r["attestation"].update({"executed": False, "skip_reason": "offline"}), "executed=false"),
        (lambda r: r["attestation"].update({"case_count": 99}), "contradicts the report body"),
        (lambda r: r["attestation"].update({"comparison_count": 99}), "contradicts the report body"),
        (lambda r: r["attestation"].update({"schema_version": "wrong.v0"}), "attestation schema"),
        (lambda r: r.update({"engines": {"left": "atlas", "right": "atlas"}}), "declared oracle"),
        (lambda r: r.update({"engines": {"left": "other", "right": "publisher"}}), "subject engine"),
        (lambda r: r.update({"waived": True}), "non-waivable"),
        (lambda r: r["attestation"].update({"waived": True}), "non-waivable"),
        (lambda r: r.update({"waivers": [{"reason": "legacy"}]}), "non-waivable"),
    ],
)
def test_execution_attestation_rejects_invalid_or_waived_runs(mutator, expected_fragment: str) -> None:
    report = _valid_report()
    mutator(report)
    att = attest_execution(report, expected_outputs=("pref_label_count",))
    assert att.eligible is False
    assert att.covers(("pref_label_count",)) is False
    assert any(expected_fragment in problem for problem in att.problems), att.problems


@pytest.mark.parametrize("bad_value", [None, float("nan"), float("inf"), float("-inf")])
def test_null_and_nonfinite_values_cannot_attest(bad_value: Any) -> None:
    report = _valid_report()
    report.pop("attestation")
    for case in report["cases"]:
        case["matches"][0]["right"] = bad_value
    att = attest_execution(report, expected_outputs=("pref_label_count",))
    assert att.eligible is False
    assert att.attested_record_pairs == 0
    assert any("finite non-null paired values" in p for p in att.problems)


def test_values_on_different_records_or_concepts_never_pair() -> None:
    report = {
        "suite": "split-records",
        "case_count": 2,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [{"concept": "urn:ref:c1", "comparison_count": 2}],
        "summary": {"comparison_count": 2, "match_count": 0, "mismatch_count": 0, "error_count": 0},
        "observed_outputs": [
            {"case_id": "rec-1", "engine": "atlas", "concept": "urn:ref:c1", "variable": "count", "value": 5},
            {"case_id": "rec-2", "engine": "publisher", "concept": "urn:ref:c1", "variable": "count", "value": 5},
        ],
    }
    att = attest_execution(report, expected_outputs=("count",))
    assert att.eligible is False
    assert att.attested_record_pairs == 0
    assert att.attested_outputs == frozenset()


def test_zero_and_false_are_valid_same_record_observations() -> None:
    report = {
        "suite": "zero-and-false",
        "case_count": 2,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [
            {"concept": "urn:ref:zero", "comparison_count": 1},
            {"concept": "urn:ref:flag", "comparison_count": 1},
        ],
        "summary": {"comparison_count": 2, "match_count": 2, "mismatch_count": 0, "error_count": 0},
        "observed_outputs": [
            {"case_id": "rec-1", "engine": "atlas", "concept": "urn:ref:zero", "variable": "n", "value": 0},
            {"case_id": "rec-1", "engine": "publisher", "concept": "urn:ref:zero", "variable": "n", "value": 0},
            {"case_id": "rec-2", "engine": "atlas", "concept": "urn:ref:flag", "variable": "active", "value": False},
            {"case_id": "rec-2", "engine": "publisher", "concept": "urn:ref:flag", "variable": "active", "value": False},
        ],
    }
    att = attest_execution(report, expected_outputs=("n", "active"))
    assert att.eligible is True
    assert att.binds_all(("n", "active")) is True
    assert att.attested_record_pairs == 2


def test_forged_match_verdict_and_missing_marker_disqualify_observation() -> None:
    report = _valid_report()
    report.pop("attestation")
    # Forge a match whose left != right (under tolerance 0.0)
    report["cases"][0]["matches"][0]["left"] = 10
    report["cases"][0]["matches"][0]["right"] = 3
    # Mark second case missing
    report["cases"][1]["missing"] = True
    att = attest_execution(report, expected_outputs=("pref_label_count",))
    assert att.eligible is False
    assert att.attested_record_pairs == 0


def test_scalar_sum_cannot_attest_individual_member_without_member_score() -> None:
    resolver = TargetResolver(
        concept_targets={
            "urn:ref:total": {
                "atlas": ("part_a", "part_b"),
                "publisher": ("part_a", "part_b"),
            }
        }
    )
    report = {
        "suite": "sum-members",
        "case_count": 1,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [{"concept": "urn:ref:total", "comparison_count": 1}],
        "summary": {"comparison_count": 1, "match_count": 1, "mismatch_count": 0, "error_count": 0},
        "cases": [
            {
                "case_id": "rec-1",
                "concept": "urn:ref:total",
                "atlas_components": {"part_a": 4, "part_b": 6},
                "publisher_components": {"part_a": 4, "part_b": 6},
                "matches": [],
                "mismatches": [],
            }
        ],
    }
    # Without per-member scored rows, components cannot claim attestation.
    att_unscored = attest_execution(report, resolver=resolver, expected_outputs=("part_a",))
    assert att_unscored.eligible is False
    assert att_unscored.attested_outputs == frozenset()

    # Adding an explicit scored member row with matching residual attests part_a only.
    report_scored = copy.deepcopy(report)
    report_scored["cases"][0]["matches"].append(
        {"concept": "urn:ref:total", "variable": "part_a", "left": 4, "right": 4, "difference": 0}
    )
    att_scored = attest_execution(report_scored, resolver=resolver, expected_outputs=("part_a",))
    assert att_scored.eligible is True
    assert att_scored.attested_outputs == frozenset({"part_a"})
    assert att_scored.binds(("part_b",)) is False


def test_oracle_identity_blocks_wrong_source_and_records_release_drift() -> None:
    report = _valid_report(
        provenance={"oracle": {"source_id": "eurovoc", "release": "4.23"}},
    )
    att_drift = attest_execution(
        report,
        oracle=OracleIdentity(engine="publisher", source_id="eurovoc", release="4.24"),
        expected_outputs=("pref_label_count",),
    )
    assert att_drift.eligible is True
    assert att_drift.oracle_release_drift == "4.23"

    att_wrong_source = attest_execution(
        report,
        oracle=OracleIdentity(engine="publisher", source_id="gemet", release="4.24"),
        expected_outputs=("pref_label_count",),
    )
    assert att_wrong_source.eligible is False
    assert any("declared 'gemet'" in p for p in att_wrong_source.problems)


def test_value_predicate_and_evidence_context_guard() -> None:
    assert is_valid_observed_value(0) is True
    assert is_valid_observed_value(False) is True
    assert is_valid_observed_value(False, allow_bool=False) is False
    assert is_valid_observed_value(None) is False
    assert is_valid_observed_value(math.nan) is False
    assert is_valid_observed_value(math.inf) is False
    assert is_valid_observed_value("hello") is False
    assert is_valid_observed_value("hello", declared_type=str) is True
    assert is_valid_observed_value("hello", allow_str=True) is True

    r1 = _valid_report()
    r2 = _valid_report()
    ev = OutputEvidence(r1)
    with pytest.raises(ValueError, match="another report"):
        observed_output_value(r2, record_id="x", output="y", value=1, engine="atlas", concept="c", evidence=ev)


# ---------------------------------------------------------------------------
# Source-fidelity receipt attestation + summary derivation
# ---------------------------------------------------------------------------


def test_source_fidelity_receipt_attestation_and_vacuous_refusals() -> None:
    receipt = _valid_fidelity_receipt()
    att = attest_source_fidelity_receipt(receipt, required_comparisons=("eurovoc",))
    assert att.eligible is True
    assert att.case_count == 1
    assert att.comparison_count == 14
    assert att.attested_outputs == frozenset({"eurovoc"})

    summary = summarize_source_fidelity_receipt(receipt)
    assert summary["covered"] == 2
    assert summary["unexplained_total"] == 0
    assert summary["bridge_artifacts"] == 0
    assert summary["attested"] is True

    # Zero paired claims on a "passed" receipt must fail closed.
    vacuous = _valid_fidelity_receipt()
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["sourceClaimCount"] = 0
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["atlasClaimCount"] = 0
    att_vacuous = attest_source_fidelity_receipt(vacuous)
    assert att_vacuous.eligible is False
    assert any("0 paired" in p for p in att_vacuous.problems)
    assert summarize_source_fidelity_receipt(vacuous)["covered"] == 0

    # Failed check or missing required comparison fails closed.
    missing_req = attest_source_fidelity_receipt(receipt, required_comparisons=("eurovoc", "gemet"))
    assert missing_req.eligible is False
    assert any("gemet" in p for p in missing_req.problems)


# ---------------------------------------------------------------------------
# Monotonic conformance ratchet (including mandatory bridge_artifacts_max)
# ---------------------------------------------------------------------------


def test_ratchet_enforces_monotonic_floor_ceilings_and_refuses_missing_bridge_ceiling() -> None:
    pinned = RatchetInvariant(
        scope="atlas-us",
        covered_min=10,
        unexplained_max=2,
        bridge_artifacts_max=3,
        local_encoding_open_max=1,
        items_in_scope=12,
    )
    ok_summary = {
        "scope": "atlas-us",
        "covered": 10,
        "unexplained_total": 2,
        "local_encoding_open": 1,
        "bridge_artifacts": 3,
        "items_in_scope": 12,
    }
    assert check_regressions(pinned, ok_summary) == []

    # Growing denominator without losing coverage is allowed.
    assert check_regressions(pinned, {**ok_summary, "items_in_scope": 15, "covered": 11}) == []

    # Every regression is caught explicitly.
    assert any("`covered` fell" in v for v in check_regressions(pinned, {**ok_summary, "covered": 9}))
    assert any("`unexplained_total` rose" in v for v in check_regressions(pinned, {**ok_summary, "unexplained_total": 3}))
    assert any("`local_encoding_open` rose" in v for v in check_regressions(pinned, {**ok_summary, "local_encoding_open": 2}))
    assert any("`bridge_artifacts` rose" in v for v in check_regressions(pinned, {**ok_summary, "bridge_artifacts": 4}))

    # Missing bridge_artifacts_max ceiling MUST be refused rather than skipped.
    missing_ceiling = RatchetInvariant(
        scope="atlas-us",
        covered_min=10,
        unexplained_max=2,
        bridge_artifacts_max=None,
        local_encoding_open_max=1,
        items_in_scope=12,
    )
    violations = check_regressions(missing_ceiling, ok_summary)
    assert len(violations) == 1
    assert "bridge_artifacts_max" in violations[0]
    assert "RATCHET incomplete" in violations[0]

    # Missing bridge_artifacts on live summary is also refused.
    no_bridge = {k: v for k, v in ok_summary.items() if k != "bridge_artifacts"}
    assert any("bridge_artifacts" in v for v in check_regressions(pinned, no_bridge))

    # Unattested live summary cannot pass ratchet.
    assert any("RATCHET unattested" in v for v in check_regressions(pinned, {**ok_summary, "attested": False}))

    # Booleans are rejected as counts.
    assert any("`covered`" in v for v in check_regressions(pinned, {**ok_summary, "covered": True}))


def test_ratchet_tightening_is_strictly_monotonic_and_never_raises_ceilings() -> None:
    existing = RatchetInvariant(
        scope="atlas-us",
        covered_min=10,
        unexplained_max=2,
        bridge_artifacts_max=3,
        local_encoding_open_max=1,
        items_in_scope=12,
    )
    # Worse live summary must NEVER loosen any invariant.
    worse = {
        "scope": "atlas-us",
        "covered": 8,
        "unexplained_total": 5,
        "local_encoding_open": 4,
        "bridge_artifacts": 9,
        "items_in_scope": 12,
    }
    tightened_worse = tighten_ratchet(existing, worse)
    assert tightened_worse.covered_min == 10
    assert tightened_worse.unexplained_max == 2
    assert tightened_worse.local_encoding_open_max == 1
    assert tightened_worse.bridge_artifacts_max == 3

    # Better live summary tightens every improved invariant.
    better = {
        "scope": "atlas-us",
        "covered": 12,
        "unexplained_total": 0,
        "local_encoding_open": 0,
        "bridge_artifacts": 1,
        "items_in_scope": 13,
    }
    tightened_better = tighten_ratchet(existing, better)
    assert tightened_better == RatchetInvariant(
        scope="atlas-us",
        covered_min=12,
        unexplained_max=0,
        bridge_artifacts_max=1,
        local_encoding_open_max=0,
        items_in_scope=13,
    )


def test_ratchet_document_detects_vanished_unpinned_and_duplicate_keys(tmp_path: Path) -> None:
    doc = build_ratchet_document(
        {
            "atlas-a": RatchetInvariant("atlas-a", covered_min=5, unexplained_max=0, bridge_artifacts_max=1),
            "atlas-b": RatchetInvariant("atlas-b", covered_min=3, unexplained_max=0, bridge_artifacts_max=0),
        }
    )
    assert doc["schema"] == RATCHET_SCHEMA

    # Missing atlas-b (vanished) and unexpected atlas-c (unpinned) both fail.
    live = [
        {"scope": "atlas-a", "covered": 5, "unexplained_total": 0, "bridge_artifacts": 1},
        {"scope": "atlas-c", "covered": 1, "unexplained_total": 0, "bridge_artifacts": 0},
    ]
    violations = check_ratchet_document(doc, live)
    assert any("atlas-b" in v and "vanished" in v for v in violations)
    assert any("atlas-c" in v and "missing" in v for v in violations)

    # Round-trip file write/load and duplicate-key rejection.
    ratchet_path = tmp_path / "ratchet.json"
    write_ratchet_file(ratchet_path, doc)
    assert load_ratchet_file(ratchet_path) == doc

    dup_path = tmp_path / "dup.json"
    dup_path.write_text('{"schema": "x", "schema": "y"}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_ratchet_file(dup_path)

    # tighten_ratchet_document refuses vanished scopes.
    with pytest.raises(ValueError, match="vanished"):
        tighten_ratchet_document(doc, live)


# ---------------------------------------------------------------------------
# Standalone binding tool portability, CLI, validate.py integration & parity
# ---------------------------------------------------------------------------


def test_binding_conformance_attestation_does_not_import_refspec_and_matches_package() -> None:
    source = (BINDING_TOOLS / "conformance_attestation.py").read_text(encoding="utf-8")
    assert "import refspec" not in source
    assert "from refspec" not in source

    binding_mod = _load_binding_tool("conformance_attestation")
    assert binding_mod.EXECUTION_ATTESTATION_SCHEMA == EXECUTION_ATTESTATION_SCHEMA
    assert binding_mod.RATCHET_SCHEMA == RATCHET_SCHEMA

    # Parity over clean + mutated reports
    cases: list[dict[str, Any]] = [
        _valid_report(),
        _valid_report(case_count=0),
        _valid_report(waived=True),
        _valid_report(errors=["e1"]),
    ]
    nan_report = _valid_report()
    nan_report.pop("attestation")
    for c in nan_report["cases"]:
        c["matches"][0]["right"] = float("nan")
    cases.append(nan_report)

    for payload in cases:
        pkg = attest_execution(payload, expected_outputs=("pref_label_count",))
        bnd = binding_mod.attest_execution(payload, expected_outputs=("pref_label_count",))
        assert pkg.to_dict() == bnd.to_dict()

    # Parity over source-fidelity receipts
    good_receipt = _valid_fidelity_receipt()
    bad_receipt = _valid_fidelity_receipt(passed=False)
    for rcpt in (good_receipt, bad_receipt):
        assert attest_source_fidelity_receipt(rcpt).to_dict() == binding_mod.attest_source_fidelity_receipt(rcpt).to_dict()
        assert summarize_source_fidelity_receipt(rcpt) == binding_mod.summarize_source_fidelity_receipt(rcpt)

    # Parity over ratchets (including missing bridge_artifacts_max)
    doc = {
        "schema": RATCHET_SCHEMA,
        "ratchets": [
            {"scope": "s1", "covered_min": 5, "unexplained_max": 0, "bridge_artifacts_max": None},
            {"scope": "s2", "covered_min": 5, "unexplained_max": 0, "bridge_artifacts_max": 1},
        ],
    }
    summaries = [
        {"scope": "s1", "covered": 5, "unexplained_total": 0, "bridge_artifacts": 0},
        {"scope": "s2", "covered": 4, "unexplained_total": 1, "bridge_artifacts": 2},
    ]
    assert check_ratchet_document(doc, summaries) == binding_mod.check_ratchet_document(doc, summaries)


def test_standalone_binding_cli_and_validate_cli_integration(tmp_path: Path) -> None:
    report_path = tmp_path / "report.json"
    bad_report_path = tmp_path / "bad_report.json"
    receipt_path = tmp_path / "receipt.json"
    ratchet_path = tmp_path / "ratchet.json"
    summary_path = tmp_path / "summary.json"

    report_path.write_text(json.dumps(_valid_report()), encoding="utf-8")
    bad_report_path.write_text(json.dumps(_valid_report(case_count=0)), encoding="utf-8")
    receipt_path.write_text(json.dumps(_valid_fidelity_receipt()), encoding="utf-8")
    summary_path.write_text(
        json.dumps({"scope": "atlas-source-fidelity", "covered": 2, "unexplained_total": 0, "bridge_artifacts": 0}),
        encoding="utf-8",
    )

    tool = str(BINDING_TOOLS / "conformance_attestation.py")
    validator = str(BINDING_TOOLS / "validate.py")

    # Standalone attestation CLI passes valid, rejects 0-case report
    ok = subprocess.run([sys.executable, tool, "attest", "--report", str(report_path)], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["eligible"] is True

    bad = subprocess.run([sys.executable, tool, "attest", "--report", str(bad_report_path)], capture_output=True, text=True)
    assert bad.returncode == 1
    assert json.loads(bad.stdout)["eligible"] is False

    # Standalone ratchet init -> check pass -> regression fail
    init = subprocess.run(
        [sys.executable, tool, "ratchet", "--ratchet", str(ratchet_path), "--summary", str(summary_path), "--init"],
        capture_output=True,
        text=True,
    )
    assert init.returncode == 0, init.stderr

    chk = subprocess.run(
        [sys.executable, tool, "ratchet", "--ratchet", str(ratchet_path), "--summary", str(summary_path), "--check"],
        capture_output=True,
        text=True,
    )
    assert chk.returncode == 0, chk.stderr

    # validate.py --verify-attestation and --check-ratchet (both direct receipt and summary)
    v_att = subprocess.run(
        [sys.executable, validator, "--verify-attestation", str(receipt_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert v_att.returncode == 0, v_att.stderr
    assert json.loads(v_att.stdout)["eligible"] is True

    v_rat = subprocess.run(
        [sys.executable, validator, "--check-ratchet", str(ratchet_path), str(receipt_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert v_rat.returncode == 0, v_rat.stderr
    assert json.loads(v_rat.stdout)["passed"] is True

    # Mutate ratchet to drop bridge_artifacts_max -> validate.py MUST fail closed
    broken_ratchet = json.loads(ratchet_path.read_text(encoding="utf-8"))
    broken_ratchet["ratchets"][0]["bridge_artifacts_max"] = None
    ratchet_path.write_text(json.dumps(broken_ratchet), encoding="utf-8")
    v_fail = subprocess.run(
        [sys.executable, validator, "--check-ratchet", str(ratchet_path), str(receipt_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert v_fail.returncode == 1
    assert "bridge_artifacts_max" in v_fail.stderr


def test_verify_atlas_source_fidelity_cli_enforces_attestation_and_ratchet(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.verify_atlas_source_fidelity as verifier

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    ratchet_path = tmp_path / "ratchet.json"
    receipt_state = {"payload": _valid_fidelity_receipt()}

    monkeypatch.setattr(verifier, "build_context", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        verifier,
        "run_checks",
        lambda _ctx: [verifier.CheckResult("label-fidelity", True, "exact")],
    )
    monkeypatch.setattr(verifier, "_receipt", lambda _ctx, _results: receipt_state["payload"])

    write_ratchet_file(
        ratchet_path,
        build_ratchet_document(
            {
                "atlas-source-fidelity": RatchetInvariant(
                    scope="atlas-source-fidelity",
                    covered_min=2,
                    unexplained_max=0,
                    bridge_artifacts_max=0,
                    local_encoding_open_max=0,
                    items_in_scope=2,
                )
            }
        ),
    )

    assert verifier.main(["--distribution", str(dist_dir), "--require-attested", "--ratchet", str(ratchet_path)]) == 0

    # Vacuous receipt fails both --require-attested and --ratchet.
    vacuous = _valid_fidelity_receipt()
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["sourceClaimCount"] = 0
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["atlasClaimCount"] = 0
    receipt_state["payload"] = vacuous
    assert verifier.main(["--distribution", str(dist_dir), "--require-attested"]) == 1
    assert verifier.main(["--distribution", str(dist_dir), "--ratchet", str(ratchet_path)]) == 1

    # Rising bridge_artifacts (readingExceptions) trips bridge_artifacts_max even when attested.
    bridge_bump = _valid_fidelity_receipt()
    bridge_bump["comparisons"][0]["readingExceptions"] = [{"reason": "fallback-read"}]
    receipt_state["payload"] = bridge_bump
    assert verifier.main(["--distribution", str(dist_dir), "--require-attested"]) == 0
    assert verifier.main(["--distribution", str(dist_dir), "--ratchet", str(ratchet_path)]) == 1

