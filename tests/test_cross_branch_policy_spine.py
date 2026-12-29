from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from urllib.parse import quote

import pytest

from refspec.atlas.v3_registry_alignments_civic import (
    ADMITTED_FIELDS,
    CONTROL_CRITERION,
    GRAPH_CONFLICT_WITHHELD_IDS,
    GRAPH_CONFLICT_WITHHELD_REASON,
    OUTCOMES,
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
            "outcome": OUTCOMES[verdict],
            "responseSha256": sha256_digest(identity["provider"].encode()),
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
        "controlCriterion": CONTROL_CRITERION,
        "graphGate": {"status": "passed"},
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

    for bad_scope in (
        {**bundle, "observedScope": None, "requestedScope": None},
        {key: value for key, value in bundle.items() if key not in {"observedScope", "requestedScope"}},
    ):
        bad_bytes = json.dumps(bad_scope).encode()
        bundle_path.write_bytes(bad_bytes)
        with pytest.raises(ValueError, match="gate has not passed"):
            load_civic_policy_spine_mapping_records(tmp_path, expected_bundle_sha256=sha256_digest(bad_bytes))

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


def test_lcsh_scope_note_is_verified_against_the_pinned_heading(monkeypatch):
    uri = build.BASE + "sh-test"
    node = {
        "@id": uri,
        "@type": ["madsrdf:Authority"],
        "bflc:marcKey": "150  $aExample",
        "madsrdf:authoritativeLabel": {"@value": "Example"},
        "madsrdf:isMemberOfMADSCollection": {"@id": build.BASE + "collection_LCSHAuthorizedHeadings"},
        "madsrdf:note": ["Use under names of cities.", "Here are entered works on the subject."],
        "skos:scopeNote": {"@value": "A distinct scope note.", "@language": "en"},
    }
    monkeypatch.setattr(verify, "lcsh_graphs", lambda _path: [(1, [node])])
    notes = ("A distinct scope note.", "Here are entered works on the subject.")
    verify.verify_headings({uri: ("Example", notes)})
    with pytest.raises(ValueError, match="scope notes differ"):
        verify.verify_headings({uri: ("Example", ())})


def test_direction_normalized_hierarchical_cycle_fails():
    safe = [claim("a", "b", "broadMatch"), claim("c", "b", "narrowMatch")]
    verify.verify_graph(safe)
    with pytest.raises(ValueError, match="hierarchical cycle"):
        verify.verify_graph([*safe, claim("c", "a", "broadMatch")])


def test_s27_fails_on_transitive_hierarchy_association_conflict():
    hierarchy = [claim("a", "b", "broadMatch"), claim("b", "c", "broadMatch")]
    verify.verify_graph([*hierarchy, claim("a", "d", "relatedMatch", eligibility="rkaf:notEligible")])
    with pytest.raises(ValueError, match="SKOS S27 hierarchy-association conflict"):
        verify.verify_graph([*hierarchy, claim("a", "c", "relatedMatch", eligibility="rkaf:notEligible")])


@pytest.mark.parametrize("relation", ["broadMatch", "narrowMatch", "relatedMatch"])
def test_s46_fails_on_transitive_exact_match_component(relation):
    safe = [claim("a", "b", "exactMatch"), claim("b", "c", "exactMatch")]
    verify.verify_graph(safe)
    conflicting = claim("a", "c", relation)
    if relation == "relatedMatch":
        conflicting["eligibility"] = "rkaf:notEligible"
    with pytest.raises(ValueError, match="S46"):
        verify.verify_graph([*safe, conflicting])


@pytest.fixture
def perfect_controls():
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
                "responseSha256": sha256_digest(f"{judge}-{name}".encode()),
                "attestedAt": "2026-12-29T14:00:00+00:00",
            }

    _, controls = fold.candidate_rows(key, results)
    return key, results, controls


