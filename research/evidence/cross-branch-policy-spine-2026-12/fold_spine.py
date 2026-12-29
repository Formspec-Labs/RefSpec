"""Fold every candidate and score the frozen controls before allowing any mapping."""

from __future__ import annotations

import csv
import io
from collections import Counter

from refspec.atlas.v3_registry_alignments_civic import (
    ADMITTED_FIELDS,
    CONTROL_CRITERION,
    GRAPH_CONFLICT_WITHHELD_IDS,
    GRAPH_CONFLICT_WITHHELD_REASON,
    OUTCOMES,
    RELATED,
    RELEASE_KEY,
    CivicGraphConflict,
    admitted_row,
    agreed_relation,
    verify_graph,
)
from refspec.registry.infrastructure.artifact_serialization import (
    canonical_json_bytes,
    canonical_jsonl_bytes,
    sha256_digest,
)

from .build_packets import HERE, REQUESTED_PARTITION, write_json
from .run_adjudication import JUDGES, expected_pairs, read_answers, strict_json

CONTROL_COUNTS = {
    "foreign": 16,
    "ablated": 16,
    "hub_random": 16,
    "wrong_bureau": 10,
    "org_random": 10,
    "congress": 10,
}


MASKED_ABLATED_CONTROLS = {
    "fr-topic-06-r11-c": {
        "sourceId": "urn:ref:source-concept:v2:loc-cgpa:019fc9f2-c758-7207-8928-11b57baf0261",
        "targetId": "urn:ref:source-concept:v2:federal-register-api:019fc4eb-9000-776b-8366-cc9b13ed73aa",
        "sourceLabel": "Law",
        "targetLabel": "Military law",
        "sourceDefinition": (
            "Primary focus of measure is matters affecting civil actions and administrative remedies, courts and "
            "judicial administration, general constitutional issues, dispute resolution, including mediation and "
            "arbitration. Measures concerning specific constitutional amendments may fall under the policy area "
            "relevant to the subject matter of the amendment (e.g., Education). Measures concerning criminal "
            "procedure and law enforcement may fall under Crime and Law Enforcement policy area."
        ),
        "reason": (
            "CRS describes a policy area focused on civil and general legal matters and explicitly distinguishes "
            "criminal procedure and law enforcement. Military law includes military criminal justice and discipline, "
            "so it is associated with this policy area without being strictly contained by it."
        ),
    },
}


def candidate_rows(key: dict, results: dict) -> tuple[list[dict], list[tuple[dict, list[dict]]]]:
    candidates, controls = [], []
    for name, packet in key["packets"].items():
        receipts = [family[name] for family in results.values() if name in family]
        if len({receipt["responseSha256"] for receipt in receipts}) != len(receipts):
            raise ValueError(f"Independent judges share a response artifact: {name}")
        for row_id, letters in expected_pairs(packet).items():
            row = packet["rows"][row_id]
            alternatives = []
            for position, letter in enumerate(letters):
                validations = []
                for receipt in receipts:
                    verdict = receipt["answers"][row_id][position]
                    validations.append(
                        {
                            **{
                                field: receipt[field]
                                for field in (
                                    "provider",
                                    "model",
                                    "actor",
                                    "session",
                                    "responseSha256",
                                    "attestedAt",
                                )
                            },
                            "verdictRelation": verdict,
                            "outcome": OUTCOMES[verdict],
                        }
                    )
                relation = agreed_relation(validations)
                alternatives.append(
                    {
                        "id": f"{name.removesuffix('.json')}-{row_id}-{letter}",
                        "source": row["source"],
                        "target": row["candidates"][letter],
                        "validations": validations,
                        "adjudicatedRelation": f"skos:{relation}" if relation else None,
                    }
                )
            if control := row.get("control"):
                controls.append((control, alternatives))
            else:
                candidates.extend(alternatives)
    return candidates, controls


MAPPING_VERDICTS = {
    "same": "exactMatch",
    "near_same": "closeMatch",
    "target_is_broader": "broadMatch",
    "target_is_narrower": "narrowMatch",
}


def planted_candidate(control, alternatives):
    return next(row for row in alternatives if row["id"].endswith(f"-{control['letter']}"))


