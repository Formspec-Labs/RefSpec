"""Read the Library of Congress heading that reviewers matched to each Federal Register topic."""

from csv import DictReader

from read import GROUPS, ROOT

MATCHES = ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26/matches.tsv"
REVIEWED = "2026-12-26"


def read_matches(path=MATCHES):
    with path.open(newline="") as file:
        return list(DictReader(file, delimiter="\t"))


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
