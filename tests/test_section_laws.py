"""The packaged table of the act behind each Code section is what the evidence gives, and claims no more than it says."""

import re

import pytest

from refspec.civic.laws import reach
from refspec.section_laws import RESOURCE, section_laws
from tools import build_section_laws as builder


def test_the_resource_is_what_the_evidence_gives():
    assert (builder.ROOT / "src/refspec" / RESOURCE).read_bytes() == builder.build()


def test_empty_fields_keep_their_tabs_and_values_have_no_padding():
    for line in (builder.ROOT / "src/refspec" / RESOURCE).read_text().splitlines():
        fields = line.split("\t")
        assert len(fields) == 7 and all(value == value.strip() for value in fields), line


@pytest.mark.parametrize(
    ("credit", "read"),
    [
        (
            "June 30, 1948, ch. 758, title I, § 101, as added Pub. L. 92-500, § 2, Oct. 18, 1972",
            ("1948:758", "title I", "101"),
        ),
        # The place in the bill counts, not that of the clause that passed the bill by reference.
        ("Pub. L. 106-387, § 1(a) [title IX, § 902], Oct. 28, 2000, 114 Stat. 1549", ("106-387", "§1(a), title IX", "902")),
        (
            "Pub. L. 115-232, div. A, title XVII, § 1742, Aug. 13, 2018, 132 Stat. 2208.)",
            ("115-232", "div. A, title XVII", "1742"),
        ),
        ("R.S. § 462.)", None),
    ],
)
def test_a_credit_starts_with_the_law_that_the_section_is_part_of(credit, read):
    assert builder.read_credit(credit) == read


@pytest.mark.parametrize(
    ("place", "name", "also"),
    [
        (("33", "1251"), "Federal Water Pollution Control Act", "Clean Water Act"),
        (("15", "1211"), "Refrigerator Safety Act", ""),
        (("20", "1681"), "Education Amendments of 1972", "Title IX"),
        # One law, whose titles go by names of their own.
        (("15", "1601"), "Truth in Lending Act", ""),
        (("15", "1671"), "Consumer Credit Protection Act", ""),
        (("15", "1692"), "Fair Debt Collection Practices Act", ""),
        (("42", "300g"), "Safe Drinking Water Act", ""),
        (("42", "201"), "Public Health Service Act", ""),
        # The index files a law of 1969 under this act of 1966, which only renamed it later.
        (("16", "668dd"), "National Wildlife Refuge System Administration Act of 1966", ""),
        # The index's name for this law belongs to its title I alone. The Code names title II, which holds this section.
        (("33", "3002"), "National Oceanic and Atmospheric Administration Commissioned Officer Corps Act of 2002", ""),
        # No source gives the law of 1948 behind 21 U.S.C. 695, on who pays for meat inspection, a name.
        (("21", "695"), "", ""),
        # Division-only override in names.tsv applies to nested "div. I, title ..." credits.
        (("22", "6711"), "Chemical Weapons Convention Implementation Act of 1998", ""),
        (("22", "6771"), "Chemical Weapons Convention Implementation Act of 1998", ""),
        # Second-session FY+1 Public Laws (previously dropped by the off-by-one year check).
        (("2", "30a"), "Legislative Branch Appropriations Act, 1991", ""),
        (("15", "2056d"), "Consolidated Appropriations Act, 2021", ""),
        (("15", "4112"), "James M. Inhofe National Defense Authorization Act for Fiscal Year 2023", ""),
        # The Code names this law, and the House's index does not.
        (("16", "4201"), "African Elephant Conservation Act", ""),
        # Pub. L. 106-554 passed nine bills, and several have a title I. This is the one for Congress's own offices.
        (("2", "1903"), "Consolidated Appropriations Act, 2001", ""),
        # One section of one of those bills passed a tenth.
        (("16", "460ppp-1"), "Black Rock Desert-High Rock Canyon Emigrant Trails National Conservation Area Act of 2000", ""),
        # Title IV of the Clean Air Act was noise pollution in 1970 and acid rain in 1990, and both have a § 402.
        (("42", "7641"), "Noise Pollution and Abatement Act of 1970", ""),
        (("42", "7651a"), "Clean Air Act", ""),
        # The House says that "this title" should be "subtitle", with its sections.
        (("34", "12291"), "Violence Against Women Act of 1994", ""),
        # The credit prints title II by mistake.
        (("16", "1455a"), "Coastal Zone Management Act of 1972", ""),
        # The House says that "this title" probably means a subtitle, which does not hold this section.
        (("22", "10701"), "National Defense Authorization Act for Fiscal Year 2026", ""),
        # "This subpart" is §§ 551-554 of title V. This is § 542.
        (("29", "2701"), "Improving America's Schools Act of 1994", ""),
        # Parts B and C of one act of 1916 number their sections anew. 16 U.S.C. 490 is in neither.
        (("7", "71"), "United States Grain Standards Act", ""),
        (("7", "241"), "United States Warehouse Act", ""),
        (("16", "490"), "", ""),
        # "The following [amending section 76o of this title]" names one amendment, not title I of the law.
        (("25", "13b"), "", ""),
        # "This title [...] (and title IV of division B [...])" still names this title.
        (("42", "17901"), "Health Information Technology for Economic and Clinical Health Act", ""),
        # One old appropriation act holds the meat inspection act, and foresters' pay ten pages on.
        (("21", "601"), "Federal Meat Inspection Act", ""),
        (("16", "499"), "", ""),
        (("7", "7760"), "Terminal Inspection Act", ""),
        (("7", "384"), "", ""),
        # Every paragraph of this one is "§ 1". The index places its act in title 21.
        (("21", "151"), "Animal Virus, Serum, Toxin, Antitoxin Act", ""),
        (("16", "501"), "", ""),
        # "This part" in 20 U.S.C. 7541 is not title VI of the law.
        (("20", "7541"), "Elementary and Secondary Education Act of 1965", ""),
        # Title short-title notes cover sections in that title even outside the short-title section's hundred block.
        (("33", "59c-2"), "Water Resources Development Act of 1974", ""),
        (("33", "549b"), "Water Resources Development Act of 2018", ""),
        (("29", "524a"), "Comprehensive Crime Control Act of 1984", ""),
        (("34", "50101"), "Comprehensive Crime Control Act of 1984", ""),
        # The credit of 7 U.S.C. 4203 prints title XIV for § 1542 of title XV, and names.tsv corrects it.
        (("7", "4203"), "Farmland Protection Policy Act", ""),
        # Title II's short-title note omits "ch. 814", which 27 U.S.C. 201's own credit supplies.
        (("27", "213"), "Alcoholic Beverage Labeling Act of 1988", ""),
        (("27", "215"), "Alcoholic Beverage Labeling Act of 1988", ""),
    ],
)
def test_a_section_goes_by_the_act_that_it_is_part_of(place, name, also):
    assert (section_laws()[place].name, section_laws()[place].also) == (name, also)


