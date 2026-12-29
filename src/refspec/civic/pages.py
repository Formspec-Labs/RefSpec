"""Which law a page of the Statutes at Large holds, for authority notes that cite a law by its page alone."""

import re
from bisect import bisect_right
from collections import defaultdict

import duckdb
from spicy_docs_citations.authority import find_public_law_citations, find_statute_citations
from spicy_docs_citations.repair.timetable import damerau_levenshtein

from refspec.civic.laws import ACTS, read_enacted
from refspec.civic.records import in_quotes

# "Pub. L. 98-502, sec. 2, 88 Stat. 1561" gives one law two ways. "Pub. L. 90-247, as amended, 88 Stat. 559" does not.
SAME_LAW = re.compile(r"(?!.*(?:amend|Stat|Pub))[^;]{0,60}", re.IGNORECASE)


class Pages:
    """Two lists place a law. GovInfo gives the first page of each public law since 1957, with no law left out, so a
    page after one law's first page and before the next law's is that law's. The House's Table III gives the pages of
    each section that went to the Code, so a page between two pages of one act is that act's.
    """

    def __init__(self, starts, acts):
        self.starts, self.acts = starts, acts

    @classmethod
    def read(cls):
        starts, acts = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(set))
        for key, law in read_enacted().items():
            if at := re.fullmatch(r"(\d+) Stat\. (\d+)", law["page"] or ""):
                starts[int(at[1])][int(at[2])].append(key)
        for key, volume, page in (
            duckdb.connect()
            .execute(f"""SELECT DISTINCT table3_key, try_cast(statutes_at_large_volume AS INTEGER) v,
            try_cast(statutes_at_large_page AS INTEGER) p FROM {in_quotes(ACTS / "usc-act-sections.parquet")}
            WHERE v > 0 AND p > 0""")
            .fetchall()
        ):
            acts[volume][key].add(page)
        return cls(starts, acts)

    def around(self, volume, page):
        """The laws that begin nearest before a page, or on it, and whether that is the page itself.

        What follows a volume's last public law is private laws, plans and proclamations, so no law is given there.
        """
        pages = sorted(self.starts.get(volume, ()))
        at = bisect_right(pages, page) - 1
        if at < 0 or at == len(pages) - 1:
            return [], [], False
        before = self.starts[volume][pages[at - 1]] if at else []
        return self.starts[volume][pages[at]], before, pages[at] == page

    def law(self, volume, page):
        """The one law on a page, or None when the lists disagree or two laws could share it."""
        acts = self.acts.get(volume, {})
        # Guard against sparse Table III outlier typos (e.g. 1947:161 pages {190, 4403} spanning 61 Stat. 1180).
        def sane_span(pages):
            span = max(pages) - min(pages)
            return span <= 500 or len(pages) >= span / 20

        inside = {key for key, pages in acts.items() if sane_span(pages) and min(pages) < page < max(pages)}
        listed = inside | {key for key, pages in acts.items() if page in pages}
        if self.starts.get(volume):
            here, _, _ = self.around(volume, page)
            return here[0] if len(here) == 1 and listed <= {*here} else None
        if len(listed) != 1:
            return None
        [key] = listed
        # An act known from one page alone may only end there.
        return key if inside or page == min(acts[key]) < max(acts[key]) else None

    def could_hold(self, law, volume, page):
        here, before, first = self.around(volume, page)
        return law in here or (first and law in before) or page in self.acts.get(volume, {}).get(law, ())

    def meant(self, law, volume, page):
        """The law a note means when it prints a number that its page contradicts, or None when that is not certain.

        Certain is a page on which one law begins, whose number is one slip away. Laws with neighboring numbers share
        pages, so those are left alone.
        """
        here, _, first = self.around(volume, page)
        if not first or len(here) != 1 or damerau_levenshtein(law, here[0]) != 1:
            return None
        (was, number), (now, other) = (map(int, key.split("-")) for key in (law, here[0]))
        return None if was == now and abs(number - other) == 1 else here[0]

    def cited(self, text):
        """The laws that a note cites by page, and the misprinted numbers in it with the law that each one means."""
        laws = [(one.start, one.end, one.citation.public_law) for one in find_public_law_citations(text)]
        found, meant = set(), {}
        for one in find_statute_citations(text):
            volume, page = one.citation.statute_volume, one.citation.statute_page
            if not volume or not page:
                continue
            printed = next((law for _, end, law in reversed(laws) if end <= one.start), None)
            gap = next((text[end : one.start] for _, end, _ in reversed(laws) if end <= one.start), "")
            # Before 1957 the Code's tables know a law by its year and chapter, so its number says nothing here.
            if printed and SAME_LAW.fullmatch(gap) and int(printed.split("-")[0]) >= 85:
                if not self.could_hold(printed, volume, page) and (law := self.meant(printed, volume, page)):
                    meant[printed] = law
                continue
            # 40 CFR 429 prints "86 Stat. 815, Pub. L. 92-500", where the law begins on page 816.
            if any(re.fullmatch(r"[,\s]*", text[one.end : start]) for start, _, _ in laws if start >= one.end):
                continue
            if law := self.law(volume, page):
                found.add(law)
        return found, meant
