"""Read reviewed links from Federal Register topics to headings, agencies and places."""

from refspec.civic.cfr import REPO_ROOT, read_rows
from refspec.civic.records import GROUPS

MATCHES = REPO_ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26/matches.tsv"
VERIFIED = MATCHES.with_name("verified-headings.tsv")
ENTITY_REVIEW = REPO_ROOT / "research/evidence/fr-topic-entity-links-2026-12-28"
AGENCY_MATCHES = ENTITY_REVIEW / "agency-matches.tsv"
PLACE_MATCHES = ENTITY_REVIEW / "place-matches.tsv"
REVIEWED = "2026-12-26"
FOLLOWUP = ("review", "RefSpec", "2026-12-28")
ENTITY_RELATIONS = {"exactMatch", "closeMatch"}
HEADING_RELATIONS = ENTITY_RELATIONS | {"narrowMatch", "broadMatch"}


def _read_review(path, target_column, relations):
    rows = read_rows(path)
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
    """Only admit IDs checked against the source collections by verify_headings.py."""
    headings = {row["heading"] for row in read_rows(VERIFIED) if row["marc"] in {"150", "151"}}
    matches = _read_review(path or MATCHES, "heading", HEADING_RELATIONS)
    for match in matches:
        if match["heading"] not in headings:
            raise SystemExit(
                f"Unverified LCSH heading {match['heading']}. Check membership in collection_LCSHAuthorizedHeadings."
            )
    return matches


def checked(records, index, key, label, list_):
    if index is None or records.rows[index]["list"] != list_ or records.rows[index]["label"] != label:
        raise SystemExit(f"{key} is no longer {label!r} in {list_}. Review the match again.")
    return index


def read_subjects(records, sources):
    """Check all three reviews and add links only between lists in this build."""
    present = {row["list"] for row in records.rows}
    links = []

    def link(match, target, locator, label, list_, source):
        if "fr-topic" not in present or list_ not in present:
            return
        topic = f"fr-topic/{match['topic']}"
        here = checked(records, records.keys.get(topic), topic, match["topic_name"], "fr-topic")
        there = checked(records, target, locator, label, list_)
        out, back = GROUPS[f"core#{match['relation']}"]
        links.append((here, there, out, back, sources[source]))

    heading_topics = set()
    for match in read_matches():
        heading_topics.add(match["topic"])
        key = f"lcsh/{match['heading']}"
        source = FOLLOWUP if match["agreed"] == "followup" else ("review", "RefSpec, blind", REVIEWED)
        link(match, records.keys.get(key), key, match["heading_name"], "lcsh", source)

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
            link(match, records.ids.get(iri), iri, match["target_name"], list_, FOLLOWUP)
    records.edges.extend(links)
