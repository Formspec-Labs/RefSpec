"""List every public law since 1957 from GovInfo's metadata.

usage: python3 -I laws.py FOLDER > laws.tsv

FOLDER holds one MODS file for each volume of the Statutes at Large and each law not yet in a volume. The volumes
print the law's number, date, page and official title. Only the newer files give a short title that is the law's own:
those of the volumes also list names of divisions, index entries and runs of misread text.

Laws are numbered in the order they were made. A date that does not fit that order is a mistake somewhere, such as
1941 for a law of 2008, so it is left empty.
"""

import html
import re
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

PART = re.compile(
    r'<relatedItem [^>]*type="constituent".*?(?=<relatedItem [^>]*type="constituent"|</mods>)',
    re.DOTALL,
)
# GovInfo prints this page of 2009 as Public Law 110-78, a law of 2007. The same entry's own law tag says 111-78.
MISPRINTS = {"STATUTE-123-Pg2085": "111-78"}
# GovInfo's MODS metadata mis-indexes the starting page of these laws (swapped granule ID, mis-segmented neighbor,
# or last page recorded as start). Each value is (printed first page, GovInfo granule) verified against the PDF.
FIRST_PAGE_FIXES = {
    "90-347": ("82 Stat. 184", "STATUTE-82-Pg184"),
    "94-284": ("90 Stat. 503", "STATUTE-90-Pg508"),
    "99-551": ("100 Stat. 3071", "STATUTE-100-Pg3074"),
    "99-602": ("100 Stat. 3358", "STATUTE-100-Pg3359"),
    "99-603": ("100 Stat. 3359", "STATUTE-100-Pg3445"),
}


def first(pattern, text):
    found = re.search(pattern, text, re.DOTALL)
    return " ".join(html.unescape(found[1]).split()) if found else ""


def in_order(dates):
    """The positions of the longest run of dates, not always next to each other, that never goes back."""
    ends, at, before = [], [], []
    for i, date in enumerate(dates):
        n = bisect_right(ends, date)
        before.append(at[n - 1] if n else None)
        ends[n : n + 1], at[n : n + 1] = [date], [i]
    i, kept = at[-1], set()
    while i is not None:
        kept.add(i)
        i = before[i]
    return kept


laws = {}


def add(law, *fields):
    if law in laws:
        raise SystemExit(f"{law} is listed twice: {laws[law]} and {fields}")
    laws[law] = fields


folder = Path(sys.argv[1])
for path in sorted(folder.glob("STATUTE-*.mods.xml")):
    for part in PART.findall(path.read_text("utf8")):
        if first(r"<granuleClass>(.*?)<", part) != "PUBLICLAW":
            continue
        page = first(r"<accessId>(.*?)<", part)
        add(
            MISPRINTS.get(page) or first(r'type="public law citation">Public Law (.*?)<', part),
            first(r"<granuleDate>(.*?)<", part),
            first(r'type="preferred citation">(.*?)<', part),
            first(r"<title>(.*?)</title>", part).rstrip("."),
            "",
            page,
        )
for path in sorted(folder.glob("PLAW-*.mods.xml")):
    law = "{}-{}".format(*re.match(r"PLAW-(\d+)publ(\d+)", path.name).groups())
    if law in laws:
        continue
    text = path.read_text("utf8")
    title, short = first(r"<titleInfo>\s*<title>(.*?)</title>", text), first(r"<shortTitle>(.*?)</shortTitle>", text)
    if first(r'type="preferred citation">Public Law (.*?)<', text) != law:
        raise SystemExit(f"{path.name} is not the page of that law")
    add(law, first(r"<dateIssued[^>]*>(.*?)<", text), "", title.rstrip("."), short, path.name.split(".")[0])

for law, (page, granule) in FIRST_PAGE_FIXES.items():
    if law in laws:
        date, _, title, short, _ = laws[law]
        laws[law] = (date, page, title, short, granule)

misdated = []
for congress in {law.split("-")[0] for law in laws}:
    own = sorted((law for law in laws if law.startswith(f"{congress}-")), key=lambda law: int(law.split("-")[1]))
    kept = in_order([laws[law][0] for law in own])
    for i in set(range(len(own))) - kept:
        misdated.append(f"{own[i]} ({laws[own[i]][0]})")
        laws[own[i]] = ("", *laws[own[i]][1:])

print("law", "date", "page", "title", "short_title", "govinfo", sep="\t")
for law in sorted(laws, key=lambda law: [int(n) for n in law.split("-")]):
    print(law, *laws[law], sep="\t")
last = Counter()
for law in laws:
    congress, number = map(int, law.split("-"))
    last[congress] = max(last[congress], number)
gaps = [f"{c}-{n}" for c in sorted(last) for n in range(1, last[c] + 1) if f"{c}-{n}" not in laws]
print(len(laws), "laws. Numbers that GovInfo does not have:", *gaps, file=sys.stderr)
print(len(misdated), "dates left out:", *sorted(misdated), file=sys.stderr)
