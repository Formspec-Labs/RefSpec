"""Reopen pinned source releases and build deterministic blind packets offline."""

from __future__ import annotations

import csv
import gzip
import heapq
import json
import math
import os
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from string import ascii_lowercase

from refspec.atlas.agency_projection import build_agency_registry_view
from refspec.atlas.v3_registry_alignments_lcsh import (
    LCSH_BULK_FILENAME,
    LCSH_BULK_SHA256,
    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
)
from refspec.atlas.v3_registry_codes import load_registry_code_releases
from refspec.atlas.v3_registry_large import FEDERAL_REGISTER_TOPICS_SHA256, load_federal_register_topics_release
from refspec.atlas.v3_registry_rosters import load_agency_roster_refresh, load_registry_roster_releases
from refspec.registry.gao_published_topics import GAO_SCIENCE_AND_TECHNOLOGY_2026_09_01, GAO_TOPICS_2026_08_15
from refspec.registry.infrastructure.artifact_serialization import sha256_digest
from refspec.registry.infrastructure.source_concept_release import SourceConceptReleaseView
from refspec.registry.lda_controlled_codes import LDA_GENERAL_ISSUE_CODES_2026_07_30
from tools.analyze_agency_roster_identifiers import load_five_agency_rosters
from tools.build_agency_registry_view import build_release

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CRS_ROOT = ROOT / "research/evidence/crs-source-concept-releases-2026-08-04"
CRS_PINS = {
    "policy-areas": "sha256:b5966cb93cc1a28cc87ea914538f9c2f3da0b44fb37f66385170b56954dabeb8",
    "legislative-entities": "sha256:aa80aaf0495a5e74a5194374cac05075fe8bcc0f0046261853293521544959fd",
}
GAO_KEY = "gao-published-topics-capture-subset-2026-09-01"
LDA_KEY = "lda-general-issue-codes"
AGENCY_VIEW_DIGEST = "sha256:8cc4bcb9f64c711b4af3f0b20635f9646a918c6a51196244eda3ff6c6172a254"
BASE = "http://id.loc.gov/authorities/subjects/"
HUB_COUNTS = {"crs-policy-area": 32, "gao-topic": 31, "lda-general-issue-code": 79}
DEFERRED_FIELDS = ("id", "label", "category", "sourceObservation", "reason")
GEO = "geographic_entity_not_agency"
CONGRESS = "congressional_entity_not_executive_agency"
INTERNATIONAL = "international_org_not_us_agency"
BLUEPRINT_PARTITION = {GEO: 301, CONGRESS: 45, INTERNATIONAL: 8, "eligible": 124}
REQUESTED_PARTITION = {GEO: 301, CONGRESS: 52, INTERNATIONAL: 3, "eligible": 122}
CONGRESSIONAL_OFFICES = {
    "Architect of the Capitol",
    "Congressional Budget Office (CBO)",
    "Congressional Research Service (CRS)",
    "Government Accountability Office (GAO)",
    "Government Publishing Office (GPO)",
    "Library of Congress",
    "Medicare Payment Advisory Commission",
}
INTERNATIONAL_ORGS = {"European Union", "Organization of American States", "United Nations"}

TOKEN = re.compile(r"[^\W_]+")
STOP_WORDS = {"a", "an", "and", "for", "from", "in", "of", "on", "or", "the", "to", "united", "states", "us"}
SYNONYMS = {
    word: group[0]
    for group in (
        ("agriculture", "agricultural", "farming"),
        ("defense", "defence", "military"),
        ("employment", "labor", "labour"),
        ("environment", "environmental"),
        ("finance", "financial"),
        ("healthcare", "health-care"),
        ("science", "scientific"),
        ("transport", "transportation"),
    )
    for word in group
}


@dataclass(frozen=True)
class Term:
    id: str
    label: str
    release: str
    alternate: tuple[str, ...] = ()
    definition: str = ""
    category: str = ""
    source: str = ""
    scope_notes: tuple[str, ...] = ()

    def blind(self) -> dict:
        result = {"label": self.label}
        if self.alternate:
            result["alternate"] = self.alternate
        if self.definition:
            result["definition"] = self.definition
        if self.scope_notes:
            result["scopeNote"] = self.scope_notes
        return result

    def endpoint(self, scheme: str) -> dict:
        return {"scheme": scheme, "id": self.id, "label": self.label, "release": self.release}


