import re
from collections import Counter

import duckdb
import pytest
from cfr import REUSED, read_rows
from extra import (
    cited_acts,
    closed_up,
    code_lists,
    in_one_act,
    in_run,
    normalize_authority_text,
    note_only_usc,
    read_reused,
    title_citations,
    what_is_linked,
)
from pages import Pages
from read import (
    Records,
    code_law_names,
    index_names,
    law_address,
    moved,
    passed_before,
    quoted,
    read_act_names,
    read_code_sections,
    read_enacted,
    read_laws,
    read_moves,
    section_order,
)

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
        # 5 CFR 1320: leading "Sec." immediately after "U.S.C." keeps 1111 while rejecting chapter numbers from 44 U.S.C.
        ("31 U.S.C. Sec. 1111 and 44 U.S.C. Chs. 21, 25, 27, 29, 31, 35.", "31:1111", True),
        # 17 CFR 240: interleaved act sections inside a "secs." clause are not title 15 U.S.C. sections.
        (
            (
                "Section 240.12a-7 also issued under 15 U.S.C. 78a et seq., particularly secs. 3(a)(12), "
                "15 U.S.C. 78c(a)(12), 6, 15 U.S.C. 78(f), 11A, 15 U.S.C. 78k, 12, 15 U.S.C. 78(l), and 23(a)(1), "
                "15 U.S.C. 78(w)(a)(1)."
            ),
            "15:6",
            False,
        ),
        (
            (
                "Section 240.12a-7 also issued under 15 U.S.C. 78a et seq., particularly secs. 3(a)(12), "
                "15 U.S.C. 78c(a)(12), 6, 15 U.S.C. 78(f), 11A, 15 U.S.C. 78k, 12, 15 U.S.C. 78(l), and 23(a)(1), "
                "15 U.S.C. 78(w)(a)(1)."
            ),
            "15:12",
            False,
        ),
        (
            (
                "Section 240.12a-7 also issued under 15 U.S.C. 78a et seq., particularly secs. 3(a)(12), "
                "15 U.S.C. 78c(a)(12), 6, 15 U.S.C. 78(f), 11A, 15 U.S.C. 78k, 12, 15 U.S.C. 78(l), and 23(a)(1), "
                "15 U.S.C. 78(w)(a)(1)."
            ),
            "15:23",
            False,
        ),
        (
            (
                "Section 240.12a-7 also issued under 15 U.S.C. 78a et seq., particularly secs. 3(a)(12), "
                "15 U.S.C. 78c(a)(12), 6, 15 U.S.C. 78(f), 11A, 15 U.S.C. 78k, 12, 15 U.S.C. 78(l), and 23(a)(1), "
                "15 U.S.C. 78(w)(a)(1)."
            ),
            "15:78k",
            True,
        ),
        (
            "Sections 240.14a-1 also issued under secs. 12, 15 U.S.C. 781, and 14, Pub. L. 99-222, 99 Stat. 1737, 15 U.S.C. 78n;",
            "15:14",
            False,
        ),
        # 49 CFR 1500 and 17 CFR 270: an act's section before its own place in the Code.
        ("Pub. L. 110-53 secs. 1408 (6 U.S.C. 1137), 1501 (6 U.S.C. 1151), and 1534 (6 U.S.C. 1184)", "6:1501", False),
        ("Pub. L. 110-53 secs. 1408 (6 U.S.C. 1137), 1501 (6 U.S.C. 1151), and 1534 (6 U.S.C. 1184)", "6:1534", False),
        ("Pub. L. 110-53 secs. 1408 (6 U.S.C. 1137), 1501 (6 U.S.C. 1151), and 1534 (6 U.S.C. 1184)", "6:1151", True),
        ("secs. 6(c) (15 U.S.C. 80a-6(c)) and 38(a) (15 U.S.C. 80a-37(a))", "15:38", False),
        # 14 CFR 13: a list that goes on after a parenthesis and opens no other title keeps its sections.
        ("(18 U.S.C. 6002, 28 U.S.C. 2461 (note)), 49 U.S.C. 106(g), 44701 (note)), 46304", "49:46304", True),
        ("6 U.S.C. 469 (c), 1140 (18 U.S.C. 842)", "6:1140", True),
        # 40 CFR 9: genuine section before the next U.S.C. title without a "secs." clause stays.
        ("21 U.S.C. 331j, 346a, 31 U.S.C. 9701", "21:346a", True),
    ],
)
def test_a_number_is_a_section_only_in_a_list_that_a_title_starts(note, section, stated):
    assert in_run(Citation(family="usc", identity=section), code_lists(note)) is stated


