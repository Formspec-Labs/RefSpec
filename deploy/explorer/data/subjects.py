"""Read the Library of Congress heading that reviewers matched to each Federal Register topic."""

from cfr import read_rows
from read import GROUPS, ROOT

MATCHES = ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26/matches.tsv"
VERIFIED = MATCHES.with_name("verified-headings.tsv")
REVIEWED = "2026-12-26"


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


def read_subjects(records, sources):
    """Link each topic to its headings. A match whose record is gone, or has another name now, stops the build."""
    if not any(key.startswith("lcsh/") for key in records.keys):
        return  # Built --without lcsh.
    source = sources[("review", "RefSpec, blind", REVIEWED)]
    for match in read_matches():
        ends = []
        for side, list_ in (("topic", "fr-topic"), ("heading", "lcsh")):
            row = records.at(f"{list_}/{match[side]}")
            if row is None or row["label"] != match[f"{side}_name"]:
                raise SystemExit(
                    f"{list_}/{match[side]} is no longer {match[f'{side}_name']!r}. Review the match again."
                )
            ends.append(records.keys[f"{list_}/{match[side]}"])
        out, back = GROUPS[f"core#{match['relation']}"]
        records.edges.append((*ends, out, back, source))
