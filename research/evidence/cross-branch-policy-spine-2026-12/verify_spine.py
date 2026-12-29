"""Independently check endpoint authority, packet coverage, and SKOS integrity."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__" and not __package__:
    script = Path(__file__).resolve()
    sys.path.insert(0, str(script.parents[3]))
    __package__ = f"research.evidence.{script.parent.name}"

from refspec.atlas.v3_registry_alignments_civic import ADMITTED_SHA256, BUNDLE_SHA256, DEFERRED_SHA256, verify_graph
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from tools.generate_atlas_v3_full import SOURCE_SPECS, _load_crs

from .build_packets import (
    BASE,
    BLUEPRINT_PARTITION,
    CONGRESS,
    HERE,
    HUB_COUNTS,
    LCSH_BULK_FILENAME,
    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
    REQUESTED_PARTITION,
    Term,
    build,
    entity_partition,
    input_pins,
    lcsh_graphs,
    lcsh_scope_notes,
    load_tables,
    source_root,
)
from .fold_spine import MASKED_ABLATED_CONTROLS, input_answers, review
from .run_adjudication import JUDGES, gemini_hub_batches, strict_json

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


def verify_headings(wanted: dict[str, tuple[str, tuple[str, ...]]]) -> None:
    found = set()
    for line, graph in lcsh_graphs(source_root() / LCSH_BULK_FILENAME):
        for node in graph:
            iri = node.get("@id")
            if iri not in wanted or "bflc:marcKey" not in node:
                continue
            label, notes = wanted[iri]
            if iri in found or heading_label(node) != label:
                raise ValueError(f"Unauthorized LCSH heading or label: {iri}, line {line}")
            if lcsh_scope_notes(node) != notes:
                raise ValueError(f"LCSH scope notes differ from the pinned heading: {iri}, line {line}")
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


def verify_packet_plan(key: dict, inventories: tuple) -> None:
    with TemporaryDirectory(prefix="civic-spine-verify-") as directory:
        regenerated = build(Path(directory), inventories=inventories)

    def controls(plan):
        return {
            (name, row_id): row["control"]
            for name, packet in plan["packets"].items()
            for row_id, row in packet["rows"].items()
            if "control" in row
        }

    if controls(key) != controls(regenerated):
        raise ValueError("Planted control inventory differs from deterministic regeneration")
    if key != regenerated:
        raise ValueError("Blind packet key differs from deterministic regeneration")


def verify_crs_inventory(tables: dict) -> None:
    for scheme, key in (("crs-policy-area", "crs-policy-areas"), ("crs-entity", "crs-legislative-entities")):
        (spec,) = [spec for spec in SOURCE_SPECS if spec.key == key]
        release = _load_crs(spec)
        expected = {
            row.iri: (next(label.value for label in row.labels if label.role == "preferred"), row.definition or "")
            for row in release.resources
        }
        observed = {row.id: (row.label, row.definition) for row in tables[scheme]}
        if observed != expected or any(row.release != release.atlas_release_iri for row in tables[scheme]):
            raise ValueError(f"Civic spine CRS endpoints or definitions disagree with the Atlas owner: {scheme}")


def verify_inventory(key: dict) -> None:
    tables, view_digest = load_tables()
    verify_packet_plan(key, (tables, view_digest))
    verify_crs_inventory(tables)
    eligible, deferred_rows, counts = entity_partition(tables["crs-entity"])
    with (HERE / "deferred-entities.tsv").open(encoding="utf-8", newline="") as stream:
        if list(csv.DictReader(stream, delimiter="\t")) != deferred_rows:
            raise ValueError("Deferred CRS entities differ from the pinned partition")
    if (
        key["scope"] != counts
        or counts != REQUESTED_PARTITION
        or key["requestedScope"] != BLUEPRINT_PARTITION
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
            if control:
                reference = f"{name.removesuffix('.json')}-{row_id}-{control['letter']}"
                if reference in MASKED_ABLATED_CONTROLS and (
                    source_term.definition != MASKED_ABLATED_CONTROLS[reference]["sourceDefinition"]
                ):
                    raise ValueError(f"Masked control definition differs from pinned CRS evidence: {reference}")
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
                    candidate = shown["candidates"][letter]
                    context = (target["label"], tuple(candidate.get("scopeNote", ())))
                    if wanted.setdefault(target["id"], context) != context:
                        raise ValueError(f"Conflicting LCSH label or scope notes for {target['id']}")
                    if set(candidate) - {"label", "alternate", "scopeNote"}:
                        raise ValueError("LCSH blind candidate leaked context")
                    if candidate["label"] != target["label"]:
                        raise ValueError("LCSH blind candidate label disagrees with key")
                else:
                    check_endpoint(target, inventory, deferred)
                    term = inventory[target_scheme][target["id"]]
                    if canonical_json_bytes(shown["candidates"][letter]) != canonical_json_bytes(term.blind()):
                        raise ValueError("Blind target differs from its pinned fields")
    if coverage != expected:
        raise ValueError("Primary shortlist coverage differs from the verified scope")
    verify_headings(wanted)


def verify_session_ablation_exposure(key: dict, results: dict) -> None:
    """Check removed controls against all packets visible in each receipt's session."""
    shown_in_packet = {
        name: {candidate["id"] for row in packet["rows"].values() for candidate in row["candidates"].values()}
        for name, packet in key["packets"].items()
    }
    controls = [
        (name, row_id, row["control"]["removed"])
        for name, packet in key["packets"].items()
        for row_id, row in packet["rows"].items()
        if row.get("control", {}).get("kind") == "ablated"
    ]
    for judge, receipts in results.items():
        sessions = {name: row.get("batchSession", row["session"]) for name, row in receipts.items()}
        viewed = defaultdict(set)
        for name, session in sessions.items():
            viewed[session].add(name)
        if judge == "gemini-neon-high":
            # Retained batch verdicts saw the original batch, even when a
            # sibling packet's receipt has since been replaced.
            for _, session, _, names in gemini_hub_batches():
                if session in viewed:
                    viewed[session].update(names)
        exposures = defaultdict(set)
        for session, packets in viewed.items():
            for name in packets:
                exposures[session].update(shown_in_packet[name])
        for name, row_id, removed in controls:
            if name not in sessions:
                continue
            session = sessions[name]
            if removed in exposures[session]:
                leaked = sorted(other for other in viewed[session] if removed in shown_in_packet[other])
                raise ValueError(
                    f"Session-level ablation exposure: {judge} session {session}, "
                    f"control {name}:{row_id}, removed target {removed} in {', '.join(leaked)}"
                )


