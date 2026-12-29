"""The packaged table of the act behind each Code section is what the evidence gives, and claims no more than it says."""

import re

import pytest

from refspec.section_laws import RESOURCE, section_laws
from tools import build_section_laws as builder


def test_the_resource_is_what_the_evidence_gives():
    assert (builder.ROOT / "src/refspec" / RESOURCE).read_bytes() == builder.build()


@pytest.mark.parametrize(
    ("credit", "read"),
    [
        (
            "June 30, 1948, ch. 758, title I, § 101, as added Pub. L. 92-500, § 2, Oct. 18, 1972",
            ("1948:758", "title I", "101"),
        ),
        # The place in the bill counts, not that of the clause that passed the bill by reference.
        ("Pub. L. 106-387, § 1(a) [title IX, § 902], Oct. 28, 2000, 114 Stat. 1549", ("106-387", "title IX", "902")),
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
        # The index's name for this law belongs to its title I alone, and this section is in title II.
        (("33", "3002"), "", ""),
        # Division-only override in names.tsv applies to nested "div. I, title ..." credits.
        (("22", "6711"), "Chemical Weapons Convention Implementation Act of 1998", ""),
        (("22", "6771"), "Chemical Weapons Convention Implementation Act of 1998", ""),
        # Second-session FY+1 Public Laws (previously dropped by the off-by-one year check).
        (("2", "30a"), "Legislative Branch Appropriations Act, 1991", ""),
        (("15", "2056d"), "Consolidated Appropriations Act, 2021", ""),
        (("15", "4112"), "James M. Inhofe National Defense Authorization Act for Fiscal Year 2023", ""),
    ],
)
def test_a_section_goes_by_the_act_that_it_is_part_of(place, name, also):
    assert (section_laws()[place].name, section_laws()[place].also) == (name, also)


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
