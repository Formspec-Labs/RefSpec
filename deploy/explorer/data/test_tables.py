from collections import defaultdict

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from cfr import SUBJECTS, read_rows
from read import Records
from tables import SCHEMAS, as_table, cfr_place, read_tables
from writers import CHAPTER_AGENCIES, CHAPTER_IS, load, read_writers

from refspec.civic.laws import REFERENCES, USC


@pytest.fixture(scope="module")
def tables():
    return {name: table.to_pylist() for name, table in read_tables().items()}


def test_a_missing_or_misplaced_value_stops_the_build():
    schema = SCHEMAS["usc-section-references"]
    assert as_table([(5, "552", 5, "551"), (1, "1", 5, "552")], schema)["title"].to_pylist() == [1, 5]
    with pytest.raises(ValueError, match="Missing cited_section"):
        as_table([(5, "552", 5, None)], schema)
    with pytest.raises((pa.ArrowInvalid, pa.ArrowTypeError)):
        as_table([("five", "552", 5, "551")], schema)


def test_every_link_ends_at_a_row_of_another_table(tables):
    laws = {row["law"] for row in tables["laws"]}
    sections = {(row["title"], row["section"]) for row in tables["usc-section-names"]}
    parts = {(row["cfr_title"], row["cfr_part"]) for row in tables["cfr-parts"]}
    agencies = {row["ecfr_agency"] for row in tables["ecfr-agencies"]}
    orders = {row["executive_order"] for row in tables["executive-orders"]}
    codes = {row["agency_code"] for row in tables["omb-agency-codes"]}
    for name, columns, held in [
        ("law-code-sections", ("law",), laws),
        ("law-code-sections", ("title", "section"), sections),
        ("usc-section-laws", ("law",), laws),
        ("usc-section-laws", ("title", "section"), sections),
        ("usc-section-moves", ("title", "section"), sections),
        ("usc-section-references", ("title", "section"), sections),
        ("usc-section-references", ("cited_title", "cited_section"), sections),
        ("cfr-part-authorities", ("cfr_title", "cfr_part"), parts),
        ("cfr-part-authorities", ("law",), laws),
        ("cfr-part-authorities", ("usc_title", "usc_section"), sections),
        ("cfr-part-citations", ("cited_title", "cited_part"), parts),
        ("cfr-subjects", ("cfr_title", "cfr_part"), parts),
        ("cfr-part-agencies", ("cfr_title", "cfr_part"), parts),
        ("cfr-part-agencies", ("ecfr_agency",), agencies),
        ("ecfr-agencies", ("parent",), agencies),
        ("cfr-part-authorities", ("executive_order",), orders),
        ("executive-order-changes", ("later_order",), orders),
        ("executive-order-changes", ("earlier_order",), orders),
        ("omb-control-numbers", ("agency_code",), codes),
    ]:
        ends = {tuple(row[c] for c in columns) for row in tables[name]} - {(None,) * len(columns)}
        assert ends <= (held if len(columns) > 1 else {(key,) for key in held}), (name, columns)


def test_moves_preserve_split_history_and_citations_to_repealed_ranges(tables):
    moves = tables["usc-section-moves"]
    listed = pq.read_table(USC / "usc-oracle-sections.parquet")
    numbers = {
        f"{title} U.S.C. § {section}": (title, section)
        for title, section in zip(listed["title"].to_pylist(), listed["section"].to_pylist(), strict=True)
    }
    destinations = defaultdict(set)
    for row in moves:
        assert (row["title"], row["section"]) == numbers.get(row["now_at"], (None, None))
        key = (row["former_title"], row["former_section"], row["first_year"], row["last_year"])
        destinations[key].add(row["now_at"])
    assert sum(map(len, destinations.values())) == len(moves) == 22_851
    # Table I gives a destination for 10 § 198. The sources do not establish that it still holds the text.
    assert destinations["10", "198", None, 1956] == {None, "50 U.S.C. § 64a"}
    assert destinations["17", "1", None, 1947] == destinations["17", "1", 1948, 1976] == {None, "17 U.S.C. § 106"}
    # The House prints these ten former destinations as two repealed ranges at 119-102.
    unlinked = {(r["former_title"], r["former_section"], r["now_at"]) for r in moves if r["title"] is None}
    for old, first, title, start, count in [("42", 5651, 34, 11141, 6), ("46", 454, 33, 1233, 4)]:
        for offset in range(count):
            assert (old, str(first + offset), f"{title} U.S.C. § {start + offset}") in unlinked


