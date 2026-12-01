"""Replay OIRA's pinned XML into the compact offline lookup resource."""

from __future__ import annotations

import argparse
import bz2
import hashlib
import os
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from refspec.registry.omb_inventory import REPORT_DATE, SOURCE_BYTES, SOURCE_SHA256, SOURCE_URL
from refspec.registry.pra_icr_codes import PRA_PUBLISHER
from refspec.storage import canonical_json


def build_extract(path: Path) -> bytes:
    directory = defaultdict(list)
    with path.open("rb") as source:
        if (os.fstat(source.fileno()).st_size != SOURCE_BYTES
                or "sha256:" + hashlib.file_digest(source, "sha256").hexdigest() != SOURCE_SHA256):
            raise ValueError("OMB inventory XML differs from the pinned source")
        source.seek(0)
        elements = ET.iterparse(source, events=("start", "end"))
        _, root = next(elements)
        if root.tag != "InformationCollectionRequestList" or root.get("RUNDATE") != "29 NOV 2026":
            raise ValueError("unexpected OMB inventory report vintage")
        for event, row in elements:
            if event != "end" or row.tag != "InformationCollectionRequest":
                continue
            fields = {
                "reference": row.findtext("ICRReferenceNumber"),
                "agency_code": row.findtext("AgencyCode"),
                "title": row.findtext("Title"),
                "status": row.findtext("ICRStatus"),
                # XML Schema dates carry a timezone. Keep the publisher's local calendar date.
                "concluded_date": row.findtext("OIRAConclusion/ConcludedDate/Date")[:10],
                "expiration_date": row.findtext("Expiration/ExpirationDate")[:10],
            }
            collections = [
                (child.findtext("Title"), [url.text for url in child.findall("Instruments/Instrument/URL") if url.text])
                for child in row.findall("InformationCollections/InformationCollection")
            ]
            directory[row.findtext("OMBControlNumber")].append({"request": fields, "collections": collections})
            root.clear()
    metadata = {
        "publisher": PRA_PUBLISHER, "report_date": REPORT_DATE, "source_url": SOURCE_URL,
        "source_sha256": SOURCE_SHA256, "source_bytes": SOURCE_BYTES,
    }
    return bz2.compress(canonical_json({"source": metadata, "numbers": directory}).encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xml", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(build_extract(args.xml))
