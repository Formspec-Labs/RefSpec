"""Extract the reviewed heading IDs and their source lines from the pinned Library of Congress file."""

import csv
import gzip
import sys
from hashlib import file_digest
from pathlib import Path

import orjson

HERE = Path(__file__).resolve().parent
SHA256 = "b33adc284bfb98e39c1331927e9ffee3d73dd0b1b83342906b6ea52c408a5856"
BASE = "http://id.loc.gov/authorities/subjects/"
# These two existing MARC 150 authorities have only the general collection in this edition.
GENERAL_ONLY = {"sh85040845", "sh85056061"}


def verified(path):
    wanted = {}
    with (HERE / "matches.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            uri, label = BASE + row["heading"], row["heading_name"]
            if wanted.setdefault(uri, label) != label:
                raise ValueError(f"Conflicting labels for {uri}")
    rows = ["heading\tmarc\tline"]
    with path.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != SHA256:
            raise ValueError("Review the new LCSH edition first")
    with gzip.open(path) as source:
        for line, raw in enumerate(source, 1):
            for node in orjson.loads(raw)["@graph"]:
                uri = node.get("@id")
                if uri not in wanted or "madsrdf:authoritativeLabel" not in node:
                    continue
                code = uri.removeprefix(BASE)
                tag = node["bflc:marcKey"][:3]
                refs = node["madsrdf:isMemberOfMADSCollection"]
                collections = {ref["@id"].removeprefix(BASE) for ref in (refs if isinstance(refs, list) else [refs])}
                general_only = code in GENERAL_ONLY and tag == "150" and collections == {"collection_LCSH_General"}
                if (
                    "madsrdf:Authority" not in node["@type"]
                    or tag not in {"150", "151"}
                    or collections & {"collection_Subdivisions", "collection_UntracedReference"}
                    or ("collection_LCSHAuthorizedHeadings" not in collections and not general_only)
                    or node["madsrdf:authoritativeLabel"]["@value"] != wanted[uri]
                ):
                    raise ValueError(f"Check {code} at line {line}")
                del wanted[uri]
                rows.append(f"{code}\t{tag}\t{line}")
    if wanted:
        raise ValueError(f"Missing headings: {sorted(wanted)}")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    print(verified(Path(sys.argv[1])), end="")
