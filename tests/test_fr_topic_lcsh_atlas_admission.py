"""REF-092 admission at the sealed-input, adjudication and registry boundaries."""

import csv
import importlib.util
import io
import json
from collections import Counter
from copy import deepcopy

import pytest
from rdflib.namespace import SKOS

from refspec.atlas import v3_registry_alignments_subject as subject
from refspec.atlas.v3_registry_alignments_lcsh import LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI

ROOT = subject.FR_TOPIC_LCSH_REVIEW
TABLE = (ROOT / "admitted-v2.tsv").read_bytes()


@pytest.fixture(scope="module")
def fold():
    spec = importlib.util.spec_from_file_location("fold_v2", ROOT / "fold_v2.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bundle():
    return json.loads((ROOT / "crosswalk-bundle-v2.json").read_bytes())


@pytest.fixture(scope="module")
def controls():
    return json.loads((ROOT / "controls-v2.json").read_bytes())


def test_complete_seal_and_blind_row_coverage(bundle, controls, fold):
    for name, sha in bundle["inputs"].items():
        if name not in {fold.LCSH_BULK_FILENAME, "federal-register-topics-zyte.json"}:
            assert fold.digest((ROOT / name).read_bytes()) == sha
    key = json.loads((ROOT / "key.json").read_bytes())
    packets, _, _ = fold.read_packets(key)
    sessions = fold.check_sessions(controls["run"], packets)
    assert len(set(packets.values())) == 10
    assert Counter(kind for kind, _ in sessions) == {"topics": 1092, "pairs": 223}
    for stem, kind in [(fold.TOPIC, "topics"), (fold.PAIR, "pairs")]:
        answers = fold.answers(ROOT / f"answers/{stem}.jsonl", key[kind], kind == "pairs")
        assert list(answers) == list(range(1, len(key[kind]) + 1))
    rows = bundle["candidates"]
    assert len(rows) == len({(r["topic"], r["heading"]) for r in rows}) == 1172
    assert Counter(r["reason"] for r in rows if r["reason"]) == bundle["withheldByReason"]
    assert fold.tables(rows)[1]["disagreements-v2.tsv"] == (ROOT / "disagreements-v2.tsv").read_bytes()


@pytest.fixture
def control_inputs(bundle, fold):
    key = json.loads((ROOT / "key.json").read_bytes())
    votes = {
        stem: fold.answers(ROOT / f"answers/{stem}.jsonl", key[kind], kind == "pairs")
        for stem, kind in [(fold.TOPIC, "topics"), (fold.PAIR, "pairs")]
    }
    records = bundle["authorities"]
    by_label = {r["label"]: code for code, r in records.items() if r["valid"]}
    return key, votes, records, by_label


def test_planted_controls_and_stop_threshold(controls, bundle, fold, control_inputs):
    assert controls["passed"] is True
    checks = controls["checks"]
    assert Counter(c["group"] for c in checks) == {"foreign": 24, "random": 16, "removed": 24, "agreed": 23}
    assert {(c["group"], c["row"]) for c in checks if not c["passed"]} == {
        ("foreign", 488),
        ("removed", 680),
        ("removed", 724),
    }
    assert controls["mask"]["heading"] == "sh99005236"
    assert controls["mask"]["row"] == 2
    assert not any(x["group"] == "agreed" and x["row"] == 2 for x in checks)
    score = controls["score"]
    assert score["precision"] == 39 / 40 and score["recall"] == 45 / 47
    assert subject.fr_topic_controls_pass(score)
    assert subject.fr_topic_controls_pass(dict(score, falsePositives=2, precision=0.95))
    for failed in [
        dict(score, falsePositives=3, precision=37 / 40),
        dict(score, truePositives=44, recall=44 / 47),
        dict(score, positiveCount=48),
    ]:
        with pytest.raises(ValueError, match="planted controls"):
            subject._fr_admitted(dict(bundle, controlScore=failed), TABLE)
    key, votes, records, by_label = control_inputs
    assert fold.score_controls(key, votes, records, by_label) == {k: v for k, v in controls.items() if k != "run"}
    votes[fold.PAIR][19]["verdict"] = "related"
    votes[fold.PAIR][7]["verdict"] = "related"
    rescored = fold.score_controls(key, votes, records, by_label)
    assert (
        not rescored["passed"] and rescored["score"]["falsePositives"] == 2 and rescored["score"]["truePositives"] == 44
    )


def _previously_valid(entry, answer, records, by_label):
    """The original scorer accepted any authorized heading, regardless of topic."""
    ids = {entry["headings"][ord(letter) - ord("a")] for letter, _ in answer["picks"]}
    ids.update(by_label.get(label) for label, _ in answer["missing"])
    return sorted(code for code in ids if code and records[code]["valid"])


def _removed_checks(result):
    return {c["row"]: c for c in result["checks"] if c["group"] == "removed"}


def test_removed_recovery_compared_with_previous_pool_rule(controls, control_inputs, fold):
    key, votes, records, by_label = control_inputs
    checks = _removed_checks(controls)
    changes = set()
    for row, check in checks.items():
        entry = key["topics"][str(row)]
        real = key["topics"][str(check["realRow"])]
        assert real["kind"] == "real" and entry["topic"] == real["topic"]
        authorized = _previously_valid(entry, votes[fold.TOPIC][row], records, by_label)
        chosen = _previously_valid(real, votes[fold.TOPIC][check["realRow"]], records, by_label)
        pool_pass = bool(set(authorized) & (set(real["headings"]) | set(chosen)))
        if pool_pass != check["passed"]:
            changes.add((row, check["passed"]))
    assert changes == {(616, True), (873, True), (680, False), (724, False)}
    score = controls["score"]
    assert score["removedHistoricalSameJudge"] == {"numerator": 22, "denominator": 24}
    assert score["removedSameJudgeAuthorizedLcshId"] == {"numerator": 20, "denominator": 24}
    assert score["removedExactDroppedId"] == {"numerator": 18, "denominator": 24}
    for row, label in ((616, "pacific islands (trust territory)"), (873, "united states virgin islands")):
        assert checks[row]["sameJudgeChoices"] == [{"kind": "label", "value": label}]
        assert checks[row]["sameJudgeAuthorizedIds"] == []
    assert checks[845]["sameJudgeAuthorizedIds"] == ["sh85132493"]
    assert checks[845]["exactDroppedHeadings"] == []


@pytest.mark.parametrize(
    "stem,hits,misses", [("first-round-a", 22, {845, 873}), ("first-round-b", 21, {506, 845, 914})]
)
def test_sealed_historical_same_judge_recovery(control_inputs, fold, stem, hits, misses):
    key, votes, _, _ = control_inputs
    votes[fold.TOPIC] = fold.answers(ROOT / f"answers/{stem}.jsonl", key["topics"], False)
    result = fold.score_controls(*control_inputs)
    assert result["score"]["removedHistoricalSameJudge"] == {"numerator": hits, "denominator": 24}
    assert {i for i, c in _removed_checks(result).items() if not c["passed"]} == misses


@pytest.mark.parametrize("row", [616, 680])
def test_removed_recovery_rejects_unrelated_authorized_heading(control_inputs, fold, row):
    key, votes, records, by_label = control_inputs
    assert by_label["Soybean"] == "sh85125884"
    answer = votes[fold.TOPIC][row]
    answer.update(picks=[], missing=[["Soybean", "same"]])
    assert _previously_valid(key["topics"][str(row)], answer, records, by_label) == ["sh85125884"]
    check = _removed_checks(fold.score_controls(*control_inputs))[row]
    assert check["passed"] is False
    assert check["sameJudgeChoices"] == []


def test_virgins_distractor_in_both_virgin_islands_pools_fails(control_inputs, fold):
    key, votes, _, _ = control_inputs
    for row in ("521", "873"):
        assert key["topics"][row]["headings"][6] == "sh2009000203"
    votes[fold.TOPIC][873].update(picks=[["g", "same"]], missing=[])
    result = fold.score_controls(*control_inputs)
    assert _removed_checks(result)[873]["passed"] is False
    assert result["passed"] is False and result["score"]["truePositives"] == 44


@pytest.mark.parametrize(
    "row, label, code, dropped",
    [(616, "  MICRONESIA ", "sh85084871", True), (914, "Adult day care centers", "sh85035959", False)],
)
def test_removed_recovery_accepts_genuine_missing_labels(control_inputs, fold, row, label, code, dropped):
    key, votes, _, _ = control_inputs
    votes[fold.TOPIC][row].update(picks=[], missing=[[label, "narrower"]])
    check = _removed_checks(fold.score_controls(*control_inputs))[row]
    assert check["passed"] is True
    assert check["sameJudgeAuthorizedIds"] == [code]
    assert check["exactDroppedHeadings"] == ([code] if dropped else [])
    assert (code in key["topics"][str(check["realRow"])]["headings"]) is dropped


@pytest.mark.parametrize("name", ["crosswalk-bundle-v2.json", "admitted-v2.tsv", "controls-v2.json"])
def test_byte_substitution_refused_even_at_same_length(name, tmp_path):
    for filename in ("crosswalk-bundle-v2.json", "admitted-v2.tsv", "controls-v2.json"):
        data = (ROOT / filename).read_bytes()
        (tmp_path / filename).write_bytes(b"!" + data[1:] if name == filename else data)
    with pytest.raises(ValueError, match="input pin differs"):
        subject.load_fr_topic_lcsh_mapping_release(tmp_path)


@pytest.fixture
def candidate(bundle):
    return deepcopy(
        next(
            r
            for r in bundle["candidates"]
            if r["adjudicatedRelation"] == "skos:exactMatch" and not r["reason"] and len(r["validations"]) == 3
        )
    )


@pytest.mark.parametrize("axis", ["provider", "actor", "group", "model", "responseDigest", "questionDigest"])
def test_independence_needs_two_families_answering_the_same_question(candidate, axis):
    votes = candidate["validations"]
    assert subject.fr_topic_decision(votes) == ("exactMatch", None)
    assert subject.fr_topic_decision(votes[:2]) == (None, "insufficientIndependence")
    votes[-1][axis] = "a different question" if axis == "questionDigest" else votes[0][axis]
    assert subject.fr_topic_decision([votes[0], votes[-1]]) == (None, "insufficientIndependence")


@pytest.mark.parametrize("direction", ["target_is_broader", "target_is_narrower"])
def test_third_vote_cannot_be_dropped_or_downgraded(candidate, bundle, direction):
    votes = candidate["validations"]
    for v in votes:
        v["verdictRelation"] = "near_same"
    votes[1]["verdictRelation"] = direction
    assert subject.fr_topic_decision(votes) == (None, "verdictDisagreement")
    with pytest.raises(ValueError, match="verdictDisagreement"):
        subject._fr_admitted(dict(bundle, candidates=[candidate]), TABLE)
    weaker = [r for r in bundle["candidates"] if r["historicalBasis"] == "weaker"]
    assert len(weaker) == 24
    assert all(r["reason"] == "verdictDisagreement" and r["adjudicatedRelation"] is None for r in weaker)


def test_unanimous_related_is_typed_but_never_a_mapping(candidate, bundle, fold):
    for v in candidate["validations"]:
        v["verdictRelation"] = "related"
    key = candidate["topic"], candidate["heading"]
    rows = fold.candidates(
        {key: candidate["validations"]}, {}, {key[0]: candidate["topic_name"]}, bundle["authorities"]
    )
    admitted, tables = fold.tables(rows)
    assert not admitted
    (refusal,) = csv.DictReader(io.StringIO(tables["disagreements-v2.tsv"].decode()), delimiter="\t")
    assert refusal["adjudicatedRelation"] == "skos:relatedMatch"
    assert refusal["usageEligibility"] == "rkaf:notEligible"
    assert subject._fr_admitted(dict(bundle, candidates=rows), tables["admitted-v2.tsv"]) == []
    rows[0]["usageEligibility"] = "rkaf:searchOnly"
    with pytest.raises(ValueError, match="adjudicatedRelated"):
        subject._fr_admitted(dict(bundle, candidates=rows), TABLE)


@pytest.mark.parametrize("code", ["sh99005236", "sh85000820"])
def test_authority_refused_inside_semantic_check_even_after_resealing(candidate, bundle, code):
    candidate.update(heading=code, heading_name=bundle["authorities"][code]["label"])
    with pytest.raises(ValueError, match="invalidAuthority"):
        subject._fr_admitted(dict(bundle, candidates=[candidate]), TABLE)


def test_heading_label_and_collection_are_mandatory(bundle, candidate):
    r = bundle["authorities"][candidate["heading"]]
    assert not subject.fr_heading_valid(r, "changed label")
    assert not subject.fr_heading_valid(dict(r, collections=[]), r["label"])
    assert not subject.fr_heading_valid(dict(r, types=["madsrdf:Topic"]), r["label"])
    assert not subject.fr_heading_valid(
        dict(r, collections=r["collections"] + ["collection_UntracedReference"]), r["label"]
    )


@pytest.mark.parametrize("predicate", ["broadMatch", "narrowMatch", "relatedMatch"])
def test_s46_follows_transitive_exact_components(predicate):
    with pytest.raises(ValueError, match="S46"):
        subject.check_fr_topic_graph([("a", "exactMatch", "b"), ("c", "exactMatch", "b"), ("c", predicate, "a")])


def test_s27_reverses_narrow_and_rejects_cycles_and_association_paths():
    path = [("a", "broadMatch", "b"), ("c", "narrowMatch", "b")]
    subject.check_fr_topic_graph(path)
    for extra in [("c", "broadMatch", "a"), ("a", "narrowMatch", "a"), ("c", "relatedMatch", "a")]:
        with pytest.raises(ValueError, match="S27"):
            subject.check_fr_topic_graph([*path, extra])


def test_refusals_and_controls_cannot_leak_into_the_release(bundle):
    release = subject.load_fr_topic_lcsh_mapping_release()
    release.verify_inputs()
    assert subject.load_subject_registry_mapping_releases(only_keys={release.key}) == (release,)
    assert release.key == "fr-topic-lcsh-adjudicated-2026-12"
    assert release.metadata["resourceKind"] == "mappingReference"
    assert release.metadata["memberDisposition"] == "mappingAssertionsOnly"
    assert Counter(m.predicate for m in release.mappings) == {
        str(SKOS.exactMatch): 470,
        str(SKOS.closeMatch): 204,
        str(SKOS.broadMatch): 87,
        str(SKOS.narrowMatch): 115,
    }
    expected = {
        (subject.FR_TOPIC_PREFIX + r["topic"], "http://id.loc.gov/authorities/subjects/" + r["heading"]): r
        for r in bundle["candidates"]
        if not r["reason"]
    }
    assert len(expected) == len(release.mappings) == 876
    assert len({m.object for m in release.mappings}) == 800
    assert {m.subject_atlas_release_iri for m in release.mappings} == {subject.FR_TOPIC_RELEASE_IRI}
    assert {m.object_atlas_release_iri for m in release.mappings} == {LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI}
    for m in release.mappings:
        row = expected[m.subject, m.object]
        (evidence,) = m.evidence
        assert evidence.review_warrant == "twoMachineAdjudication"
        assert evidence.native_payload["usageEligibility"] == "rkaf:searchOnly"
        assert evidence.native_payload["validations"] == row["validations"]
        assert {v["provider"] for v in row["validations"]} == {"openai", "anthropic"}
        assert m.predicate == str(SKOS[row["adjudicatedRelation"].split(":")[1]])
    (hold,) = [r for r in bundle["candidates"] if r["reason"] == "priorScopeExclusion"]
    assert (hold["heading"], hold["adjudicatedRelation"]) == ("sh85067046", "skos:closeMatch")


def test_all_recorded_votes_survive_the_join(bundle):
    """Reconstruct vote identities directly from the key and the five answer files."""
    key = json.loads((ROOT / "key.json").read_bytes())
    codes = {r["label"]: code for code, r in bundle["authorities"].items() if r["valid"]}
    expected = Counter()
    for path in (ROOT / "answers").glob("*.jsonl"):
        for line in path.read_text().splitlines():
            answer = json.loads(line)
            i = answer["row"]
            if "verdict" in answer:
                entry = key["pairs"][str(i)]
                if entry["kind"] == "random":
                    continue
                items = [(entry["heading"], answer["verdict"])]
            else:
                entry = key["topics"][str(i)]
                if entry["kind"] != "real":
                    continue
                items = [
                    (entry["headings"]["abcdefghij".index(letter)], verdict) for letter, verdict in answer["picks"]
                ]
                items += [(codes.get(label), verdict) for label, verdict in answer["missing"]]
            for code, verdict in items:
                expected[entry["topic"], code, path.name, i, verdict, answer["why"]] += 1

    def identity(topic, code, vote):
        return (
            topic,
            code,
            vote["answerFile"].split("/")[-1],
            vote["row"],
            vote["verdictRelation"].removeprefix("target_is_"),
            vote["why"],
        )

    actual = Counter(identity(r["topic"], r["heading"], v) for r in bundle["candidates"] for v in r["validations"])
    actual.update(identity(v["topic"], None, v) for v in bundle["unresolvedSuggestions"])
    assert expected == actual


def test_rejection_or_abstention_blocks_agreeing_machines(candidate):
    votes = candidate["validations"]
    for verdict, outcome in [("unrelated", "rejects"), ("insufficient_evidence", "abstains")]:
        votes[1].update(verdictRelation=verdict, outcome=outcome)
        assert subject.fr_topic_decision(votes) == (None, "verdictDisagreement")
        votes[1]["outcome"] = "supports"
        with pytest.raises(ValueError, match="outcome"):
            subject.fr_topic_decision(votes)