def test_historical_citations_keep_the_exact_numbers_the_house_linked(tables):
    gone = {(r["title"], r["section"]) for r in tables["usc-section-names"] if r["state"] == "gone"}
    expected = {
        (r["title"], r["section"], r["to_title"], r["to_section"])
        for r in pq.read_table(REFERENCES).to_pylist()
        if (r["to_title"], r["to_section"]) in gone
    }
    refs = tables["usc-section-references"]
    actual = {
        (r["title"], r["section"], r["cited_title"], r["cited_section"])
        for r in refs
        if (r["cited_title"], r["cited_section"]) in gone
    }
    assert actual == expected
    assert (len(refs), len(actual), len({pair[2:] for pair in actual})) == (59_922, 149, 114)
    assert (7, "518", 7, "1311") in actual  # Repealed with sections 1311 through 1314-1.


def test_rule_subjects_preserve_every_assignment_and_its_source(tables):
    rows = tables["cfr-subjects"]
    parts = {(r["cfr_title"], r["cfr_part"]) for r in rows}
    assert len(rows) == 369 and len(parts) == 72
    assert parts <= {(r["cfr_title"], r["cfr_part"]) for r in tables["cfr-parts"] if r["state"] == "in force"}
    assert {(str(r["cfr_title"]), r["cfr_part"], r["topic"], r["rule"], r["date"]) for r in rows} == {
        (r["title"], r["part"], r["topic"], r["rule"], r["date"]) for r in read_rows(SUBJECTS)
    }


def test_counties_retain_splits_in_both_directions_and_the_dates_that_apply(tables):
    counties = {r["county_fips"]: r for r in tables["county-succession"]}
    assert len(counties) == len(tables["county-succession"]) == 37
    pairs = {(code, target) for code, row in counties.items() for target in row["successors"]}
    assert len(pairs) == 32
    assert pairs == {(source, code) for code, row in counties.items() for source in row["predecessors"]}
    assert [(e["effective_on"], e["results"]) for e in counties["02201"]["events"]] == [
        ("2008-05-19", ["02130", "02198"]),
        ("2008-06-01", ["02275"]),
    ]
    assert counties["09001"]["successors"] == ["09120", "09140", "09190"]
    assert counties["09001"]["events"][0]["date_basis"] == "censusReferenceYear"
    assert "08001" not in counties  # A boundary adjustment left the original county in use.


def test_each_authority_names_one_source_and_how_it_is_known(tables):
    rows = tables["cfr-part-authorities"]
    assert all(sum(row[k] is not None for k in ("law", "usc_section", "executive_order")) == 1 for row in rows)
    assert {row["basis"] for row in rows} == {"cited", "inside a cited range", "cited by page", "misprinted number"}
    # The note prints "Pub. L. 98-502, 88 Stat. 1561" and means 93-502, the Freedom of Information Act amendments.
    found = {
        row["law"]: row["basis"] for row in rows if (row["cfr_title"], row["cfr_part"]) == (17, "145") and row["law"]
    }
    assert found["93-502"] == "misprinted number"
    assert "98-502" not in found
    gone = {(r["cfr_title"], r["cfr_part"]) for r in tables["cfr-parts"] if r["state"] != "in force"}
    assert not any((r["cfr_title"], r["cfr_part"]) in gone for r in rows)

    def part_rows(title, part):
        return [r for r in rows if (r["cfr_title"], r["cfr_part"]) == (title, part)]

    assert any(
        r["usc_title"] == 31 and r["usc_section"] == "1111" and r["basis"] == "cited" for r in part_rows(5, "1320")
    )
    assert not any(r["usc_title"] == 15 and r["usc_section"] in {"6", "12", "14", "23"} for r in part_rows(17, "240"))
    hipaa = {(r["usc_title"], r["usc_section"]): r["basis"] for r in part_rows(45, "164") if r["usc_title"] == 42}
    assert hipaa[42, "1320d"] == "cited" and hipaa[42, "1320d-9"] == "cited"
    assert hipaa[42, "1320d-2"] == "inside a cited range"
    cfr1_301 = {(r["usc_title"], r["usc_section"]): r["basis"] for r in part_rows(1, "301") if r["usc_title"] == 5}
    assert cfr1_301[5, "591"] == "cited" and cfr1_301[5, "596"] == "cited"
    assert not any(r["law"] == "1947:161" for r in part_rows(14, "91"))
    assert not any(r["usc_title"] == 49 and r["usc_section"] == "44703" for r in part_rows(14, "91"))


