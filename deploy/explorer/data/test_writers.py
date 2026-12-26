import json

import pytest
from writers import EVIDENCE, covers, load, read_parts, split_parts

PLACE = {"title": "7", "subtitle": "B", "chapter": "II", "subchapter": "A", "parts": "210,215"}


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
    assert covers(reference, PLACE, "210") is want


def test_a_part_outside_every_reference_has_no_writer():
    assert read_parts([PLACE], {7: [("someone", {"title": 7, "chapter": "I"})]}) == {
        (7, "210"): set(),
        (7, "215"): set(),
    }


def test_every_part_in_force_has_a_writer_but_one():
    structure, references, review = load()
    parts = read_parts(structure, references)
    assert len(parts) == 8317
    # 2 CFR chapter XIX is the Agency for Global Media's, and the eCFR's agency list leaves it out.
    assert [part for part, slugs in parts.items() if not slugs] == [(2, "1900")]
    assert {slug for slugs in parts.values() for slug in slugs} <= set(review)


def test_references_that_reach_no_part_are_the_known_ones():
    structure, references, _ = load()
    parts = [(place, part) for place in structure for part in split_parts(place)]
    idle = {
        (title, *(reference.get(k) for k in ("subtitle", "chapter")))
        for title, found in references.items()
        for _, reference in found
        if not any(int(place["title"]) == title and covers(reference, place, part) for place, part in parts)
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
