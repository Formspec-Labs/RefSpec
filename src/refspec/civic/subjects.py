"""Read reviewed links between civic vocabularies."""

import json
from csv import DictReader
from io import StringIO
from pathlib import Path

from refspec.atlas.v3_registry_alignments_civic import ADMITTED_SHA256 as SPINE_MATCHES_SHA256
from refspec.atlas.v3_registry_alignments_civic import BUNDLE_SHA256 as SPINE_BUNDLE_SHA256
from refspec.atlas.v3_registry_alignments_civic import admitted_row
from refspec.atlas.v3_registry_alignments_subject import fr_heading_valid
from refspec.civic.cfr import REPO_ROOT
from refspec.civic.records import GROUPS
from refspec.registry.infrastructure.artifact_serialization import sha256_digest

MATCHES = REPO_ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26/admitted-v2.tsv"
VERIFIED = MATCHES.with_name("verified-headings.tsv")
HEADING_BUNDLE = MATCHES.with_name("crosswalk-bundle-v2.json")
# The Atlas subject loader pins the bundle, which in turn pins the admitted TSV.
MATCHES_SHA256 = "sha256:ec6bc9e78c9c7a8b2ccc489086cd8ab82cafc466f3bafc96942bc4677524ded7"
HEADING_BUNDLE_SHA256 = "sha256:798f77ab1dc37d8665a6efe4e909a0215d0ebae59c9585a4a3460e31d4804143"
SPINE_MATCHES = REPO_ROOT / "research/evidence/cross-branch-policy-spine-2026-12/admitted-v2.tsv"
SPINE_BUNDLE = SPINE_MATCHES.with_name("crosswalk-bundle-v2.json")
ENTITY_REVIEW = REPO_ROOT / "research/evidence/fr-topic-entity-links-2026-12-28"
AGENCY_MATCHES = ENTITY_REVIEW / "agency-matches.tsv"
PLACE_MATCHES = ENTITY_REVIEW / "place-matches.tsv"
REVIEWED = ("review", "RefSpec, blind cross-model", "2026-12-29")
FOLLOWUP = ("review", "RefSpec", "2026-12-28")
ENTITY_RELATIONS = {"exactMatch", "closeMatch"}
HEADING_RELATIONS = ENTITY_RELATIONS | {"narrowMatch", "broadMatch"}
SPINE_RELATIONS = {f"skos:{relation}" for relation in HEADING_RELATIONS}
SPINE_SOURCES = {
    "crs-policy-area": {"urn:ref:source-concept:v2:loc-cgpa:": "policy-area"},
    "gao-topic": {"urn:ref:gao-topic:": "gao-topic"},
    "lda-general-issue-code": {"urn:ref:source-concept:v2:lda-general-issues:": "lobby-issue"},
    "crs-entity": {"urn:ref:source-concept:v2:loc-lst:": "crs-subject"},
}
AGENCY_TARGETS = {
    "urn:ref:federal-register-agency:": "agency",
    "urn:ref:federal-hierarchy-org:": "sam-org",
    "urn:ref:ecfr-agency:": "ecfr-agency",
    "urn:ref:opm-ehri-agency-subelement:": "opm-agency",
}
SPINE_TARGETS = {
    "fr-topic": {"urn:ref:source-concept:v2:federal-register-api:": "fr-topic"},
    "lcsh": {"http://id.loc.gov/authorities/subjects/": "lcsh"},
    "agency": AGENCY_TARGETS,
}


def _review_bytes(path, pin):
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise SystemExit(f"Cannot read reviewed evidence {path.name}: {error}") from error
    if pin and sha256_digest(raw) != pin:
        raise SystemExit(f"SHA-256 mismatch for reviewed evidence {path.name}")
    return raw


def _review_tsv(path, pin):
    return list(DictReader(StringIO(_review_bytes(path, pin).decode("utf-8")), delimiter="\t"))


def _read_review(path, target_column, relations, *, pin=None):
    rows = _review_tsv(path, pin)
    if not rows:
        raise SystemExit(f"No reviewed matches in {path.name}")
    pairs = set()
    for row in rows:
        topic, target = row["topic"], row[target_column]
        if row["relation"] not in relations:
            raise SystemExit(f"Invalid relation {row['relation']!r} for {target} in {path.name}")
        if (topic, target) in pairs:
            raise SystemExit(f"Duplicate pair in {path.name} for topic {topic} and target {target}")
        pairs.add((topic, target))
    return rows


def read_matches(path=None):
    """Check standalone Library of Congress authority records for the admitted headings."""
    path = MATCHES if path is None else Path(path)
    pinned = path.resolve() == MATCHES.resolve()
    matches = _read_review(path, "heading", HEADING_RELATIONS, pin=MATCHES_SHA256 if pinned else None)
    # The v1 receipt predates 11 headings checked against the bulk MARC capture in v2.
    bundle = json.loads(_review_bytes(HEADING_BUNDLE, HEADING_BUNDLE_SHA256)) if pinned else {}
    verified_pin = bundle["inputs"]["verified-headings.tsv"] if pinned else None
    headings = {row["heading"]: row["marc"] for row in _review_tsv(VERIFIED, verified_pin)}
    authorities = bundle.get("authorities", {})
    for match in matches:
        code = match["heading"]
        authority = authorities.get(code, {})
        if headings.get(code, authority.get("marc")) not in {"150", "151"} or (
            pinned and (not authority or not fr_heading_valid(authority, match["heading_name"]))
        ):
            raise SystemExit(f"Unverified LCSH heading {code}. Check membership in collection_LCSHAuthorizedHeadings.")
    return matches