def test_omb_matches_distinguish_name_matching_from_specific_office_corrections(tables):
    codes = {row["agency_code"]: row for row in tables["omb-agency-codes"]}
    assert all(bool(r["match_basis"]) == bool(r["agency"]) for r in codes.values())
    assert "One Claude model" in codes["1615"]["match_basis"]
    assert "2001" in codes["1515"]["match_basis"]
    assert "rename" in codes["0584"]["match_basis"]
    assert "Navy" in codes["0712"]["match_basis"]
    assert codes["3100"]["match_basis"] is None


def test_a_law_from_before_a_rewrite_leads_to_the_section_of_today(tables):
    rows = [r for r in tables["law-code-sections"] if (r["law"], r["title"], r["section"]) == ("89-487", 5, "552")]
    assert [(r["link"], r["former_citation"]) for r in rows] == [("moved", "5 U.S.C. § 1002")]


def test_part_agencies_say_what_the_explorer_says(tables):
    """The explorer adds the writers to its records by a road of its own."""
    records, numbers = Records(), defaultdict(lambda: len(numbers))
    _, _, review = load()
    for slug, found in review.items():
        records.add("ecfr-agency", slug, slug)
        for agency in {found["same"], found["writer"]} - {None}:
            if records.at(f"agency/{agency}") is None:
                records.add("agency", agency, agency)
    for agency in CHAPTER_AGENCIES.values():
        if records.at(f"agency/{agency}") is None:
            records.add("agency", agency, agency)
    for row in tables["cfr-parts"]:
        records.add("cfr", f"{row['cfr_title']}-{row['cfr_part']}", row["heading"])
    read_writers(records, numbers)
    want = {
        (*cfr_place(records.rows[part]), records.rows[home]["list"], records.rows[home]["local"])
        for home, part, group, *_ in records.edges
        if group == "writes"
    }
    got = set()
    for row in tables["cfr-part-agencies"]:
        part = row["cfr_title"], row["cfr_part"]
        if row["agency"]:
            got.add((*part, "agency", row["agency"]))
        if row["agency_is"] not in ("the same agency", CHAPTER_IS):
            got.add((*part, "ecfr-agency", row["ecfr_agency"]))
        assert bool(row["agency"]) == bool(row["match_basis"])
    assert got == want
    # Spot-check RefSpec#44 attribution and hierarchy fixes in published tables.
    ecfr = {r["ecfr_agency"]: r for r in tables["ecfr-agencies"]}
    assert ecfr["federal-highway-administration"]["belongs_to"] is None
    assert ecfr["rural-utilities-service"]["belongs_to"] is None
    assert ecfr["food-and-nutrition-service"]["same_agency"] == "food-and-nutrition-administration"
    assert ecfr["food-and-nutrition-service"]["belongs_to"] is None
    by_part = defaultdict(set)
    for r in tables["cfr-part-agencies"]:
        by_part[(r["cfr_title"], r["cfr_part"])].add((r["agency"], r["agency_is"]))
    assert by_part[(5, "2420")] == {("federal-labor-relations-authority", "the same agency")}
    assert by_part[(41, "109-1")] == {("energy-department", "the same agency")}
    assert by_part[(41, "114-51")] == {("interior-department", "the same agency")}
    assert by_part[(41, "115-1")] == {("environmental-protection-agency", "the same agency")}
    assert by_part[(41, "128-1")] == {("justice-department", "the same agency")}
    assert by_part[(7, "4270")] == {("rural-business-cooperative-service", "the same agency")}
    assert by_part[(32, "507")] == {("army-department", CHAPTER_IS)}
    assert by_part[(32, "705")] == {("navy-department", CHAPTER_IS)}
    assert by_part[(32, "809a")] == {("air-force-department", CHAPTER_IS)}
    assert any(a == "defense-department" for a, _ in by_part[(32, "2")])