@pytest.fixture(scope="module")
def records():
    db, found = duckdb.connect(), Records()
    read_code_sections(db, found, read_laws(db, found))
    return found


@pytest.fixture(scope="module")
def moves():
    return read_moves(duckdb.connect())


@pytest.fixture(scope="module")
def code_names():
    return code_law_names()


@pytest.mark.parametrize(
    ("law", "name"),
    [
        # The index also files "Medicare Act", 79 Stat. 291, and "Migrant Health Act", 76 Stat. 592, under these two.
        ("1935-ch531", "Social Security Act"),
        ("1944-ch373", "Public Health Service Act"),
        # Named where section 1 went. Another name shares the page.
        ("109-171", "Deficit Reduction Act of 2005"),
        # Every name on file belongs to one division.
        (
            "111-31",
            (
                "Public Law 111-31: An act to protect the public health by providing the Food and Drug Administration "
                "with certain authority to regulate …"
            ),
        ),
        # Two acts of 1917 are chapter 53.
        ("1917-ch53", "Act of 1917, chapter 53"),
        # Two acts of 1913 are chapter 6. The other is the Newlands Act, and the table lists the sections of this one.
        ("1913-ch6", "Federal Reserve Act"),
        # Its parts share the page where it begins. GovInfo gives the name of the whole.
        ("100-203", "Omnibus Budget Reconciliation Act of 1987"),
        # Its only popular name, the Trade Secrets Act, is one section 108 pages in.
        ("1948-ch645", "Act of 1948, chapter 645"),
        # The index puts the short form, GREAT Act, first.
        ("116-103", "Grant Reporting Efficiency and Agreements Transparency Act of 2019"),
        ("1936-ch638", "Randolph-Sheppard Act / Randolph-Sheppard Vending Stand Act"),
        # The Code names titles I and II separately. GovInfo lists a rider from nine pages in.
        ("106-313", "Public Law 106-313"),
        ("107-372", "Public Law 107-372"),
        # A blank review rejects an index guess. The Code can still supply a name for the whole law.
        ("114-11", "Energy Efficiency Improvement Act of 2015"),
        ("85-624", "Amendments to the Fish and Wildlife Coordination Act"),
        ("88-210", "Carl D. Perkins Career and Technical Education Act of 2006"),
        ("90-482", "Amendments to the Fishermen's Protective Act of 1967"),
        ("96-611", "Parental Kidnaping Prevention Act of 1980 (sections 6–10)"),
        ("106-580", "National Institute of Biomedical Imaging and Bioengineering Establishment Act"),
        ("1949-ch288", "Federal Property and Administrative Services Act of 1949"),
        # A year added by the index is part of the name. An index mark is not.
        ("1951-ch378", "Defense Housing and Community Facilities and Services Act"),
        ("1914-ch323", "Clayton Act (Antitrust)"),
        # The first page names six bills, and GovInfo lists a rider printed 139 pages in.
        ("99-190", "Public Law 99-190"),
        # Its table of contents fills six pages, and every other name is a division's.
        ("117-167", "CHIPS and Science Act of 2022"),
        # Two names on the first page, with no place in the Code. Then one with a place, beside one for a part.
        ("1820-ch22", "Compromise of 1820 (Missouri) / Missouri Compromise"),
        ("1887-ch104", "Interstate Commerce Act"),
        # The index lacks this one, and gives only later acts under the next. A reader checked both.
        ("1956-ch890", "Refrigerator Safety Act"),
        ("89-10", "Elementary and Secondary Education Act of 1965"),
        ("1954-ch736", "Internal Revenue Code of 1986"),
        # Renamed whole in 2003.
        ("1940-ch888", "Servicemembers Civil Relief Act"),
        # The index files a law of 1986 under this chapter by mistake.
        ("1935-ch541", "Act of 1935, chapter 541"),
    ],
)
def test_a_law_goes_by_the_name_of_the_whole_law(records, law, name):
    assert records.at(f"law/{law}")["label"] == name