def source_root() -> Path:
    return Path(os.environ.get("CIVIC_SPINE_SOURCE_ROOT", ROOT / "output/registry-real-data-sources"))


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def crs_terms(name: str) -> list[Term]:
    view = SourceConceptReleaseView.open(
        CRS_ROOT / name / "bundle-manifest.json", expected_manifest_digest=CRS_PINS[name]
    )
    observations = {row["id"]: row for row in view.source_bundle.observations}
    terms = []
    for concept in view.concepts:
        row = observations[concept["sourceObservation"]]
        iri = concept["id"]
        if concept["identityKind"] == "refspecSourceScoped":
            namespace = {
                "http://id.loc.gov/vocabulary/subjectSchemes/cgpa": "loc-cgpa",
                "http://id.loc.gov/vocabulary/subjectSchemes/lst": "loc-lst",
            }[concept["sourceScheme"]]
            iri = f"urn:ref:source-concept:v2:{namespace}:" + concept["localRecordId"].removeprefix("urn:uuid:")
        elif concept["identityKind"] != "publisherConceptIri":
            raise ValueError(f"Unexpected CRS identity: {iri}")
        labels = [label["value"] for label in row["labels"] if label["language"] == "en"]
        preferred = next(
            label["value"] for label in row["labels"] if (label["language"], label["role"]) == ("en", "preferred")
        )
        terms.append(
            Term(
                iri,
                preferred,
                view.release_id + ":atlas-3",
                tuple(label for label in labels if label != preferred),
                definition=row["definition"] if name == "policy-areas" else "",
                category=row["category"],
                source=row["id"],
            )
        )
    return terms


def registry_terms(release) -> list[Term]:
    return [
        Term(
            row.iri,
            next(label.value for label in row.labels if label.role == "preferred"),
            release.atlas_release_iri,
            tuple(dict.fromkeys(label.value for label in row.labels if label.role in {"alternate", "hidden"})),
            row.definition or "",
        )
        for row in release.resources
    ]


def agency_terms() -> tuple[list[Term], str]:
    roster_root = Path(os.environ.get("CIVIC_SPINE_ROSTER_ROOT", ROOT))
    rosters = (*load_five_agency_rosters(roster_root), *load_agency_roster_refresh(ROOT))
    view = build_agency_registry_view(build_release(rosters, schema_version="1.9"))
    if view.digest != AGENCY_VIEW_DIGEST:
        raise ValueError("Agency Registry View 1.9 content differs from the pin")
    # A bridge is evidence for named roster endpoints. It does not mint a new agency IRI.
    # For IDs shared across captures, take the current roster last.
    roster_terms = {term.id: term for release in rosters for term in registry_terms(release)}
    aliases = defaultdict(set)
    endpoints = set()
    for row in view.bridges:
        subject, target = row["subject"], row["object"]
        endpoints.update((subject, target))
        if row["relation"].endswith("#sameEntityAs"):
            aliases[target].add(roster_terms[subject].label)
            aliases[subject].add(roster_terms[target].label)
    for row in view.aliases or ():
        if row["target"]:
            endpoints.add(row["target"])
            aliases[row["target"]].add(row["name_key"])
    for row in view.events:
        endpoints.update((*row["originals"], row["result"]))
        # Successors and predecessors keep separate identities.
    terms = []
    for iri in sorted(endpoints):
        term = roster_terms[iri]
        names = {*term.alternate, *aliases[iri]} - {term.label}
        terms.append(Term(iri, term.label, term.release, tuple(sorted(names))))
    return terms, view.digest


def input_pins(agency_digest: str) -> dict:
    return {
        "crs": CRS_PINS,
        "agencyView1.9": agency_digest,
        "fr-topic": FEDERAL_REGISTER_TOPICS_SHA256,
        "gao-browse": GAO_TOPICS_2026_08_15.expected_sha256,
        "gao-science-and-technology": GAO_SCIENCE_AND_TECHNOLOGY_2026_09_01.expected_sha256,
        "lda-general-issue-code": LDA_GENERAL_ISSUE_CODES_2026_07_30.expected_sha256,
        "lcsh": LCSH_BULK_SHA256,
    }


