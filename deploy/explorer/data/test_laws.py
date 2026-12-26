import duckdb
import pytest
from extra import closed_up, code_lists, in_run
from read import Records, moved, read_code_sections, read_laws, read_moves

from refspec.registry.cfr_authority_notes import Citation


@pytest.mark.parametrize(
    ("note", "section", "stated"),
    [
        ("7 U.S.C. 7701-7772 and 7781-7786; 7 CFR 2.22.", "7:7781", True),
        ("8 U.S.C. 1101 and note, 1185 (pursuant to E.O. 13323, 69 FR 241), 1201.", "8:1201", True),
        # 29 CFR 1910: orders of the Secretary of Labor, not sections of title 29.
        ("29 U.S.C. 655, 657; Secretary of Labor's Order No. 12-71 (36 FR 8754), 9-83 (48 FR 35736)", "29:9", False),
        # 32 CFR 103: public laws. 10 CFR 40: sections of an act, ahead of the Code sections they became.
        ("10 U.S.C. 113, and Public Laws 106-65, 108-375, 109-163", "10:108", False),
        ("42 U.S.C. 2021; Energy Reorganization Act of 1974, secs. 201, 202 (42 U.S.C. 5841, 5842)", "42:202", False),
        ("42 U.S.C. 2021; Energy Reorganization Act of 1974, secs. 201, 202 (42 U.S.C. 5841, 5842)", "42:5842", True),
    ],
)
def test_a_number_is_a_section_only_in_a_list_that_a_title_starts(note, section, stated):
    assert in_run(Citation(family="usc", identity=section), code_lists(note)) is stated


@pytest.fixture(scope="module")
def records():
    db, found = duckdb.connect(), Records()
    read_code_sections(db, found, read_laws(db, found))
    return found


@pytest.mark.parametrize(
    ("law", "name"),
    [
        # The index also files "Medicare Act", 79 Stat. 291, and "Migrant Health Act", 76 Stat. 592, under these two.
        ("1935-ch531", "Social Security Act"),
        ("1944-ch373", "Public Health Service Act"),
        # Named where section 1 went. Another name shares the page.
        ("109-171", "Deficit Reduction Act of 2005"),
        # Every name on file belongs to one division.
        ("111-31", "Public Law 111-31"),
        # Two acts of 1917 are chapter 53.
        ("1917-ch53", "Act of 1917, chapter 53"),
    ],
)
def test_a_law_goes_by_the_first_name_of_the_whole_law(records, law, name):
    assert records.at(f"law/{law}")["label"] == name


def test_a_law_wrote_the_sections_that_are_still_its_own(records):
    def wrote(law):
        return dict(records.at(f"law/{law}")["x"]["wrote"])

    # "101-8707" in the House's table is all of title 41, and "613A" is section 613a.
    assert {"41-101", "41-3301", "41-8707"} <= wrote("111-350").keys()
    assert "26-613a" in wrote("106-170")
    # 19 U.S.C. 1202 has only notes from this law, and they were left out of the Code.
    assert "19-1202" not in wrote("91-65")
    # Its section 2 went to 33 U.S.C. 1231, since repealed.
    assert "33-1231" not in wrote("95-474")


def test_a_law_follows_its_text_through_a_rewritten_title(records):
    # The Pipeline Safety Act of 1979 wrote 49 U.S.C. 1680, which is 49 U.S.C. 60108 since 1994.
    assert ["49-60108", "105(a)", "49 U.S.C. § 1680", 1] in records.at("law/96-129")["x"]["moved"]
    # The Air Carrier Access Act of 1986 wrote part of 49 U.S.C. 1374, which was split among several sections.
    split = [row for row in records.at("law/99-435")["x"]["moved"] if row[2] == "49 U.S.C. § 1374"]
    assert "49-41705" in {row[0] for row in split}
    assert all(row[3] == 6 for row in split)
    # Before 1956 the same numbers in title 10 meant other sections, so the table of the 1990s says nothing.
    moves = read_moves(duckdb.connect())
    assert moved(moves, "99-661", "10", "263", "Rev. T.") == {("10", "10103")}
    assert moved(moves, "1950-ch1", "10", "263", "Rev. T.") == ()


@pytest.mark.parametrize(
    ("printed", "meant"),
    [
        ("15 U.S.C. 78 l, 78 o (c)(4), 78 o -4(c)", "15 U.S.C. 78l, 78o(c)(4), 78o-4(c)"),
        ("15 U.S.C. 78 o- 5, 78 ll (d)", "15 U.S.C. 78o-5, 78ll(d)"),
        ("16 U.S.C. 470 a-1; 460 l-6a", "16 U.S.C. 470a-1; 460l-6a"),
        ("114 Stat. 2763A-326 to -328", "114 Stat. 2763A-326 to -328"),
        ("sec. 5 in 80a-37 and", "sec. 5 in 80a-37 and"),
    ],
)
def test_an_italic_letter_joins_its_section_number(printed, meant):
    assert closed_up(printed) == meant
