import pytest
from read import Records
from subjects import read_matches, read_subjects

MATCHES = read_matches()


def held(rename=None):
    records = Records()
    for match in MATCHES:
        for side, list_ in (("topic", "fr-topic"), ("heading", "lcsh")):
            if f"{list_}/{match[side]}" not in records.keys:
                records.add(list_, match[side], rename or match[f"{side}_name"])
    return records


def test_a_topic_links_to_each_heading_once_and_as_one_kind_of_match():
    pairs = [(m["topic"], m["heading"]) for m in MATCHES]
    assert len(set(pairs)) == len(pairs)
    assert {m["relation"] for m in MATCHES} == {"exactMatch", "closeMatch", "broadMatch", "narrowMatch"}


def test_every_match_becomes_a_link_seen_from_both_ends():
    records = held()
    read_subjects(records, {("review", "RefSpec, blind", "2026-12-26"): 0})
    assert len(records.edges) == len(MATCHES)
    slides = records.keys["fr-topic/" + next(m["topic"] for m in MATCHES if m["topic_name"] == "Swimming pool slides")]
    assert [(out, back) for here, _, out, back, _ in records.edges if here == slides] == [("wider", "tighter")]


def test_a_renamed_record_stops_the_build():
    with pytest.raises(SystemExit, match="Review the match again"):
        read_subjects(held(rename="Something else"), {("review", "RefSpec, blind", "2026-12-26"): 0})


def test_a_site_without_the_headings_still_builds():
    records = Records()
    read_subjects(records, {})
    assert records.edges == []
