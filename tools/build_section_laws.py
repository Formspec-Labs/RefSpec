"""Build the packaged table of the act that each U.S. Code section is part of.

    python tools/build_section_laws.py [--check]

``credits.tsv.xz`` holds the first law of every source credit. The name of an act comes from one of three places. The
narrowest wins, so a name for one title of a law beats the name of the whole law, and then the first of these:

1. ``names.tsv``, the names that a reader checked. A row with no name drops one that the index gives for a whole law and
   that names only a title of it.
2. ``short-titles.tsv.xz``, the words of the Code itself: "This title may be cited as ...".
3. The name that the explorer's reader finds for the whole law (REF-095), mostly in the House's index.
"""

import argparse
import re
import sys
from pathlib import Path

import duckdb

from refspec.section_laws import RESOURCE

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research/evidence/law-names-and-house-rules-2026-12-29"
INDEX = ROOT / "portfolio/distributions/usc-act-index-2026-08-22/usc-popular-names.parquet"
sys.path.insert(0, str(ROOT / "deploy/explorer/data"))
from read import Records, law_name, quoted, read_act_names, read_laws
from short_titles import ADDED, CREDITS, number_of, read_credit, read_short_titles, reused_titles, rows

# Titles that Congress enacted as law. Their first credit is the law that rewrote the title, which nobody cites.
ENACTED = {1, 3, 4, 5, 9, 10, 11, 13, 14, 17, 18, 23, 26, 28, 31, 32, 35, 36, 37, 38, 39, 40, 41, 44, 46, 49, 51, 54}


# The index marks two acts of one name, as in "Clayton Act (Antitrust)". Initials in brackets are the act's own.
MARK = re.compile(r" \((?=[^)]*[a-z])[^)]*\)(?= / |$)")


def read_names():
    """law -> [(title of the law, first and last section or None, name, another name, None)], the narrowest first."""
    names = {}
    for row in read_act_names():
        span = (int(row["first"]), int(row["last"])) if row["first"] else None
        names.setdefault(row["law"], []).append((row["part"], span, row["name"], row["also"], None))
    for found in names.values():
        found.sort(key=lambda one: (not one[1], not one[0]))
    return names


def whole_names(db):
    """law -> the name of the whole law and another it goes by, where the sources single one out."""
    placed = {
        f"{quoted(name)}|{key}"
        for name, key in db.execute(
            f"""SELECT DISTINCT a.name, a.table3_key FROM '{INDEX}' a JOIN '{INDEX}' b USING (name_key)
            WHERE a.content_type = 'cite' AND a.table3_key IS NOT NULL AND b.content_type = 'short-title-ref'"""
        ).fetchall()
    }
    names = {}
    for key, row in read_laws(db, Records()).items():
        if not row["code"] or row["label"].startswith(law_name(key)):
            continue
        name, also, *_ = *re.sub(MARK, "", row["label"]).split(" / "), ""
        # A later year is right for an act that was renamed, and those have a place in the Code. Else it is misfiled.
        year = re.search(r"\b(\d{4})$", name)
        made = int(key[:4]) if ":" in key else 1789 + 2 * int(key.partition("-")[0])
        if year and int(year[1]) > made and f"{row['label']}|{key}" not in placed:
            continue
        names[key] = name, also
    return names


def strays(db, whole):
    """The sections of a law of many acts that its name from the index does not cover.

    An old appropriation act holds acts that are only a paragraph of it, and the index names one for the whole law. The
    act of Mar. 4, 1907 is the Federal Meat Inspection Act from page 1260 on, and pays foresters on page 1270. Those
    paragraphs have no section number, or all have the number 1. The index says where in the Code the named act is.
    """
    places, sections = {}, {}
    for law, name, title, section in db.execute(
        f"""SELECT table3_key, name, usc_title, usc_section FROM '{INDEX}'
        WHERE content_type = 'cite' AND table3_key IS NOT NULL AND usc_title IS NOT NULL"""
    ).fetchall():
        places.setdefault((law, re.sub(MARK, "", quoted(name))), set()).add((title, re.sub(r"\W+$", "", section or "").lower()))
    for row in rows(CREDITS):
        if credit := read_credit(row["first"]):
            sections.setdefault(credit[0], []).append(
                (row["title"], row["section"].lower(), credit, ", as added " in row["first"])
            )
    found = set()
    for law, own in sections.items():
        if not (named := places.get((law, whole.get(law, ("",))[0]))):
            continue
        titles, plain = {title for title, _ in named}, all(section in ("", "1") for _, _, (*_, section), _ in own)
        for title, number, (_, part, section), added in own:
            paragraph = not section and not part and not added
            if (title, number) not in named and (paragraph or (plain and title not in titles)):
                found.add((title, number))
    return found