def _spine_list(endpoint, schemes):
    scheme, iri = endpoint["scheme"], endpoint["id"]
    if scheme not in schemes:
        raise SystemExit(f"Unknown civic spine endpoint scheme {scheme!r}")
    if not isinstance(iri, str) or not iri.strip():
        raise SystemExit(f"Empty civic spine endpoint ID for {scheme}")
    for prefix, slug in schemes[scheme].items():
        if iri.startswith(prefix):
            if not iri[len(prefix) :].strip():
                raise SystemExit(f"Empty local ID for civic spine {scheme}: {iri!r}")
            return slug
    raise SystemExit(f"Invalid civic spine URI prefix for {scheme}: {iri!r}")


def read_civic_spine(matches_path=None, bundle_path=None):
    """Check the admitted pairs against the pinned bundle, which supplies their exact labels."""
    matches_path = SPINE_MATCHES if matches_path is None else Path(matches_path)
    bundle_path = SPINE_BUNDLE if bundle_path is None else Path(bundle_path)
    matches_pin = SPINE_MATCHES_SHA256 if matches_path.resolve() == SPINE_MATCHES.resolve() else None
    bundle_pin = SPINE_BUNDLE_SHA256 if bundle_path.resolve() == SPINE_BUNDLE.resolve() else None
    rows = _review_tsv(matches_path, matches_pin)
    bundle = json.loads(_review_bytes(bundle_path, bundle_pin))
    candidates = [row for row in bundle["candidates"] if row["eligibility"] == "rkaf:searchOnly"]
    if not rows or rows != [admitted_row(candidate) for candidate in candidates]:
        raise SystemExit("Civic spine admitted TSV disagrees with the bundle")

    found, pairs, ids = [], set(), set()
    for row, candidate in zip(rows, candidates, strict=True):
        id_, pair, relation = row["candidate"], (row["source"], row["target"]), row["relation"]
        if not isinstance(id_, str) or not id_.strip():
            raise SystemExit("Empty civic spine candidate ID")
        if id_ in ids or pair in pairs:
            raise SystemExit(f"Duplicate civic spine candidate ID or pair: {id_}")
        if relation not in SPINE_RELATIONS:
            raise SystemExit(f"Invalid civic spine relation {relation!r} for {id_}")
        source, target = candidate["source"], candidate["target"]
        if any(not isinstance(label, str) or not label.strip() for label in (source.get("label"), target.get("label"))):
            raise SystemExit(f"Missing civic spine endpoint label for {id_}")
        source_list = _spine_list(source, SPINE_SOURCES)
        target_list = _spine_list(target, SPINE_TARGETS)
        ids.add(id_)
        pairs.add(pair)
        found.append(
            {
                "candidate_id": id_,
                "source_scheme": source["scheme"],
                "source_resource": source["id"],
                "source_label": source["label"],
                "source_list": source_list,
                "relation": relation.removeprefix("skos:"),
                "target_scheme": target["scheme"],
                "target_resource": target["id"],
                "target_label": target["label"],
                "target_list": target_list,
                "eligibility": row["eligibility"],
            }
        )
    return found


def checked(records, index, key, label, list_):
    if index is None or records.rows[index]["list"] != list_ or records.rows[index]["label"] != label:
        raise SystemExit(f"{key} is no longer {label!r} in {list_}. Review the match again.")
    return index


def read_subjects(records, sources):
    """Check the reviews and add links only between lists in this build."""
    present = {row["list"] for row in records.rows}
    links = []
    pairs = set()

    def link(here, there, relation, source):
        pair = (min(here, there), max(here, there))
        if pair in pairs:
            raise SystemExit(f"Duplicate reviewed link between {records.key(here)} and {records.key(there)}")
        pairs.add(pair)
        out, back = GROUPS[f"core#{relation}"]
        links.append((here, there, out, back, sources[source]))

    def topic_link(match, target, locator, label, list_, source):
        if "fr-topic" not in present or list_ not in present:
            return
        topic = f"fr-topic/{match['topic']}"
        here = checked(records, records.keys.get(topic), topic, match["topic_name"], "fr-topic")
        there = checked(records, target, locator, label, list_)
        link(here, there, match["relation"], source)

    heading_topics = set()
    for match in read_matches():
        heading_topics.add(match["topic"])
        key = f"lcsh/{match['heading']}"
        topic_link(match, records.keys.get(key), key, match["heading_name"], "lcsh", REVIEWED)

    entities = {}
    for path, by_prefix in (
        (AGENCY_MATCHES, {"urn:ref:federal-register-agency:": "agency"}),
        (PLACE_MATCHES, {"http://eurovoc.europa.eu/": "eurovoc", "https://id.nlm.nih.gov/mesh/": "mesh"}),
    ):
        for match in _read_review(path, "target_iri", ENTITY_RELATIONS):
            topic, iri = match["topic"], match["target_iri"]
            list_ = next((slug for prefix, slug in by_prefix.items() if iri.startswith(prefix)), None)
            if list_ is None:
                raise SystemExit(f"Unknown target list for {iri} in {path.name}. Review the match again.")
            if topic in heading_topics:
                raise SystemExit(f"Topic {topic} appears in both {MATCHES.name} and {path.name}")
            if topic in entities:
                raise SystemExit(f"Multiple entities for topic {topic} ({entities[topic]} and {iri} in {path.name})")
            entities[topic] = f"{iri} in {path.name}"
            topic_link(match, records.ids.get(iri), iri, match["target_name"], list_, FOLLOWUP)

    for match in read_civic_spine():
        if match["source_list"] not in present or match["target_list"] not in present:
            continue
        source, target = match["source_resource"], match["target_resource"]
        here = checked(records, records.ids.get(source), source, match["source_label"], match["source_list"])
        there = checked(records, records.ids.get(target), target, match["target_label"], match["target_list"])
        link(here, there, match["relation"], REVIEWED)
    records.edges.extend(links)
