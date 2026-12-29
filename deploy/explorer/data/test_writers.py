import json
from collections import defaultdict

import pytest
from read import Records
from writers import EVIDENCE, chapter_agency, covers, load, normalize_review, read_agencies

from refspec.civic import writers

PART = {"title": "7", "part": "210", "subtitle": "B", "chapter": "II", "subchapter": "A"}


@pytest.mark.parametrize(
    ("reference", "want"),
    [
        ({"title": 7, "chapter": "II"}, True),
        ({"title": 7, "subtitle": "B"}, True),
        ({"title": 7, "chapter": "II", "part": "210"}, True),
        ({"title": 7, "chapter": "I"}, False),
        ({"title": 7, "subtitle": "A"}, False),
        ({"title": 7, "chapter": "II", "subchapter": "B"}, False),
        ({"title": 7, "chapter": "II", "part": "215"}, False),
    ],
)
def test_a_reference_takes_in_what_is_below_the_level_it_names(reference, want):
    assert covers(reference, PART) is want


def test_a_part_outside_every_reference_has_no_writer():
    assert read_agencies([PART], {7: [("someone", {"title": 7, "chapter": "I"})]}) == {("7", "210"): set()}


def test_every_part_in_force_has_a_writer():
    in_force, references, review = load()
    parts = read_agencies(in_force, references)
    assert len(parts) == 8299 and all(parts.values())
    assert parts["2", "1900"] == {"united-states-agency-for-global-media"}
    assert review["united-states-agency-for-global-media"]["same"] == "united-states-agency-for-global-media"
    assert {slug for slugs in parts.values() for slug in slugs} <= set(review)


@pytest.mark.parametrize("date", [None, "2026-12-29"])
def test_documented_far_attribution_keeps_its_own_source_alongside_blind_matches(monkeypatch, date):
    parts, references, review = load()
    far, system = "federal-acquisition-regulation", "federal-acquisition-regulation-system"
    usagm = "united-states-agency-for-global-media"
    parts = [p for p in parts if (p["title"], p["chapter"]) in {("48", "1"), ("2", "XIX")}]
    review[far] = {"same": None, "writer": system, "basis": "48 CFR chapter 1 and OMB code 9000"}
    if date:
        review[far]["date"] = date
    monkeypatch.setattr(writers, "load", lambda: (parts, references, review))
    records, sources = Records(), defaultdict(lambda: len(sources))
    for slug, home in ((far, system), (usagm, usagm)):
        records.add("ecfr-agency", slug, slug)
        records.add("agency", home, home)
    for part in parts:
        records.add("cfr", f"{part['title']}-{part['part']}", part["heading"])
    writers.read_writers(records, sources)

    evidence = list(sources)
    checked = ("review", "RefSpec", date or "2026-12-28")
    blind = ("review", "RefSpec, blind", "2026-12-26")
    attributed = set()
    for a, b, group, _, source in records.edges:
        if a == records.keys[f"agency/{system}"]:
            assert group == "writes" and evidence[source] == checked
            attributed.add(records.rows[b]["local"])
        elif evidence[source][0] == "review":
            assert records.rows[a]["local"] == usagm and evidence[source] == blind
    assert len(attributed) == 51
    assert blind in evidence


def test_references_that_reach_no_part_are_the_known_ones():
    parts, references, _ = load()
    idle = {
        (title, *(reference.get(k) for k in ("subtitle", "chapter")))
        for title, found in references.items()
        for _, reference in found
        if not any(int(part["title"]) == title and covers(reference, part) for part in parts)
    }
    # Chapters that are now reserved or empty.
    assert idle == {
        (7, None, "XVI"), (7, None, "XX"), (12, None, "VIII"), (15, None, "XIII"), (15, None, "XXIII"),
        (34, None, "V"), (41, "A", None), (47, None, "IV"),
    }  # fmt: skip


def answers(name):
    return [json.loads(line) for line in (EVIDENCE / "verdicts" / name).read_text().splitlines()]