def test_a_title_stays_searchable_without_naming_the_law(records):
    law = records.at("law/107-372")
    assert ["Hydrographic Services Improvement Act Amendments of 2002"] in law["alts"]
    section = records.at("usc/33-3001")["x"]["of"]
    assert section[:2] == [
        "law/107-372",
        "National Oceanic and Atmospheric Administration Commissioned Officer Corps Act of 2002",
    ]
    assert not section[4]


def test_sections_and_laws_agree_on_the_whole_law(records, code_names):
    assert records.at("usc/20-2301")["x"]["of"][1] == records.at("law/88-210")["label"]
    current = "Volunteers in the National Forests and Public Lands Act"
    assert records.at("usc/16-558a")["x"]["of"][1] == records.at("law/92-300")["label"] == current
    assert records.at("usc/43-2401")["x"]["of"][4] == "Rural Water Supply Act of 2006"
    blank = {row["law"] for row in read_act_names() if not (row["name"] or row["part"] or row["first"])}
    whole = {f"law/{law_address(k)}": name for k, (name, _) in code_names.items() if k in blank}
    nested = Counter()
    for row in records.rows:
        if not (act := row["x"].get("of")):
            continue
        law, name, _, _, within = act
        if within:
            assert within in index_names(records.at(law)["label"]), act
        if law in whole:
            assert records.at(law)["label"] == whole[law]
            if name != whole[law]:
                assert within == whole[law], act
                nested[law] += 1
    assert nested == {
        "law/109-451": 23,
        "law/100-607": 5,
        "law/96-477": 4,
        "law/107-295": 1,
        "law/100-220": 1,
        "law/99-58": 1,
        "law/114-11": 1,
    }


def test_code_notes_can_limit_a_name_to_sections_with_through(code_names):
    assert code_names["101-612"][0] == "Smith River National Recreation Area Act (sections 1–14)"


def test_govinfo_quotes_survive_once_in_the_title_and_label(records):
    coast_guard = records.at("law/85-144")
    for field in ("about", "label"):
        assert 'entitled "Coast Guard," with respect' in coast_guard[field]
    assert not [row["local"] for row in records.rows if row["list"] == "law" and '""' in row["label"]]


def test_govinfo_superscripts_and_subscripts_keep_their_text(records):
    law = records.at("law/113-111")
    for field in ("label", "about"):
        assert "9th Street" in law[field]
    assert quoted("10<SUP>th</SUP> and H<sub>2</sub>O") == "10th and H2O"
    laws = [row for row in records.rows if row["list"] == "law"]
    assert len(laws) == 30_180
    assert not any(re.search(r"</?su[bp]\b", row["label"], re.IGNORECASE) for row in laws)


def test_index_quotes_are_clean_in_search_names_browse_labels_and_cfr_law_links(records):
    for row in records.rows:
        if row["list"] == "law":
            for name in (row["label"], *row["also"], *(a[0] for a in row["alts"]), *(n[0] for n in row["x"]["names"])):
                assert "``" not in name and "''" not in name
    assert '"Buck"' in records.at("law/113-291")["label"]  # 32 CFR 114
    assert quoted('A "quoted" act and a reader’s guide') == 'A "quoted" act and a reader’s guide'


def test_section_credit_limits_names_of_acts_inside_appropriations(records):
    for section, expected in [
        ("7-2219", "Act of 1907, chapter 2907"),
        ("7-2247", "Act of 1915, chapter 144"),
        ("21-601", "Federal Meat Inspection Act"),
        ("7-7760", "Terminal Inspection Act"),
    ]:
        x = records.at(f"usc/{section}")["x"]
        assert x["of"][1] == expected
        assert [row[1] for row in x["laws"] if row[0] == x["of"][0]] == [expected]


def test_an_unlisted_chapter_needs_independent_confirmation_of_the_title(records):
    for suffix, valid in [("", False), (", Section 9999999", False), (", Section 9511a.", True)]:
        targets = [key for key, _ in title_citations("10 U.S.C. Chap 931" + suffix, records)]
        assert targets == ([records.keys["usc-title/10"]] if valid else [])


