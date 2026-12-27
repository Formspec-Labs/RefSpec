"""Build the packaged table of OMB agency codes from OIRA's list and RefSpec's matches.

    python tools/build_omb_agencies.py [--check]

To refresh it, save https://www.reginfo.gov/public/do/XMLViewFileAction?f=AGY_AGENCY_LIST.xml over the evidence copy. A
code that a control number uses and nothing matches stops the build, so a new code cannot pass unseen.
"""

import argparse
import csv
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from refspec.registry.omb_inventory import AGENCY_RESOURCE, control_number_codes

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research/evidence/omb-agency-codes-2026-12-27"
# Not on the Federal Register's list: the National Gallery of Art, "Other Independent Agencies", "Other Temporary
# Commissions" and Grants.gov.
UNLISTED = {"3100", "3200", "3312", "4040"}


def build() -> bytes:
    with (EVIDENCE / "matches.tsv").open() as file:
        matches = {row["code"]: row for row in csv.DictReader(file, delimiter="\t")}
    lines, codes = ["code\tname\tacronym\tagency\tmatch"], set()
    for agency in ET.parse(EVIDENCE / "AGY_AGENCY_LIST.xml").getroot().iterfind("AGENCY"):
        code, name, acronym = (" ".join((agency.findtext(f) or "").split()) for f in ("AGENCY_CODE", "NAME", "ACRONYM"))
        match = matches.get(code, {"agency": "", "match": ""})
        lines.append("\t".join((code, name, acronym, match["agency"], match["match"])))
        codes.add(code)
    if unknown := (set(matches) | control_number_codes()) - codes:
        raise SystemExit(f"OIRA's list lacks these codes: {sorted(unknown)}")
    if unmatched := control_number_codes() - set(matches) - UNLISTED:
        raise SystemExit(f"No match says whose these codes are: {sorted(unmatched)}")
    return ("\n".join(lines) + "\n").encode("utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="write nothing, and fail if the resource is out of date")
    made, path = build(), ROOT / "src/refspec" / AGENCY_RESOURCE
    if not parser.parse_args().check:
        path.write_bytes(made)
    elif path.read_bytes() != made:
        sys.exit(f"Out of date: {path}")
