"""Build the packaged table of the act that each U.S. Code section is part of.

    python tools/build_section_laws.py [--check]

``credits.tsv.xz`` holds the first law of every source credit, and ``names.tsv`` the names that a reader checked, for
acts that go by a name for one title of a law or that the House's index files under another. A row with no name there
drops one that the index gives for a whole law and that names only a title of it. Every other name is the one that the
explorer's reader finds for the whole law (REF-095).
"""

import argparse
import csv
import lzma
import re
import sys
from pathlib import Path

import duckdb

from refspec.section_laws import RESOURCE

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research/evidence/law-names-and-house-rules-2026-12-29"
INDEX = ROOT / "portfolio/distributions/usc-act-index-2026-08-22/usc-popular-names.parquet"
sys.path.insert(0, str(ROOT / "deploy/explorer/data"))
from read import Records, law_name, read_act_names, read_laws

# Titles that Congress enacted as law. Their first credit is the law that rewrote the title, which nobody cites.
ENACTED = {1, 3, 4, 5, 9, 10, 11, 13, 14, 17, 18, 23, 26, 28, 31, 32, 35, 36, 37, 38, 39, 40, 41, 44, 46, 49, 51, 54}
CREDIT = re.compile(
    r"(?:Added )?(?:Pub\. L\. (?P<public>\d+-\d+)|\w+\.? \d+, (?P<year>\d{4}), ch\. ?(?P<chapter>\d+))"
    r"(?P<part>[^§]*)(?:§§? ?(?P<section>[\w-]+))?"
)
# A law that passed other bills by reference prints the bill's own place in brackets: "§ 1(a) [title IX, § 902]".
BILL = re.compile(r"\[(?P<part>[^\]§]*)§§? ?(?P<section>[\w-]+)")
PART = re.compile(r"(?:div\. \w+, )?title [IVXL]+\b|div\. \w+")


def read_credit(credit):
    """(law, the title of the law, the section of the law), or None for the Revised Statutes and treaties."""
    # An act that went by its section number before says "formerly", and one renamed says "Formerly act July 1, 1944".
    own = re.split(r", as added |, formerly |, (?:\w+\.? \d+, \d{4}, )?\d+[A-Z]? Stat\. ", credit)[0]
    found = CREDIT.match(own)
    if not found:
        return None
    place = BILL.search(own) or found
    part = PART.search(place["part"])
    return found["public"] or f"{found['year']}:{found['chapter']}", part[0] if part else "", place["section"] or ""


def read_names():
    """law -> [(title of the law, first and last section or None, name, another name)], the narrowest first."""
    names = {}
    for row in read_act_names():
        span = (int(row["first"]), int(row["last"])) if row["first"] else None
        names.setdefault(row["law"], []).append((row["part"], span, row["name"], row["also"]))
    for found in names.values():
        found.sort(key=lambda one: (not one[1], not one[0]))
    return names


def whole_names(db):
    """law -> the name of the whole law and another it goes by, where the sources single one out."""
    placed = {
        key
        for (key,) in db.execute(
            f"""SELECT DISTINCT a.name || '|' || a.table3_key FROM '{INDEX}' a JOIN '{INDEX}' b USING (name_key)
            WHERE a.content_type = 'cite' AND a.table3_key IS NOT NULL AND b.content_type = 'short-title-ref'"""
        ).fetchall()
    }
    names = {}
    for key, row in read_laws(db, Records()).items():
        if not row["code"] or row["label"].startswith(law_name(key)):
            continue
        # The index marks two acts of one name, as in "Clayton Act (Antitrust)". Initials in brackets are the act's own.
        name, also, *_ = *re.sub(r" \((?=[^)]*[a-z])[^)]*\)(?= / |$)", "", row["label"]).split(" / "), ""
        # A later year is right for an act that was renamed, and those have a place in the Code. Else it is misfiled.
        year = re.search(r"\b(\d{4})$", name)
        made = int(key[:4]) if ":" in key else 1789 + 2 * int(key.partition("-")[0])
        if year and int(year[1]) > made and f"{row['label']}|{key}" not in placed:
            continue
        names[key] = name, also
    return names


def build() -> bytes:
    db = duckdb.connect()
    checked, whole = read_names(), whole_names(db)
    lines, seen, used = ["title\tsection\tlaw\tact_section\tname\talso"], set(), set()
    with lzma.open(EVIDENCE / "credits.tsv.xz", "rt", encoding="utf8") as file:
        for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            place = row["title"], row["section"].lower()
            credit = read_credit(row["first"])
            if int(row["title"]) in ENACTED or not credit:
                continue
            if place in seen:
                raise SystemExit(f"Two source credits for {place}")
            seen.add(place)
            law, part, section = credit
            number = int(re.match(r"\d*", section)[0] or 0)
            name = whole.get(law, ("", ""))
            for its_part, span, *found in checked.get(law, ()):
                if (its_part in ("", part) or (its_part and part.startswith(f"{its_part}, "))) and (
                    not span or span[0] <= number <= span[1]
                ):
                    name = found
                    used.add((law, its_part, span))
                    break
            lines.append("\t".join((*place, law, section, *name)))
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
