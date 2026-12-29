"""Fold every candidate and score the frozen controls before allowing any mapping."""

from __future__ import annotations

import csv
import io
from collections import Counter

from refspec.atlas.v3_registry_alignments_civic import (
    ADMITTED_FIELDS,
    RELATED,
    RELEASE_KEY,
    admitted_row,
    agreed_relation,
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


def candidate_rows(key: dict, results: dict) -> tuple[list[dict], list[tuple[dict, list[dict]]]]:
    candidates, controls = [], []
    for name, packet in key["packets"].items():
        receipts = [family[name] for family in results.values() if name in family]
        for row_id, letters in expected_pairs(packet).items():
            row = packet["rows"][row_id]
            alternatives = []
            for position, letter in enumerate(letters):
                validations = []
                for receipt in receipts:
                    verdict = receipt["answers"][row_id][position]
                    outcome = {"unrelated": "rejects", "insufficient_evidence": "abstains"}.get(verdict, "supports")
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
                            "outcome": outcome,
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


def count_metrics(controls, provider: str) -> dict:
    counts = Counter(tp=0, fp=0, fn=0, tn=0, wrongPositiveRelation=0, forbiddenAgencyAdmissions=0)
    for control, alternatives in controls:
        kind = control["kind"]
        rows = alternatives if kind == "congress" else [planted_candidate(control, alternatives)]
        relations = []
        for row in rows:
            validations = row["validations"]
            if provider == "folded":
                relations.append(agreed_relation(validations))
            else:
                (proof,) = [proof for proof in validations if proof["provider"] == provider]
                relations.append(MAPPING_VERDICTS.get(proof["verdictRelation"]))
        maps = sum(relation not in {None, RELATED} for relation in relations)
        if kind == "ablated":
            recovered = relations[0] == "narrowMatch"
            counts["tp" if recovered else "fn"] += 1
            counts["wrongPositiveRelation"] += bool(maps) and not recovered
        else:
            counts["fp" if maps else "tn"] += 1
            if kind == "congress":
                counts["forbiddenAgencyAdmissions"] += maps
    called_positive = counts["tp"] + counts["fp"] + counts["wrongPositiveRelation"]
    precision = counts["tp"] / called_positive if called_positive else 0.0
    recall = counts["tp"] / (counts["tp"] + counts["fn"])
    specificity = counts["tn"] / (counts["tn"] + counts["fp"])
    return {
        **counts,
        "precision": precision,
        "recall": recall,
        "specificity": specificity,
        "passed": precision >= 0.95 and recall >= 0.95 and counts["forbiddenAgencyAdmissions"] == 0,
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


def control_report(key: dict, results: dict, controls: list) -> dict:
    kinds = Counter(control["kind"] for control, _ in controls)
    if kinds != CONTROL_COUNTS:
        raise ValueError(f"Planted control inventory differs: {dict(kinds)}")
    packet_count = len(key["packets"])
    reviewers = {}
    for judge, identity in JUDGES.items():
        count = len(results[judge])
        score = count_metrics(controls, identity["provider"]) if count == packet_count else None
        reviewers[judge] = {"packets": count, "metrics": score}
    complete = all(row["metrics"] is not None for row in reviewers.values())
    folded = count_metrics(controls, "folded") if complete else None
    passed = complete and folded["passed"] and all(row["metrics"]["passed"] for row in reviewers.values())
    judge_failed = any(row["metrics"] is not None and not row["metrics"]["passed"] for row in reviewers.values())
    status = "passed" if passed else "failed" if complete or judge_failed else "incomplete"
    return {
        "schemaVersion": "2.0",
        "threshold": 0.95,
        "packetCount": packet_count,
        "counts": dict(kinds),
        "reviewers": reviewers,
        "folded": folded,
        "strictRandomUnrelated": strict_random_unrelated(controls, reviewers, complete),
        "status": status,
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
    release_allowed = report["status"] == "passed" and key["scope"] == REQUESTED_PARTITION
    admitted, withheld = [], []
    for row in candidates:
        relation = row["adjudicatedRelation"]
        eligible = release_allowed and relation not in {None, "skos:relatedMatch"}
        row["eligibility"] = "rkaf:searchOnly" if eligible else "rkaf:notEligible"
        if eligible:
            admitted.append(admitted_row(row))
            continue
        if len(row["validations"]) != len(JUDGES):
            reason = "missing_independent_review"
        elif relation == f"skos:{RELATED}":
            reason = "related_not_eligible"
        elif relation is None:
            verdicts = {proof["verdictRelation"] for proof in row["validations"]}
            reason = "unanimous_refusal" if len(verdicts) == 1 else "verdict_disagreement"
        else:
            reason = "release_gate_blocked"
        withheld.append({**admitted_row(row), "relation": relation or "", "reason": reason})
    admitted_bytes = tsv_bytes(ADMITTED_FIELDS, admitted)
    withheld_bytes = tsv_bytes((*ADMITTED_FIELDS, "reason"), withheld)
    bundle = {
        "schemaVersion": "2.0",
        "releaseKey": RELEASE_KEY,
        "status": "passed" if release_allowed else "blocked",
        "controlGate": report["status"],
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
    bundle, report, admitted, withheld = review(
        key, input_answers(key), deferred_sha256=sha256_digest((HERE / "deferred-entities.tsv").read_bytes())
    )
    if bundle["status"] == "passed":
        from .verify_spine import verify_graph, verify_inventory

        verify_inventory(key)
        verify_graph(bundle["candidates"])
    write_json(HERE / "controls-v2.json", report)
    (HERE / "admitted-v2.tsv").write_bytes(admitted)
    (HERE / "disagreements-v2.tsv").write_bytes(withheld)
    write_json(HERE / "crosswalk-bundle-v2.json", bundle)
    if bundle["status"] != "passed":
        raise SystemExit(
            f"Civic spine held: controls {report['status']}; scope matches: {key['scope'] == REQUESTED_PARTITION}"
        )


if __name__ == "__main__":
    fold()
