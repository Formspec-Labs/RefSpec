"""Read which agency writes each CFR part, and the laws behind each agency's rules.

The eCFR names the chapters each agency writes, and cfr/parts.tsv names the chapter of each part. Two
blind reviewers matched its agencies to the Federal Register's.
"""

import json
from collections import Counter, defaultdict

from cfr import AGENCIES, LEVELS, in_force
from read import ROOT

EVIDENCE = ROOT / "research/evidence/ecfr-agency-parts-2026-12-26"
REVIEWED = "2026-12-26"
LAWS_SHOWN = 12


def read_references(roster):
    """CFR title -> [(eCFR agency, reference)]."""
    found = defaultdict(list)

    def walk(agency):
        for reference in agency["cfr_references"]:
            found[reference["title"]].append((agency["slug"], reference))
        for child in agency.get("children", []):
            walk(child)

    for agency in roster["agencies"]:
        walk(agency)
    return found


def covers(reference, part):
    """Whether a reference takes in a part. It takes in everything below the level it names."""
    return all((reference.get(level) or part[level]) == part[level] for level in (*LEVELS, "part"))


def read_agencies(parts, references):
    """(CFR title, part) -> the eCFR agencies that write it."""
    return {
        (part["title"], part["part"]): {
            slug for slug, reference in references[int(part["title"])] if covers(reference, part)
        }
        for part in parts
    }


def load():
    """The parts in force, the eCFR agencies' references to them, and the review."""
    review = {r["ecfr"]: r for r in map(json.loads, (EVIDENCE / "review.jsonl").read_text().splitlines())}
    return in_force(), read_references(json.loads(AGENCIES.read_text())), review


def read_writers(records, sources):
    """Rules go on the Federal Register's record of an agency, because that one holds its history and codes.

    The eCFR states which of its agencies writes a part, and the reviewers which agency of the Federal Register that is,
    so such a link names both. An office that the Federal Register does not list keeps its rules on its eCFR record, and the
    agency it belongs to gets them too. So does an agency whose chapter now carries a new name.
    """
    in_force, references, review = load()
    stated = sources[("stated", "Electronic Code of Federal Regulations", max(part["edition"] for part in in_force))]
    checked = sources[("review", "RefSpec, blind", REVIEWED)]
    joined = {frozenset(edge[:2]) for edge in records.edges if edge[2] == "same"}
    homes = {}
    for slug, found in review.items():
        here = records.keys.get(f"ecfr-agency/{slug}")
        if here is None:  # The list was left out of this build.
            continue
        same, writer = (records.keys[f"agency/{found[k]}"] if found[k] else None for k in ("same", "writer"))
        if same is not None and frozenset((here, same)) not in joined:
            records.edges.append((here, same, "same", "same", checked))
        if same is not None and writer in (None, same):
            homes[slug] = [(same, stated), (same, checked)]
        else:
            homes[slug] = [(here, stated)] + ([(writer, checked)] if writer is not None else [])
    written = defaultdict(set)
    for (title, part), slugs in read_agencies(in_force, references).items():
        target = records.keys[f"cfr/{title}-{part}"]
        for home, source in sorted({h for slug in slugs for h in homes.get(slug, ())}):
            records.edges.append((home, target, "writes", "writtenby", source))
            written[home].add(target)
    behind = defaultdict(set)
    for part, law, group, *_ in records.edges:
        if group == "authority":
            behind[part].add(law)
    for home, parts in written.items():
        cited = Counter(law for part in parts for law in behind[part])
        top = sorted(cited, key=lambda law: (-cited[law], records.rows[law]["label"]))[:LAWS_SHOWN]
        rows = [records.rows[law] for law in top]
        records.rows[home]["x"]["behind"] = [
            [f"{row['list']}/{row['local']}", row["label"], cited[law]] for law, row in zip(top, rows, strict=True)
        ]
    print(f"  {len(in_force):,} CFR parts in force given their writers")
