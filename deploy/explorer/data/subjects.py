"""Read reviewed links from Federal Register topics to headings, agencies and places."""

from cfr import read_rows
from read import GROUPS, ROOT

MATCHES = ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26/matches.tsv"
VERIFIED = MATCHES.with_name("verified-headings.tsv")
ENTITY_REVIEW = ROOT / "research/evidence/fr-topic-entity-links-2026-12-28"
AGENCY_MATCHES = ENTITY_REVIEW / "agency-matches.tsv"
PLACE_MATCHES = ENTITY_REVIEW / "place-matches.tsv"
REVIEWED = "2026-12-26"
FOLLOWUP = ("review", "RefSpec", "2026-12-28")


def read_matches(path=None):
    """Only admit IDs checked against the source collections by verify_headings.py."""
    headings = {row["heading"] for row in read_rows(VERIFIED) if row["marc"] in {"150", "151"}}
    matches = read_rows(path or MATCHES)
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
    """Add links only after both endpoints of every match pass their label and list checks."""
    present = {row["list"] for row in records.rows}
    if "fr-topic" not in present:
        return
    links = []

    def link(match, target, locator, label, list_, source):
        topic = f"fr-topic/{match['topic']}"
        here = checked(records, records.keys.get(topic), topic, match["topic_name"], "fr-topic")
        there = checked(records, target, locator, label, list_)
        out, back = GROUPS[f"core#{match['relation']}"]
        links.append((here, there, out, back, sources[source]))

    if "lcsh" in present:
        for match in read_matches():
            key = f"lcsh/{match['heading']}"
            source = FOLLOWUP if match["agreed"] == "followup" else ("review", "RefSpec, blind", REVIEWED)
            link(match, records.keys.get(key), key, match["heading_name"], "lcsh", source)

    for path, by_prefix in (
        (AGENCY_MATCHES, {"urn:ref:federal-register-agency:": "agency"}),
        (PLACE_MATCHES, {"http://eurovoc.europa.eu/": "eurovoc", "https://id.nlm.nih.gov/mesh/": "mesh"}),
    ):
        if present.isdisjoint(by_prefix.values()):
            continue
        for match in read_rows(path):
            iri = match["target_iri"]
            list_ = next((slug for prefix, slug in by_prefix.items() if iri.startswith(prefix)), None)
            if list_ is None:
                raise SystemExit(f"Unknown target list for {iri} in {path.name}. Review the match again.")
            if list_ not in present:
                continue
            if match["relation"] not in {"exactMatch", "closeMatch"}:
                raise SystemExit(f"Invalid relation {match['relation']!r} for {iri} in {path.name}")
            link(match, records.ids.get(iri), iri, match["target_name"], list_, FOLLOWUP)
    records.edges.extend(links)