def verify_answer_sessions(key: dict, results: dict) -> None:
    answer_files = {path.name for path in (HERE / "answers").glob("*.jsonl")}
    if unexpected := answer_files - {f"{judge}.jsonl" for judge in JUDGES}:
        raise ValueError(f"Unknown judge answer files: {sorted(unexpected)}")
    verify_session_ablation_exposure(key, results)


def verify(*, unpinned: bool = False) -> dict:
    key = strict_json((HERE / "key.json").read_bytes())
    payloads = {
        name: (HERE / name).read_bytes()
        for name in ("crosswalk-bundle-v2.json", "admitted-v2.tsv", "deferred-entities.tsv")
    }
    if not unpinned:
        for name, pin in (
            ("crosswalk-bundle-v2.json", BUNDLE_SHA256),
            ("admitted-v2.tsv", ADMITTED_SHA256),
            ("deferred-entities.tsv", DEFERRED_SHA256),
        ):
            if sha256_digest(payloads[name]) != pin:
                raise ValueError(f"Civic spine {name} differs from its external SHA-256 pin")

    verify_inventory(key)
    actual = strict_json(payloads["crosswalk-bundle-v2.json"])
    results = input_answers(key)
    verify_answer_sessions(key, results)
    bundle, controls, admitted, withheld = review(
        key, results, deferred_sha256=sha256_digest(payloads["deferred-entities.tsv"])
    )
    if actual.get("answersCanonicalSha256") != bundle["answersCanonicalSha256"]:
        raise ValueError("Civic spine answer artifacts differ from the bundle SHA-256 pins")
    verify_graph(actual["candidates"])
    if (
        actual != bundle
        or strict_json((HERE / "controls-v2.json").read_bytes()) != controls
        or payloads["admitted-v2.tsv"] != admitted
        or (HERE / "disagreements-v2.tsv").read_bytes() != withheld
    ):
        raise ValueError("Folded outputs differ from the pinned packet and judge evidence")
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-blocked", action="store_true", help="verify a held run without granting admission")
    parser.add_argument("--unpinned", action="store_true", help="verify a fresh bundle before setting external pins")
    options = parser.parse_args()
    bundle = verify(unpinned=options.unpinned)
    print(
        f"Verified source authority, packet coverage, session ablation exposure, and controls. Release {bundle['status']}."
    )
    graph = bundle["graphGate"]
    print(f"Graph gate {graph['status']}. {graph.get('error', '')}".rstrip())
    if bundle["status"] != "passed" and not options.allow_blocked:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
