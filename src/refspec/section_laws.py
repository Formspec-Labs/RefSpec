"""Which act of Congress a section of the U.S. Code is part of, and the name that act goes by.

The Code prints the answer in each section's source credit. 33 U.S.C. 1251 begins "June 30, 1948, ch. 758, title I,
§ 101, as added Pub. L. 92-500", so it is section 101 of the act of 1948, the Federal Water Pollution Control Act.
The laws after that first one only added or amended the section, and :func:`section_laws` leaves them out.

A title that Congress enacted as law, such as title 49, is itself the law, so its sections are not here. Neither are
sections from the Revised Statutes. ``name`` is empty where no source gives the act one.

``tools/build_section_laws.py`` makes the resource from ``research/evidence/law-names-and-house-rules-2026-12-29``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from types import MappingProxyType

RESOURCE = "resources/section_laws/2026-08-24.tsv"
AS_OF = "2026-08-24"  # The day of the House's files, which run through Public Law 119-102.


@dataclass(frozen=True, slots=True)
class SectionLaw:
    """``law`` is Table III's key, "92-573" or, before 1957, year and chapter as in "1948:758".

    ``within`` is the name of the whole law when ``name`` is that of one title of it, as the Consumer Financial Protection
    Act of 2010 is title X of the Dodd-Frank Wall Street Reform and Consumer Protection Act.
    """

    title: str
    section: str
    law: str
    act_section: str
    name: str
    also: str
    within: str


@cache
def section_laws() -> MappingProxyType[tuple[str, str], SectionLaw]:
    """(title, section in lower case) -> the act it is part of."""
    text = files("refspec").joinpath(RESOURCE).read_text("utf8")
    rows = (SectionLaw(**row) for row in csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))
    return MappingProxyType({(row.title, row.section): row for row in rows})