def test_a_section_names_the_act_that_it_is_part_of(records):
    section = records.at("usc/33-1251")
    act = ["law/1948-ch758", "Federal Water Pollution Control Act", "Clean Water Act"]
    assert section["x"]["of"] == [*act, "101", ""]
    # A rewritten title is itself the law. A law without a name goes by its number.
    assert "of" not in records.at("usc/49-101")["x"]
    assert records.at("usc/21-695")["x"]["of"][1] == "Act of 1948, chapter 423"
    cited = [records.at(f"usc/{one}") for one in ("42-7401", "33-1251", "49-101", "33-1321")]
    assert cited_acts(cited) == [[*act, ["33-1251", "33-1321"], ""], ["law/1955-ch360", "Clean Air Act", "", ["42-7401"], ""]]
    # One title of a law that has a name of its own keeps the name of the whole.
    lending = records.at("usc/15-1601")["x"]["of"]
    assert (lending[1], lending[4]) == ("Truth in Lending Act", "Consumer Credit Protection Act")


def test_a_law_wrote_the_sections_that_are_still_its_own(records):
    def wrote(law):
        return {local for local, *_ in records.at(f"law/{law}")["x"]["wrote"]}

    # "101-8707" in the House's table is all of title 41, and "613A" is section 613a.
    assert {"41-101", "41-3301", "41-8707"} <= wrote("111-350")
    assert "26-613a" in wrote("106-170")
    # 19 U.S.C. 1202 has only notes from this law, and they were left out of the Code.
    assert "19-1202" not in wrote("91-65")
    # Its section 2 went to 33 U.S.C. 1231, since repealed.
    assert "33-1231" not in wrote("95-474")


def test_the_page_links_only_to_places_that_have_a_record(records):
    for row in records.rows:
        for _, title, places, state in row["x"].get("sections", ()) if row["list"] == "law" else ():
            for place in (places or "").split(", ") if title else ():
                key = f"{title}-{re.sub(r' nts?$', '', place).lower()}"
                old = (state or "").startswith(("Rev. T.", "I.R.C."))
                if not old and "prec." not in place and key not in row["x"].get("unheld", ()):
                    assert records.at(f"usc/{key}"), (row["local"], key)


def test_text_that_left_a_number_says_whether_it_was_a_note(records):
    # The Gun Control Act's section is in force. Only notes under it went to title 34.
    guns = records.at("usc/18-922")["x"]
    assert guns["state"] == "current" and guns["to"] and all(here for *_, here in guns["to"])
    assert ["34", "10101", "34-10101", True, True] in [[str(move[0]), *move[1:]] for move in guns["to"]]
    # It came to be a note under section 10101, whose own text is from title 42.
    assert ["18", "922", "18-922", True, True] in [
        [str(move[0]), *move[1:]] for move in records.at("usc/34-10101")["x"]["from"]
    ]
    assert [31, "5112", "31-5112", False, False] in records.at("usc/31-321")["x"]["to"]


def test_every_public_law_since_1957_has_a_record(records):
    enacted = read_enacted()
    for congress, last in ((85, 936), (99, 664), (111, 383), (118, 274)):
        numbers = {law for law in enacted if law.startswith(f"{congress}-")}
        assert numbers == {f"{congress}-{n}" for n in range(1, last + 1)}
    held = {row["local"] for row in records.rows if row["list"] == "law"}
    # GovInfo has not printed the last three of these. Congress.gov has their titles.
    assert {f"119-{n}" for n in range(1, 165)} == {law for law in enacted if law.startswith("119-")}
    assert set(enacted) <= held
    newest = records.at("law/119-164")
    assert newest["uri"].startswith("https://www.congress.gov/") and newest["label"] != "Public Law 119-164"


def test_a_law_without_sections_still_leads_to_the_code(records):
    # The House's table names no section of these short laws, and RefSpec's index sets such rows aside.
    flag = records.at("law/100-14")["x"]
    assert flag["sections"] == [[None, "12", "1721", None]]
    assert [local for local, *_ in flag["wrote"]] == ["12-1721"]
    # The House's table does not have this one.
    week = records.at("law/93-2")
    assert week["x"]["sections"] == [] and week["x"]["act"] == ["1973-01-26", "87 Stat. 4"]


def test_the_newest_laws_come_from_the_houses_first_table(records):
    law = records.at("law/119-75")["x"]["sections"]
    assert ['7070(c) "38"', "22", "285ii", None] in law
    assert [None, "26", "9501 nt", None] in law