def count_metrics(controls, provider: str, *, strict_random: bool = False) -> dict:
    counts = Counter(
        tp=0,
        fp=0,
        fn=0,
        tn=0,
        wrongPositiveRelation=0,
        abstainedNegatives=0,
        unrejectedNegatives=0,
        strictRandomMisses=0,
        forbiddenAgencyAdmissions=0,
    )
    for control, alternatives in controls:
        kind = control["kind"]
        rows = alternatives if kind == "congress" else [planted_candidate(control, alternatives)]
        relations, verdicts = [], []
        for row in rows:
            validations = row["validations"]
            if provider == "folded":
                relations.append(agreed_relation(validations))
                verdicts.extend(proof["verdictRelation"] for proof in validations)
            else:
                (proof,) = [proof for proof in validations if proof["provider"] == provider]
                verdict = proof["verdictRelation"]
                relations.append(MAPPING_VERDICTS.get(verdict))
                verdicts.append(verdict)
        maps = sum(relation not in {None, RELATED} for relation in relations)
        if kind == "ablated":
            recovered = relations[0] == "narrowMatch"
            counts["tp" if recovered else "fn"] += 1
            counts["wrongPositiveRelation"] += bool(maps) and not recovered
            continue
        if kind == "congress":
            counts["forbiddenAgencyAdmissions"] += maps
        if maps:
            counts["fp"] += 1
        elif strict_random and kind.endswith("_random") and not all(v == "unrelated" for v in verdicts):
            counts["strictRandomMisses"] += 1
        elif "insufficient_evidence" in verdicts:
            counts["abstainedNegatives"] += 1
        elif not all(v in {"unrelated", "related"} for v in verdicts):
            counts["unrejectedNegatives"] += 1
        else:
            counts["tn"] += 1
    false_claims = counts["fp"] + counts["wrongPositiveRelation"] + counts["strictRandomMisses"]
    called_positive = counts["tp"] + false_claims
    precision = counts["tp"] / called_positive if called_positive else 0.0
    recall = counts["tp"] / (counts["tp"] + counts["fn"])
    negatives = (
        counts["tn"]
        + counts["fp"]
        + counts["abstainedNegatives"]
        + counts["unrejectedNegatives"]
        + counts["strictRandomMisses"]
    )
    specificity = counts["tn"] / negatives
    return {
        **counts,
        "precision": precision,
        "recall": recall,
        "specificity": specificity,
        "passed": precision >= 0.95
        and recall >= 0.95
        and counts["abstainedNegatives"] == 0
        and counts["unrejectedNegatives"] == 0
        and counts["forbiddenAgencyAdmissions"] == 0,
    }


def strict_random_unrelated(controls, reviewers: dict, complete: bool) -> dict:
    rows = [
        planted_candidate(control, alternatives)
        for control, alternatives in controls
        if control["kind"].endswith("_random")
    ]
    return {
        "total": len(rows),
        "codex": sum(
            proof["verdictRelation"] == "unrelated"
            for row in rows
            for proof in row["validations"]
            if proof["provider"] == "openai"
        )
        if reviewers["codex-sol"]["metrics"] is not None
        else None,
        "gemini": sum(
            proof["verdictRelation"] == "unrelated"
            for row in rows
            for proof in row["validations"]
            if proof["provider"] == "google"
        )
        if reviewers["gemini-neon-high"]["metrics"] is not None
        else None,
        "foldedBothUnrelated": sum(
            all(proof["verdictRelation"] == "unrelated" for proof in row["validations"]) for row in rows
        )
        if complete
        else None,
        "foldedAdjudicatedRelatedOnRandom": sum(row["adjudicatedRelation"] == f"skos:{RELATED}" for row in rows)
        if complete
        else None,
    }


