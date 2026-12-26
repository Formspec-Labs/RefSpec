"""Turn pinned RefSpec tables into the static files the explorer reads.

    python build.py --atlas DIR --release DIR --out DIR

--atlas is the `tables` directory of a full Atlas Parquet view, and --release a
downloaded US civic core release. The U.S. Code tables and the ID definitions come
from this checkout. inputs.json pins every outside file, and a mismatch stops the build.

Every record gets one number, its rank, so sorting by number sorts by usefulness:
  t/  names, 256 records a file        d/  whole records, cut at about 160 KB
  k/  hash of a key or name -> number  w/  word -> numbers, cut by first letters
  b/  each list in reading order       lists.bin  the list each record is in
Files are gzip under a .bin name, so any static host serves them untouched.
"""

import argparse
import json
import shutil
from csv import DictReader
from hashlib import sha256
from pathlib import Path

import duckdb
import orjson
from read import (
    DEFINITIONS,
    HERE,
    ROOT,
    SCHEME,
    Records,
    in_quotes,
    read_atlas,
    read_atlas_links,
    read_code_sections,
    read_definitions,
    read_glossaries,
    read_laws,
    read_registry,
)
from write import write

FORMAT = 1
SOURCES = {  # Lists the resource inventory does not carry, or carries under another page.
    "law": "https://uscode.house.gov/popularnames/popularnames.htm",
    "usc": "https://uscode.house.gov/",
    "usc-title": "https://uscode.house.gov/",
    "congress-glossary": "https://www.congress.gov/help/legislative-glossary",
    "budget-glossary": "https://www.congress.gov/help/legislative-glossary",
    "crs-subject": "https://www.congress.gov/help/field-values/legislative-subject-terms",
}


def digest(path):
    with path.open("rb") as file:
        value = sha256()
        while chunk := file.read(1 << 20):
            value.update(chunk)
    return value.hexdigest()


def check_inputs(atlas, release):
    """Compare each outside file with its pin. Returns the pins that name this build."""
    pins = json.loads((HERE / "inputs.json").read_text())
    if digest(release / "release.json") != pins["release"]:
        raise SystemExit("release.json is not the pinned release")
    members = {
        m["path"]: m["sha256"].removeprefix("sha256:")
        for m in json.loads((release / "release.json").read_text())["members"]
    }
    wanted = {atlas / name: value for name, value in pins["atlas"].items()}
    wanted |= {release / name: value for name, value in members.items() if name.endswith((".parquet", ".sqlite"))}
    for path, value in wanted.items():
        if digest(path) != value:
            raise SystemExit(f"{path} does not match its pin")
    return pins


class Sources(dict):
    """Numbers each distinct source as it is first seen."""

    def __missing__(self, key):
        self[key] = len(self)
        return self[key]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--atlas", type=Path, required=True)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--without", nargs="*", default=[], metavar="LIST", help="leave these lists out, by slug")
    args = parser.parse_args()
    pins = check_inputs(args.atlas, args.release)
    with (HERE / "lists.tsv").open() as file:
        lists = {row["slug"]: row for row in DictReader(file, delimiter="\t") if row["slug"] not in args.without}
    if len(lists) > 255:
        raise SystemExit("lists.bin holds one byte a record")
    inventory = {
        r["resourceId"]: r["officialLocator"]
        for r in json.loads((ROOT / "portfolio/resource-inventory-v0.json").read_text())["resources"]
    }
    db = duckdb.connect()
    for view, name in (
        ("resources", "resources"),
        ("labels", "labels"),
        ("statements", "statements"),
        ("releases", "releases"),
        ("derived", "derived-relations"),
    ):
        db.execute(f"CREATE VIEW {view} AS SELECT * FROM read_parquet({in_quotes(args.atlas / f'{name}.parquet')})")
    if args.without:
        keep = ", ".join(f"'{SCHEME}{row['scheme']}'" for row in lists.values())
        db.execute(f"CREATE TABLE kept AS SELECT * FROM resources WHERE scheme IN ({keep})")
        db.execute("CREATE OR REPLACE VIEW resources AS SELECT * FROM kept")
    dates = dict(db.execute("SELECT scheme, max(issued) FROM releases WHERE scheme IS NOT NULL GROUP BY 1").fetchall())
    extra = {
        "law": "2026-08-22",
        "congress-glossary": "2026-08-04",
        "budget-glossary": "2026-08-04",
        "usc": "2026-08-24",
        "usc-title": "2026-08-24",
        "id": "",
        "agency": "2026-12-05",
    }
    for row in lists.values():
        scheme = row["scheme"]
        url = inventory.get(scheme) or inventory.get(scheme.split(":")[0]) or ""
        row["source"] = url if url.startswith("http") else ""
        row["source"] = SOURCES.get(row["slug"]) or row["source"]
        row["date"] = extra.get(row["slug"]) or dates.get(SCHEME + scheme) or ""

    records, sources = Records(), Sources()
    print("Reading the Atlas")
    read_atlas(db, records, lists)
    print("Reading the agency registry")
    read_registry(db, args.release / "agency-registry-view/tables", records, sources)
    read_glossaries(args.release / "vocabulary-pack.sqlite", records)
    print("Reading laws and the U.S. Code")
    read_code_sections(db, records, read_laws(db, records))
    read_definitions(records)
    print("Reading links")
    read_atlas_links(db, records, lists, sources)
    stamp = sha256(json.dumps(pins, sort_keys=True).encode())
    for path in [
        *sorted(HERE.glob("*.py")),
        HERE / "lists.tsv",
        HERE / "usc-titles.json",
        *sorted(DEFINITIONS.glob("*.json")),
    ]:
        stamp.update(path.read_bytes())
    stamp.update(" ".join(sorted(args.without)).encode())
    version = stamp.hexdigest()[:12]
    if args.out.exists():
        shutil.rmtree(args.out)
    print(f"Writing {len(records.rows):,} records")
    manifest = write(
        records,
        lists,
        sources,
        args.out / version,
        {"format": FORMAT, "version": version, "release": pins["release"], "atlas": pins["atlasDate"]},
    )
    (args.out / "manifest.json").write_bytes(orjson.dumps(manifest))
    files = [p for p in args.out.rglob("*") if p.is_file()]
    print(f"{len(files):,} files, {sum(p.stat().st_size for p in files) / 1e6:.0f} MB, version {version}")


if __name__ == "__main__":
    main()