def test_a_section_number_is_the_named_acts_own():
    laws = section_laws()
    # Pub. L. 98-473, § 101(c) [title I, § 100]: section 100 of a bill that § 101(c) passed.
    assert (laws["25", "13b"].law, laws["25", "13b"].act_section) == ("98-473", "")
    # Section 125 of a bill is the whole of the act that goes by this name.
    assert laws["16", "460ppp-1"].name.startswith("Black Rock Desert") and laws["16", "460ppp-1"].act_section == ""
    assert laws["33", "1251"].act_section == "101"
    # A checked single-section override in names.tsv (e.g. a misprinted title credit) keeps its act section.
    assert laws["7", "4203"].act_section == "1542"


def test_a_model_agreement_does_not_replace_the_real_section():
    # 25 U.S.C. 1 is R.S. § 462. The agreement that 25 U.S.C. 5329 prints has a section 1 too.
    assert ("25", "1") not in section_laws()


def test_misfiled_later_year_renames_remain_filtered():
    import duckdb

    whole = builder.whole_names(duckdb.connect())
    for key in ("99-548", "1885:164", "88-482", "1946:80"):
        assert key not in whole
    # 89-669 is kept because the index explicitly places it in the Code ("placed").
    assert whole["89-669"] == ("National Wildlife Refuge System Administration Act of 1966", "")


def test_nothing_here_is_a_title_that_is_itself_a_law_or_an_index_mark():
    laws = section_laws().values()
    assert not {int(law.title) for law in laws} & builder.ENACTED
    assert all(re.fullmatch(r"\d+-\d+|\d{4}:\d+", law.law) for law in laws)
    assert not [law for law in laws if " / " in law.name or re.search(r"\([^)]*[a-z][^)]*\)$", law.name)]


def test_a_name_for_one_title_keeps_the_name_of_the_whole_law():
    laws = section_laws()
    assert (laws["12", "5511"].name, laws["12", "5511"].within) == (
        "Consumer Financial Protection Act of 2010",
        "Dodd-Frank Wall Street Reform and Consumer Protection Act",
    )
    assert laws["33", "1251"].within == ""
    assert laws["33", "549b"].within == "America's Water Infrastructure Act of 2018"
    assert laws["16", "1455a"].within == "Marine Resources and Engineering Development Act of 1966"
    assert laws["7", "4203"].within == "Agriculture and Food Act of 1981"
    # One act of 1940 holds two, side by side. The index gives its first title's name to the whole.
    assert (laws["15", "80b-1"].name, laws["15", "80b-1"].within) == ("Investment Advisers Act of 1940", "")
    assert laws["15", "80a-1"].name == "Investment Company Act of 1940"
    assert not [law for law in laws.values() if law.within == law.name and law.name]
    assert not [law for law in laws.values() if re.search(r"[\[\]“”‘’]", law.name + law.within)]
    assert not [law for law in laws.values() if "``" in law.name + law.within]


@pytest.mark.parametrize(
    ("unit", "aside", "part", "section", "covers"),
    [
        ("act", "", "", "1", ("", None)),
        ("title", "", "title III", "301", ("title III", None)),
        ("title", "", "title X", "1001", ("title X", None)),
        ("subtitle", " [subtitle C (§§ 1731-1733)]", "title XVII", "1731", ("title XVII", (1731, 1733))),
        ("division", "", "div. B, §1000(a)(7), div. A, title VI", "601", ("div. B, §1000(a)(7), div. A", None)),
        ("act", "", "§1(a)(9), title I", "101", ("§1(a)(9)", None)),
        ("section", "", "title V", "596", ("title V", (596, 596))),
        ("title", ' [probably should be “subtitle”, meaning subtitle B (§§ 40201-40295)]', "title IV", "40201", ("title IV", (40201, 40295))),
        ("act", " [probably should be ‘this title’, enacting this chapter]", "title II", "201", ("title II", None)),
        # Nothing printed says how far these reach.
        ("subtitle", "", "title I", "101", None),
        ("part", "", "title VI", "6301", None),
    ],
)
def test_a_short_title_covers_what_its_words_say(unit, aside, part, section, covers):
    assert reach(unit, aside, part, section) == covers