def load_tables() -> tuple[dict[str, list[Term]], str]:
    (gao,) = load_registry_roster_releases(ROOT, only_keys={GAO_KEY})
    (lda,) = load_registry_code_releases(ROOT, only_keys={LDA_KEY})
    fr = load_federal_register_topics_release(source_root() / "federal-register-topics-zyte.json")
    agencies, agency_digest = agency_terms()
    tables = {
        "crs-policy-area": crs_terms("policy-areas"),
        "gao-topic": registry_terms(gao),
        "lda-general-issue-code": registry_terms(lda),
        "crs-entity": crs_terms("legislative-entities"),
        "fr-topic": registry_terms(fr),
        "agency": agencies,
    }
    observed = {scheme: len(tables[scheme]) for scheme in HUB_COUNTS}
    if observed != HUB_COUNTS or len(tables["fr-topic"]) != 1044:
        raise ValueError(f"Unexpected vocabulary sizes: {observed}")
    return tables, agency_digest


def entity_partition(terms: list[Term]) -> tuple[list[Term], list[dict], dict[str, int]]:
    eligible, deferred = [], []
    if Counter(term.category for term in terms) != {"organizationName": 177, "geographicEntity": 301}:
        raise ValueError("Unexpected CRS entity categories")
    for term in sorted(terms, key=lambda item: (item.category, item.label)):
        if term.category == "geographicEntity":
            reason = GEO
        elif term.label.startswith(("House ", "Joint ", "Senate ")) or term.label in CONGRESSIONAL_OFFICES:
            reason = CONGRESS
        elif term.label in INTERNATIONAL_ORGS:
            reason = INTERNATIONAL
        else:
            eligible.append(term)
            continue
        deferred.append(
            dict(zip(DEFERRED_FIELDS, (term.id, term.label, term.category, term.source, reason), strict=True))
        )
    counts = {**Counter(row["reason"] for row in deferred), "eligible": len(eligible)}
    return eligible, deferred, counts


def lcsh_heading(node: dict) -> bool:
    memberships = node.get("madsrdf:isMemberOfMADSCollection", [])
    if isinstance(memberships, dict):
        memberships = [memberships]
    collections = {member["@id"].removeprefix(BASE) for member in memberships}
    types = node.get("@type", [])
    if isinstance(types, str):
        types = [types]
    return (
        node.get("@id", "").startswith(BASE)
        and "madsrdf:Authority" in types
        and "madsrdf:DeprecatedAuthority" not in types
        and node.get("bflc:marcKey", "")[:3] in {"150", "151"}
        and "collection_LCSHAuthorizedHeadings" in collections
        and not collections & {"collection_Subdivisions", "collection_UntracedReference"}
        and bool(node.get("madsrdf:authoritativeLabel", {}).get("@value"))
    )


def lcsh_graphs(path: Path):
    with path.open("rb") as stream:
        if "sha256:" + file_digest(stream, "sha256").hexdigest() != LCSH_BULK_SHA256:
            raise ValueError("LCSH source digest differs from the pinned edition")
        stream.seek(0)
        with gzip.GzipFile(fileobj=stream) as source:
            for line, raw in enumerate(source, 1):
                yield line, json.loads(raw)["@graph"]


def lcsh_scope_notes(node: dict) -> tuple[str, ...]:
    notes = []
    for field in ("madsrdf:hasScopeNote", "skos:scopeNote", "madsrdf:note"):
        values = node.get(field, [])
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, dict):
                lang = value.get("@language", "en")
                if lang.split("-")[0].lower() != "en":
                    continue
                value = value.get("@value")
            if (
                isinstance(value, str)
                and value.strip()
                and not value.lstrip().casefold().startswith(("use as a", "use under"))
            ):
                notes.append(value)
    return tuple(dict.fromkeys(notes))


def lcsh_terms(path: Path):
    for _, graph in lcsh_graphs(path):
        for node in graph:
            if lcsh_heading(node):
                label = node["madsrdf:authoritativeLabel"]["@value"]
                # Variant labels on this authority's own raw graph. No hierarchy or references.
                variants = node.get("madsrdf:hasVariant", [])
                if isinstance(variants, dict):
                    variants = [variants]
                variant_ids = {variant["@id"] for variant in variants}
                alternate = {
                    variant["madsrdf:variantLabel"]["@value"]
                    for variant in graph
                    if variant.get("@id") in variant_ids and "madsrdf:variantLabel" in variant
                }
                yield Term(
                    node["@id"],
                    label,
                    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
                    tuple(sorted(alternate - {label})),
                    scope_notes=lcsh_scope_notes(node),
                )


def words(text: str) -> list[str]:
    return [SYNONYMS.get(word, word) for word in TOKEN.findall(text.casefold()) if word not in STOP_WORDS]


