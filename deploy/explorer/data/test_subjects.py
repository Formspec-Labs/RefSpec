import json

import pytest
from build import Sources
from cfr import read_rows, write_rows
from read import Records
from subjects import read_matches, read_subjects
from write import join_links

from refspec.civic import subjects

MATCHES = read_matches()
AGENCIES = read_rows(subjects.AGENCY_MATCHES)
PLACES = read_rows(subjects.PLACE_MATCHES)
REVIEWS = {"MATCHES": MATCHES, "AGENCY_MATCHES": AGENCIES, "PLACE_MATCHES": PLACES}
SOURCES = {("review", "RefSpec, blind", "2026-12-26"): 0, ("review", "RefSpec", "2026-12-28"): 1}


def held(rename=None, *, without=()):
    records = Records()
    for match in MATCHES:
        for side, list_ in (("topic", "fr-topic"), ("heading", "lcsh")):
            if list_ not in without and f"{list_}/{match[side]}" not in records.keys:
                records.add(list_, match[side], rename or match[f"{side}_name"])
    return records


def add_entities(records, without=()):
    for family, matches in (("agency", AGENCIES), ("place", PLACES)):
        for match in matches:
            if "fr-topic" not in without and f"fr-topic/{match['topic']}" not in records.keys:
                records.add("fr-topic", match["topic"], match["topic_name"])
            iri = match["target_iri"]
            list_ = family if family == "agency" else ("mesh" if "nlm.nih.gov" in iri else "eurovoc")
            if list_ not in without and iri not in records.ids:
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
    for match in MATCHES:
        here = records.keys[f"fr-topic/{match['topic']}"]
        there = records.keys[f"lcsh/{match['heading']}"]
        source = 1 if match["agreed"] == "followup" else 0
        assert links[here][there, "x"][1] == links[there][here, "x"][1] == (source,)
    assert sum(m["agreed"] == "followup" for m in MATCHES) == 4
    for match in AGENCIES + PLACES:
        here = records.keys[f"fr-topic/{match['topic']}"]
        there = records.ids[match["target_iri"]]
        group = {"exactMatch": "same", "closeMatch": "close"}[match["relation"]]
        assert links[here][there, "x"] == links[there][here, "x"] == (group, (1,))


def test_a_renamed_record_stops_the_build():
    with pytest.raises(SystemExit, match="Review the match again"):
        read_subjects(held(rename="Something else"), SOURCES)


def test_an_empty_site_has_no_links():
    records = Records()
    read_subjects(records, {})
    assert records.edges == []


@pytest.mark.parametrize("without", ["lcsh", "fr-topic", "agency", "mesh", "eurovoc"])
def test_omitting_one_list_keeps_all_other_links(without):
    records = held(without=(without,))
    add_entities(records, without=(without,))
    read_subjects(records, SOURCES)
    if without == "fr-topic":
        assert records.edges == []
        return
    actual = {(a, b) for a, b, *_ in records.edges}
    expected = set()
    for match in MATCHES:
        heading = records.keys.get(f"lcsh/{match['heading']}")
        if heading is not None:
            expected.add((records.keys[f"fr-topic/{match['topic']}"], heading))
    for match in AGENCIES + PLACES:
        target = records.ids.get(match["target_iri"])
        if target is not None:
            expected.add((records.keys[f"fr-topic/{match['topic']}"], target))
    assert actual == expected
    assert len(records.edges) == len(expected)


@pytest.fixture
def assert_rejected(tmp_path, monkeypatch):
    """Change one review file while keeping the original records at both ends."""

    def check(evidence, rows, error, *, without=()):
        path = tmp_path / getattr(subjects, evidence).name
        if rows is None:
            path.touch()
        else:
            write_rows(path, tuple(REVIEWS[evidence][0]), rows)
        monkeypatch.setattr(subjects, evidence, path)
        records = held(without=without)
        add_entities(records, without=without)
        with pytest.raises(SystemExit, match=error):
            read_subjects(records, SOURCES)
        assert not records.edges

    return check


@pytest.mark.parametrize("evidence", REVIEWS)
@pytest.mark.parametrize("rows", [None, []], ids=["empty", "header-only"])
def test_a_review_without_matches_stops_the_build(assert_rejected, evidence, rows):
    assert_rejected(evidence, rows, f"No reviewed matches in {getattr(subjects, evidence).name}")


@pytest.mark.parametrize("evidence", REVIEWS)
@pytest.mark.parametrize("relation", ["exactMatch", "closeMatch"], ids=["duplicate", "conflicting"])
def test_a_repeated_pair_stops_the_build(assert_rejected, evidence, relation):
    first = next(row for row in REVIEWS[evidence] if row["relation"] == "exactMatch")
    assert_rejected(evidence, [first, dict(first, relation=relation)], "Duplicate pair")


@pytest.mark.parametrize(
    ("evidence", "other"),
    [("AGENCY_MATCHES", AGENCIES[1]), ("PLACE_MATCHES", PLACES[1]), ("PLACE_MATCHES", AGENCIES[0])],
    ids=["two-agencies", "two-places", "agency-and-place"],
)
def test_a_topic_cannot_link_to_two_entities(assert_rejected, evidence, other):
    rows = REVIEWS[evidence]
    extra = dict(rows[0], topic=other["topic"], topic_name=other["topic_name"])
    assert_rejected(evidence, [*rows, extra], "Multiple entities")


