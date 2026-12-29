import json

import pytest
import subjects
from cfr import read_rows
from read import Records
from subjects import read_matches, read_subjects
from write import join_links

MATCHES = read_matches()
AGENCIES = read_rows(subjects.AGENCY_MATCHES)
PLACES = read_rows(subjects.PLACE_MATCHES)
SOURCES = {("review", "RefSpec, blind", "2026-12-26"): 0, subjects.FOLLOWUP: 1}


def held(rename=None):
    records = Records()
    for match in MATCHES:
        for side, list_ in (("topic", "fr-topic"), ("heading", "lcsh")):
            if f"{list_}/{match[side]}" not in records.keys:
                records.add(list_, match[side], rename or match[f"{side}_name"])
    return records


def add_entities(records):
    for family, matches in (("agency", AGENCIES), ("place", PLACES)):
        for match in matches:
            if f"fr-topic/{match['topic']}" not in records.keys:
                records.add("fr-topic", match["topic"], match["topic_name"])
            iri = match["target_iri"]
            if iri not in records.ids:
                list_ = family if family == "agency" else ("mesh" if "nlm.nih.gov" in iri else "eurovoc")
                records.add(list_, iri.rsplit("/" if family == "place" else ":", 1)[1], match["target_name"], ids=[iri])


def test_a_topic_links_to_each_heading_once_and_as_one_kind_of_match():
    pairs = [(m["topic"], m["heading"]) for m in MATCHES]
    assert len(set(pairs)) == len(pairs)
    assert {m["relation"] for m in MATCHES} == {"exactMatch", "closeMatch", "broadMatch", "narrowMatch"}


def test_every_match_becomes_a_link_seen_from_both_ends():
    records = held()
    add_entities(records)
    read_subjects(records, SOURCES)
    assert len(records.edges) == len(MATCHES) + len(AGENCIES) + len(PLACES)
    slides = records.keys["fr-topic/" + next(m["topic"] for m in MATCHES if m["topic_name"] == "Swimming pool slides")]
    assert [(out, back) for here, _, out, back, _ in records.edges if here == slides] == [("wider", "tighter")]
    links = join_links(records)
    for match in AGENCIES + PLACES:
        here = records.keys[f"fr-topic/{match['topic']}"]
        there = records.ids[match["target_iri"]]
        group = {"exactMatch": "same", "closeMatch": "close"}[match["relation"]]
        assert links[here][there, "x"] == links[there][here, "x"] == (group, (1,))


def test_a_renamed_record_stops_the_build():
    with pytest.raises(SystemExit, match="Review the match again"):
        read_subjects(held(rename="Something else"), SOURCES)


def test_a_site_without_the_headings_still_builds():
    records = Records()
    add_entities(records)
    read_subjects(records, SOURCES)
    assert len(records.edges) == len(AGENCIES) + len(PLACES)


@pytest.mark.parametrize("evidence", ["AGENCY_MATCHES", "PLACE_MATCHES"])
@pytest.mark.parametrize("field", ["target_name", "target_iri"])
def test_a_tampered_entity_link_stops_the_build(tmp_path, monkeypatch, evidence, field):
    original = getattr(subjects, evidence)
    header, first, *rest = original.read_text().splitlines()
    columns = first.split("\t")
    columns[header.split("\t").index(field)] += "-changed"
    tampered = tmp_path / original.name
    tampered.write_text("\n".join([header, "\t".join(columns), *rest]) + "\n")
    monkeypatch.setattr(subjects, evidence, tampered)
    records = Records()
    add_entities(records)
    with pytest.raises(SystemExit, match="-changed.*Review the match again"):
        read_subjects(records, SOURCES)
    assert not records.edges


