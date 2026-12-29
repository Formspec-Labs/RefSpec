"""Independently check endpoint authority, packet coverage, and SKOS integrity."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict

from refspec.atlas.v3_registry_alignments_civic import RELATED
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from refspec.text_norm import iterative_tarjan_sccs

from .build_packets import (
    BASE,
    CONGRESS,
    HERE,
    HUB_COUNTS,
    LCSH_BULK_FILENAME,
    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
    REQUESTED_PARTITION,
    Term,
    entity_partition,
    input_pins,
    lcsh_graphs,
    load_tables,
    source_root,
)
from .fold_spine import input_answers, review
from .run_adjudication import strict_json

TRACKS = {
    "crs-policy-area": {"fr-topic": 8, "lcsh": 10},
    "gao-topic": {"fr-topic": 8, "lcsh": 10},
    "lda-general-issue-code": {"fr-topic": 8, "lcsh": 10},
    "crs-entity": {"agency": 8},
}


def heading_label(node: dict) -> str | None:
    """Verify a raw heading independently of the shortlist reader."""
    memberships = node.get("madsrdf:isMemberOfMADSCollection", ())
    if isinstance(memberships, dict):
        memberships = (memberships,)
    iris = {entry["@id"] for entry in memberships}
    types = node.get("@type", ())
    if isinstance(types, str):
        types = (types,)
    approved = (
        "madsrdf:Authority" in types
        and "madsrdf:DeprecatedAuthority" not in types
        and node.get("bflc:marcKey", "").startswith(("150 ", "151 "))
        and BASE + "collection_LCSHAuthorizedHeadings" in iris
        and not ({BASE + "collection_Subdivisions", BASE + "collection_UntracedReference"} & iris)
    )
    return node.get("madsrdf:authoritativeLabel", {}).get("@value") if approved else None


def verify_headings(wanted: dict[str, str]) -> None:
    found = set()
    for line, graph in lcsh_graphs(source_root() / LCSH_BULK_FILENAME):
        for node in graph:
            iri = node.get("@id")
            if iri not in wanted or "bflc:marcKey" not in node:
                continue
            if iri in found or heading_label(node) != wanted[iri]:
                raise ValueError(f"Unauthorized LCSH heading or label: {iri}, line {line}")
            found.add(iri)
    if missing := wanted.keys() - found:
        raise ValueError(f"LCSH heading IDs absent from the pinned source: {sorted(missing)}")


def check_endpoint(
    endpoint: dict, inventory: dict[str, dict[str, Term]], deferred: dict[str, str], *, congress: bool = False
) -> None:
    scheme, iri = endpoint["scheme"], endpoint["id"]
    if scheme == "crs-entity":
        reason = deferred.get(iri)
        if reason != (CONGRESS if congress else None):
            raise ValueError(f"Forbidden CRS agency alignment endpoint: {iri}")
    try:
        term = inventory[scheme][iri]
    except KeyError as error:
        raise ValueError(f"Endpoint absent from pinned {scheme}: {iri}") from error
    if term.endpoint(scheme) != endpoint:
        raise ValueError(f"Endpoint label or release differs from pinned {scheme}: {iri}")


def verify_inventory(key: dict) -> None:
    tables, view_digest = load_tables()
    eligible, deferred_rows, counts = entity_partition(tables["crs-entity"])
    with (HERE / "deferred-entities.tsv").open(encoding="utf-8", newline="") as stream:
        if list(csv.DictReader(stream, delimiter="\t")) != deferred_rows:
            raise ValueError("Deferred CRS entities differ from the pinned partition")
    if (
        key["scope"] != counts
        or key["requestedScope"] != REQUESTED_PARTITION
        or key["inputs"] != input_pins(view_digest)
    ):
        raise ValueError("The scope or source pins differ from verified inputs")
    deferred = {row["id"]: row["reason"] for row in deferred_rows}
    inventory = {scheme: {term.id: term for term in terms} for scheme, terms in tables.items()}
    wanted = {}
    coverage = set()
    expected = {
        (scheme, term.id, target)
        for scheme in (*HUB_COUNTS, "crs-entity")
        for term in (eligible if scheme == "crs-entity" else tables[scheme])
        for target in TRACKS[scheme]
    }
    brief = HERE / "blind" / "brief.txt"
    if sha256_digest(brief.read_bytes()) != key["briefSha256"]:
        raise ValueError("Blind brief SHA-256 differs")
    if set(key["packets"]) != {path.name for path in (HERE / "blind").glob("*.json")}:
        raise ValueError("Blind packet files differ from the key")
    for name, packet in key["packets"].items():
        raw = (HERE / "blind" / name).read_bytes()
        blind = strict_json(raw)
        if sha256_digest(raw) != packet["sha256"] or blind["rows"].keys() != packet["rows"].keys():
            raise ValueError(f"Blind packet differs from the key: {name}")
        for row_id, row in packet["rows"].items():
            shown = blind["rows"][row_id]
            source = row["source"]
            candidates = row["candidates"]
            control = row.get("control")
            is_congress = control is not None and control["kind"] == "congress"
            check_endpoint(source, inventory, deferred, congress=is_congress)
            if set(shown) != {"source", "sourceVocabulary", "candidates"}:
                raise ValueError(f"Unexpected blind data in {name} {row_id}")
            source_term = inventory[source["scheme"]][source["id"]]
            if canonical_json_bytes(shown["source"]) != canonical_json_bytes(source_term.blind()):
                raise ValueError("Blind source differs from its pinned fields")
            (target_scheme,) = {target["scheme"] for target in candidates.values()}
            track = (source["scheme"], source["id"], target_scheme)
            width = TRACKS[source["scheme"]][target_scheme]
            if len(candidates) != width or len({item["id"] for item in candidates.values()}) != width:
                raise ValueError(f"Candidate count or uniqueness changed: {name} {row_id}")
            if set(candidates) != set(shown["candidates"]):
                raise ValueError("Blind candidate letters differ from the key")
            if control is None:
                if track in coverage:
                    raise ValueError(f"Repeated primary shortlist: {track}")
                coverage.add(track)
            elif control["letter"] not in candidates:
                raise ValueError(f"Control does not identify a candidate: {name} {row_id}")
            elif control["kind"] == "ablated" and control["removed"] in {item["id"] for item in candidates.values()}:
                raise ValueError(f"Ablated candidate was shown: {name} {row_id}")
            for letter, target in candidates.items():
                if target_scheme == "lcsh":
                    if target["release"] != LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI:
                        raise ValueError("LCSH endpoint release differs from its pin")
                    if wanted.setdefault(target["id"], target["label"]) != target["label"]:
                        raise ValueError(f"Conflicting LCSH label for {target['id']}")
                    if set(shown["candidates"][letter]) - {"label", "alternate"}:
                        raise ValueError("LCSH blind candidate leaked context")
                    if shown["candidates"][letter]["label"] != target["label"]:
                        raise ValueError("LCSH blind candidate label disagrees with key")
                else:
                    check_endpoint(target, inventory, deferred)
                    term = inventory[target_scheme][target["id"]]
                    if canonical_json_bytes(shown["candidates"][letter]) != canonical_json_bytes(term.blind()):
                        raise ValueError("Blind target differs from its pinned fields")
    if coverage != expected:
        raise ValueError("Primary shortlist coverage differs from the verified scope")
    verify_headings(wanted)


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


def verify() -> dict:
    key = strict_json((HERE / "key.json").read_bytes())
    verify_inventory(key)
    actual = strict_json((HERE / "crosswalk-bundle-v2.json").read_bytes())
    verify_graph(actual["candidates"])
    bundle, controls, admitted, withheld = review(key, input_answers(key))
    if (
        actual != bundle
        or strict_json((HERE / "controls-v2.json").read_bytes()) != controls
        or (HERE / "admitted-v2.tsv").read_bytes() != admitted
        or (HERE / "disagreements-v2.tsv").read_bytes() != withheld
    ):
        raise ValueError("Folded outputs differ from the pinned packet and judge evidence")
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-blocked", action="store_true", help="verify a held run without granting admission")
    options = parser.parse_args()
    bundle = verify()
    print(f"Verified source authority, packet coverage, controls, and SKOS checks. Release {bundle['status']}.")
    if bundle["status"] != "passed" and not options.allow_blocked:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
