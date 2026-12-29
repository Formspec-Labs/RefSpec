from __future__ import annotations

import json
from importlib import import_module
from pathlib import Path
from urllib.parse import quote

import pytest

from refspec.atlas.v3_registry_alignments_civic import (
    ADMITTED_FIELDS,
    ADMITTED_SHA256,
    BUNDLE_SHA256,
    RELEASE_KEY,
    admitted_row,
    agreed_relation,
    load_civic_policy_spine_mapping_records,
    mapping_records,
)
from refspec.registry.infrastructure.artifact_serialization import sha256_digest

PACKAGE = "research.evidence.cross-branch-policy-spine-2026-12"
build = import_module(f"{PACKAGE}.build_packets")
runner = import_module(f"{PACKAGE}.run_adjudication")
fold = import_module(f"{PACKAGE}.fold_spine")
verify = import_module(f"{PACKAGE}.verify_spine")


def two_proofs(first, second):
    return [
        {
            **identity,
            "session": f"test-{i}",
            "verdictRelation": verdict,
            "attestedAt": "2026-12-29T14:00:00+00:00",
        }
        for i, (identity, verdict) in enumerate(zip(runner.JUDGES.values(), (first, second), strict=True))
    ]


def endpoint(id, scheme):
    return {"id": "urn:test:" + quote(id, safe=""), "scheme": scheme, "label": id, "release": f"urn:test:{scheme}"}


def claim(source, target, relation, *, eligibility="rkaf:searchOnly", validations=()):
    return {
        "id": quote(f"{source}-{target}", safe=""),
        "source": endpoint(source, "crs-policy-area"),
        "target": endpoint(target, "fr-topic"),
        "adjudicatedRelation": f"skos:{relation}",
        "eligibility": eligibility,
        "validations": validations,
    }


@pytest.mark.parametrize(
    ("first", "second", "relation"),
    [
        ("same", "same", "exactMatch"),
        ("same", "near_same", "closeMatch"),
        ("near_same", "near_same", "closeMatch"),
        ("target_is_broader", "target_is_broader", "broadMatch"),
        ("target_is_narrower", "target_is_narrower", "narrowMatch"),
        ("related", "related", "relatedMatch"),
        ("near_same", "target_is_broader", None),
        ("near_same", "target_is_narrower", None),
        ("unrelated", "unrelated", None),
        ("insufficient_evidence", "insufficient_evidence", None),
    ],
)
def test_universal_lattice(first, second, relation):
    assert agreed_relation(two_proofs(first, second)) == relation


@pytest.mark.parametrize("position", [0, 1])
def test_one_family_cannot_admit(position):
    proof = two_proofs("same", "same")[position]
    assert agreed_relation([proof]) is None
    assert agreed_relation([proof, {**proof, "session": "different-session"}]) is None


def test_shared_session_cannot_admit():
    first, second = two_proofs("same", "same")
    assert agreed_relation([first, {**second, "session": first["session"]}]) is None


def test_related_is_recorded_but_never_emits_mapping():
    row = claim(
        "Energy",
        "Minerals",
        "relatedMatch",
        eligibility="rkaf:notEligible",
        validations=two_proofs("related", "related"),
    )
    assert row["adjudicatedRelation"] == "skos:relatedMatch"
    assert mapping_records({"candidates": [row]}, sha256_digest(b"bundle")) == ()
    row["eligibility"] = "rkaf:searchOnly"
    with pytest.raises(ValueError, match="eligibility"):
        mapping_records({"candidates": [row]}, sha256_digest(b"bundle"))


