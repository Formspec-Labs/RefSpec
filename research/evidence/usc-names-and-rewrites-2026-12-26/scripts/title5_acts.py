"""List the laws behind the three acts that moved from the former Appendix to Title 5 into the title itself.

usage: python3 -I scripts/title5_acts.py usc05.xml > title5-acts.tsv

Public Law 117-286 moved them on December 27, 2022. Under each section of today the House prints which section of the act
it came from and every law that wrote or changed it: "Pub. L. 95-452, § 8E, formerly § 8D, as added Pub. L. 100-504,
title I, § 102(f), ...; renumbered § 8E, Pub. L. 103-204, § 23(a)(3), ...". A law that added a section wrote it. The act
ahead of "as added" only says where the section was put.
"""

import re
import sys
import xml.etree.ElementTree as ET

USLM, HTML = "{http://xml.house.gov/schemas/uslm/1.0}", "{http://www.w3.org/1999/xhtml}"
FROM = re.compile(r"5 U\.S\.C\. App\. \((FACA|IGA|EGA) (?:§§? ?|Sec\. )(\d+[A-Z]*)(.*)\)$")
LAW = re.compile(r"Pub\. L\. (\d+-\d+)(.*?)(?=, [A-Z][a-z]+\.? \d+, \d{4}|, formerly|, Pub\. L\.|$)")
PLACE = re.compile(r"§§? ?(.+)")


def words(node):
    return " ".join("".join(node.itertext()).split()).replace("–", "-").replace("\u2011", "-")


print("law", "act_section", "act", "old_section", "part", "section", sep="\t")
rows, odd = [], []
for section in ET.parse(sys.argv[1]).iter(f"{USLM}section"):
    for note in section.iterfind(f".//{USLM}note[@topic='historicalAndRevision']"):
        for row in note.iter(f"{HTML}tr"):
            cells = [words(cell) for cell in row.iterfind(f"{HTML}td")]
            if len(cells) != 3 or "5 U.S.C. App. (" not in cells[1]:
                continue
            source = FROM.match(cells[1])
            now = re.match(r"\d+", cells[0] or section.get("identifier").rpartition("/s")[2])
            if not source or not now:
                odd.append(cells[:2])
                continue
            for clause in cells[2].split(";"):
                clause = clause.partition("as added ")[2] or clause
                laws = list(LAW.finditer(clause))
                if not laws:
                    odd.append((cells[0], clause))
                for law in laws:
                    place = PLACE.search(law[2])
                    rows.append((law[1], place[1].rstrip(".") if place else "", source[1], source[2], source[3].strip(), now[0]))
for row in dict.fromkeys(rows):
    print(*row, sep="\t")
for one in odd:
    print("not read:", one, file=sys.stderr)