def test_a_law_did_not_write_a_section_that_is_younger(records):
    def wrote(law):
        return {local for local, *_ in records.at(f"law/{law}")["x"]["wrote"]}

    # The table gives all of title 26 to the tax code of 1954. The child tax credit is from 1997.
    assert "26-61" in wrote("1954-ch736") and "26-24" not in wrote("1954-ch736")
    # The act of 1956 is title 10 as a whole. Section 1074a came in 1983.
    assert "10-101" in wrote("1956-ch1041") and "10-1074a" not in wrote("1956-ch1041")
    # Two sections share 40 U.S.C. 3318, and this law wrote the older one. Title 51 is from 2010, so the table's
    # number for a law of 1990 can only be the number of today.
    assert "40-3318" in wrote("116-30") and "51-70901" in wrote("101-611")
    # The law that wrote title 40 anew as "101-18304" is from 2002, and the old section 486 was gone by then.
    assert "40-121" in wrote("107-217") and "40-486" not in wrote("107-217")
    assert records.at("usc/40-486")["x"]["laws"] == []


@pytest.mark.parametrize(
    ("law", "other", "before"),
    [("95-1", "95-2", True), ("95-2", "95-1", False), ("1956-ch3", "85-1", True), ("1956-ch3", "1956-ch9", False)],
)
def test_laws_are_ordered_by_congress_and_number(law, other, before):
    assert passed_before(law, other) is before


def test_a_law_follows_its_text_through_a_rewritten_title(records, moves):
    # The Pipeline Safety Act of 1979 wrote 49 U.S.C. 1680, which is 49 U.S.C. 60108 since 1994.
    assert ["49-60108", "105(a)", "49 U.S.C. § 1680", 1] in [row[:4] for row in records.at("law/96-129")["x"]["moved"]]
    # The Air Carrier Access Act of 1986 wrote part of 49 U.S.C. 1374, which was split among several sections.
    split = [row for row in records.at("law/99-435")["x"]["moved"] if row[2] == "49 U.S.C. § 1374"]
    assert "49-41705" in {row[0] for row in split}
    assert all(row[3] == 6 for row in split)
    # Before 1956 the same numbers in title 10 meant other sections, so the table of the 1990s says nothing.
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


@pytest.mark.parametrize(
    ("law", "title", "old", "new"),
    [
        # The Miller Act.
        ("1935-ch642", "40", "270b", {("40", "3133")}),
        # Title 38 was rewritten in 1958 and renumbered in 1991. Both roads end at the same section.
        ("85-56", "38", "2310", {("38", "1110")}),
        ("88-450", "38", "310", {("38", "1110")}),
        # Table I gives 5 U.S.C. 3346, but Congress wrote another section with that number in 1998.
        ("1950-ch1", "5", "5", {None}),
        # Table I gives 10 U.S.C. 3062, now a section on contracts. The Army's section is 7062.
        ("1950-ch383", "10", "1b", {("10", "7062")}),
        # Other numbers were in use before the tax code of 1939.
        ("1938-ch289", "26", "23", ()),
    ],
)
def test_a_rewrite_leads_to_the_section_that_holds_the_text_now(moves, law, title, old, new):
    assert moved(moves, law, title, old, "Rev. T.") == new


def test_double_rewrites_chain_without_breaking_title_38(moves):
    # Old title 17 (1947) chains through 17-2 (1948-1976); old title 39 (1960) chains through 39-2 (1961-1970).
    assert ("17", "106") in moved(moves, "1947-ch391", "17", "1", "Rev. T.")
    assert moved(moves, "1947-ch391", "17", "2", "Rev. T.") == {("17", "301")}
    assert moved(moves, "1960-ch1", "39", "255", "Rev. T.") == {("39", "3003")}
    # Title 38 sections already tracked directly in standing.tsv keep their 1958 identity.
    assert moved(moves, "85-56", "38", "3306", "Rev. T.") == {("38", "7107")}
    assert moved(moves, "85-56", "38", "695", "Rev. T.") == {("38", "4101")}


