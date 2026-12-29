"""Digest-pinned intake for the civic spine's Atlas mapping records."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path

from refspec.atlas.v3_source_data import RegistryMapping, RegistryMappingEvidence
from refspec.registry.infrastructure.artifact_serialization import sha256_digest
from refspec.text_norm import iterative_tarjan_sccs

RELEASE_KEY = "civic-hub-policy-spine-2026-12"
SKOS = "http://www.w3.org/2004/02/skos/core#"
FAMILIES = {
    "openai": ("gpt-6.2-sol", "urn:ref:judge:openai:gpt-6.2-sol"),
    "google": ("gemini-4-neon-high", "urn:ref:judge:google:gemini-4-neon-high"),
}
RELATIONS = {
    frozenset({"same"}): "exactMatch",
    frozenset({"same", "near_same"}): "closeMatch",
    frozenset({"near_same"}): "closeMatch",
    frozenset({"target_is_broader"}): "broadMatch",
    frozenset({"target_is_narrower"}): "narrowMatch",
    frozenset({"related"}): "relatedMatch",
}
ADMITTED_FIELDS = ("candidate", "sourceScheme", "source", "targetScheme", "target", "relation", "eligibility")
RELATED = "relatedMatch"
BUNDLE_SHA256 = "sha256:305fa56853b2a2a01ad090a4e20fa841554cc603bc8103995313e86ede5f97a0"
ADMITTED_SHA256 = "sha256:e1c484c77f5b3524df3e1b9aa1ceaf3c984864f0bbb3fcdd789833218097d65d"


def agreed_relation(validations: Sequence[Mapping[str, str]]) -> str | None:
    """Fold the full verdict set after checking exact model, actor and session identity."""
    if len(validations) != len(FAMILIES):
        return None
    providers = {proof["provider"]: (proof["model"], proof["actor"]) for proof in validations}
    sessions = {proof["session"] for proof in validations}
    if providers != FAMILIES or len(sessions) != len(FAMILIES) or "" in sessions:
        return None
    return RELATIONS.get(frozenset(proof["verdictRelation"] for proof in validations))


def admitted_row(candidate: Mapping) -> dict[str, str]:
    return {
        "candidate": candidate["id"],
        "sourceScheme": candidate["source"]["scheme"],
        "source": candidate["source"]["id"],
        "targetScheme": candidate["target"]["scheme"],
        "target": candidate["target"]["id"],
        "relation": candidate["adjudicatedRelation"],
        "eligibility": candidate["eligibility"],
    }


def verify_graph(candidates: list[dict]) -> None:
    """Check S46 and cycles on the exact-match components of the released edges."""
    related = f"skos:{RELATED}"
    edges = [
        (row["source"]["id"], row["adjudicatedRelation"], row["target"]["id"])
        for row in candidates
        if row["eligibility"] == "rkaf:searchOnly" or row["adjudicatedRelation"] == related
    ]
    parent = {node: node for source, _, target in edges for node in (source, target)}
    sizes = dict.fromkeys(parent, 1)

    def root(node):
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for source, relation, target in edges:
        if relation == "skos:exactMatch":
            left, right = root(source), root(target)
            if left == right:
                continue
            if sizes[left] < sizes[right]:
                left, right = right, left
            parent[right] = left
            sizes[left] += sizes[right]
    ids = {node: number for number, node in enumerate(parent)}
    hierarchy = defaultdict(list)
    for source, relation, target in edges:
        if relation not in {"skos:broadMatch", "skos:narrowMatch", related}:
            continue
        left, right = root(source), root(target)
        if left == right:
            raise ValueError(f"SKOS S46 exact-match component conflicts with {relation}: {source}, {target}")
        if relation == "skos:broadMatch":
            hierarchy[ids[left]].append(ids[right])
        elif relation == "skos:narrowMatch":
            hierarchy[ids[right]].append(ids[left])
    if iterative_tarjan_sccs(hierarchy):
        raise ValueError("SKOS S27 hierarchical cycle")


def mapping_records(bundle: Mapping, bundle_digest: str) -> tuple[RegistryMapping, ...]:
    """Retain the protocol's search-only claims and both machine evidence records."""
    result = []
    for row in bundle["candidates"]:
        relation = agreed_relation(row["validations"])
        stated = row.get("adjudicatedRelation")
        if stated != (f"skos:{relation}" if relation else None):
            raise ValueError(f"Unsupported adjudicated relation: {row['id']}")
        eligible = relation is not None and relation != RELATED
        if row["eligibility"] != ("rkaf:searchOnly" if eligible else "rkaf:notEligible"):
            raise ValueError(f"Unsupported eligibility: {row['id']}")
        if not eligible:
            continue
        source, target = row["source"], row["target"]
        predicate = SKOS + relation
        records = tuple(
            RegistryMappingEvidence(
                source_locator=f"urn:ref:{RELEASE_KEY}:{row['id']}:{proof['provider']}",
                source_digest=bundle_digest,
                native_payload={
                    "candidate": row["id"],
                    "source": source,
                    "target": target,
                    "relation": predicate,
                    "usageEligibility": row["eligibility"],
                    "validation": proof,
                },
                review_warrant="twoMachineAdjudication",
                reviewer_iri=proof["actor"],
                attested_at=proof["attestedAt"],
            )
            for proof in row["validations"]
        )
        result.append(
            RegistryMapping(
                subject=source["id"],
                predicate=predicate,
                object=target["id"],
                subject_atlas_release_iri=source["release"],
                object_atlas_release_iri=target["release"],
                asserted_at=max(proof["attestedAt"] for proof in row["validations"]),
                evidence=records,
            )
        )
    verify_graph(bundle["candidates"])
    triples = {(record.subject, record.predicate, record.object) for record in result}
    if len(triples) != len(result):
        raise ValueError("Civic spine repeats a mapping triple")
    return tuple(result)


