"""Read which agency writes each CFR part, and the laws behind each agency's rules.

The eCFR names the chapters each agency writes, and its structure files name the parts in each
chapter. Two blind reviewers matched its agencies to the Federal Register's.
"""

import json
from collections import Counter, defaultdict
from csv import DictReader

from read import ROOT

EVIDENCE = ROOT / "research/evidence/ecfr-agency-parts-2026-12-26"
AGENCIES = ROOT / "tests/fixtures/cfr_list_of_subjects/ecfr-agencies-2026-08-15.json"
LEVELS = ("subtitle", "chapter", "subchapter")
AS_OF, REVIEWED = "2026-12-22", "2026-12-26"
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


def covers(reference, place, part):
    """Whether a reference takes in a part. It takes in everything below the level it names."""
    return all(reference.get(level) in (None, place[level]) for level in LEVELS) and reference.get("part") in (
        None,
        part,
    )


def split_parts(place):
    """The parts directly under a chapter. One of them, "S 660", has a space in its number."""
    return [part for part in place["parts"].split(",") if part]


def read_parts(structure, references):
    """(CFR title, part) -> the eCFR agencies that write it, for every part in force."""
    return {
        (int(place["title"]), part): {
            slug for slug, reference in references[int(place["title"])] if covers(reference, place, part)
        }
        for place in structure
        for part in split_parts(place)
    }


def load():
    with (EVIDENCE / "structure.tsv").open() as file:
        structure = list(DictReader(file, delimiter="\t"))
    review = {r["ecfr"]: r for r in map(json.loads, (EVIDENCE / "review.jsonl").read_text().splitlines())}
    return structure, read_references(json.loads(AGENCIES.read_text())), review


def read_writers(records, sources):
    """Rules go on the Federal Register's record of an agency, because that one holds its history and codes.

    An office that the Federal Register does not list keeps its rules on its eCFR record, and the
    agency it belongs to gets them too. So does an agency whose chapter now carries a new name.
    """
    structure, references, review = load()
    stated = sources[("stated", "Electronic Code of Federal Regulations", AS_OF)]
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
            homes[slug] = [(same, stated)]
        else:
            homes[slug] = [(here, stated)] + ([(writer, checked)] if writer is not None else [])
    written = defaultdict(set)
    held = missing = 0
    for (title, part), slugs in read_parts(structure, references).items():
        target = records.keys.get(f"cfr/{title}-{part}")
        held, missing = held + (target is not None), missing + (target is None)
        for home, source in {h for slug in slugs for h in homes.get(slug, ())} if target is not None else ():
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
    print(f"  {held:,} CFR parts in force given their writers, {missing:,} newer than the list of parts")