def test_controls_gate_passes_at_full_agreement_and_refuses_a_missed_positive(perfect_controls):
    key, results, controls = perfect_controls
    report = fold.control_report(key, results, controls)
    assert report["status"] == "passed"
    assert report["criterion"] == CONTROL_CRITERION
    assert report["threshold"] == 0.95
    folded = report["mappingAdmission"]["folded"]
    assert folded["recall"] == folded["precision"] == folded["specificity"] == 1.0

    gold, alternatives = next(
        (control, rows)
        for control, rows in controls
        if control["kind"] == "ablated"
        and fold.planted_candidate(control, rows)["id"] not in fold.MASKED_ABLATED_CONTROLS
    )
    target = fold.planted_candidate(gold, alternatives)
    target["validations"][0].update(verdictRelation="insufficient_evidence", outcome="abstains")
    failed = fold.control_report(key, results, controls)
    assert failed["mappingAdmission"]["folded"]["recall"] == 14 / 15
    assert failed["status"] == "failed"


def test_negative_abstentions_fail_mapping_admission(perfect_controls):
    key, results, controls = perfect_controls
    for control, alternatives in controls:
        if control["kind"].endswith("_random"):
            for proof in fold.planted_candidate(control, alternatives)["validations"]:
                proof.update(verdictRelation="insufficient_evidence", outcome="abstains")
    report = fold.control_report(key, results, controls)
    assert report["status"] == "failed"
    for score in [
        report["mappingAdmission"]["folded"],
        *(review["metrics"] for review in report["mappingAdmission"]["reviewers"].values()),
    ]:
        assert (score["fp"], score["abstainedNegatives"], score["tn"]) == (0, 26, 36)
        assert not score["passed"]


def test_random_related_is_diagnostic_but_random_mappings_fail_the_gate(perfect_controls):
    key, results, controls = perfect_controls
    control, alternatives = next(item for item in controls if item[0]["kind"] == "hub_random")
    planted = fold.planted_candidate(control, alternatives)
    for validation in planted["validations"]:
        validation.update(verdictRelation="related", outcome="supports")
    planted["adjudicatedRelation"] = "skos:relatedMatch"
    report = fold.control_report(key, results, controls)
    assert report["mappingAdmission"]["passed"]
    original = report["originalProtocolStrictUnrelated"]
    assert not original["passed"]
    assert original["precision"] == 16 / 17
    assert original["strictRandomUnrelated"]["foldedAdjudicatedRelatedOnRandom"] == 1

    for validation in planted["validations"]:
        validation.update(verdictRelation="same", outcome="supports")
    planted["adjudicatedRelation"] = "skos:exactMatch"
    report = fold.control_report(key, results, controls)
    assert report["status"] == "failed"
    scores = report["mappingAdmission"]["folded"]
    assert (scores["fp"], scores["tn"], scores["precision"]) == (1, 61, 15 / 16)


def test_masked_law_control_keeps_raw_denominator(perfect_controls):
    key, results, controls = perfect_controls
    target = next(
        row
        for control, alternatives in controls
        if (row := fold.planted_candidate(control, alternatives))["id"] == "fr-topic-06-r11-c"
    )
    for validation in target["validations"]:
        validation.update(verdictRelation="related", outcome="supports")

    report = fold.control_report(key, results, controls)
    assert report["mappingAdmission"]["passed"]
    assert report["mappingAdmission"]["recall"] == 1
    assert report["mappingAdmission"]["folded"]["tp"] == 15
    assert not report["unmaskedMappingAdmission"]["passed"]
    assert report["unmaskedMappingAdmission"]["recall"] == 15 / 16
    (mask,) = report["maskedAblatedControls"]
    assert mask["candidate"] == target["id"]
    assert mask["verdicts"] == {"openai": "related", "google": "related"}

    target["source"] = {**target["source"], "id": "urn:test:different-source"}
    with pytest.raises(ValueError, match="differs from its pinned pair"):
        fold.control_report(key, results, controls)