def test_the_review_agrees_with_the_decisions_hidden_in_it():
    review = load()[2]
    key = json.loads((EVIDENCE / "key/round-1.json").read_text())
    earlier = {row["ecfr"]: row["reviewedEarlier"] for row in key if row["reviewedEarlier"]}
    assert len(earlier) == 18
    assert all(review[ecfr]["same"] in found for ecfr, found in earlier.items())
    # The owner withdrew this one on 2026-09-26, because the names differ in scope.
    assert review["international-boundary-and-water-commission-united-states-and-mexico"]["same"] is None


def test_both_reviewers_answered_every_row_and_differed_once():
    for part, rows, differ in (("round-1", 316, []), ("round-2", 59, [17])):
        one, two = (answers(f"{part}-reviewer-{n}.jsonl") for n in (1, 2))
        assert [a["row"] for a in one] == [b["row"] for b in two] == list(range(1, rows + 1))
        fields = ("same",) if part == "round-1" else ("same", "writer")
        assert [a["row"] for a, b in zip(one, two, strict=True) if any(a[f] != b[f] for f in fields)] == differ


def test_chapter_heading_corrections_and_umbrella_scoping():
    in_force, references, _ = load()
    parts = read_agencies(in_force, references)
    by_key = {(p["title"], p["part"]): p for p in in_force}
    # 5 CFR 2420–2430 (subchapter C, 11 parts) go to FLRA, not Federal Service Impasses Panel.
    cfr5_subch_c = [p for (t, p), info in by_key.items() if t == "5" and info["chapter"] == "XIV" and info["subchapter"] == "C"]
    assert len(cfr5_subch_c) == 11
    assert all(parts[("5", p)] == {"federal-labor-relations-authority"} for p in cfr5_subch_c)
    assert "federal-service-impasses-panel" in parts[("5", "2470")]
    # 41 CFR chapters 109, 114, 115, 128 go only to their owning agencies, not also GSA's subtitle C umbrella.
    for chapter, owner in (
        ("109", "energy-department"),
        ("114", "interior-department"),
        ("115", "environmental-protection-agency"),
        ("128", "justice-department"),
    ):
        ch_parts = [p for (t, p), info in by_key.items() if t == "41" and info["chapter"] == chapter]
        assert ch_parts and all(parts[("41", p)] == {owner} for p in ch_parts), chapter
    # Chapters 101 and 102 have no dedicated agency and retain the GSA umbrella.
    assert parts[("41", "101-1")] == {"federal-property-management-regulations-system"}
    assert parts[("41", "102-2")] == {"federal-property-management-regulations-system"}
    # 7 CFR chapter XLII belongs to Rural Business-Cooperative Service, not Rural Utilities Service.
    cfr7_xlii = [p for (t, p), info in by_key.items() if t == "7" and info["chapter"] == "XLII"]
    assert cfr7_xlii and all(parts[("7", p)] == {"rural-business-cooperative-service"} for p in cfr7_xlii)
    assert "rural-utilities-service" in parts[("7", "1710")]
    # Title 32 subtitle A chapters V, VI, VII map to Army, Navy, Air Force; chapter I stays with Defense.
    assert chapter_agency("32", "V", "defense-department") == "army-department"
    assert chapter_agency("32", "VI", "defense-department") == "navy-department"
    assert chapter_agency("32", "VII", "defense-department") == "air-force-department"
    assert chapter_agency("32", "I", "defense-department") is None


def test_review_normalization_clears_self_parenting_and_renames():
    review = load()[2]
    assert not any(v["same"] is not None and v["same"] == v["writer"] for v in review.values())
    assert review["federal-highway-administration"]["writer"] is None
    assert review["rural-utilities-service"]["writer"] is None
    assert (review["food-and-nutrition-service"]["same"], review["food-and-nutrition-service"]["writer"]) == (
        "food-and-nutrition-administration",
        None,
    )
    # Generic guard drops any synthetic self-parenting entry.
    norm = normalize_review({"x": {"ecfr": "x", "same": "a", "writer": "a"}, "y": {"ecfr": "y", "same": None, "writer": "b"}})
    assert norm["x"]["writer"] is None and norm["y"]["writer"] == "b"