def mask_ablated_controls(key: dict, controls: list) -> tuple[list, list[dict]]:
    scored, excluded = [], {}
    for control, alternatives in controls:
        planted = planted_candidate(control, alternatives)
        reference = planted["id"]
        if reference not in MASKED_ABLATED_CONTROLS:
            scored.append((control, alternatives))
            continue
        mask = MASKED_ABLATED_CONTROLS[reference]
        source, target = planted["source"], planted["target"]
        if (
            control["kind"] != "ablated"
            or (source["scheme"], target["scheme"]) != ("crs-policy-area", "fr-topic")
            or (source["id"], source["label"]) != (mask["sourceId"], mask["sourceLabel"])
            or (target["id"], target["label"]) != (mask["targetId"], mask["targetLabel"])
            or reference in excluded
        ):
            raise ValueError(f"Masked ablated control differs from its pinned pair: {reference}")
        packet, row_id, letter = reference.rsplit("-", 2)
        packet += ".json"
        row = key["packets"][packet]["rows"][row_id]
        if row.get("control") != control or row["candidates"][letter] != target:
            raise ValueError(f"Masked ablated control differs from the key: {reference}")
        excluded[reference] = {
            "candidate": reference,
            "packet": packet,
            "row": row_id,
            "letter": letter,
            **mask,
            "verdicts": {proof["provider"]: proof["verdictRelation"] for proof in planted["validations"]},
        }
    if excluded.keys() != MASKED_ABLATED_CONTROLS.keys():
        raise ValueError("Masked ablated controls differ from the pinned inventory")
    return scored, list(excluded.values())


def control_report(key: dict, results: dict, controls: list) -> dict:
    kinds = Counter(control["kind"] for control, _ in controls)
    if kinds != CONTROL_COUNTS:
        raise ValueError(f"Planted control inventory differs: {dict(kinds)}")
    packet_count = len(key["packets"])
    scored, masked = mask_ablated_controls(key, controls)

    def scores(rows: list, *, strict_random: bool = False) -> dict:
        reviewers = {}
        for judge, identity in JUDGES.items():
            count = len(results[judge])
            metrics = (
                count_metrics(rows, identity["provider"], strict_random=strict_random)
                if count == packet_count
                else None
            )
            reviewers[judge] = {"packets": count, "metrics": metrics}
        complete = all(row["metrics"] is not None for row in reviewers.values())
        folded = count_metrics(rows, "folded", strict_random=strict_random) if complete else None
        passed = complete and folded["passed"] and all(row["metrics"]["passed"] for row in reviewers.values())
        return {"reviewers": reviewers, "folded": folded, "passed": passed}

    mapping = scores(scored)
    unmasked = scores(controls)
    original = scores(controls, strict_random=True)
    complete = mapping["folded"] is not None
    judge_failed = any(
        row["metrics"] is not None and not row["metrics"]["passed"] for row in mapping["reviewers"].values()
    )
    for metric in ("precision", "specificity", "recall"):
        mapping[metric] = mapping["folded"][metric] if complete else None
        unmasked[metric] = unmasked["folded"][metric] if complete else None
    original["precision"] = original["folded"]["precision"] if complete else None
    original["strictRandomUnrelated"] = strict_random_unrelated(controls, mapping["reviewers"], complete)
    return {
        "schemaVersion": "2.0",
        "criterion": CONTROL_CRITERION,
        "threshold": 0.95,
        "packetCount": packet_count,
        "counts": dict(kinds),
        "maskedAblatedControls": masked,
        "mappingAdmission": mapping,
        "unmaskedMappingAdmission": unmasked,
        "originalProtocolStrictUnrelated": original,
        "status": "passed" if mapping["passed"] else "failed" if complete or judge_failed else "incomplete",
    }