def test_sealed_revision_quarantines_only_the_animals_conflict():
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    judges = fold.input_answers(key)
    assert all(len(receipts) == len(key["packets"]) == 32 for receipts in judges.values())
    verify.verify_session_ablation_exposure(key, judges)
    bundle, controls, admitted, withheld = fold.review(
        key, judges, deferred_sha256=sha256_digest((build.HERE / "deferred-entities.tsv").read_bytes())
    )
    assert controls["mappingAdmission"]["passed"]
    assert controls["unmaskedMappingAdmission"]["recall"] == 15 / 16
    assert bundle["status"] == "passed"
    assert bundle["graphGate"]["provisionalMappingCount"] == 1170
    assert bundle["graphGate"]["status"] == "passed"
    assert bundle["graphGate"]["checkedMappingCount"] == 1166
    admitted_rows = list(csv.DictReader(io.StringIO(admitted.decode()), delimiter="\t"))
    assert len(admitted_rows) == 1166
    assert {
        track: sum(row["targetScheme"] == track for row in admitted_rows) for track in ("fr-topic", "lcsh", "agency")
    } == {
        "fr-topic": 368,
        "lcsh": 722,
        "agency": 76,
    }

    withheld_rows = list(csv.DictReader(io.StringIO(withheld.decode()), delimiter="\t"))
    assert len(withheld_rows) == 2366
    assert {
        row["candidate"] for row in withheld_rows if row["reason"] == GRAPH_CONFLICT_WITHHELD_REASON
    } == GRAPH_CONFLICT_WITHHELD_IDS

    quarantine = [row for row in bundle["candidates"] if row["id"] in GRAPH_CONFLICT_WITHHELD_IDS]
    assert all(
        row["eligibility"] == "rkaf:notEligible"
        and row["adjudicatedRelation"] == f"skos:{agreed_relation(row['validations'])}"
        for row in quarantine
    )
    restored = [
        {**row, "eligibility": "rkaf:searchOnly"} if row["id"] in GRAPH_CONFLICT_WITHHELD_IDS else row
        for row in bundle["candidates"]
    ]
    with pytest.raises(ValueError, match="SKOS S46"):
        verify.verify_graph(restored)

    for row in quarantine:
        promoted = {**row, "eligibility": "rkaf:searchOnly"}
        with pytest.raises(ValueError, match="Unsupported eligibility"):
            mapping_records({"candidates": [promoted]}, sha256_digest(b"bundle"))

    commerce = next(row for row in bundle["candidates"] if row["id"] == "lcsh-04-r05-g")
    assert commerce["adjudicatedRelation"] == "skos:relatedMatch"
    assert commerce["eligibility"] == "rkaf:notEligible"
    assert len(load_civic_policy_spine_mapping_records(build.HERE)["mappings"]) == 1166


@pytest.mark.parametrize("batched", [False, True])
def test_session_ablation_rejects_removed_target_in_another_packet(batched):
    key = {
        "packets": {
            "control.json": {
                "rows": {
                    "r01": {
                        "control": {"kind": "ablated", "removed": "urn:test:removed"},
                        "candidates": {"a": {"id": "urn:test:alternative"}},
                    }
                }
            },
            "sibling.json": {"rows": {"r01": {"candidates": {"a": {"id": "urn:test:removed"}}}}},
        }
    }
    if batched:
        receipts = {name: {"session": f"shared:{name}", "batchSession": "shared"} for name in key["packets"]}
    else:
        receipts = {name: {"session": "shared"} for name in key["packets"]}
    with pytest.raises(ValueError, match=r"control control.json:r01.*in sibling.json"):
        verify.verify_session_ablation_exposure(key, {"test-judge": receipts})

    receipts["control.json"] = {"session": "new-single-packet-session"}
    verify.verify_session_ablation_exposure(key, {"test-judge": receipts})
    key["packets"]["control.json"]["rows"]["r01"]["candidates"]["a"]["id"] = "urn:test:removed"
    with pytest.raises(ValueError, match=r"control control.json:r01.*in control.json"):
        verify.verify_session_ablation_exposure(key, {"test-judge": receipts})