@pytest.mark.parametrize(
    ("code", "label"),
    [
        ("sh99004967", "Charitable contributions"),  # 180
        ("sh99005236", "Employment"),
        ("sh00005654", "Fees"),
        ("sh99005297", "Security measures"),
        ("sh00000015-781", "Oregon--Trail Creek Watershed (Jackson County)"),  # 181
        ("sh2001008862", "500-1400"),  # 182
        ("sh00006088", "Conversation and phrase books (for caregivers)"),  # 185
        ("sh85000820", "Additives"),  # Untraced references can have the usual 150 tag.
        ("sh85127314", "Standards"),
        ("sh85022654", "Charitable contributions"),
        ("sh85040845", "Economic statistics"),  # Traced references also carry a 150 tag.
        ("sh85056061", "Government employees"),
    ],
)
def test_a_non_heading_stops_the_build_even_when_its_name_matches(tmp_path, monkeypatch, code, label):
    planted = tmp_path / "matches.tsv"
    planted.write_text(
        "topic\ttopic_name\trelation\theading\theading_name\tagreed\n"
        f"topic\t{label}\texactMatch\t{code}\t{label}\tboth\n"
    )
    monkeypatch.setattr(subjects, "MATCHES", planted)
    records = Records()
    records.add("fr-topic", "topic", label)
    records.add("lcsh", code, label)
    with pytest.raises(SystemExit, match=f"Unverified LCSH heading {code}"):
        read_subjects(records, SOURCES)
    assert not records.edges


def test_a_receipt_for_a_marc_180_record_does_not_authorize_it(tmp_path, monkeypatch):
    receipt = tmp_path / "verified-headings.tsv"
    receipt.write_text("heading\tmarc\tline\nsh99005236\t180\t517795\n")
    monkeypatch.setattr(subjects, "VERIFIED", receipt)
    matches = tmp_path / "matches.tsv"
    matches.write_text(
        "topic\ttopic_name\trelation\theading\theading_name\tagreed\n"
        "topic\tEmployment\texactMatch\tsh99005236\tEmployment\tboth\n"
    )
    with pytest.raises(SystemExit, match="Unverified LCSH heading sh99005236"):
        read_matches(matches)


def test_every_real_topic_is_accounted_for_once():
    root = subjects.MATCHES.parent
    topics = json.loads((root / "key.json").read_bytes())["topics"]
    real = {v["topic"] for v in topics.values() if v["kind"] == "real"}
    headings = {r["topic"] for r in MATCHES}
    unmatched = read_rows(root / "unmatched.tsv")
    rest = [r["topic"] for r in AGENCIES + PLACES + unmatched]
    assert (len(MATCHES), len(headings), len(AGENCIES), len(PLACES), len(unmatched)) == (1006, 902, 22, 54, 66)
    assert headings.isdisjoint(rest)
    assert len(rest) == len(set(rest))
    assert headings | set(rest) == real


def test_weaker_matches_follow_both_rounds_and_never_reverse_direction():
    root = subjects.MATCHES.parent
    key = json.loads((root / "key.json").read_bytes())
    real = {v["topic"]: (int(i), v["headings"]) for i, v in key["topics"].items() if v["kind"] == "real"}

    def answers(name):
        lines = (root / "answers" / f"{name}.jsonl").read_text().splitlines()
        return {row["row"]: row for row in map(json.loads, lines)}

    first = [answers("first-round-a"), answers("first-round-b")]
    settling = answers("settling-round")
    matches = {(m["topic"], m["heading"]): m for m in MATCHES}
    weaker, related = set(), set()
    for number, pair in key["pairs"].items():
        if pair["kind"] != "disputed":
            continue
        i = int(number)
        topic, heading = pair["topic"], pair["heading"]
        match = matches.get((topic, heading))
        verdict = settling[i]["verdict"]
        if verdict == "related":
            related.add(i)
        if verdict in {"related", "unrelated", "insufficient_evidence"} or i in {37, 43, 210, 220}:
            assert match is None
        if not match or match["agreed"] != "weaker":
            continue
        row, headings = real[topic]
        votes = set()
        for reviewer in first:
            votes.update(v for letter, v in reviewer[row]["picks"] if headings[ord(letter) - ord("a")] == heading)
            votes.update(v for label, v in reviewer[row]["missing"] if label == match["heading_name"])
        direction = {"broadMatch": "broader", "narrowMatch": "narrower"}[match["relation"]]
        assert len(votes) == 1 and votes | {verdict} == {"near_same", direction}
        weaker.add(i)
    assert len(related) == 26
    assert weaker == {1, 8, 28, 60, 74, 77, 79, 81, 86, 97, 104, 114, 124, 129, 139, 150, 168, 169, 176, 181, 188, 199, 213, 223}
    assert len(weaker) == sum(m["agreed"] == "weaker" for m in MATCHES)
