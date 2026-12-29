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


def checked(records, index, key, label, lists):
    if index is None or records.rows[index]["list"] not in lists or records.rows[index]["label"] != label:
        raise SystemExit(f"{key} is no longer {label!r} in {', '.join(lists)}. Review the match again.")
    return index


def read_subjects(records, sources):
    """Add links only after both endpoints of every match pass their label and list checks."""
    if not records.rows:
        return
    links = []

    def link(match, target, locator, label, lists, source):
        topic = f"fr-topic/{match['topic']}"
        here = checked(records, records.keys.get(topic), topic, match["topic_name"], ("fr-topic",))
        there = checked(records, target, locator, label, lists)
        out, back = GROUPS[f"core#{match['relation']}"]
        links.append((here, there, out, back, sources[source]))

    if any(key.startswith("lcsh/") for key in records.keys):
        for match in read_matches():
            key = f"lcsh/{match['heading']}"
            source = FOLLOWUP if match["agreed"] == "followup" else ("review", "RefSpec, blind", REVIEWED)
            link(match, records.keys.get(key), key, match["heading_name"], ("lcsh",), source)

    for path, lists in ((AGENCY_MATCHES, ("agency",)), (PLACE_MATCHES, ("eurovoc", "mesh"))):
        for match in read_rows(path):
            iri = match["target_iri"]
            if match["relation"] not in {"exactMatch", "closeMatch"}:
                raise SystemExit(f"Invalid relation {match['relation']!r} for {iri} in {path.name}")
            link(match, records.ids.get(iri), iri, match["target_name"], lists, FOLLOWUP)
    records.edges.extend(links)