def test_authority_text_normalization_notes_and_statute_span_guard():
    assert normalize_authority_text("42 U.S.C. 1320d-1320d-9;") == "42 U.S.C. 1320d to 1320d-9;"
    assert "28:2461" in note_only_usc("28 U.S.C. 2461 note")
    assert "49:44703" in note_only_usc("Pub. L. 114-190 (49 U.S.C. 44703 note)")
    assert "42:1320d-2" in note_only_usc("sec. 264 (42 U.S.C. 1320d-2(note))")
    assert "28:2461" not in note_only_usc("28 U.S.C. 2461, 2461 note")
    pages = Pages.read()
    assert pages.law(61, 1180) is None
    assert Pages({}, {61: {"1947:161": {190, 4403}}}).law(61, 190) == "1947:161"
    assert Pages({}, {61: {"1947:161": {190, 4403}}}).law(61, 1180) is None


def test_a_section_goes_by_its_number_and_heading(records):
    def name(section):
        return records.at(f"usc/{section}")["label"]

    assert name("42-7401") == "42 U.S.C. § 7401: Congressional findings and declaration of purpose"
    # Two sections share this number. A repealed section has only its number.
    assert name("40-3318") == (
        "40 U.S.C. § 3318: Availability of Federal building project information / Lactation room in public buildings"
    )
    assert name("2-31a") == "2 U.S.C. § 31a"
    assert "42 U.S.C. § 7401" in records.at("usc/42-7401")["also"]


def test_a_cited_range_says_whether_one_act_holds_all_of_it(records):
    def whole(first, last, *between):
        return in_one_act(records, [f"7-{first}", f"7-{last}"], [records.keys[f"usc/7-{one}"] for one in between])

    assert whole("7481", "7491", "7482", "7486")  # the Popcorn Act
    assert not whole("7481", "7491", "7401")  # a section of the 1996 law that is not in that act
    assert not whole("7481", "8301")  # and the Animal Health Protection Act
    assert not whole("7481", "74910")  # no such section
    # Positive-law title (title 49) where every section lacks "of" still counts as one act.
    assert in_one_act(records, ["49-101", "49-105"], [records.keys["usc/49-102"], records.keys["usc/49-103"]])


@pytest.mark.parametrize(
    ("note", "sections", "state"),
    [
        ("33 U.S.C. 1251 et seq.", "1251", "all"),
        ("Sec. 504, Rehabilitation Act of 1973, Pub. L. 93-112, 87 Stat. 394 (29 U.S.C. 794).", "794", "all"),
        ("5 U.S.C. 552; E.O. 12600, 52 FR 23781, 3 CFR, 1987 Comp., p. 235, unless otherwise noted.", "552", "all"),
        ("21 U.S.C. 821. Link to an amendment published at 91 FR 77731, Dec. 2, 2026.", "821", "all"),
        # 14 CFR 201, 46 CFR 349, 40 CFR 1 and 48 CFR 1303 each cite something that no list here holds.
        ("5 U.S.C. 1008; 49 U.S.C. Chapters 401, 411, 413, 415, 417; 14 CFR 1.", "1008", "some"),
        ("10 U.S.C. chapter 4 and 10 U.S.C. chapter 137 legacy provisions; 51 U.S.C. 20113.", "20113", "some"),
        # Whole chapters lead to their title.
        ("5 U.S.C. 1008; 49 U.S.C. Subtitle I and Chapters 401, 411, 413, and 415.", "1008", "chapters"),
        ("29 U.S.C. 49k; 38 U.S.C. chapters 41 and 42, 29 U.S.C. 49k", "49k", "chapters"),
        ("Merchant Marine Act, 1936 (46 App. U.S.C. 1114(b)); 38 U.S.C. 4301 et seq.; 49 CFR 1.66", "4301", "some"),
        ("5 U.S.C. 552; Reorganization Plan No. 3 of 1970, 84 Stat. 2086 (July 9, 1970).", "552", "some"),
        ("12 U.S.C. 1851; 1811 et seq.; and 5412.", "1851 5412", "some"),
        ("41 U.S.C. 414; 48 CFR 1.301-1.304.", "414", "some"),
        ("16 U.S.C. 470 a-1, a-2, d.", "470a-1", "some"),
        ("7 U.S.C. 136a, d, and w.", "136a", "some"),
        ("16 U.S.C. 2103(d) & 2109(e).", "2103", None),
        ("21 U.S.C. 802, 871(b) 890.", "802 871", None),
        # Unlinked hyphenated sections and ranges must not pass just because their prefix is linked.
        ("42 U.S.C. 300gg through 300gg-63, 300gg-11 300gg-91, and 300-gg92, as amended.", "300gg 300gg-63 300gg-11 300gg-92", None),
        ("16 U.S.C. 825s, 832-8321, 838-838k, 839-839h.", "825s 832 838 838k 839 839h", None),
        ("Sec. 402, Pub. L. 89-80; 79 Stat. 244, as amended (42 U.S.C. 1962-1962d-5), unless otherwise noted.", "1962", None),
        ("Sec. 402, Pub. L. 89-80; 79 Stat. 244, as amended (42 U.S.C. 1962-1962d-5), unless otherwise noted.", "1962 1962d-5", "all"),
        ("12 U.S.C. 1702-1715z-21; 42 U.S.C. 3535(d).", "1702 3535", None),
        ("12 U.S.C. 1702-1715z-21; 42 U.S.C. 3535(d).", "1702 1715z-21 3535", "all"),
        ("21 U.S.C. 321-393; 42 U.S.C. 241, 262, 263b-263n, 264.", "321 393 241 262 263b 264", None),
        ("20 U.S.C. 1071—1087-2, 1078-6(a)(5).", "1071 1087 1078-6", None),
        # Abbreviated numeric ranges still pass when both expanded endpoints are linked.
        ("5 U.S.C. 552, 591-96.", "552 591 596", "all"),
        ("5 U.S.C. 552, 591-96.", "552 591", None),
        # Words and pages that may or may not mean another law.
        ("Sec. 5, 23 Stat. 101; 43 U.S.C. 1464.", "1464", None),
        ("31 U.S.C. 321, Treasury Order 170-09.", "321", None),
        ("5 U.S.C. 301; Executive order of October 7, 2022.", "301", None),
        ("42 U.S.C. 303 and 1383 (note).", "303 1383", None),
    ],
)
def test_a_note_is_wholly_linked_only_when_nothing_else_is_left_in_it(note, sections, state):
    names = {"Rehabilitation Act of 1973"}
    assert what_is_linked(normalize_authority_text(note), names, Pages.read(), set(sections.split())) == state


