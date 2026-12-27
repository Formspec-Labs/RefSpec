"""List the laws that GovInfo has no law page for yet, from the status file of the bill that each one was.

usage: python3 -I recent.py FOLDER > recent.tsv

FOLDER holds one BILLSTATUS XML file for each law. The columns are those of laws.tsv, with the bill's page on
Congress.gov in place of GovInfo's ID. A bill can become law with other text than it began with, and the file then still
gives the first text's official title. So a title counts if Congress agreed to it with the text or amended it, or if
the bill kept one name all along. Otherwise the law has only its short title.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

KINDS = {"HR": "house-bill", "S": "senate-bill", "HJRES": "house-joint-resolution", "SJRES": "senate-joint-resolution"}
COLUMNS = ("law", "date", "page", "title", "short_title", "govinfo")


def read(path):
    bill = ET.parse(path).getroot().find("bill")
    said = lambda at, node=bill: " ".join((node.findtext(at) or "").split())  # noqa: E731
    laws = [law for law in bill.iterfind("laws/item") if law.findtext("type") == "Public Law"]
    if len(laws) != 1:
        raise SystemExit(f"{path.name} names {len(laws)} public laws")
    signed = [a.findtext("actionDate") for a in bill.iterfind("actions/item") if a.findtext("type") == "BecameLaw"]
    titles = [(said("titleType", t), said("title", t).rstrip(".")) for t in bill.iterfind("titles/item")]
    enacted = {title for kind, title in titles if kind == "Short Titles from ENR (Enrolled) bill text"}
    if enacted != {said("title")}:
        raise SystemExit(f"{path.name}: the enrolled bill is named {enacted}")
    settled = {t for kind, t in titles if kind.startswith(("Official Title as Agreed", "Official Titles as Amended"))}
    if not settled and {t for kind, t in titles if kind.startswith("Short Title") and "portions" not in kind} == enacted:
        settled = {title for kind, title in titles if kind.startswith("Official Title")}
    if len(settled) > 1:
        raise SystemExit(f"{path.name} gives several official titles: {settled}")
    number = f"{said('congress')}th-congress/{KINDS[said('type')]}/{said('number')}"
    return (
        laws[0].findtext("number"),
        min(signed),
        "",
        next(iter(settled), ""),
        *enacted,
        f"https://www.congress.gov/bill/{number}",
    )


print(*COLUMNS, sep="\t")
for row in sorted(map(read, Path(sys.argv[1]).glob("BILLSTATUS-*.xml")), key=lambda r: [int(n) for n in r[0].split("-")]):
    print(*row, sep="\t")