def tsv_bytes(fields: tuple[str, ...], rows: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def review(key: dict, results: dict, *, deferred_sha256: str) -> tuple[dict, dict, bytes, bytes]:
    candidates, controls = candidate_rows(key, results)
    report = control_report(key, results, controls)
    preconditions_met = report["status"] == "passed" and key["scope"] == REQUESTED_PARTITION
    trial = Counter()
    quarantined = set()
    for row in candidates:
        relation = row["adjudicatedRelation"]
        eligible = preconditions_met and relation not in {None, f"skos:{RELATED}"}
        if eligible:
            trial[(row["target"]["scheme"], relation)] += 1
            if row["id"] in GRAPH_CONFLICT_WITHHELD_IDS:
                quarantined.add(row["id"])
                eligible = False
        row["eligibility"] = "rkaf:searchOnly" if eligible else "rkaf:notEligible"

    if preconditions_met and quarantined != GRAPH_CONFLICT_WITHHELD_IDS:
        raise ValueError("Graph quarantine differs from the sealed Animals candidates")

    graph = {
        "status": "not_run",
        "provisionalMappingCount": sum(trial.values()),
        "quarantinedCandidateIds": sorted(quarantined),
        "checkedMappingCount": sum(trial.values()) - len(quarantined),
        "provisionalByTrackAndRelation": [
            {"track": scheme, "relation": relation, "count": count}
            for (scheme, relation), count in sorted(trial.items())
        ],
    }
    if preconditions_met:
        try:
            verify_graph(candidates)
        except CivicGraphConflict as error:
            graph.update(status="failed", error=str(error))
        else:
            graph["status"] = "passed"

    release_allowed = graph["status"] == "passed"
    admitted, withheld = [], []
    for row in candidates:
        relation = row["adjudicatedRelation"]
        if release_allowed and row["eligibility"] == "rkaf:searchOnly":
            admitted.append(admitted_row(row))
            continue
        row["eligibility"] = "rkaf:notEligible"
        if row["id"] in quarantined:
            reason = GRAPH_CONFLICT_WITHHELD_REASON
        elif len(row["validations"]) != len(JUDGES):
            reason = "missing_independent_review"
        elif relation == f"skos:{RELATED}":
            reason = "related_not_eligible"
        elif relation is None:
            verdicts = {proof["verdictRelation"] for proof in row["validations"]}
            reason = "unanimous_refusal" if len(verdicts) == 1 else "verdict_disagreement"
        else:
            reason = "graph_gate_blocked" if graph["status"] == "failed" else "release_gate_blocked"
        withheld.append({**admitted_row(row), "relation": relation or "", "reason": reason})
    admitted_bytes = tsv_bytes(ADMITTED_FIELDS, admitted)
    withheld_bytes = tsv_bytes((*ADMITTED_FIELDS, "reason"), withheld)
    bundle = {
        "schemaVersion": "2.0",
        "releaseKey": RELEASE_KEY,
        "status": "passed" if release_allowed else "blocked",
        "controlGate": report["status"],
        "controlCriterion": CONTROL_CRITERION,
        "graphGate": graph,
        "observedScope": key["scope"],
        "requestedScope": REQUESTED_PARTITION,
        "blueprintScope": key["requestedScope"],
        "deferredEntitiesSha256": deferred_sha256,
        "inputs": key["inputs"],
        "admittedSha256": sha256_digest(admitted_bytes),
        "withheldSha256": sha256_digest(withheld_bytes),
        "blindKeyCanonicalSha256": sha256_digest(canonical_json_bytes(key)),
        "controlsCanonicalSha256": sha256_digest(canonical_json_bytes(report)),
        "answersCanonicalSha256": {
            judge: sha256_digest(canonical_jsonl_bytes([receipts[name] for name in sorted(receipts)]))
            for judge, receipts in results.items()
            if receipts
        },
        "candidates": candidates,
    }
    return bundle, report, admitted_bytes, withheld_bytes


def input_answers(key):
    return {judge: read_answers(HERE / "answers" / f"{judge}.jsonl", judge, key, complete=False) for judge in JUDGES}


def fold() -> None:
    key = strict_json((HERE / "key.json").read_bytes())
    from .verify_spine import verify_answer_sessions, verify_inventory

    results = input_answers(key)
    verify_answer_sessions(key, results)
    bundle, report, admitted, withheld = review(
        key, results, deferred_sha256=sha256_digest((HERE / "deferred-entities.tsv").read_bytes())
    )
    if report["status"] == "passed":
        verify_inventory(key)
    write_json(HERE / "controls-v2.json", report)
    (HERE / "admitted-v2.tsv").write_bytes(admitted)
    (HERE / "disagreements-v2.tsv").write_bytes(withheld)
    write_json(HERE / "crosswalk-bundle-v2.json", bundle)
    if bundle["status"] != "passed":
        raise SystemExit(
            f"Civic spine held: controls {report['status']}; scope matches: {key['scope'] == REQUESTED_PARTITION}; "
            f"graph {bundle['graphGate']['status']}: {bundle['graphGate'].get('error', 'no conflict reported')}"
        )


if __name__ == "__main__":
    fold()
