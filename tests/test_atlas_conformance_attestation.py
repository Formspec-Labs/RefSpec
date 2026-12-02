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
    build_attested_summary,
    build_ratchet_document,
    check_ratchet_document,
    check_regressions,
    is_valid_observed_value,
    load_ratchet_file,
    observed_output_value,
    summarize_source_fidelity_receipt,
    tighten_ratchet,
    tighten_ratchet_document,
    verify_summary_against_receipt,
    write_ratchet_file,
)

ROOT = Path(__file__).resolve().parents[1]
BINDING_TOOLS = ROOT / "bindings" / "atlas" / "3.1" / "tools"
TEST_EVIDENCE_DIGEST = "sha256:" + "a" * 64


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
        "scope": {
            "evaluatedComparisons": ["eurovoc"],
            "scopedOutComparisons": [],
            "scopedOutUnits": [],
            "complete": True,
        },
        "coverage": {
            "constructionUnitCount": 2,
            "coveredUnitCount": 2,
            "exactUnitCount": 2,
            "coveredUnits": ["eurovoc-4.24", "eurovoc-domains-4.24"],
            "uncoveredUnits": [],
            "constructionUnits": [
                {"key": "eurovoc-4.24", "kind": "vocabulary", "status": "exact"},
                {"key": "eurovoc-domains-4.24", "kind": "vocabulary", "status": "exact"},
            ],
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
                "failures": [],
                "failuresTotalCount": 0,
                "failuresTruncated": False,
                "failuresDigest": "sha256:00",
                "sourceFindings": [],
                "sourceFindingsTotalCount": 0,
                "sourceFindingsTruncated": False,
                "sourceFindingsDigest": "sha256:00",
                "sourceFindingsCountsByKind": {},
            }
        ],
    }
    receipt.update(overrides)
    return receipt