@pytest.mark.parametrize(
    ("note", "read"),
    [
        ("42 U.S.C.4332; 22 U.S.C. 2381.", "42 U.S.C. 4332; 22 U.S.C. 2381."),
        ("15 U.S.C. § 272(b)(1) and (c)(3) and § 2781.", "15 U.S.C. § 272(b)(1) and (c)(3) and 2781."),
        ("16 U.S.C. 470aa-mm; 470aaa-aaa-11", "16 U.S.C. 470aa to 470mm; 470aaa to 470aaa-11"),
        ("16 U.S.C. 742j-l; 42 U.S.C. 1973aa-la", "16 U.S.C. 742j-1; 42 U.S.C. 1973aa-1a"),
        ("16 U.S.C. 742a-j-l", "16 U.S.C. 742a to 742j-1"),
        ("5 U.S.C. 301; Pub. L. 101-1, and § 5.", "5 U.S.C. 301; Pub. L. 101-1, and § 5."),
        # 45 CFR 96 repeats "§ " across a list; 29 CFR 102 cites dotted CFR section "§ 102.119".
        (
            "42 U.S.C. 300w et seq., § 300x et seq., § 300y et seq., § 701 et seq., § 8621 et seq., § 9901 et seq., § 1397 et seq., 5 U.S.C. § 301.",
            "42 U.S.C. 300w et seq., 300x et seq., 300y et seq., 701 et seq., 8621 et seq., 9901 et seq., 1397 et seq., 5 U.S.C. § 301.",
        ),
        (
            "5 U.S.C. 552(a)(4)(A), and § 102.119 also issued under 5 U.S.C. 552a(j).",
            "5 U.S.C. 552(a)(4)(A), and § 102.119 also issued under 5 U.S.C. 552a(j).",
        ),
        # 17 CFR 240. Section 781 is on energy planning, and 78l is section 12 of the Securities Exchange Act.
        ("also issued under secs. 12, 15 U.S.C. 781, and 14", "also issued under secs. 12, 15 U.S.C. 78l, and 14"),
        ("15 U.S.C. 764, 781.", "15 U.S.C. 764, 781."),
    ],
)
def test_a_note_is_read_as_it_was_meant(note, read):
    assert normalize_authority_text(note) == read