def shortlist(sources: list[Term], targets, limit: int) -> dict[str, list[Term]]:
    """Index only query tokens. Rank matching postings with BM25 and an exact-name bonus."""
    queries = {source.id: set(words(source.label)) for source in sources}
    wanted = set().union(*queries.values())
    postings = defaultdict(list)
    fallback = []
    length_sum = count = 0
    for target in targets:
        count += 1
        tokens = Counter(words(" ".join((target.label, *target.alternate))))
        length = sum(tokens.values())
        length_sum += length
        if len(fallback) < limit:
            fallback.append(target)
        for token in wanted & tokens.keys():
            postings[token].append((target, tokens[token], length))
    if count < limit:
        raise ValueError("Target vocabulary is too small")
    average = length_sum / count
    result = {}
    for source in sources:
        scores = defaultdict(float)
        literal = source.label.casefold()
        for token in sorted(queries[source.id]):
            matches = postings[token]
            idf = math.log1p((count - len(matches) + 0.5) / (len(matches) + 0.5))
            for target, frequency, length in matches:
                scores[target] += idf * 2.2 * frequency / (frequency + 1.2 * (0.25 + 0.75 * length / average))
        ordered = heapq.nsmallest(
            limit,
            scores,
            key=lambda target: (
                literal not in {name.casefold() for name in (target.label, *target.alternate)},
                -scores[target],
                target.id,
            ),
        )
        found = set(ordered)
        result[source.id] = (ordered + [target for target in fallback if target not in found])[:limit]
    return result


# Each retained pair has a publisher label that warrants a directional match.
# These spellings deliberately refer to the original labels, before shuffling.
ABLATION = (
    ("crs-policy-area", "Animals", "lcsh", "Laboratory animals"),
    ("crs-policy-area", "Education", "fr-topic", "Vocational education"),
    ("crs-policy-area", "Energy", "fr-topic", "Solar energy"),
    ("crs-policy-area", "Environmental Protection", "lcsh", "Environmental protection--United States"),
    ("crs-policy-area", "Health", "fr-topic", "Dental health"),
    ("crs-policy-area", "Law", "fr-topic", "Military law"),
    ("crs-policy-area", "Taxation", "lcsh", "Local taxation"),
    ("crs-policy-area", "Water Resources Development", "lcsh", "Water resources development--United States"),
    ("lda-general-issue-code", "Agriculture", "lcsh", "Hill farming"),
    ("lda-general-issue-code", "Housing", "fr-topic", "Public housing"),
    ("lda-general-issue-code", "Insurance", "fr-topic", "Crop insurance"),
    ("lda-general-issue-code", "Railroads", "lcsh", "Rack-railroads"),
    ("lda-general-issue-code", "Religion", "lcsh", "United States--Religion"),
    ("lda-general-issue-code", "Tobacco", "lcsh", "Smokeless tobacco"),
    ("lda-general-issue-code", "Torts", "lcsh", "Torts--United States"),
    ("lda-general-issue-code", "Transportation", "fr-topic", "Intermodal transportation"),
)

WRONG_BUREAUS = (
    ("Department of Agriculture", "Food and Nutrition Service"),
    ("Department of Commerce", "Bureau of Economic Analysis, Department of Commerce"),
    ("Department of Defense", "U.S. SPECIAL OPERATIONS COMMAND (USSOCOM)"),
    ("Department of Education", "National Assessment Governing Board"),
    ("Department of the Interior", "Ocean Energy Management Bureau"),
    ("Department of Health and Human Services", "Centers for Medicare & Medicaid Services"),
    ("Department of Homeland Security", "U.S. Customs and Border Protection"),
    ("Department of Transportation", "Pipeline and Hazardous Materials Safety Administration"),
    ("Department of Veterans Affairs", "VETERANS BENEFITS ADMINISTRATION"),
    ("Department of the Treasury", "Bureau of the Fiscal Service"),
)

BRIEF = """Judge each candidate pair independently for search use. The source is the first
term and the target is the lettered candidate in the second vocabulary.
Use exactly one verdict per target.
- same: the concepts are interchangeable for indexing and identity is safe.
- near_same: substitution is safe in both directions, with identity unclaimed.
- target_is_broader: the target concept strictly contains the source concept.
- target_is_narrower: the source concept strictly contains the target concept.
- related: relevant association without substitution or strict containment.
- unrelated: no useful relation.
- insufficient_evidence: the supplied labels and definitions do not settle it.

Read the provided labels and definitions as vocabulary evidence. A shared word,
jurisdiction or field alone does not show equivalence. For organizations,
part-of, oversight, successor, and sibling relationships are not concept
containment or identity. For the agency track only, a congressional office
cannot be identified with an executive agency. A parent department cannot
stand for its bureau. Multiple candidates may have useful relations and a
row can have none. Decide each pair even when the list contains no good match.
Use only the supplied brief and packet. Do not use tools or other sources.

Return only a JSON object keyed by row ID. Each value is an array of full
verdict strings in letter order (a, b, c, …). Include each row and each
candidate exactly once. Do not include explanations or Markdown.
"""


