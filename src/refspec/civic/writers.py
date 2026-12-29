"""Read which agency writes each CFR part, and the laws behind each agency's rules.

The eCFR names the chapters each agency writes, and cfr/parts.tsv names the chapter of each part.
The review file distinguishes blind matches from later editorial decisions.
"""

import json
from collections import Counter, defaultdict

from refspec.civic.cfr import AGENCIES, LEVELS, REPO_ROOT, in_force

EVIDENCE = REPO_ROOT / "research/evidence/ecfr-agency-parts-2026-12-26"
REVIEWED = "2026-12-26"
LAWS_SHOWN = 12

# Corrections where the eCFR's agency list is broader than or disagrees with the chapter headings in structure.tsv.
# 5 CFR ch. XIV subch. C (parts 2420–2430) is headed FLRA and General Counsel, not Federal Service Impasses Panel.
# 7 CFR ch. XLII is headed Rural Business-Cooperative Service, not Rural Utilities Service.
DROP_REFERENCES = {
    ("5", "XIV", "C"): frozenset({"federal-service-impasses-panel"}),
    ("7", "XLII", None): frozenset({"rural-utilities-service"}),
}
ADD_REFERENCES = {
    # Chapter XIX names USAGM (2 CFR 1900, 89 FR 99696). Its roster entry omits title 2.
    ("2", "XIX", None): frozenset({"united-states-agency-for-global-media"}),
    ("5", "XIV", "C"): frozenset({"federal-labor-relations-authority"}),
}
# 41 CFR subtitle C chapters with a dedicated agency reference (105, 109, 114, 115, 128) should not also inherit
# the subtitle-wide GSA umbrella. Chapters 101 and 102 have no chapter-level agency and keep it.
SUBTITLE_UMBRELLAS = {
    ("41", "C"): frozenset({"federal-property-management-regulations-system"}),
}
# 32 CFR subtitle A assigns only the umbrella to Defense; chapters V, VI, and VII name Army, Navy, and Air Force.
CHAPTER_AGENCIES = {
    ("32", "V"): "army-department",
    ("32", "VI"): "navy-department",
    ("32", "VII"): "air-force-department",
}
CHAPTER_IS = "the department that writes this chapter"
CHAPTER_BASIS = (
    "The eCFR chapter heading names this department; the eCFR's agency list covers only Subtitle A as Defense."
)
# Food and Nutrition Service was renamed to Food and Nutrition Administration (event:fr200), not placed under it.
RENAMED_AGENCIES = {
    "food-and-nutrition-service": "food-and-nutrition-administration",
}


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
    found = {}
    for part in parts:
        title = part["title"]
        hits = [(slug, ref) for slug, ref in references[int(title)] if covers(ref, part)]
        slugs = {slug for slug, _ in hits}
        umbrellas = SUBTITLE_UMBRELLAS.get((title, part["subtitle"]))
        if umbrellas and any(slug not in umbrellas and ref.get("chapter") for slug, ref in hits):
            slugs -= umbrellas
        for key in ((title, part["chapter"], part["subchapter"]), (title, part["chapter"], None)):
            slugs -= DROP_REFERENCES.get(key, frozenset())
            slugs |= ADD_REFERENCES.get(key, frozenset())
        found[(title, part["part"])] = slugs
    return found


def normalize_review(review):
    """Drop self-parenting entries and treat renamed agencies as the same agency rather than parent/child."""
    out = {}
    for slug, entry in review.items():
        same, writer = entry["same"], entry["writer"]
        if (renamed := RENAMED_AGENCIES.get(slug)) and same is not None and writer == renamed:
            same, writer = renamed, None
        elif same is not None and writer == same:
            writer = None
        out[slug] = {**entry, "same": same, "writer": writer}
    return out


def chapter_agency(title, chapter, slug):
    """Return the Federal Register department named by a Title 32 chapter heading, or None if not overridden."""
    if slug == "defense-department":
        return CHAPTER_AGENCIES.get((title, chapter))
    return None


def read_review():
    review = {r["ecfr"]: r for r in map(json.loads, (EVIDENCE / "review.jsonl").read_text().splitlines())}
    return normalize_review(review)


def load():
    """The parts in force, the eCFR agencies' references to them, and the review."""
    return in_force(), read_references(json.loads(AGENCIES.read_text())), read_review()


def read_writers(records, sources):
    """Rules go on the Federal Register's record of an agency, because that one holds its history and codes.

    The eCFR states which of its agencies writes a part, and the reviewers which agency of the Federal Register that is,
    so such a link names both. An office that the Federal Register does not list keeps its rules on its eCFR record, and the
    agency it belongs to gets them too. So does an agency whose chapter now carries a new name.
    """
    in_force, references, review = load()
    stated = sources[("stated", "Electronic Code of Federal Regulations", max(part["edition"] for part in in_force))]
    joined = {frozenset(edge[:2]) for edge in records.edges if edge[2] == "same"}
    chapters = {(part["title"], part["part"]): part["chapter"] for part in in_force}
    homes = {}
    for slug, found in review.items():
        here = records.keys.get(f"ecfr-agency/{slug}")
        if here is None:  # The list was left out of this build.
            continue
        if "agency" not in records.lists:
            homes[slug] = [(here, stated)]
            continue
        checked = sources[
            ("review", "RefSpec", found.get("date") or "2026-12-28")
            if found.get("basis")
            else ("review", "RefSpec, blind", REVIEWED)
        ]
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
        links = set()
        for slug in slugs:
            if "agency" in records.lists and (dept := chapter_agency(title, chapters[(title, part)], slug)):
                links.add((records.keys[f"agency/{dept}"], stated))
            else:
                links.update(homes.get(slug, ()))
        for home, source in sorted(links):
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