def test_an_old_section_number_is_in_use_and_its_text_has_a_new_place(records):
    ended = {f"{row['title']}-{row['first']}" for row in read_rows(REUSED) if row["now"].endswith("(repealed)")}
    assert ended == {"10-133"}
    for told in read_reused().values():
        for numbers, (*_, places) in told:
            for one in [*(number.replace(":", "-") for number in numbers), *places]:
                section = records.at(f"usc/{one}")
                # The range 10 U.S.C. 7621 to 7623 takes in a number that nothing holds now.
                assert section is None or section["x"]["state"] == "current" or one in ended | {"10-7623"}, one


def test_sections_are_in_the_order_of_the_code():
    ordered = ["470", "470-1", "470a", "470a-1", "470a-2", "470b", "470aa", "470mm", "470aaa", "470aaa-11", "471"]
    assert sorted(sorted(ordered), key=section_order) == ordered


def test_a_hyphen_printed_in_the_wrong_place_does_not_cut_a_section_short():
    # 45 CFR 148 and 24 CFR 267. Without this, the first leads to 42 U.S.C. 300, on family planning.
    assert normalize_authority_text("300gg-91, and 300-gg92") == "300gg-91, and 300gg-92"
    assert normalize_authority_text("15 U.S.C. 78-o-11") == "15 U.S.C. 78o-11"
    assert normalize_authority_text("42 U.S.C. 1395w-101, 300gg-11") == "42 U.S.C. 1395w-101, 300gg-11"


def test_the_three_acts_of_the_old_title_5_appendix_lead_to_the_code_of_today(records):
    def went(law):
        return [row[:4] for row in records.at(f"law/{law}")["x"]["moved"]]

    # The Inspector General Act of 1978, § 3, the Ethics in Government Act of 1978, § 101, and FACA, § 2.
    assert ["5-403", "3", "Inspector General Act § 3 (5 U.S.C. App.)", 1] in went("95-452")
    assert any(row[0] == "5-13103" and row[2].startswith("Ethics in Government Act § 101") for row in went("95-521"))
    assert any(
        row[0].startswith("5-100") and row[2].startswith("Federal Advisory Committee Act") for row in went("92-463")
    )
    # A later law that only amended the first act leads to the section that it wrote.
    assert any(row[2].startswith("Inspector General Act") for row in went("110-409"))


def test_govinfo_first_page_fixes_match_printed_statutes():
    enacted = read_enacted()
    for law, page, granule in (
        ("90-347", "82 Stat. 184", "STATUTE-82-Pg184"),
        ("90-348", "82 Stat. 184", "STATUTE-82-Pg184"),
        ("94-284", "90 Stat. 503", "STATUTE-90-Pg508"),
        ("99-551", "100 Stat. 3071", "STATUTE-100-Pg3074"),
        ("99-602", "100 Stat. 3358", "STATUTE-100-Pg3359"),
        ("99-603", "100 Stat. 3359", "STATUTE-100-Pg3445"),
    ):
        assert (enacted[law]["page"], enacted[law]["govinfo"]) == (page, granule), law
    pages = Pages.read()
    assert pages.around(82, 184) == (["90-347", "90-348"], ["90-346"], True)
    assert pages.around(90, 503) == (["94-284"], ["94-283"], True)
    assert pages.around(100, 3071) == (["99-551"], ["99-550"], True)
    assert pages.around(100, 3358) == (["99-602"], ["99-601"], True)
    assert pages.around(100, 3359) == (["99-603"], ["99-602"], True)


def test_retroactive_amendments_follow_the_1939_tax_code_only_when_table_iii_says_so(moves, records):
    assert moved(moves, "85-866", "26", "3711", "Rev. T.") == {("26", "6333")}
    assert moved(moves, "85-866", "26", "3711", None) == ()
    assert moved(moves, "86-1", "26", "3711", "Rev. T.") == ()
    assert moved(moves, "1955-ch663", "26", "3416", "Rev. T.") == {None}
    tax = records.at("law/85-866")["x"]
    assert any(old == "26 U.S.C. § 3711" and local == "26-6333" for local, _, old, *_ in tax["moved"])
    assert all(old != "26 U.S.C. § 3772" for _, _, old, *_ in tax["moved"])  # note only