def test_acquisition_rules_and_forms_lead_to_the_right_system(tables):
    far = "federal-acquisition-regulation-system"
    council = next(r for r in tables["ecfr-agencies"] if r["ecfr_agency"] == "federal-acquisition-regulation")
    assert council["same_agency"] is None and council["belongs_to"] == far
    assert "9000" in council["match_basis"]
    chapter = {
        r["cfr_part"]
        for r in tables["cfr-parts"]
        if r["cfr_title"] == 48 and r["chapter"] == "1" and r["state"] == "in force"
    }
    writers = [r for r in tables["cfr-part-agencies"] if r["agency"] == far]
    assert len(chapter) == len(writers) == 51
    assert {(r["cfr_title"], r["cfr_part"]) for r in writers} == {(48, p) for p in chapter}
    assert all(r["match_basis"] == council["match_basis"] for r in writers)
    codes = {r["agency_code"]: r for r in tables["omb-agency-codes"]}
    assert codes["9000"]["agency"] == far
    assert codes["0750"]["agency"] == "defense-acquisition-regulations-system"
    assert codes["0750"]["agency_is"] == "the agency it belongs to"
    assert codes["4040"]["agency"] is codes["4040"]["agency_is"] is None
    active = [r["agency_code"] for r in tables["omb-control-numbers"] if r["request_status"] == "Active"]
    assert active.count("0750") == 8 and active.count("4040") == 17


def test_orders_and_forms_say_what_is_known_of_each(tables):
    orders = {row["executive_order"]: row for row in tables["executive-orders"]}
    assert orders["10340"]["title"] and orders["10340"]["president"] == "Harry S. Truman"
    assert orders["11292"]["signed_on"] == "1966-08-01"
    assert orders["7523"]["title"] is None and orders["7523"]["name"] == "Executive Order 7523"
    assert orders["7532"]["state"] == "not noted as revoked by another executive order"
    laws = tables["laws"]
    assert all(row["enacted_on"] != "" and row["statutes_page"] != "" for row in laws)
    assert any(row["enacted_on"] is None and row["official_title"] for row in laws)
    ended = {row["earlier_order"] for row in tables["executive-order-changes"] if row["change"] == "ended"}
    over = {number for number, row in orders.items() if row["state"] == "revoked or replaced"}
    # Later orders put these back in force.
    assert over < ended and ended - over == {"13690", "13933", "13934", "13957", "13978"}
    forms = {row["control_number"]: row for row in tables["omb-control-numbers"]}
    assert forms["1615-0047"]["agency_code"] == "1615" and forms["1615-0047"]["title"]
    # The number has no request in the inventory of today, so nothing but its first digits says whose it was.
    old = next(row for row in forms.values() if row["latest_request"] is None)
    assert old["in_2001_inventory"] and old["title"] is None and old["agency_code"] == old["control_number"][:4]
    # Other agencies' requests to use this form of the credit union regulator do not make it theirs.
    assert forms["3133-0196"]["agency_code"] == "3133" and forms["3133-0196"]["latest_request"] == "202412-3064-001CF"


def test_library_headings_lead_to_topics_and_say_how_each_match_was_made(tables):
    rows = tables["subject-headings"]
    assert len(rows) == 876 and len({r["topic_resource"] for r in rows}) == 818
    assert {r["relation"] for r in rows} == {"exactMatch", "closeMatch", "broadMatch", "narrowMatch"}
    pets = [r for r in rows if r["topic"] == "Pets"]
    assert [(r["heading"], r["heading_name"], r["relation"]) for r in pets] == [
        ("http://id.loc.gov/authorities/subjects/sh85100482", "Pets", "exactMatch")
    ]
    # Topics have the identifiers that the other subject table uses.
    named = {r["topic"].casefold(): r["topic_resource"] for r in rows}
    shared = [r for r in tables["cfr-subjects"] if r["topic"].casefold() in named]
    assert shared and all(named[r["topic"].casefold()] == r["topic_resource"] for r in shared)


def test_usc_section_laws_emits_whole_law_only_for_sub_acts(tables):
    by_section = {(r["title"], r["section"]): r for r in tables["usc-section-laws"]}
    assert by_section[12, "5511"]["whole_law"] == "Dodd-Frank Wall Street Reform and Consumer Protection Act"
    assert by_section[33, "1251"]["whole_law"] is None