def test_release_builder_checks_external_bundle_and_tsv_pins(tmp_path: Path):
    row = claim(
        "Energy", "Solar energy", "narrowMatch", validations=two_proofs("target_is_narrower", "target_is_narrower")
    )
    tsv = fold.tsv_bytes(ADMITTED_FIELDS, [admitted_row(row)])
    deferred = b"id\tlabel\tcategory\tsourceObservation\treason\n"
    (tmp_path / "deferred-entities.tsv").write_bytes(deferred)
    scope = build.REQUESTED_PARTITION
    bundle = {
        "schemaVersion": "2.0",
        "releaseKey": RELEASE_KEY,
        "status": "passed",
        "controlGate": "passed",
        "observedScope": scope,
        "requestedScope": scope,
        "admittedSha256": sha256_digest(tsv),
        "deferredEntitiesSha256": sha256_digest(deferred),
        "candidates": [row],
    }
    bundle_path = tmp_path / "crosswalk-bundle-v2.json"
    tsv_path = tmp_path / "admitted-v2.tsv"
    bundle_bytes = json.dumps(bundle).encode()
    pin = sha256_digest(bundle_bytes)
    bundle_path.write_bytes(bundle_bytes)
    tsv_path.write_bytes(tsv)
    result = load_civic_policy_spine_mapping_records(tmp_path, expected_bundle_sha256=pin)
    assert result["resourceKind"] == "mappingReference"
    assert result["disposition"] == "mappingAssertionsOnly"
    (mapping,) = result["mappings"]
    assert mapping.predicate.endswith("#narrowMatch")
    assert {evidence.reviewer_iri for evidence in mapping.evidence} == {proof["actor"] for proof in row["validations"]}

    bundle_path.write_bytes(bundle_bytes + b" ")
    with pytest.raises(ValueError, match="bundle SHA-256"):
        load_civic_policy_spine_mapping_records(tmp_path, expected_bundle_sha256=pin)
    bundle_path.write_bytes(bundle_bytes)
    tsv_path.write_bytes(tsv + b"\n")
    with pytest.raises(ValueError, match="TSV SHA-256"):
        load_civic_policy_spine_mapping_records(tmp_path, expected_bundle_sha256=pin)

    tsv_path.write_bytes(tsv)
    deferred += (f"{row['source']['id']}\tCongress\torganizationName\tobs\t{build.CONGRESS}\n").encode()
    (tmp_path / "deferred-entities.tsv").write_bytes(deferred)
    bundle["deferredEntitiesSha256"] = sha256_digest(deferred)
    bundle_bytes = json.dumps(bundle).encode()
    bundle_path.write_bytes(bundle_bytes)
    with pytest.raises(ValueError, match="admits a deferred"):
        load_civic_policy_spine_mapping_records(tmp_path, expected_bundle_sha256=sha256_digest(bundle_bytes))


@pytest.mark.parametrize("reason", [build.CONGRESS, build.GEO, build.INTERNATIONAL])
def test_forbidden_agency_source_is_rejected(reason):
    term = build.Term("urn:test:excluded", "Excluded", "urn:test:release")
    inventory = {"crs-entity": {term.id: term}}
    with pytest.raises(ValueError, match="Forbidden CRS"):
        verify.check_endpoint(term.endpoint("crs-entity"), inventory, {term.id: reason})


@pytest.mark.parametrize("tag", ["150", "151", "180"])
def test_lcsh_requires_an_authorized_heading_not_a_subdivision(tag):
    node = {
        "@id": build.BASE + "sh-test",
        "@type": ["madsrdf:Authority"],
        "bflc:marcKey": f"{tag}  $aExample",
        "madsrdf:authoritativeLabel": {"@value": "Example"},
        "madsrdf:isMemberOfMADSCollection": {"@id": build.BASE + "collection_LCSHAuthorizedHeadings"},
    }
    assert verify.heading_label(node) == ("Example" if tag in {"150", "151"} else None)
    node["madsrdf:isMemberOfMADSCollection"] = [
        node["madsrdf:isMemberOfMADSCollection"],
        {"@id": build.BASE + "collection_UntracedReference"},
    ]
    assert verify.heading_label(node) is None


def test_s27_fails_on_direction_normalized_cycle():
    safe = [claim("a", "b", "broadMatch"), claim("c", "b", "narrowMatch")]
    verify.verify_graph(safe)
    with pytest.raises(ValueError, match="S27"):
        verify.verify_graph([*safe, claim("c", "a", "broadMatch")])


@pytest.mark.parametrize("relation", ["broadMatch", "narrowMatch", "relatedMatch"])
def test_s46_fails_on_transitive_exact_match_component(relation):
    safe = [claim("a", "b", "exactMatch"), claim("b", "c", "exactMatch")]
    verify.verify_graph(safe)
    conflicting = claim("a", "c", relation)
    if relation == "relatedMatch":
        conflicting["eligibility"] = "rkaf:notEligible"
    with pytest.raises(ValueError, match="S46"):
        verify.verify_graph([*safe, conflicting])


