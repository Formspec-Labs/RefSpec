"""Read the House's Table I, "Revised Titles", into one row for each place that an old section's text went.

usage: python3 -I scripts/table1.py usctable1.html.xz former-sections.tsv

A row with no new section is text that went nowhere that this table states: repealed, eliminated, left as a note, only
"See", or words that this script does not read. A row whose `last` is set covers every old section in that range.
"""

import html
import lzma
import re
import sys

SECTION = r"\d+[A-Za-z]*(?:-\d+[A-Za-z]*)*"
PARTS = r"(?:\(\w{1,5}\))+(?:(?:-| to | through )(?:\(\w{1,5}\))+)?"
# "(1st sentence)", "(less (a))", "(related to 49:1373(c)(3))", but not a subsection such as "(a)" or "(iii)".
ASIDE = r" ?\((?!\w{1,5}\))(?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"
ACT = r"^(FACA|IGA|EGA) §§? "
unread = []
stems = set()  # Of the table at hand: "1a", because "1a-1" can only be a section. So "1a-14" and "1a-7b" are too, not ranges.


def order(section):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"\d+|[A-Za-z]+", section)]


def text(cell):
    cell = re.sub(r"<[^>]+>", "", re.sub(r"<br ?/?>", " ", cell))
    return " ".join(html.unescape(cell).replace("\u2013", "-").split())


def ends(item):
    """("865", "867") for a range, ("498c-5", "") for a section, None for anything else."""
    if letters := re.fullmatch(r"(\d+)([a-z])-([a-z])", item):  # "744h-l"
        return letters[1] + letters[2], letters[1] + letters[3]
    if re.fullmatch(SECTION, item):
        for dash in re.finditer("-", item):
            first, last = item[: dash.start()], item[dash.end() :]
            if first in stems and re.match(r"\d*", last)[0] != re.match(r"\d+", first)[0]:
                break
            if last[0].isdigit() and order(first) < order(last):
                return first, last
        return item, ""
    if pair := re.fullmatch(rf"({SECTION}) (?:to|through) ({SECTION})", item):
        return pair.groups()
    return None


def items(words):
    """Each section or range in a list, without its subsections. A bare "(b)" belongs to the section before it."""
    for item in re.sub(PARTS, "", words).split(","):
        if item := re.sub(r"^and |(?<=\d[a-z]) $", "", item.strip()):
            yield item


def old_sections(cell):
    words = re.sub(ASIDE, "", re.sub(r"\((notes?)\)", r"\1", cell))
    for item in items(words):
        item = re.sub(rf"^T\. 40 App\. § |{ACT}", "", item)
        if re.search(r"\bnotes?\b|\bnts?\b", item):
            continue  # A note is not the section.
        found = ends(re.sub(r" (to|through)$", "", item).strip())
        if found:
            yield found
        else:
            unread.append(("old", cell))


def new_sections(cell, title):
    """The places as (title, section), with None for text that this table does not place."""
    places = set()
    words = re.sub(r" \(See Rev\. T\. \d+ Table\)", "", cell).rstrip(".")
    # Sections of the 1954 tax code that a later law revised: "5247(d) (Rev. See 5206(a))".
    revised = r"[\w()-]+ \((?:Rev\.|Rep\.)(?:[^()]|\([^()]*\))*\)"
    if re.search(revised, words):
        places.add(None)
        words = re.sub(revised, "", words)
    first, *others = re.split(r"(?<!T)(?<!App)(?<!Rep)(?<!Elim)\. |(?<=\d)\. ", words)
    if others or re.match(r"\(|See|Rep|Elim|Omit|Prev|Transfer|Obs", first):
        places.add(None)
    if re.match(r"\(|See|Rep|Elim|Omit|Prev|Transfer|Obs", first):
        return places
    for part in first.split(";"):
        into = title
        if named := re.match(r"\s*T\. (\d+)( App\.)? §§? ", part):
            into, part = named[1] + (named[2] or ""), part[named.end() :]
        for item in items(part):
            span = ends(item)
            if span is None:
                places.add(None)
                if not re.search(r"\bnotes?\b|\bnts?\b", item):
                    unread.append(("new", cell))
            elif not span[1]:
                places.add((into, span[0]))
            elif span[0].isdigit() and span[1].isdigit():
                places |= {(into, str(n)) for n in range(int(span[0]), int(span[1]) + 1)}
            else:
                places |= {(into, span[0]), (into, span[1]), None}
    return places


def read(page):
    title, part, tables = "", "", {}
    for found in re.finditer(r"<h([1-6])[^>]*>(.*?)</h\1>|<table[^>]*>(.*?)</table>", page, re.DOTALL):
        if found[2] is not None:
            heading = text(found[2])
            if number := re.match(r"TITLE (\d+)", heading):
                title, part = number[1], ""
            elif re.match(r"[AB]\. Title", heading):
                part = heading[0]
            continue
        rows = [
            [text(cell) for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", found[3], re.DOTALL)
        ]
        old = re.match(r"Title (\d+)", rows[0][0])[1]
        name = f"{title}{part}-{sum(key.startswith(title + part + '-') for key in tables) + 1}"
        tables[name] = (old, title, [row for row in rows[1:] if not row[0].startswith("Title ")])
    return tables


if __name__ == "__main__":
    with lzma.open(sys.argv[1], "rt", encoding="utf-8") as file:
        tables = read(file.read())
    rows = set()
    for name, (old, title, pairs) in tables.items():
        stems.clear()
        for stem, last in re.findall(r"\b(\d+[a-z]+)-(\d+)\b", " ".join(cell for pair in pairs for cell in pair)):
            if int(last) <= int(re.match(r"\d+", stem)[0]):
                stems.add(stem)
        for former, new in pairs:
            app = " App." if former.startswith("T. 40 App.") else ""
            # The former Appendix to Title 5 held three acts, each with its own section numbers: "IGA § 8A(c)".
            act = re.match(ACT, former)
            for first, last in old_sections(former):
                for place in new_sections(new, title):
                    rows.add((name, act[1] if act else old + app, first.lower(), last.lower(), *(place or ("", ""))))
    with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as file:
        print("table", "old_title", "first", "last", "new_title", "new_section", sep="\t", file=file)
        for row in sorted(rows, key=lambda r: (r[0], r[1], order(r[2]), r[3:])):
            print(*row, sep="\t", file=file)
    print(len(tables), "tables,", len(rows), "rows,", len(unread), "cells not fully read")
    if "--unread" in sys.argv:
        for kind, cell in dict.fromkeys(unread):
            print(kind, "|", cell)