def _valid_agency_fidelity_receipt(**overrides: Any) -> dict[str, Any]:
    """Producer-shaped receipt matching tools/atlas_independent_agency.py:1466 and verify_atlas_source_fidelity.py."""
    endpoints = [
        {
            "resourceIri": f"urn:ref:federal-register-agency:{idx}",
            "sourcePath": "tests/fixtures/federal_register_native_controls/fr-agencies-2026-08-15.json",
            "sourceSha256": TEST_EVIDENCE_DIGEST,
            "match": True,
        }
        for idx in range(1, 5)
    ]
    receipt: dict[str, Any] = {
        "type": "AtlasSourceFidelityReceipt",
        "verifier": "atlas-source-fidelity/16",
        "passed": True,
        "languageScope": {"atlasScanFailures": []},
        "scope": {
            "evaluatedComparisons": ["agency-registry-2026-09-26"],
            "scopedOutComparisons": [],
            "scopedOutUnits": [],
            "complete": True,
        },
        "coverage": {
            "constructionUnitCount": 1,
            "coveredUnitCount": 1,
            "exactUnitCount": 1,
            "coveredUnits": ["agency-registry-2026-09-26"],
            "uncoveredUnits": [],
            "constructionUnits": [
                {"key": "agency-registry-2026-09-26", "kind": "agency", "status": "exact"},
            ],
        },
        "comparisons": [
            {
                "name": "agency-registry-2026-09-26",
                "kind": "agency",
                "publisherReader": "independent-agency",
                "releaseKeys": ["agency-registry-2026-09-26"],
                "publisherLoaded": True,
                "atlasLoaded": True,
                "fidelityStatus": "exact",
                "readingExceptions": [],
                "claimScope": {
                    "status": "exact",
                    "claimFamilies": [],
                    "independentAgencyComparison": {
                        "status": "passed",
                        "failures": [],
                        "rdfQuadCount": 4200,
                        "rawRosterInputs": endpoints,
                        "rawRosterEndpointsChecked": len(endpoints),
                        "aliasRecordsRead": [{"id": "a1", "match": True}],
                        "comparedRows": {
                            "bridges": 13,
                            "events": 15,
                            "non-emissions": 11,
                            "aliases": 157,
                            "current-successors": 15,
                            "projection": 321,
                            "projection-unresolved": 10,
                            "organizations": 472,
                        },
                    },
                },
            }
        ],
        "results": [
            {
                "check": "agency-fidelity",
                "passed": True,
                "summary": "exact",
                "failures": [],
                "failuresTotalCount": 0,
                "failuresTruncated": False,
                "failuresDigest": "sha256:00",
                "sourceFindings": [],
                "sourceFindingsTotalCount": 0,
                "sourceFindingsTruncated": False,
                "sourceFindingsDigest": "sha256:00",
                "sourceFindingsCountsByKind": {},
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
    split_records = {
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
    att_records = attest_execution(split_records, expected_outputs=("count",))
    assert att_records.eligible is False
    assert att_records.attested_record_pairs == 0
    assert att_records.attested_outputs == frozenset()

    split_concepts = {
        "suite": "split-concepts",
        "case_count": 1,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [
            {"concept": "urn:ref:c1", "comparison_count": 1},
            {"concept": "urn:ref:c2", "comparison_count": 1},
        ],
        "summary": {"comparison_count": 2, "match_count": 0, "mismatch_count": 0, "error_count": 0},
        "observed_outputs": [
            {"case_id": "rec-1", "engine": "atlas", "concept": "urn:ref:c1", "variable": "count", "value": 5},
            {"case_id": "rec-1", "engine": "publisher", "concept": "urn:ref:c2", "variable": "count", "value": 5},
        ],
    }
    att_concepts = attest_execution(split_concepts, expected_outputs=("count",))
    assert att_concepts.eligible is False
    assert att_concepts.attested_record_pairs == 0
    assert att_concepts.attested_outputs == frozenset()


def test_same_engine_cannot_attest_itself_even_with_two_declared_engines() -> None:
    binding_mod = _load_binding_tool("conformance_attestation")
    report = {
        "suite": "self-attesting-engine",
        "case_count": 1,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [{"concept": "urn:ref:c1", "comparison_count": 1}],
        "summary": {"comparison_count": 1, "match_count": 1, "mismatch_count": 0, "error_count": 0},
        "observed_outputs": [
            {"case_id": "rec-1", "engine": "atlas", "concept": "urn:ref:c1", "variable": "count", "value": 5},
        ],
    }
    pkg = attest_execution(report, subject_engine="atlas", oracle="atlas", expected_outputs=("count",))
    bnd = binding_mod.attest_execution(report, subject_engine="atlas", oracle="atlas", expected_outputs=("count",))
    assert pkg.eligible is False
    assert pkg.attested_record_pairs == 0
    assert any("distinct engines" in p for p in pkg.problems), pkg.problems
    assert pkg.to_dict() == bnd.to_dict()

    # Two distinct engine names that resolve to the SAME comparison side ("left") must also fail.
    same_side = {
        "suite": "same-side-engines",
        "case_count": 1,
        "engines": {"left": "atlas", "right": "publisher"},
        "aggregates": [{"concept": "urn:ref:c1", "comparison_count": 1}],
        "summary": {"comparison_count": 1, "match_count": 1, "mismatch_count": 0, "error_count": 0},
        "cases": [
            {
                "case_id": "rec-1",
                "left_engine": "other_left",
                "matches": [{"concept": "urn:ref:c1", "left": 5, "right": 5, "difference": 0}],
                "mismatches": [],
            }
        ],
        "observed_outputs": [
            {"case_id": "rec-1", "engine": "atlas", "concept": "urn:ref:c1", "variable": "count", "value": 5},
            {"case_id": "rec-1", "engine": "other_left", "concept": "urn:ref:c1", "variable": "count", "value": 5},
        ],
    }
    pkg_side = attest_execution(same_side, subject_engine="atlas", oracle="other_left", expected_outputs=("count",))
    bnd_side = binding_mod.attest_execution(
        same_side, subject_engine="atlas", oracle="other_left", expected_outputs=("count",)
    )
    assert pkg_side.eligible is False
    assert pkg_side.attested_record_pairs == 0
    assert pkg_side.to_dict() == bnd_side.to_dict()


def test_named_singleton_verdict_and_unknown_comparison_kind_fail_closed() -> None:
    binding_mod = _load_binding_tool("conformance_attestation")

    # 1. Named singleton forged match (left=10, right=3, difference=0) with explicit variable name.
    forged_named = _valid_report()
    forged_named.pop("attestation")
    forged_named["cases"][0]["matches"][0].update(
        {"variable": "pref_label_count", "left": 10, "right": 3, "difference": 0}
    )
    forged_named["cases"].pop(1)
    forged_named["case_count"] = 1
    forged_named["aggregates"][0]["comparison_count"] = 1
    forged_named["summary"]["comparison_count"] = 1
    forged_named["summary"]["match_count"] = 1

    pkg_forged = attest_execution(forged_named, expected_outputs=("pref_label_count",))
    bnd_forged = binding_mod.attest_execution(forged_named, expected_outputs=("pref_label_count",))
    assert pkg_forged.eligible is False
    assert pkg_forged.attested_record_pairs == 0
    assert pkg_forged.to_dict() == bnd_forged.to_dict()

    # 2. Named singleton with correct residual (difference=7) trying to self-widen tolerance=7
    # against declared concept tolerance=0 MUST fail closed in both package and binding.
    widened_named = copy.deepcopy(forged_named)
    widened_named["cases"][0]["matches"][0].update({"difference": 7, "tolerance": 7})
    pkg_widened = attest_execution(widened_named, expected_outputs=("pref_label_count",))
    bnd_widened = binding_mod.attest_execution(widened_named, expected_outputs=("pref_label_count",))
    assert pkg_widened.eligible is False
    assert pkg_widened.attested_record_pairs == 0
    assert pkg_widened.to_dict() == bnd_widened.to_dict()

    # Even when `concepts` is omitted, a retained row cannot self-declare tolerance > 0.
    undeclared_widened = copy.deepcopy(widened_named)
    undeclared_widened.pop("concepts")
    pkg_undec = attest_execution(undeclared_widened, expected_outputs=("pref_label_count",))
    bnd_undec = binding_mod.attest_execution(undeclared_widened, expected_outputs=("pref_label_count",))
    assert pkg_undec.eligible is False
    assert pkg_undec.attested_record_pairs == 0
    assert pkg_undec.to_dict() == bnd_undec.to_dict()

    # 3. Unknown comparison kind ("fuzzy") must never fall back to truthiness or exact comparison.
    unknown_kind = _valid_report()
    unknown_kind.pop("attestation")
    unknown_kind["concepts"][0]["comparison"] = "fuzzy"
    pkg_fuzzy = attest_execution(unknown_kind, expected_outputs=("pref_label_count",))
    bnd_fuzzy = binding_mod.attest_execution(unknown_kind, expected_outputs=("pref_label_count",))
    assert pkg_fuzzy.eligible is False
    assert pkg_fuzzy.attested_record_pairs == 0
    assert any("unsupported" in p for p in pkg_fuzzy.problems), pkg_fuzzy.problems
    assert pkg_fuzzy.to_dict() == bnd_fuzzy.to_dict()


def test_skipped_case_without_comparisons_and_malformed_containers_fail_structured() -> None:
    binding_mod = _load_binding_tool("conformance_attestation")

    # One clean pair + one explicitly skipped case with empty matches/mismatches.
    skipped_report = _valid_report()
    skipped_report.pop("attestation")
    skipped_report["cases"].append(
        {"case_id": "http://eurovoc.europa.eu/skip", "skipped": True, "matches": [], "mismatches": []}
    )
    skipped_report["case_count"] = 3
    pkg_skip = attest_execution(skipped_report, expected_outputs=("pref_label_count",))
    bnd_skip = binding_mod.attest_execution(skipped_report, expected_outputs=("pref_label_count",))
    assert pkg_skip.eligible is False
    assert any("skipped" in p for p in pkg_skip.problems), pkg_skip.problems
    assert pkg_skip.to_dict() == bnd_skip.to_dict()

    # Malformed integer left_errors / non-list containers / unhashable root `concept: []`
    # must fail structurally, never raise TypeError.
    malformed = _valid_report()
    malformed.pop("attestation")
    malformed["cases"][0]["left_errors"] = 1
    pkg_bad_err = attest_execution(malformed, expected_outputs=("pref_label_count",))
    bnd_bad_err = binding_mod.attest_execution(malformed, expected_outputs=("pref_label_count",))
    assert pkg_bad_err.eligible is False
    assert pkg_bad_err.error_count >= 1
    assert any("left_errors" in p for p in pkg_bad_err.problems), pkg_bad_err.problems
    assert pkg_bad_err.to_dict() == bnd_bad_err.to_dict()

    unhashable_root_concept = _valid_report(concept=[])
    pkg_root = attest_execution(unhashable_root_concept, expected_outputs=("pref_label_count",))
    bnd_root = binding_mod.attest_execution(unhashable_root_concept, expected_outputs=("pref_label_count",))
    assert pkg_root.eligible is False
    assert any("report.concept" in p for p in pkg_root.problems), pkg_root.problems
    assert pkg_root.to_dict() == bnd_root.to_dict()

    bad_containers = _valid_report(cases="not-a-list", observed_outputs=42, concepts="invalid")
    bad_containers.pop("attestation")
    pkg_bad_cont = attest_execution(bad_containers, expected_outputs=("pref_label_count",))
    bnd_bad_cont = binding_mod.attest_execution(bad_containers, expected_outputs=("pref_label_count",))
    assert pkg_bad_cont.eligible is False
    assert pkg_bad_cont.to_dict() == bnd_bad_cont.to_dict()


def test_many_named_outputs_attestation_scales_linearly(monkeypatch: pytest.MonkeyPatch) -> None:
    import refspec.atlas.attestation as att_mod

    binding_mod = _load_binding_tool("conformance_attestation")

    def _wide_report(count: int) -> dict[str, Any]:
        outputs = [f"metric_{i}" for i in range(count)]
        matches = [
            {"concept": "urn:ref:wide", "variable": name, "left": i, "right": i, "difference": 0}
            for i, name in enumerate(outputs)
        ]
        return {
            "suite": f"wide-outputs-{count}",
            "case_count": 1,
            "engines": {"left": "atlas", "right": "publisher"},
            "aggregates": [{"concept": "urn:ref:wide", "comparison_count": count}],
            "summary": {"comparison_count": count, "match_count": count, "mismatch_count": 0, "error_count": 0},
            "output_bindings": {"urn:ref:wide": {"atlas": outputs, "publisher": outputs}},
            "cases": [{"case_id": "rec-1", "matches": matches, "mismatches": []}],
        }

    orig_stopped = att_mod._comparison_stopped
    orig_var_of = att_mod._variable_of
    orig_agree = att_mod._values_agree
    counts = {"calls": 0}

    def _counted(fn):
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            counts["calls"] += 1
            return fn(*args, **kwargs)

        return _wrapped

    monkeypatch.setattr(att_mod, "_comparison_stopped", _counted(orig_stopped))
    monkeypatch.setattr(att_mod, "_variable_of", _counted(orig_var_of))
    monkeypatch.setattr(att_mod, "_values_agree", _counted(orig_agree))

    counts["calls"] = 0
    rep_100 = _wide_report(100)
    att_100 = attest_execution(rep_100, expected_outputs=("metric_0", "metric_99"))
    ops_100 = counts["calls"]
    assert att_100.eligible is True, att_100.problems
    assert len(att_100.attested_outputs) == 100
    assert att_100.attested_record_pairs == 100

    counts["calls"] = 0
    rep_400 = _wide_report(400)
    att_400 = attest_execution(rep_400, expected_outputs=("metric_0", "metric_399"))
    ops_400 = counts["calls"]
    assert att_400.eligible is True, att_400.problems
    assert len(att_400.attested_outputs) == 400
    assert att_400.attested_record_pairs == 400
    # 4x increase in named outputs must scale linearly (~4x), not quadratically (16x).
    assert ops_100 > 0
    assert ops_400 / ops_100 < 5.0, (ops_100, ops_400)
    assert att_400.to_dict() == binding_mod.attest_execution(
        rep_400, expected_outputs=("metric_0", "metric_399")
    ).to_dict()


def test_explicit_member_tolerances_work_consistently_across_singleton_and_multi_output_paths() -> None:
    binding_mod = _load_binding_tool("conformance_attestation")

    def _member_report(matches: list[dict[str, Any]]) -> dict[str, Any]:
        outputs = ["cash_benefit", "is_eligible", "tier_code"]
        return {
            "suite": "explicit-member-rules",
            "case_count": 1,
            "engines": {"left": "atlas", "right": "publisher"},
            "concepts": [
                {
                    "id": "urn:ref:benefit_pkg",
                    "comparison": "amount",
                    "tolerance": 0.0,
                    "member_tolerances": {
                        "cash_benefit": {"comparison": "amount", "tolerance": 1.0},
                        "is_eligible": {"comparison": "boolean"},
                        "tier_code": {"comparison": "exact"},
                    },
                }
            ],
            "aggregates": [{"concept": "urn:ref:benefit_pkg", "comparison_count": len(matches)}],
            "summary": {
                "comparison_count": len(matches),
                "match_count": len(matches),
                "mismatch_count": 0,
                "error_count": 0,
            },
            "output_bindings": {"urn:ref:benefit_pkg": {"atlas": outputs, "publisher": outputs}},
            "cases": [{"case_id": "rec-1", "matches": matches, "mismatches": []}],
        }

    # Explicit member_tolerances allow amount tolerance=1.0 (overriding concept tolerance=0.0),
    # boolean exact match, and exact string match across both package & standalone binding.
    valid_report = _member_report(
        [
            {"concept": "urn:ref:benefit_pkg", "variable": "cash_benefit", "left": 100.0, "right": 100.5, "difference": -0.5},
            {"concept": "urn:ref:benefit_pkg", "variable": "is_eligible", "left": True, "right": True},
            {"concept": "urn:ref:benefit_pkg", "variable": "tier_code", "left": "tier_a", "right": "tier_a"},
        ]
    )
    pkg_ok = attest_execution(
        valid_report,
        expected_outputs=("cash_benefit", "is_eligible", "tier_code"),
        allow_str_values=True,
    )
    bnd_ok = binding_mod.attest_execution(
        valid_report,
        expected_outputs=("cash_benefit", "is_eligible", "tier_code"),
        allow_str_values=True,
    )
    assert pkg_ok.eligible is True, pkg_ok.problems
    assert pkg_ok.attested_outputs == frozenset({"cash_benefit", "is_eligible", "tier_code"})
    assert pkg_ok.to_dict() == bnd_ok.to_dict()

    # Refusal mutations: widening beyond member tolerance, wrong bool/int type, forged exact match, or row tolerance on exact.
    for bad_row, expected_var in (
        (
            {
                "concept": "urn:ref:benefit_pkg",
                "variable": "cash_benefit",
                "left": 100.0,
                "right": 102.0,
                "difference": -2.0,
                "tolerance": 5.0,
            },
            "cash_benefit",
        ),
        ({"concept": "urn:ref:benefit_pkg", "variable": "is_eligible", "left": 1, "right": 1}, "is_eligible"),
        ({"concept": "urn:ref:benefit_pkg", "variable": "is_eligible", "left": True, "right": False}, "is_eligible"),
        ({"concept": "urn:ref:benefit_pkg", "variable": "tier_code", "left": "tier_a", "right": "tier_b"}, "tier_code"),
        (
            {
                "concept": "urn:ref:benefit_pkg",
                "variable": "tier_code",
                "left": "tier_a",
                "right": "tier_a",
                "tolerance": 1.0,
            },
            "tier_code",
        ),
    ):
        mutated = _member_report([bad_row])
        pkg_bad = attest_execution(mutated, expected_outputs=(expected_var,), allow_str_values=True)
        bnd_bad = binding_mod.attest_execution(mutated, expected_outputs=(expected_var,), allow_str_values=True)
        assert pkg_bad.eligible is False, (bad_row, pkg_bad)
        assert expected_var not in pkg_bad.attested_outputs
        assert pkg_bad.to_dict() == bnd_bad.to_dict()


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

    # Requesting an OracleIdentity.source_id on a report without provenance fails closed.
    no_prov = _valid_report()
    att_missing_prov = attest_execution(
        no_prov,
        oracle=OracleIdentity(engine="publisher", source_id="eurovoc"),
        expected_outputs=("pref_label_count",),
    )
    assert att_missing_prov.eligible is False
    assert any("provenance.oracle" in p for p in att_missing_prov.problems)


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

    # Missing or malformed readingExceptions fails attestation and never invents 0 bridge artifacts.
    missing_bridge = _valid_fidelity_receipt()
    del missing_bridge["comparisons"][0]["readingExceptions"]
    att_missing_bridge = attest_source_fidelity_receipt(missing_bridge)
    assert att_missing_bridge.eligible is False
    assert any("readingExceptions" in p for p in att_missing_bridge.problems)
    assert summarize_source_fidelity_receipt(missing_bridge)["bridge_artifacts"] is None

    # Phantom releaseKeys not in coverage.constructionUnits cannot inflate covered count.
    phantom = _valid_fidelity_receipt()
    phantom["comparisons"][0]["releaseKeys"] = ["eurovoc-4.24", "eurovoc-domains-4.24", "phantom-unit"]
    assert summarize_source_fidelity_receipt(phantom)["covered"] == 2

    # ReleaseKey whose ledger status is not exact fails attestation.
    bad_ledger = _valid_fidelity_receipt()
    bad_ledger["coverage"]["constructionUnits"][1]["status"] = "differences-found"
    bad_ledger["coverage"]["exactUnitCount"] = 1
    assert attest_source_fidelity_receipt(bad_ledger).eligible is False
    assert summarize_source_fidelity_receipt(bad_ledger)["covered"] == 0

    # Missing constructionUnits ledger MUST fail attestation and score covered=0 (no exactUnitCount fallback).
    no_ledger = _valid_fidelity_receipt()
    del no_ledger["coverage"]["constructionUnits"]
    assert attest_source_fidelity_receipt(no_ledger).eligible is False
    assert summarize_source_fidelity_receipt(no_ledger)["covered"] == 0

    # Partial/scoped audit (scopedOutComparisons / not-evaluated-scoped-out) MUST fail full-scope attestation & ratchet.
    scoped_receipt = _valid_fidelity_receipt()
    scoped_receipt["scope"] = {
        "evaluatedComparisons": ["eurovoc"],
        "scopedOutComparisons": ["gemet"],
        "scopedOutUnits": ["gemet-2026"],
        "complete": False,
    }
    scoped_receipt["coverage"]["constructionUnitCount"] = 3
    scoped_receipt["coverage"]["constructionUnits"].append(
        {"key": "gemet-2026", "kind": "vocabulary", "status": "not-evaluated-scoped-out"}
    )
    att_scoped = attest_source_fidelity_receipt(scoped_receipt)
    assert att_scoped.eligible is False
    assert any("scope.complete" in p for p in att_scoped.problems), att_scoped.problems
    sum_scoped = summarize_source_fidelity_receipt(scoped_receipt)
    assert sum_scoped["attested"] is False
    assert sum_scoped["scope_complete"] is False
    assert sum_scoped["covered"] == 0
    full_ratchet = build_ratchet_document(
        {
            "atlas-source-fidelity": RatchetInvariant(
                scope="atlas-source-fidelity",
                covered_min=2,
                unexplained_max=0,
                bridge_artifacts_max=0,
            )
        }
    )
    scoped_violations = check_ratchet_document(full_ratchet, sum_scoped)
    assert any("incomplete scope" in v for v in scoped_violations), scoped_violations

    # Incomplete ledger with an `uncovered` unit while leaving `uncoveredUnits: []` and `scope.complete: true`
    # MUST be rejected by attestation, marked incomplete with unexplained_total >= 1, and refused by full-scope ratchet.
    binding_mod = _load_binding_tool("conformance_attestation")
    hidden_uncovered = _valid_fidelity_receipt()
    hidden_uncovered["coverage"]["constructionUnitCount"] = 3
    hidden_uncovered["coverage"]["constructionUnits"].append(
        {"key": "gemet-2026", "kind": "vocabulary", "status": "uncovered"}
    )
    att_uncov_pkg = attest_source_fidelity_receipt(hidden_uncovered)
    att_uncov_bnd = binding_mod.attest_source_fidelity_receipt(hidden_uncovered)
    assert att_uncov_pkg.eligible is False
    assert any("uncoveredUnits" in p or "non-exact" in p for p in att_uncov_pkg.problems), att_uncov_pkg.problems
    assert att_uncov_pkg.to_dict() == att_uncov_bnd.to_dict()
    sum_uncov_pkg = summarize_source_fidelity_receipt(hidden_uncovered)
    sum_uncov_bnd = binding_mod.summarize_source_fidelity_receipt(hidden_uncovered)
    assert sum_uncov_pkg == sum_uncov_bnd
    assert sum_uncov_pkg["attested"] is False
    assert sum_uncov_pkg["scope_complete"] is False
    assert sum_uncov_pkg["covered"] == 0
    assert sum_uncov_pkg["unexplained_total"] >= 1
    assert check_ratchet_document(full_ratchet, sum_uncov_pkg)

    # Unsupported constructionUnits status string or mismatched scope.evaluatedComparisons MUST fail closed.
    bad_status_rcpt = _valid_fidelity_receipt()
    bad_status_rcpt["coverage"]["constructionUnits"][1]["status"] = "custom-exempt"
    assert attest_source_fidelity_receipt(bad_status_rcpt).eligible is False
    assert any("unsupported status" in p for p in attest_source_fidelity_receipt(bad_status_rcpt).problems)
    assert summarize_source_fidelity_receipt(bad_status_rcpt)["scope_complete"] is False

    bad_eval_scope = _valid_fidelity_receipt()
    bad_eval_scope["scope"]["evaluatedComparisons"] = ["eurovoc", "gemet"]
    assert attest_source_fidelity_receipt(bad_eval_scope).eligible is False
    assert any("evaluatedComparisons" in p for p in attest_source_fidelity_receipt(bad_eval_scope).problems)
    assert summarize_source_fidelity_receipt(bad_eval_scope)["scope_complete"] is False


def test_agency_source_fidelity_receipt_producer_shape_and_refusals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    from types import SimpleNamespace

    import pyarrow as pa
    import pyarrow.parquet as pq
    from backports import zstd

    from tools import atlas_independent_agency as agency
    from tools import verify_atlas_source_fidelity as verifier

    binding_mod = _load_binding_tool("conformance_attestation")
    agency_receipt = _valid_agency_fidelity_receipt()

    pkg_att = attest_source_fidelity_receipt(agency_receipt, required_comparisons=("agency-registry-2026-09-26",))
    bnd_att = binding_mod.attest_source_fidelity_receipt(
        agency_receipt, required_comparisons=("agency-registry-2026-09-26",)
    )
    expected_pairs = sum(
        agency_receipt["comparisons"][0]["claimScope"]["independentAgencyComparison"]["comparedRows"].values()
    ) + 4
    assert pkg_att.eligible is True, pkg_att.problems
    assert pkg_att.case_count == 1
    assert pkg_att.comparison_count == expected_pairs
    assert pkg_att.attested_outputs == frozenset({"agency-registry-2026-09-26"})
    assert pkg_att.to_dict() == bnd_att.to_dict()

    pkg_sum = summarize_source_fidelity_receipt(agency_receipt)
    bnd_sum = binding_mod.summarize_source_fidelity_receipt(agency_receipt)
    assert pkg_sum == bnd_sum
    assert pkg_sum["attested"] is True
    assert pkg_sum["covered"] == 1
    assert pkg_sum["bridge_artifacts"] == 0

    # End-to-end REAL wrapper handoff: execute tools.atlas_independent_agency.verify_agency_artifacts
    # against ALL 4 committed agency batches, real roster JSON fixtures, and the committed
    # agency-registry.nq.zst pack, then feed its ACTUAL return dict through verifier._receipt -> both attesters.
    batches = [
        (json.loads((ROOT / cp).read_text(encoding="utf-8")), json.loads((ROOT / dp).read_text(encoding="utf-8")))
        for cp, dp, *_ in agency.BATCHES
    ]
    merged_c, _ = agency.merged_plans(batches)
    expected_tables, _ = agency.expected_from_batches(batches)
    rosters = agency.read_rosters(ROOT)
    expected_tables["projection"], expected_tables["projection-unresolved"] = agency.expected_projection(
        ROOT, rosters, merged_c["inputs"]["roster_releases"]
    )
    expected_tables["organizations"] = agency.expected_organizations(
        rosters, expected_tables["projection"], expected_tables["current-successors"]
    )

    view_dir = tmp_path / "agency-view"
    (view_dir / "tables").mkdir(parents=True)
    members = []
    for table_key, table_rows in expected_tables.items():
        rel_path = agency.table_path(table_key)
        out_pq = view_dir / rel_path
        tbl = pa.Table.from_pylist(table_rows) if table_rows else pa.Table.from_pylist([], schema=pa.schema([]))
        pq.write_table(tbl, out_pq)
        raw_pq = out_pq.read_bytes()
        members.append(
            {
                "path": rel_path,
                "sha256": "sha256:" + hashlib.sha256(raw_pq).hexdigest(),
                "byteLength": len(raw_pq),
            }
        )
    view_manifest_path = view_dir / "view-manifest.json"
    view_manifest_path.write_text(
        json.dumps(
            {
                "release": {
                    "candidatesDigests": {
                        cp_name: plan["candidates_digest"]
                        for (cp_name, *_), (plan, _) in zip(agency.BATCHES, batches, strict=True)
                    }
                },
                "members": members,
            }
        ),
        encoding="utf-8",
    )
    view_manifest_sha = "sha256:" + agency.sha(view_manifest_path)

    dist_dir = tmp_path / "agency-dist"
    pack_rel = f"packs/mappings/{agency.KEY}.nq.zst"
    pack_dst = dist_dir / pack_rel
    pack_dst.parent.mkdir(parents=True)
    pack_bytes = (ROOT / "tests/fixtures/atlas_independent_adapters/agency-registry.nq.zst").read_bytes()
    pack_dst.write_bytes(pack_bytes)
    (dist_dir / "atlas-manifest.json").write_text(
        json.dumps(
            {
                "packs": [
                    {
                        "path": pack_rel,
                        "transport": {"digest": "sha256:" + hashlib.sha256(pack_bytes).hexdigest()},
                        "content": {"digest": "sha256:" + hashlib.sha256(zstd.decompress(pack_bytes)).hexdigest()},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    ev_base = ROOT / "research/atlas-refresh-2026-09-27/independent/agency"
    ev_manifest = ev_base / "audit-evidence-manifest.json"
    ev_receipt = ev_base / "claim-receipt.json"
    orig_check_rdf = agency.check_rdf
    b1_c, b1_d = batches[0]
    b1_expected, b1_details = agency.expected_from_plans(b1_c, b1_d)
    b1_decision_file = (agency.BATCHES[0][1], agency.sha(ROOT / agency.BATCHES[0][1]))
    _, b1_ep_receipts, _ = agency.check_raw_endpoints(ROOT, b1_c, {}, rosters)
    b1_endpoints = agency.independent_endpoint_records(b1_c, b1_ep_receipts)

    def _check_batch1_rdf(graph, *_args, **_kwargs):
        return orig_check_rdf(
            graph,
            b1_c,
            b1_d,
            b1_expected,
            b1_details,
            dict.fromkeys(b1_d["decisions"], b1_decision_file),
            b1_endpoints,
        )

    # Stub only external output/ download checks (OPM workbook & primary evidence archive) absent from git checkout.
    monkeypatch.setattr(agency, "authenticate_agency_evidence", lambda *args, **kwargs: [])
    monkeypatch.setattr(agency, "read_opm_names", lambda *args, **kwargs: {})
    monkeypatch.setattr(agency, "check_alias_records", lambda *args, **kwargs: ([], [{"id": "a1", "match": True}]))
    monkeypatch.setattr(agency, "check_alias_rosters", lambda *args, **kwargs: [])
    monkeypatch.setattr(agency, "check_rdf", _check_batch1_rdf)

    real_agency_result = agency.verify_agency_artifacts(
        source_root=ROOT,
        distribution=dist_dir,
        agency_view=view_dir,
        agency_view_manifest_sha256=view_manifest_sha,
        agency_audit_evidence_manifest=ev_manifest,
        agency_audit_evidence_sha256="sha256:" + agency.sha(ev_manifest),
        agency_review_receipt=ev_receipt,
        agency_review_receipt_sha256="sha256:" + agency.sha(ev_receipt),
    )
    assert real_agency_result["status"] == "passed", real_agency_result["failures"]
    assert real_agency_result["rawRosterEndpointsChecked"] == 52
    assert real_agency_result["comparedRows"] == {
        "bridges": 13,
        "events": 15,
        "non-emissions": 11,
        "aliases": 157,
        "current-successors": 15,
        "projection": 321,
        "projection-unresolved": 10,
        "organizations": 472,
    }

    agency_spec = next(spec for spec in verifier.SOURCES if spec.kind == "agency")
    fake_atlas_view = SimpleNamespace(
        structural_failures=(),
        checked_packs=(pack_rel,),
        checked_pack_transports={},
    )
    unit = verifier.DistributionUnit(
        key="agency-registry-2026-09-26",
        kind="agency",
        inputs=(),
        packs=(pack_rel,),
        record_counts={"resources": real_agency_result["comparedRows"]["organizations"]},
    )
    ctx = verifier.Context(
        distribution=dist_dir,
        source_root=ROOT,
        specs=(agency_spec,),
        pairs=(),
        native_control_pairs=(),
        atlas_views=((agency_spec, fake_atlas_view),),  # type: ignore[arg-type]
        expectations=verifier.Expectations(),
        units=(unit,),
        construction_summary_digest=TEST_EVIDENCE_DIGEST,
        construction_language_scope=verifier.ENGLISH_LANGUAGE_SCOPE,
        manifest_digest=TEST_EVIDENCE_DIGEST,
        pack_pins={},
        verified_pins=frozenset(agency_spec.inputs),
        pin_failures=(),
        load_failures=(),
        atlas_language_scope_evidence=verifier.AtlasLanguageScopeEvidence(),
        scoped_out_specs=(),
        agency_result=real_agency_result,
    )
    producer_receipt = verifier._receipt(ctx, [verifier.CheckResult("agency-fidelity", True, "exact")])
    prod_pkg = attest_source_fidelity_receipt(producer_receipt, required_comparisons=("agency-registry-2026-09-26",))
    prod_bnd = binding_mod.attest_source_fidelity_receipt(
        producer_receipt, required_comparisons=("agency-registry-2026-09-26",)
    )
    assert prod_pkg.eligible is True, prod_pkg.problems
    assert prod_pkg.comparison_count == sum(real_agency_result["comparedRows"].values()) + 52
    assert prod_pkg.to_dict() == prod_bnd.to_dict()
    assert summarize_source_fidelity_receipt(producer_receipt) == binding_mod.summarize_source_fidelity_receipt(
        producer_receipt
    )

    # Mutate one retained rawRosterInputs endpoint verdict to match=False -> both attesters MUST refuse.
    mutated_endpoint = copy.deepcopy(producer_receipt)
    mutated_endpoint["comparisons"][0]["claimScope"]["independentAgencyComparison"]["rawRosterInputs"][0]["match"] = (
        False
    )
    mut_pkg = attest_source_fidelity_receipt(mutated_endpoint)
    mut_bnd = binding_mod.attest_source_fidelity_receipt(mutated_endpoint)
    assert mut_pkg.eligible is False
    assert any("rawRosterInputs" in p for p in mut_pkg.problems), mut_pkg.problems
    assert mut_pkg.to_dict() == mut_bnd.to_dict()

    # Duplicate endpoint identity (inflating rawRosterEndpointsChecked + rawRosterInputs) -> both attesters MUST refuse.
    dup_endpoint = copy.deepcopy(producer_receipt)
    ind_dup = dup_endpoint["comparisons"][0]["claimScope"]["independentAgencyComparison"]
    ind_dup["rawRosterInputs"].append(dict(ind_dup["rawRosterInputs"][0]))
    ind_dup["rawRosterEndpointsChecked"] = len(ind_dup["rawRosterInputs"])
    dup_pkg = attest_source_fidelity_receipt(dup_endpoint)
    dup_bnd = binding_mod.attest_source_fidelity_receipt(dup_endpoint)
    assert dup_pkg.eligible is False
    assert any("duplicate endpoint resourceIri" in p for p in dup_pkg.problems), dup_pkg.problems
    assert dup_pkg.to_dict() == dup_bnd.to_dict()

    # Negative agency mutations must fail closed in both package and standalone binding.
    for mutator, fragment in (
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update(
                {"comparedRows": {"bridges": 0}}
            ),
            "comparedRows",
        ),
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update(
                {"rawRosterEndpointsChecked": 0}
            ),
            "rawRosterEndpointsChecked",
        ),
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update({"rawRosterInputs": []}),
            "rawRosterInputs",
        ),
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update(
                {"rawRosterEndpointsChecked": 99}
            ),
            "rawRosterInputs length",
        ),
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update({"rdfQuadCount": 0}),
            "rdfQuadCount",
        ),
        (
            lambda r: r["comparisons"][0]["claimScope"]["independentAgencyComparison"].update(
                {"failures": [{"path": "x", "reason": "bad"}]}
            ),
            "failure",
        ),
    ):
        mutated = copy.deepcopy(agency_receipt)
        mutator(mutated)
        p_res = attest_source_fidelity_receipt(mutated)
        b_res = binding_mod.attest_source_fidelity_receipt(mutated)
        assert p_res.eligible is False
        assert any(fragment in prob for prob in p_res.problems), p_res.problems
        assert p_res.to_dict() == b_res.to_dict()


def test_source_fidelity_flat_capped_counts_and_truncated_model_findings() -> None:
    import tools.verify_atlas_source_fidelity as verifier

    binding_mod = _load_binding_tool("conformance_attestation")

    # 1. Real producer flat capped failure total (237 total, 100 retained).
    many_failures = _valid_fidelity_receipt(passed=False)
    many_failures["results"][0].update(
        {
            "passed": False,
            "failures": [f"f-{i}" for i in range(100)],
            "failuresTotalCount": 237,
            "failuresTruncated": True,
        }
    )
    att_237 = attest_source_fidelity_receipt(many_failures)
    assert att_237.eligible is False
    assert att_237.error_count == 237
    assert att_237.to_dict() == binding_mod.attest_source_fidelity_receipt(many_failures).to_dict()
    assert summarize_source_fidelity_receipt(many_failures)["unexplained_total"] >= 237

    # 2. Contradictory receipt: passed=True, failures=[], failuresTotalCount=237.
    contradictory = _valid_fidelity_receipt()
    contradictory["results"][0].update(
        {"failures": [], "failuresTotalCount": 237, "failuresTruncated": True}
    )
    att_contra = attest_source_fidelity_receipt(contradictory)
    assert att_contra.eligible is False
    assert att_contra.error_count == 237
    assert att_contra.to_dict() == binding_mod.attest_source_fidelity_receipt(contradictory).to_dict()

    # 3. Hybrid flat + nested failure/finding formats MUST fail closed (never hiding flat counts).
    hybrid_fail = _valid_fidelity_receipt()
    hybrid_fail["results"][0] = {
        "check": "label-fidelity",
        "passed": True,
        "summary": "exact",
        "failures": {"items": [], "totalCount": 0, "truncated": False},
        "failuresTotalCount": 237,
        "sourceFindings": {"items": [], "totalCount": 0, "truncated": False},
    }
    att_hybrid = attest_source_fidelity_receipt(hybrid_fail)
    assert att_hybrid.eligible is False
    assert att_hybrid.error_count >= 237
    assert any("cannot mix nested failures" in p for p in att_hybrid.problems), att_hybrid.problems
    assert att_hybrid.to_dict() == binding_mod.attest_source_fidelity_receipt(hybrid_fail).to_dict()

    # Orphaned flat sourceFindings metadata without sourceFindings list MUST fail closed.
    orphaned_find = _valid_fidelity_receipt()
    orphaned_find["results"][0] = {
        "check": "label-fidelity",
        "passed": True,
        "summary": "exact",
        "failures": [],
        "sourceFindingsTotalCount": 5,
        "sourceFindingsCountsByKind": {"model": 5},
    }
    att_orphan = attest_source_fidelity_receipt(orphaned_find)
    assert att_orphan.eligible is False
    assert any("orphaned flat sourceFindings" in p for p in att_orphan.problems), att_orphan.problems
    assert att_orphan.to_dict() == binding_mod.attest_source_fidelity_receipt(orphaned_find).to_dict()
    assert summarize_source_fidelity_receipt(orphaned_find)["local_encoding_open"] >= 5
    assert summarize_source_fidelity_receipt(orphaned_find) == binding_mod.summarize_source_fidelity_receipt(
        orphaned_find
    )

    # 4. Real _capped_result emits sourceFindingsCountsByKind over truncated tail (100 source + 50 model).
    findings = [verifier.Finding("source", "src", f"s-{i}") for i in range(100)] + [
        verifier.Finding("model", "src", f"m-{i}") for i in range(50)
    ]
    capped_row = verifier._capped_result(verifier.CheckResult("label-fidelity", True, "capped", [], findings))
    assert capped_row["sourceFindingsTotalCount"] == 150
    assert capped_row["sourceFindingsTruncated"] is True
    assert capped_row["sourceFindingsCountsByKind"] == {"model": 50, "source": 100}

    with_trunc_model = _valid_fidelity_receipt()
    with_trunc_model["results"] = [capped_row]
    sum_with_counts = summarize_source_fidelity_receipt(with_trunc_model)
    assert sum_with_counts["local_encoding_open"] == 50
    assert sum_with_counts == binding_mod.summarize_source_fidelity_receipt(with_trunc_model)

    # 5. Truncated sourceFindings WITHOUT sourceFindingsCountsByKind fails closed using omitted tail.
    without_kind_counts = copy.deepcopy(with_trunc_model)
    del without_kind_counts["results"][0]["sourceFindingsCountsByKind"]
    sum_no_counts = summarize_source_fidelity_receipt(without_kind_counts)
    assert sum_no_counts["local_encoding_open"] == 50
    assert sum_no_counts == binding_mod.summarize_source_fidelity_receipt(without_kind_counts)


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
        expected_comparisons=("eurovoc",),
    )
    ok_summary = build_attested_summary(
        scope="atlas-us",
        covered=10,
        unexplained_total=2,
        local_encoding_open=1,
        bridge_artifacts=3,
        items_in_scope=12,
        evidence_sha256=TEST_EVIDENCE_DIGEST,
        attested_comparisons=("eurovoc",),
    )
    assert check_regressions(pinned, ok_summary) == []

    # Growing denominator without losing coverage is allowed.
    assert check_regressions(pinned, {**ok_summary, "items_in_scope": 15, "covered": 11}) == []

    # Every regression is caught explicitly.
    assert any("`covered` fell" in v for v in check_regressions(pinned, {**ok_summary, "covered": 9}))
    assert any("`unexplained_total` rose" in v for v in check_regressions(pinned, {**ok_summary, "unexplained_total": 3}))
    assert any("`local_encoding_open` rose" in v for v in check_regressions(pinned, {**ok_summary, "local_encoding_open": 2}))
    assert any("`bridge_artifacts` rose" in v for v in check_regressions(pinned, {**ok_summary, "bridge_artifacts": 4}))
    assert any(
        "incomplete population" in v for v in check_regressions(pinned, {**ok_summary, "attested_comparisons": []})
    )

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

    # Missing, False, or non-bool `attested`, untrusted producer, missing evidence_sha256, or scope_complete=False
    # on raw summary MUST be refused on check AND init/tighten.
    no_attested = {k: v for k, v in ok_summary.items() if k != "attested"}
    bare_caller_attested = {
        "scope": "atlas-us",
        "covered": 10,
        "unexplained_total": 2,
        "bridge_artifacts": 3,
        "attested": True,
    }
    for bad_summary, fragment in (
        (no_attested, "RATCHET unattested"),
        ({**ok_summary, "attested": False}, "RATCHET unattested"),
        ({**ok_summary, "attested": 1}, "RATCHET unattested"),
        (bare_caller_attested, "untrusted producer"),
        ({**ok_summary, "producer": "untrusted-script"}, "untrusted producer"),
        ({**ok_summary, "evidence_sha256": "not-a-digest"}, "unbound summary"),
        ({**ok_summary, "scope_complete": False}, "incomplete scope"),
    ):
        assert any(fragment in v for v in check_regressions(pinned, bad_summary))
        with pytest.raises(ValueError, match=fragment):
            RatchetInvariant.from_summary(bad_summary)
        with pytest.raises(ValueError, match=fragment):
            tighten_ratchet(pinned, bad_summary)

    # Booleans are rejected as counts.
    assert any("`covered`" in v for v in check_regressions(pinned, {**ok_summary, "covered": True}))

    # Editing metrics in a summary while preserving valid `producer` + `evidence_sha256` MUST fail receipt verification.
    real_rcpt = _valid_fidelity_receipt()
    derived = summarize_source_fidelity_receipt(real_rcpt)
    assert verify_summary_against_receipt(derived, real_rcpt) == []
    edited_metrics = {**derived, "covered": 99}
    assert edited_metrics["producer"] == derived["producer"]
    assert edited_metrics["evidence_sha256"] == derived["evidence_sha256"]
    mismatches = verify_summary_against_receipt(edited_metrics, real_rcpt)
    assert any("summary.covered=99" in m for m in mismatches), mismatches
    rcpt_ratchet = RatchetInvariant.from_summary(derived)
    reg_violations = check_regressions(rcpt_ratchet, edited_metrics, receipt=real_rcpt)
    assert any("RATCHET unverified summary" in v and "summary.covered=99" in v for v in reg_violations), reg_violations
    doc_violations = check_ratchet_document(
        build_ratchet_document({"atlas-source-fidelity": rcpt_ratchet}),
        edited_metrics,
        receipts={"atlas-source-fidelity": real_rcpt},
    )
    assert any("RATCHET unverified summary" in v for v in doc_violations), doc_violations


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
    worse = build_attested_summary(
        scope="atlas-us",
        covered=8,
        unexplained_total=5,
        local_encoding_open=4,
        bridge_artifacts=9,
        items_in_scope=12,
        evidence_sha256=TEST_EVIDENCE_DIGEST,
    )
    tightened_worse = tighten_ratchet(existing, worse)
    assert tightened_worse.covered_min == 10
    assert tightened_worse.unexplained_max == 2
    assert tightened_worse.local_encoding_open_max == 1
    assert tightened_worse.bridge_artifacts_max == 3

    # Better live summary tightens every improved invariant.
    better = build_attested_summary(
        scope="atlas-us",
        covered=12,
        unexplained_total=0,
        local_encoding_open=0,
        bridge_artifacts=1,
        items_in_scope=13,
        evidence_sha256=TEST_EVIDENCE_DIGEST,
    )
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
        build_attested_summary(
            scope="atlas-a",
            covered=5,
            unexplained_total=0,
            bridge_artifacts=1,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
        build_attested_summary(
            scope="atlas-c",
            covered=1,
            unexplained_total=0,
            bridge_artifacts=0,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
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

    # tighten_ratchet_document refuses vanished scopes AND unattested summaries (even init_only=True).
    with pytest.raises(ValueError, match="vanished"):
        tighten_ratchet_document(doc, live)
    unattested_live = [
        {"scope": "atlas-a", "covered": 5, "unexplained_total": 0, "bridge_artifacts": 1},
        build_attested_summary(
            scope="atlas-b",
            covered=3,
            unexplained_total=0,
            bridge_artifacts=0,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
    ]
    with pytest.raises(ValueError, match="attested: true"):
        tighten_ratchet_document(doc, unattested_live, init_only=True)

    # tighten_ratchet_document tightens existing scopes cleanly without double-parsing.
    tighter_live = [
        build_attested_summary(
            scope="atlas-a",
            covered=7,
            unexplained_total=0,
            bridge_artifacts=0,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
        build_attested_summary(
            scope="atlas-b",
            covered=4,
            unexplained_total=0,
            bridge_artifacts=0,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
    ]
    updated_doc = tighten_ratchet_document(doc, tighter_live)
    assert updated_doc["ratchets"][0]["covered_min"] == 7
    assert updated_doc["ratchets"][0]["bridge_artifacts_max"] == 0
    assert updated_doc["ratchets"][1]["covered_min"] == 4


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

    # Parity over ratchets (including missing bridge_artifacts_max and missing attested/trust metadata)
    doc = {
        "schema": RATCHET_SCHEMA,
        "ratchets": [
            {"scope": "s1", "covered_min": 5, "unexplained_max": 0, "bridge_artifacts_max": None},
            {"scope": "s2", "covered_min": 5, "unexplained_max": 0, "bridge_artifacts_max": 1},
        ],
    }
    summaries = [
        build_attested_summary(
            scope="s1",
            covered=5,
            unexplained_total=0,
            bridge_artifacts=0,
            evidence_sha256=TEST_EVIDENCE_DIGEST,
        ),
        {"scope": "s2", "covered": 4, "unexplained_total": 1, "bridge_artifacts": 2},
    ]
    assert check_ratchet_document(doc, summaries) == binding_mod.check_ratchet_document(doc, summaries)


def test_standalone_binding_cli_and_validate_cli_integration(tmp_path: Path) -> None:
    report_path = tmp_path / "report.json"
    bad_report_path = tmp_path / "bad_report.json"
    bad_root_concept_path = tmp_path / "bad_root_concept.json"
    receipt_path = tmp_path / "receipt.json"
    ratchet_path = tmp_path / "ratchet.json"
    summary_path = tmp_path / "summary.json"
    unattested_summary_path = tmp_path / "unattested_summary.json"

    receipt_payload = _valid_fidelity_receipt()
    report_path.write_text(json.dumps(_valid_report()), encoding="utf-8")
    bad_report_path.write_text(json.dumps(_valid_report(case_count=0)), encoding="utf-8")
    bad_root_concept_path.write_text(json.dumps(_valid_report(concept=[])), encoding="utf-8")
    receipt_path.write_text(json.dumps(receipt_payload), encoding="utf-8")
    summary_path.write_text(
        json.dumps(summarize_source_fidelity_receipt(receipt_payload)),
        encoding="utf-8",
    )
    unattested_summary_path.write_text(
        json.dumps({"scope": "atlas-source-fidelity", "covered": 2, "unexplained_total": 0, "bridge_artifacts": 0}),
        encoding="utf-8",
    )

    tool = str(BINDING_TOOLS / "conformance_attestation.py")
    validator = str(BINDING_TOOLS / "validate.py")

    # Standalone attestation CLI passes valid, rejects 0-case report, self-attestation, and unhashable root concept.
    ok = subprocess.run([sys.executable, tool, "attest", "--report", str(report_path)], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["eligible"] is True

    bad = subprocess.run([sys.executable, tool, "attest", "--report", str(bad_report_path)], capture_output=True, text=True)
    assert bad.returncode == 1
    assert json.loads(bad.stdout)["eligible"] is False

    bad_concept_cli = subprocess.run(
        [sys.executable, tool, "attest", "--report", str(bad_root_concept_path)], capture_output=True, text=True
    )
    assert bad_concept_cli.returncode == 1
    assert "Traceback" not in bad_concept_cli.stderr
    assert any("report.concept" in p for p in json.loads(bad_concept_cli.stdout)["problems"])

    bad_concept_val = subprocess.run(
        [sys.executable, validator, "--verify-attestation", str(bad_root_concept_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert bad_concept_val.returncode == 1
    assert "Traceback" not in bad_concept_val.stderr
    assert "report.concept" in bad_concept_val.stderr

    self_att = subprocess.run(
        [sys.executable, tool, "attest", "--report", str(report_path), "--subject-engine", "atlas", "--oracle", "atlas"],
        capture_output=True,
        text=True,
    )
    assert self_att.returncode == 1
    assert any("distinct engines" in p for p in json.loads(self_att.stdout)["problems"])

    # Standalone ratchet CLI refuses standalone raw summary JSON (unedited OR edited metrics with valid producer/digest),
    # succeeds on audited --receipt, and rejects --summary paired with --receipt when metrics were edited.
    edited_summary_path = tmp_path / "edited_summary.json"
    edited_summary = {**summarize_source_fidelity_receipt(receipt_payload), "covered": 99}
    edited_summary_path.write_text(json.dumps(edited_summary), encoding="utf-8")

    for rejected_summary in (unattested_summary_path, summary_path, edited_summary_path):
        bad_init = subprocess.run(
            [
                sys.executable,
                tool,
                "ratchet",
                "--ratchet",
                str(ratchet_path),
                "--summary",
                str(rejected_summary),
                "--init",
            ],
            capture_output=True,
            text=True,
        )
        assert bad_init.returncode == 1
        assert "raw summary JSON cannot self-attest" in bad_init.stderr

    init = subprocess.run(
        [sys.executable, tool, "ratchet", "--ratchet", str(ratchet_path), "--receipt", str(receipt_path), "--init"],
        capture_output=True,
        text=True,
    )
    assert init.returncode == 0, init.stderr

    chk = subprocess.run(
        [sys.executable, tool, "ratchet", "--ratchet", str(ratchet_path), "--receipt", str(receipt_path), "--check"],
        capture_output=True,
        text=True,
    )
    assert chk.returncode == 0, chk.stderr

    # Pairing an UNEDITED summary with its audited --receipt passes; editing `covered` while retaining
    # valid `producer` + `evidence_sha256` fails closed on both --check and --tighten.
    paired_ok = subprocess.run(
        [
            sys.executable,
            tool,
            "ratchet",
            "--ratchet",
            str(ratchet_path),
            "--summary",
            str(summary_path),
            "--receipt",
            str(receipt_path),
            "--check",
        ],
        capture_output=True,
        text=True,
    )
    assert paired_ok.returncode == 0, paired_ok.stderr

    for mode_flag in ("--check", "--tighten"):
        paired_tampered = subprocess.run(
            [
                sys.executable,
                tool,
                "ratchet",
                "--ratchet",
                str(ratchet_path),
                "--summary",
                str(edited_summary_path),
                "--receipt",
                str(receipt_path),
                mode_flag,
            ],
            capture_output=True,
            text=True,
        )
        assert paired_tampered.returncode == 1
        assert "contradicts verified receipt-derived" in paired_tampered.stderr

    # validate.py --verify-attestation and --check-ratchet (requires receipt; refuses raw summary JSON files)
    v_att = subprocess.run(
        [sys.executable, validator, "--verify-attestation", str(receipt_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert v_att.returncode == 0, v_att.stderr
    assert json.loads(v_att.stdout)["eligible"] is True

    v_rat_receipt = subprocess.run(
        [sys.executable, validator, "--check-ratchet", str(ratchet_path), str(receipt_path), "--quiet"],
        capture_output=True,
        text=True,
    )
    assert v_rat_receipt.returncode == 0, v_rat_receipt.stderr
    assert json.loads(v_rat_receipt.stdout)["passed"] is True

    for raw_summary_file in (summary_path, edited_summary_path, unattested_summary_path):
        v_rat_raw = subprocess.run(
            [sys.executable, validator, "--check-ratchet", str(ratchet_path), str(raw_summary_file), "--quiet"],
            capture_output=True,
            text=True,
        )
        assert v_rat_raw.returncode == 1
        assert "raw summary JSON cannot self-attest" in v_rat_raw.stderr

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

    binding_mod = _load_binding_tool("conformance_attestation")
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
    monkeypatch.setattr(verifier, "_receipt", lambda _ctx, _results: copy.deepcopy(receipt_state["payload"]))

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

    clean_out = tmp_path / "clean-receipt.json"
    assert (
        verifier.main(
            [
                "--distribution",
                str(dist_dir),
                "--output",
                str(clean_out),
                "--require-attested",
                "--ratchet",
                str(ratchet_path),
            ]
        )
        == 0
    )
    clean_written = json.loads(clean_out.read_text(encoding="utf-8"))
    assert clean_written["passed"] is True
    assert clean_written["auditPassed"] is True
    assert [g["check"] for g in clean_written["gates"]] == ["execution-attestation", "conformance-ratchet"]
    assert all(g["passed"] is True for g in clean_written["gates"])
    assert attest_source_fidelity_receipt(clean_written).eligible is True
    assert binding_mod.attest_source_fidelity_receipt(clean_written).eligible is True

    # Vacuous receipt fails both --require-attested and --ratchet.
    vacuous = _valid_fidelity_receipt()
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["sourceClaimCount"] = 0
    vacuous["comparisons"][0]["claimScope"]["claimFamilies"][0]["atlasClaimCount"] = 0
    receipt_state["payload"] = vacuous
    assert verifier.main(["--distribution", str(dist_dir), "--require-attested"]) == 1
    assert verifier.main(["--distribution", str(dist_dir), "--ratchet", str(ratchet_path)]) == 1

    # Rising bridge_artifacts trips ratchet AND writes a failed receipt whose persisted gates/status agree.
    bridge_bump = _valid_fidelity_receipt()
    bridge_bump["comparisons"][0]["readingExceptions"] = [{"reason": "fallback-read"}]
    receipt_state["payload"] = bridge_bump
    assert verifier.main(["--distribution", str(dist_dir), "--require-attested"]) == 0

    failed_out = tmp_path / "failed-ratchet-receipt.json"
    assert (
        verifier.main(
            [
                "--distribution",
                str(dist_dir),
                "--output",
                str(failed_out),
                "--require-attested",
                "--ratchet",
                str(ratchet_path),
            ]
        )
        == 1
    )
    written = json.loads(failed_out.read_text(encoding="utf-8"))
    assert written["passed"] is False
    assert written["auditPassed"] is True
    assert written["results"] == bridge_bump["results"]
    gates_by_name = {g["check"]: g for g in written["gates"]}
    assert gates_by_name["execution-attestation"]["passed"] is True
    assert gates_by_name["conformance-ratchet"]["passed"] is False
    assert any("bridge_artifacts" in msg for msg in gates_by_name["conformance-ratchet"]["failures"])
    # Offline attestation MUST reject the persisted failed-ratchet receipt.
    offline_pkg = attest_source_fidelity_receipt(written)
    offline_bnd = binding_mod.attest_source_fidelity_receipt(written)
    assert offline_pkg.eligible is False
    assert any("conformance-ratchet" in p for p in offline_pkg.problems), offline_pkg.problems
    assert offline_pkg.to_dict() == offline_bnd.to_dict()