def test_controls_gate_passes_at_full_agreement_and_refuses_a_missed_positive():
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    results = {judge: {} for judge in runner.JUDGES}
    for name, packet in key["packets"].items():
        for judge, identity in runner.JUDGES.items():
            values = {}
            for row, data in packet["rows"].items():
                control = data.get("control")
                letters = sorted(data["candidates"])
                values[row] = ["unrelated"] * len(letters)
                if control and control["kind"] == "ablated":
                    values[row][letters.index(control["letter"])] = "target_is_narrower"
            results[judge][name] = {
                **identity,
                "answers": values,
                "session": f"{judge}-{name}",
                "responseSha256": "test-receipt",
                "attestedAt": "2026-12-29T14:00:00+00:00",
            }

    _, controls = fold.candidate_rows(key, results)
    report = fold.control_report(key, results, controls)
    assert report["status"] == "passed"
    assert report["threshold"] == 0.95
    assert report["folded"]["recall"] == report["folded"]["precision"] == 1.0

    gold, alternatives = next(item for item in controls if item[0]["kind"] == "ablated")
    target = next(row for row in alternatives if row["id"].endswith(f"-{gold['letter']}"))
    target["validations"][0]["verdictRelation"] = "insufficient_evidence"
    failed = fold.control_report(key, results, controls)
    assert failed["folded"]["recall"] == 15 / 16
    assert failed["status"] == "failed"


def test_checked_in_run_recomputes_both_control_scores_and_loads_all_records():
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    results = fold.input_answers(key)
    _, controls = fold.candidate_rows(key, results)
    report = fold.control_report(key, results, controls)
    assert report == json.loads((build.HERE / "controls-v2.json").read_bytes())
    assert report["status"] == "passed"
    assert report["strictRandomUnrelated"] == {
        "total": 26,
        "codex": 21,
        "gemini": 24,
        "foldedBothUnrelated": 21,
        "foldedAdjudicatedRelatedOnRandom": 2,
    }
    for reviewer in report["reviewers"].values():
        assert reviewer["packets"] == len(key["packets"])
    for scores in [report["folded"], *(reviewer["metrics"] for reviewer in report["reviewers"].values())]:
        assert (scores["fp"], scores["tn"], scores["tp"], scores["forbiddenAgencyAdmissions"]) == (0, 62, 16, 0)
        assert scores["precision"] == scores["recall"] == scores["specificity"] == 1.0

    assert sha256_digest((build.HERE / "crosswalk-bundle-v2.json").read_bytes()) == BUNDLE_SHA256
    assert sha256_digest((build.HERE / "admitted-v2.tsv").read_bytes()) == ADMITTED_SHA256
    result = load_civic_policy_spine_mapping_records(build.HERE)
    assert len(result["mappings"]) == 1285
    assert all(len(mapping.evidence) == 2 for mapping in result["mappings"])


def test_random_related_is_diagnostic_but_random_mappings_fail_the_gate():
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    results = fold.input_answers(key)
    _, controls = fold.candidate_rows(key, results)
    control, alternatives = next(item for item in controls if item[0]["kind"] == "hub_random")
    planted = fold.planted_candidate(control, alternatives)
    for validation in planted["validations"]:
        validation["verdictRelation"] = "same"
    planted["adjudicatedRelation"] = "skos:exactMatch"
    report = fold.control_report(key, results, controls)
    assert report["status"] == "failed"
    scores = report["folded"]
    assert (scores["fp"], scores["tn"], scores["precision"]) == (1, 61, 16 / 17)


def test_gemini_intake_refuses_misattributed_batch_session(tmp_path: Path):
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    source = build.HERE / "answers/gemini-neon-high.jsonl"
    receipt = runner.strict_json(source.read_bytes().splitlines()[0])
    receipt["session"] = "other-session:" + receipt["packet"]
    path = tmp_path / "gemini-neon-high.jsonl"
    path.write_text(json.dumps(receipt) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Incorrect Gemini batch provenance"):
        runner.read_answers(path, "gemini-neon-high", key, complete=False)


def test_response_requires_every_candidate_and_unique_json_keys():
    with pytest.raises(ValueError, match="coverage"):
        runner.validate_response({"r01": ["same"]}, {"r01": ["a", "b"]})
    with pytest.raises(ValueError, match="Repeated JSON field"):
        runner.strict_json('{"r01": ["same"], "r01": ["unrelated"]}')