def load_civic_policy_spine_mapping_records(
    evidence_root: Path, *, expected_bundle_sha256: str = BUNDLE_SHA256
) -> dict:
    """Load verified inputs for an Atlas producer that supports machine proof records."""
    bundle_bytes = (evidence_root / "crosswalk-bundle-v2.json").read_bytes()
    if sha256_digest(bundle_bytes) != expected_bundle_sha256:
        raise ValueError("Civic spine bundle SHA-256 differs from its external pin")
    bundle = json.loads(bundle_bytes)
    if (
        bundle.get("schemaVersion") != "2.0"
        or bundle.get("releaseKey") != RELEASE_KEY
        or bundle.get("status") != "passed"
        or bundle.get("controlGate") != "passed"
        or bundle.get("observedScope") != bundle.get("requestedScope")
    ):
        raise ValueError("Civic spine gate has not passed")
    tsv_bytes = (evidence_root / "admitted-v2.tsv").read_bytes()
    admitted_pin = bundle["admittedSha256"]
    if (expected_bundle_sha256 == BUNDLE_SHA256 and admitted_pin != ADMITTED_SHA256) or (
        sha256_digest(tsv_bytes) != admitted_pin
    ):
        raise ValueError("Civic spine admitted TSV SHA-256 differs from the bundle pin")
    reader = csv.DictReader(io.StringIO(tsv_bytes.decode("utf-8")), delimiter="\t")
    expected = [admitted_row(row) for row in bundle["candidates"] if row["eligibility"] == "rkaf:searchOnly"]
    if tuple(reader.fieldnames or ()) != ADMITTED_FIELDS or list(reader) != expected:
        raise ValueError("Civic spine admitted TSV disagrees with the bundle")
    deferred_bytes = (evidence_root / "deferred-entities.tsv").read_bytes()
    if sha256_digest(deferred_bytes) != bundle["deferredEntitiesSha256"]:
        raise ValueError("Civic spine deferred entities SHA-256 differs from the bundle pin")
    deferred = {row["id"] for row in csv.DictReader(io.StringIO(deferred_bytes.decode("utf-8")), delimiter="\t")}
    if any(row["source"] in deferred or row["target"] in deferred for row in expected):
        raise ValueError("Civic spine admits a deferred entity")
    return {
        "key": RELEASE_KEY,
        "disposition": "mappingAssertionsOnly",
        "resourceKind": "mappingReference",
        "intendedUses": ("mappingReference",),
        "sourceReleaseDigest": expected_bundle_sha256,
        "mappings": mapping_records(bundle, expected_bundle_sha256),
    }