def named(terms, label):
    return next(term for term in terms if term.label == label)


def negative_pair(rng, sources, targets, rank, limit):
    for _ in range(1000):
        scheme, source = rng.choice(sources)
        target = rng.choice(targets)
        if target not in rank[source.id][:limit] and not set(words(source.label)).intersection(
            words(" ".join((target.label, *target.alternate)))
        ):
            return (scheme, source), target
    raise ValueError("Could not sample a lexically disjoint control outside the shortlist")


def ablation_exposure(batch):
    removed = {key.get("control", {}).get("removed") for _, key in batch} - {None}
    return sum(target["id"] in removed for _, key in batch for target in key["candidates"].values())


def separate_ablations(batches: list[list[tuple[dict, dict]]]) -> None:
    """Move ablated rows between packets so their removed targets stay outside."""

    proposed = [
        (batch, position)
        for batch in batches
        for position, (_, key) in enumerate(batch)
        if key.get("control", {}).get("kind") == "ablated"
    ]
    for batch, position in proposed:
        if batch[position][1].get("control", {}).get("kind") != "ablated":
            continue
        before = ablation_exposure(batch)
        if not before:
            continue
        for peer in batches:
            if peer is batch:
                continue
            peer_before = ablation_exposure(peer)
            for index, (_, key) in enumerate(peer):
                if key.get("control", {}).get("kind") == "ablated":
                    continue
                batch[position], peer[index] = peer[index], batch[position]
                if ablation_exposure(batch) + ablation_exposure(peer) < before + peer_before:
                    break
                batch[position], peer[index] = peer[index], batch[position]
            else:
                continue
            break
    if any(map(ablation_exposure, batches)):
        raise ValueError("An ablated target is visible elsewhere in its packet")


def distribute_crs_context(batches):
    """Give every hub packet at least one corrected CRS definition."""

    def is_crs(row):
        return row[1]["source"]["scheme"] == "crs-policy-area"

    for batch in batches:
        if any(map(is_crs, batch)):
            continue
        for peer in batches:
            if sum(map(is_crs, peer)) < 2:
                continue
            for index, row in enumerate(peer):
                if not is_crs(row) or "control" in row[1]:
                    continue
                batch[0], peer[index] = peer[index], batch[0]
                if not (ablation_exposure(batch) or ablation_exposure(peer)):
                    break
                batch[0], peer[index] = peer[index], batch[0]
            else:
                continue
            break
        else:
            raise ValueError("Could not distribute the CRS definitions across the hub packets")