def told_names(whole):
    """law -> [(title of the law, first and last section or None, name, "", the laws that it came with or None)] in the Code's own words.

    A name that the index has too keeps the index's spelling and its second name. Two names for one whole law are left out.
    So is a whole law's name from the index that the Code gives to one title, which is dropped from ``whole``.
    """
    names, reused = {}, reused_titles()
    for law, found in read_short_titles().items():
        known, whole_ones = whole.get(law, ("", "")), set()
        if known[0].casefold() in {name.casefold() for part, span, name, *_ in found if part or span}:
            known = whole.pop(law) and ("", "")
        for part, span, name, _, words in found:
            if part or span:
                # In a title that Congress filled twice, the name is for the sections of the law that it came with.
                by = frozenset(re.findall(r"\d+-\d+", words)) if (law, part) in reused else None
                names.setdefault(law, []).append((part, span, name, "", by))
            elif not (known[0] and known[0].casefold() in words.casefold()):
                whole_ones.add(name)
        if len(whole_ones) == 1:
            names.setdefault(law, []).append(("", None, whole_ones.pop(), "", None))
    return names


def build() -> bytes:
    db = duckdb.connect()
    checked, whole = read_names(), whole_names(db)
    astray = strays(db, whole)  # Before told_names, which drops some of the index's names.
    told = told_names(whole)
    lines, seen, used = ["title\tsection\tlaw\tact_section\tname\talso\twithin"], set(), set()
    for row in rows(CREDITS):
        place = row["title"], row["section"].lower()
        credit = read_credit(row["first"])
        # 25 U.S.C. 5329 prints a model agreement with a "section 1" and a credit of its own, after the real 25 U.S.C. 1.
        again = place in seen
        seen.add(place)
        if int(row["title"]) in ENACTED or not credit or again:
            continue
        law, part, section = credit
        number, fits, added = number_of(section), [], ADDED.search(row["first"])
        for rank, names in enumerate((checked.get(law, ()), told.get(law, ()))):
            for its_part, span, *name, by in names:
                if by and not (added and added[1] in by):
                    continue
                if not its_part and not span and place in astray:
                    continue
                if (its_part in ("", part) or (its_part and part.startswith(f"{its_part}, "))) and (
                    not span or span[0] <= number <= span[1]
                ):
                    width = span[1] - span[0] if span else 10**6
                    fits.append((not span and not its_part, width, -len(its_part), rank, name, (law, its_part, span)))
        used |= {fit[5] for fit in fits if fit[3] == 0}
        dropped = any(fit[3] == 0 and not fit[4][0] for fit in fits)
        name = min((fit for fit in fits if fit[4][0]), default=None)
        alone = name and name[3] == 1 and section.isdigit() and name[5][2] == (number, number)
        # The law's own name: a checked one, one that the Code tells, or the index's.
        own = min((fit for fit in fits if fit[0] and fit[4][0]), default=None)
        own = own[4] if own else ("", "") if dropped or place in astray else whole.get(law, ("", ""))
        name = name[4] if name else own
        # "Pub. L. 98-473, § 101(c) [title I, § 100]" is section 100 of the bill that the law passed, not of the law.
        # An act that is one section of its law, such as § 1256 of a defense law, has no section of that number either.
        if alone or ("§" in part and name == own):
            section = ""
        lines.append("\t".join((*place, law, section, *name, own[0] if own[0] != name[0] else "")))
    if idle := {(law, part, span) for law, rows in checked.items() for part, span, *_ in rows} - used:
        raise SystemExit(f"No section of the Code is in these parts: {sorted(idle, key=str)}")
    return ("\n".join(lines) + "\n").encode("utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing, and fail if the resource is out of date")
    made, path = build(), ROOT / "src/refspec" / RESOURCE
    if not parser.parse_args().check:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(made)
    elif path.read_bytes() != made:
        sys.exit(f"Out of date: {path}")
