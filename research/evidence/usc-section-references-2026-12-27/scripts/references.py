"""Write references.parquet: each section of the U.S. Code whose text cites another section, as the House marked it.

usage: uv run python research/evidence/usc-section-references-2026-12-27/scripts/references.py xml_uscAll_119-102.zip
"""

import hashlib
import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from extract_uslm_reference_edges import dedupe

from refspec.registry.uslm import read_edges

PINS = ROOT / "research/evidence/uslm-reference-edges-2026-08-07/manifest.json"
SECTION = re.compile(r"/us/usc/t(\d+)/s(\d[^/]*)(?:/.*)?")


def read(archive, pin):
    """The references in the text of one title. The count must be the one that the full extraction recorded."""
    with ZipFile(archive) as file:
        xml = file.read(pin["member"])
    if hashlib.sha256(xml).hexdigest() != pin["xmlSha256"].removeprefix("sha256:"):
        raise SystemExit(f"{pin['member']} is not the pinned file")
    rows = []
    read_edges(xml, pin["title"], Counter(), rows.append)
    found = [r for r in dedupe(rows)[0] if r["context"] == "operative" and r["edgeType"] == "uscCrossReference"]
    if len(found) != pin["operativeUscCrossReferences"]:
        raise SystemExit(f"{pin['member']} gave {len(found)} references, not {pin['operativeUscCrossReferences']}")
    return [(row["sourceSection"], row["href"]) for row in found]


def main(archive):
    pins = json.loads(PINS.read_text())["inputs"]
    pairs, left = Counter(), Counter()
    with ProcessPoolExecutor() as pool:
        for found in pool.map(read, [archive] * len(pins), pins):
            for source, target in found:
                ends = [SECTION.fullmatch(end or "") for end in (source, target)]
                if not all(ends):
                    left["an end in an appendix, or no section"] += 1
                    continue
                here, there = ((int(end[1]), end[2].lower().replace("–", "-")) for end in ends)
                if here == there:
                    left["a section citing itself"] += 1
                else:
                    pairs[*here, *there] += 1
    names = ("title", "section", "to_title", "to_section", "times")
    columns = zip(*((*pair, times) for pair, times in sorted(pairs.items())), strict=True)
    out = Path(__file__).parents[1] / "references.parquet"
    pq.write_table(pa.table(dict(zip(names, columns, strict=True))), out, compression="zstd")
    print(f"{sum(pairs.values()):,} references between {len(pairs):,} pairs of sections. Left out: {dict(left)}")


if __name__ == "__main__":
    main(sys.argv[1])