def build(output: Path = HERE, *, inventories=None) -> dict:
    tables, agency_digest = load_tables() if inventories is None else inventories
    agencies = tables["agency"]
    eligible, deferred, partition = entity_partition(tables["crs-entity"])
    with (output / "deferred-entities.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=DEFERRED_FIELDS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(deferred)
    hubs = [(scheme, term) for scheme in HUB_COUNTS for term in tables[scheme]]
    orgs = [("crs-entity", term) for term in eligible]
    target_tables = {
        "fr-topic": tables["fr-topic"],
        "lcsh": lcsh_terms(source_root() / LCSH_BULK_FILENAME),
        "agency": agencies,
    }
    ranks = {
        scheme: shortlist([term for _, term in sources], target_tables[scheme], limit)
        for scheme, sources, limit in (("fr-topic", hubs, 8), ("lcsh", hubs, 11), ("agency", orgs, 8))
    }
    lists = {"fr-topic": [], "lcsh": [], "agency": []}
    seen = Counter()

    def add(source, target_scheme, candidates, *, control=None, planted=None, removed=None):
        source_scheme, term = source
        shown = list(candidates)
        rng.shuffle(shown)
        letters = dict(zip(ascii_lowercase[: len(shown)], shown, strict=True))
        blind = {"source": term.blind(), "candidates": {letter: item.blind() for letter, item in letters.items()}}
        key = {
            "source": term.endpoint(source_scheme),
            "candidates": {letter: item.endpoint(target_scheme) for letter, item in letters.items()},
        }
        if control:
            key["control"] = {
                "kind": control,
                "letter": next(letter for letter, item in letters.items() if item == planted),
            }
            if removed is not None:
                key["control"]["removed"] = removed.id
            seen[control] += 1
        lists[target_scheme].append((blind, key))

    rng = random.Random("civic-hub-policy-spine-2026-12")
    for target_scheme, sources, limit in (("fr-topic", hubs, 8), ("lcsh", hubs, 10), ("agency", orgs, 8)):
        rank = ranks[target_scheme]
        for source in sources:
            add(source, target_scheme, rank[source[1].id][:limit])
        for foreign in (False, True) if target_scheme != "agency" else (False,):
            if foreign:
                targets = list(dict.fromkeys(item for candidates in rank.values() for item in candidates[:limit]))
            elif target_scheme == "lcsh":
                targets = list(dict.fromkeys(candidates[-1] for candidates in rank.values()))
            else:
                targets = target_tables[target_scheme]
            for _ in range(10 if target_scheme == "agency" else 8):
                source, target = negative_pair(rng, sources, targets, rank, limit)
                kind = "foreign" if foreign else ("org_random" if target_scheme == "agency" else "hub_random")
                add(source, target_scheme, (*rank[source[1].id][: limit - 1], target), control=kind, planted=target)

    for scheme, label, target_scheme, narrower in ABLATION:
        term = named(tables[scheme], label)
        width = 10 if target_scheme == "lcsh" else 8
        best, *alternatives = ranks[target_scheme][term.id]
        if len(alternatives) < width:
            alternatives.append(
                next(item for item in tables[target_scheme] if item != best and item not in alternatives)
            )
        kept = alternatives[:width]
        target = named(kept, narrower)
        add((scheme, term), target_scheme, kept, control="ablated", planted=target, removed=best)

    for label, decoy in WRONG_BUREAUS:
        term = named(eligible, label)
        target = named(agencies, decoy)
        choices = [item for item in ranks["agency"][term.id] if item != target][:7]
        add(("crs-entity", term), "agency", (*choices, target), control="wrong_bureau", planted=target)

    committees = [
        term
        for term in tables["crs-entity"]
        if term.category == "organizationName" and term.label.startswith(("House ", "Senate ", "Joint "))
    ]
    congress = shortlist(committees, agencies, 8)
    for term in rng.sample(committees, 10):
        candidates = congress[term.id]
        add(("crs-entity", term), "agency", candidates, control="congress", planted=candidates[0])

    (output / "blind").mkdir(exist_ok=True)
    brief = output / "blind" / "brief.txt"
    brief.write_text(BRIEF, encoding="utf-8")
    packet_keys = {}
    for target_scheme, rows in lists.items():
        rng.shuffle(rows)
        batches = [rows[offset : offset + 16] for offset in range(0, len(rows), 16)]
        if target_scheme != "agency":
            separate_ablations(batches)
            distribute_crs_context(batches)
        for index, batch in enumerate(batches, 1):
            name = f"{target_scheme}-{index:02d}.json"
            packet = output / "blind" / name
            scheme_names = {
                "fr-topic": "Federal Register Topics",
                "lcsh": "Library of Congress Subject Headings",
                "agency": "RefSpec Agency Registry",
            }
            source_names = {
                "crs-policy-area": "CRS Policy Areas",
                "gao-topic": "GAO Topics",
                "lda-general-issue-code": "LDA General Issue Codes",
                "crs-entity": "CRS organization names",
            }
            blind_rows, keyed_rows = {}, {}
            for i, (blind, key) in enumerate(batch, 1):
                row = f"r{i:02d}"
                blind_rows[row] = {**blind, "sourceVocabulary": source_names[key["source"]["scheme"]]}
                keyed_rows[row] = key
            write_json(packet, {"targetVocabulary": scheme_names[target_scheme], "rows": blind_rows})
            packet_keys[name] = {"sha256": sha256_digest(packet.read_bytes()), "rows": keyed_rows}
    key = {
        "schemaVersion": "2.0",
        "briefSha256": sha256_digest(brief.read_bytes()),
        "packets": packet_keys,
        "inputs": input_pins(agency_digest),
        "scope": partition,
        "requestedScope": BLUEPRINT_PARTITION,
    }
    write_json(output / "key.json", key)
    return key


if __name__ == "__main__":
    build()