def test_session_ablation_checks_superseded_inputs_of_retained_batches(monkeypatch):
    key = {
        "packets": {
            "control.json": {
                "rows": {
                    "r01": {
                        "control": {"kind": "ablated", "removed": "urn:test:old"},
                        "candidates": {"a": {"id": "urn:test:other"}},
                    }
                }
            },
            "sibling.json": {"rows": {"r01": {"candidates": {"a": {"id": "urn:test:old"}}}}},
        }
    }
    monkeypatch.setattr(
        verify, "gemini_hub_batches", lambda: iter([("test", "original", "digest", tuple(key["packets"]))])
    )
    receipts = {
        "control.json": {"session": "original:control.json", "batchSession": "original"},
        "sibling.json": {"session": "new-independent-session"},
    }
    with pytest.raises(ValueError, match=r"session original.*in sibling.json"):
        verify.verify_session_ablation_exposure(key, {"gemini-neon-high": receipts})


def test_shared_response_artifact_cannot_admit(perfect_controls):
    first, second = two_proofs("same", "same")
    assert agreed_relation([first, second]) == "exactMatch"
    first["responseSha256"] = second["responseSha256"]
    assert agreed_relation([first, second]) is None

    key, results, _ = perfect_controls
    name = next(iter(key["packets"]))
    results["codex-sol"][name]["responseSha256"] = results["gemini-neon-high"][name]["responseSha256"]
    with pytest.raises(ValueError, match="share a response artifact"):
        fold.candidate_rows(key, results)


def test_verdict_requires_matching_outcome():
    first, second = two_proofs("same", "same")
    first["outcome"] = "abstains"
    assert agreed_relation([first, second]) is None


def test_atlas_owner_refuses_incorrect_crs_policy_namespace():
    tables = {
        "crs-policy-area": build.crs_terms("policy-areas"),
        "crs-entity": build.crs_terms("legislative-entities"),
    }
    verify.verify_crs_inventory(tables)
    original = tables["crs-policy-area"][0]
    assert original.definition
    tables["crs-policy-area"][0] = replace(original, id=original.id.replace("loc-cgpa", "loc-lst"))
    with pytest.raises(ValueError, match="disagree with the Atlas owner"):
        verify.verify_crs_inventory(tables)


def test_verify_refuses_reassigned_control_letter(monkeypatch, tmp_path: Path):
    key = runner.strict_json((build.HERE / "key.json").read_bytes())
    altered = deepcopy(key)
    control = next(
        row["control"]
        for packet in altered["packets"].values()
        for row in packet["rows"].values()
        if row.get("control", {}).get("letter") == "c"
    )
    control["letter"] = "a"
    (tmp_path / "key.json").write_text(json.dumps(altered), encoding="utf-8")
    for name in ("crosswalk-bundle-v2.json", "admitted-v2.tsv", "deferred-entities.tsv"):
        (tmp_path / name).symlink_to(build.HERE / name)

    monkeypatch.setattr(verify, "HERE", tmp_path)
    monkeypatch.setattr(verify, "load_tables", lambda: ({}, "test"))
    monkeypatch.setattr(verify, "build", lambda *_args, **_kwargs: key)
    with pytest.raises(ValueError, match="Planted control inventory differs"):
        verify.verify()


@pytest.mark.parametrize("name", ["crosswalk-bundle-v2.json", "admitted-v2.tsv", "deferred-entities.tsv"])
def test_verify_authenticates_each_external_artifact_pin(monkeypatch, tmp_path: Path, name):
    for candidate in ("key.json", "crosswalk-bundle-v2.json", "admitted-v2.tsv", "deferred-entities.tsv"):
        path = tmp_path / candidate
        if candidate == name:
            path.write_bytes((build.HERE / name).read_bytes() + b" ")
        else:
            path.symlink_to(build.HERE / candidate)
    monkeypatch.setattr(verify, "HERE", tmp_path)
    with pytest.raises(ValueError, match="external SHA-256 pin"):
        verify.verify()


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