@pytest.mark.parametrize("evidence", ["AGENCY_MATCHES", "PLACE_MATCHES"])
@pytest.mark.parametrize("without", [(), ("lcsh",)], ids=["all-lists", "omitted-lcsh"])
def test_a_topic_cannot_link_to_a_heading_and_an_entity(assert_rejected, evidence, without):
    row = dict(REVIEWS[evidence][0], topic=MATCHES[0]["topic"], topic_name=MATCHES[0]["topic_name"])
    assert_rejected(evidence, [row], "appears in both matches.tsv and", without=without)


@pytest.mark.parametrize("relation", ["relatedMatch", "unknown"])
def test_an_unreviewed_heading_relation_stops_the_build(assert_rejected, relation):
    assert_rejected("MATCHES", [dict(MATCHES[0], relation=relation)], f"Invalid relation '{relation}'")


@pytest.mark.parametrize("evidence", ["AGENCY_MATCHES", "PLACE_MATCHES"])
@pytest.mark.parametrize(
    ("field", "error"),
    [
        ("topic_name", "-changed' in fr-topic"),
        ("target_name", "-changed.*Review the match again"),
        ("target_iri", "-changed.*Review the match again"),
        ("relation", "Invalid relation 'broadMatch'"),
    ],
)
def test_a_tampered_entity_link_stops_the_build(assert_rejected, evidence, field, error):
    first = REVIEWS[evidence][0].copy()
    first[field] = "broadMatch" if field == "relation" else first[field] + "-changed"
    assert_rejected(evidence, [first], error)


def test_a_place_identifier_in_the_wrong_list_stops_the_build():
    records = Records()
    add_entities(records)
    first = PLACES[0]
    records.add("mesh", "misfiled", first["target_name"], ids=[first["target_iri"]])
    with pytest.raises(SystemExit, match="no longer 'Afghanistan' in eurovoc"):
        read_subjects(records, SOURCES)
    assert not records.edges


@pytest.mark.parametrize("iri", ["urn:unknown:place", AGENCIES[0]["target_iri"]])
def test_an_unknown_place_list_stops_the_build_even_when_one_place_list_is_omitted(assert_rejected, iri):
    row = dict(PLACES[0], target_iri=iri)
    assert_rejected("PLACE_MATCHES", [row], f"Unknown target list for {iri}", without=("mesh",))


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
    want = {1, 8, 28, 60, 74, 77, 79, 81, 86, 97, 104, 114, 124, 129, 139, 150, 168, 169, 176, 181, 188, 199, 213, 223}
    assert weaker == want
    assert len(weaker) == sum(m["agreed"] == "weaker" for m in MATCHES)


def test_headings_set_a_reversed_match_right_and_leave_the_rest_undecided():
    import duckdb
    from read import AS_PUBLISHED, SCHEME, TURNED_ROUND, Records, read_atlas_links

    names = {
        "lcsh": ["Trees", "Brides--Religious aspects--Judaism", "Isar River (Germany)"],
        "fast": ["Trees--Research", "Brides--Religious aspects", "Germany--Isar River Region"],
        "yso": ["Trees--Research"],
    }
    records, sources = Records(), Sources()
    for slug, headings in names.items():
        for n, heading in enumerate(headings):
            records.add(slug, str(n), heading, ids=[f"{slug}{n}"])
    lists = {slug: {"slug": slug, "scheme": slug, "publisher": slug} for slug in names}
    pairs = [("lcsh0", "fast0"), ("lcsh1", "fast1"), ("lcsh2", "fast2"), ("lcsh0", "yso0")]
    with duckdb.connect() as db:
        db.execute("CREATE TABLE resources (id VARCHAR, scheme VARCHAR)")
        db.executemany("INSERT INTO resources VALUES (?, ?)", [(i, SCHEME + i[:-1]) for i in records.ids])
        db.execute("""CREATE TABLE statements (subject VARCHAR, object VARCHAR, predicate VARCHAR,
            statement_type VARCHAR, asserted_at VARCHAR)""")
        broad = "http://www.w3.org/2004/02/skos/core#broadMatch"
        db.executemany("INSERT INTO statements VALUES (?, ?, ?, 'Stated', '2026-08-15')", [(*p, broad) for p in pairs])
        db.execute(
            "CREATE TABLE derived AS SELECT *, '' AS generated_at, '' AS derivation_rule FROM statements LIMIT 0"
        )
        read_atlas_links(db, records, lists, sources)
    told = {number: source for source, number in sources.items()}
    links = join_links(records)

    def seen(here, there):
        group, found = links[records.ids[here]][records.ids[there], "x"]
        return group, sorted(told[n][:2] for n in found)

    stated = ("stated", "Library of Congress")
    assert seen("lcsh0", "fast0") == ("tighter", [("rule", TURNED_ROUND), stated])
    assert seen("fast0", "lcsh0") == ("wider", [("rule", TURNED_ROUND), stated])
    assert seen("lcsh1", "fast1") == ("wider", [("rule", AS_PUBLISHED), stated])
    assert seen("lcsh2", "fast2") == ("wider", [stated])
    assert seen("lcsh0", "yso0") == ("wider", [stated])  # YSO does not build its headings this way.
