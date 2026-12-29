"""FAO associations between existing Ideas. Only publisher exact matches compose."""

import csv
from collections import defaultdict
from hashlib import sha256
from itertools import chain
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[3] / "research/evidence/agrovoc-skos-2026-12-04"
PINS = {
    "agrovoc-lcsh-exact.tsv": "3e0496e9f46b25779042f3814428882bad32f61d190f0024a38dc25280783d4d",
    "agrovoc-bridges.tsv": "9c7853c8106ae4db636e530b988ffa2518b0abfb53494b7e96f688212d4c756f",
    "agrovoc-related.tsv": "aba5dfd34a7fe26c3fb3b6c3580627679f191ad56d3f3fcfb2e6cb3f415e5172",
    "agrovoc-definitions.tsv": "a5fba46ae7f80f542b7320dac1c75ef9e4e78ab3af69f2132bc6cc6c00c9c640",
}
AGROVOC_EVIDENCE_FILES = tuple(EVIDENCE / name for name in PINS)

# Keep publisher statements in the evidence even where their scopes disagree.
# The evidence README records the context on each side.
REFUSED = {
    ("c_11768", "lcsh/sh85071079"),  # information dissemination vs. jurisdiction, territorial
    ("c_14093", "lcsh/sh85117635"),  # equipment vs. natural satellites
    ("c_28514", "lcsh/sh85070999"),  # pumping vs. jumping
    ("c_28588", "lcsh/sh85133722"),  # tempering food vs. metals
    ("c_29483", "lcsh/sh2002000839"),  # adenylate vs. guanylate cyclase
    ("c_31152", "lcsh/sh85006955"),  # Arctica (clam genus) vs. Arctic regions
    ("c_35126", "lcsh/sh85136889"),  # genetic transcription vs. writing
    ("c_3823", "lcsh/sh85064799"),  # incorporating soil amendments vs. corporations
    ("c_6111", "lcsh/sh85104929"),  # population dynamics vs. population transfers
    ("c_7118", "lcsh/sh85123693"),  # preserving food vs. smoking tobacco
}


def rows(name):
    data = (EVIDENCE / name).read_bytes()
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f"Wrong SHA-256 for {name}")
    reader = csv.reader(data.decode().splitlines(), delimiter="\t")
    next(reader)
    yield from reader


def idea_pairs(held, ideas):
    """Look up the actual exact links, including matches omitted from the display shortlist."""
    matches = defaultdict(set)
    for concept, key in chain(rows("agrovoc-lcsh-exact.tsv"), rows("agrovoc-bridges.tsv")):
        matches[key].add(concept)
    candidates = defaultdict(set)
    for n, members in enumerate(ideas):
        root = members[0][0]
        if held.slug(root) != "lcsh":
            continue
        heading = held.key(root)
        concepts = set(matches.get(heading, ()))
        for i in held.links(root, "same"):
            if held.slug(i) == "agrovoc":
                concepts.add(held.rows[i]["k"])
            elif held.slug(i) in ("eurovoc", "gnd", "nalt"):
                concepts.update(matches.get(held.key(i), ()))
        for concept in concepts:
            if (concept, heading) not in REFUSED:
                candidates[concept].add(n)

    # Don't guess which heading owns a concept, or connect every possible pair.
    owner = {c: next(iter(ns)) for c, ns in candidates.items() if len(ns) == 1}
    for a, _, b in rows("agrovoc-related.tsv"):
        if a in owner and b in owner and owner[a] != owner[b]:
            yield min(owner[a], owner[b]), max(owner[a], owner[b])


def reconcile_related(held, ideas, parents, related):
    """Enforce SKOS S27 in both directions, after merging sources and repairing cycles."""
    proposed = set(idea_pairs(held, ideas)) if "agrovoc" in held.number else set()
    endpoints = {n for pair in proposed for n in pair}
    below = defaultdict(set)
    # Walk up once per linked Idea. Index descendants only for proposed endpoints.
    for child, others in enumerate(related):
        if not others and child not in endpoints:
            continue
        seen = set()
        pending = list(parents[child])
        while pending:
            node = pending.pop()
            if node not in seen:
                seen.add(node)
                pending.extend(parents[node])
        for ancestor in others & seen:
            others.remove(ancestor)
            related[ancestor].discard(child)
        for ancestor in seen & endpoints:
            below[ancestor].add(child)

    # Keep a more specific existing link (Barley to Malt) ahead of a shortcut
    # between its ancestors (Grain to Alcoholic beverages). Freeze this before adding pairs.
    opposite = {n: set().union(*(related[i] for i in below[n])) for n in endpoints}
    for a, b in proposed:
        if a in below[b] or b in below[a] or not opposite[a].isdisjoint(below[b]):
            continue
        related[a].add(b)
        related[b].add(a)


def add_definitions(held, described):
    """Use FAO definitions only as a fallback for directly matched Library headings."""
    if "agrovoc" not in held.number:
        return
    by_concept = defaultdict(set)
    for concept, key in rows("agrovoc-lcsh-exact.tsv"):
        if (concept, key) not in REFUSED:
            by_concept[concept].add(key)
    headings = {c: next(iter(ks)) for c, ks in by_concept.items() if len(ks) == 1}
    missing = {row["k"]: row for row in described if "d" not in row}
    for concept, predicate, _, text in rows("agrovoc-definitions.tsv"):
        if predicate == "definition" and (row := missing.pop(headings.get(concept), None)):
            row["d"] = [text, held.number["agrovoc"], f"AGROVOC {concept}, CC BY 4.0"]
