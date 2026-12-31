"""Turn pinned RefSpec tables into the static files the explorer reads.

    uv run --with orjson python build.py --atlas DIR --newer DIR --release DIR --counties FILE --out DIR

--atlas is the `tables` directory of a full Atlas Parquet view, and --release a
downloaded US civic core release. The U.S. Code tables and the ID definitions come
from this checkout. inputs.json pins every outside file, and a mismatch stops the build.

Every record gets one number, its rank, so sorting by number sorts by usefulness:
  t/  names, 256 records a file        d/  whole records, cut at about 160 KB
  k/  address, =name or ~alias -> ID   w/  primary and secondary word postings
  len.bin  two preferred label lengths per byte, earliest record in the low nibble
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
from agency_crosswalks import CROSSWALK_FILES
from agrovoc_links import AGROVOC_EVIDENCE_FILES
from cfr import AGENCIES, PARTS, REUSED, SUBJECTS, read_rows
from extra import (
    ARCHIVES_DATE,
    PACKAGE,
    read_authorities,
    read_closures,
    read_counties,
    read_forms,
    read_orders,
    read_other_names,
    read_rule_subjects,
)
from ideas import add_ideas
from plain import speak_plainly
from read import (
    ACT_NAMES,
    CODE_DATE,
    CREDITS,
    DEFINITIONS,
    HERE,
    LAWS,
    NAMES,
    REFERENCES,
    ROOT,
    SCHEME,
    SHORT_TITLES,
    Records,
    in_quotes,
    read_atlas,
    read_atlas_links,
    read_code_sections,
    read_definitions,
    read_glossaries,
    read_laws,
    read_references,
    read_registry,
)
from subjects import (
    AGENCY_MATCHES,
    HEADING_BUNDLE,
    MATCHES,
    PLACE_MATCHES,
    SPINE_BUNDLE,
    SPINE_MATCHES,
    VERIFIED,
    read_subjects,
)
from ties import add_ties
from write import FORMAT, MANIFEST_FILE, write
from writers import EVIDENCE, read_writers

from refspec import section_laws
from refspec.atlas.agency_history import HISTORY_FILES
from refspec.civic import counties_roster
from refspec.civic.counties import read_county_roster, read_state_roster
from refspec.registry import executive_orders, omb_inventory

SOURCES = {
    "eo": "https://www.federalregister.gov/presidential-documents/executive-orders",
    "omb-form": "https://www.reginfo.gov/public/do/PRAXML?type=inventory",
    "county": "https://www.census.gov/programs-surveys/geography/technical-documentation/county-changes.html",  # Lists the resource inventory does not carry, or carries under another page.
    "us-state": "https://www.census.gov/library/reference/code-lists/ansi.html",
    "us-county": "https://www.census.gov/library/reference/code-lists/ansi.html",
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


def check_inputs(atlas, newer, release):
    """Compare each outside file with its pin. Returns the pins that name this build."""
    pins = json.loads((HERE / "inputs.json").read_text())
    if digest(release / "release.json") != pins["release"]:
        raise SystemExit("release.json is not the pinned release")
    members = {
        m["path"]: m["sha256"].removeprefix("sha256:")
        for m in json.loads((release / "release.json").read_text())["members"]
    }
    wanted = {atlas / name: value for name, value in pins["atlas"].items()}
    wanted |= {newer / name: value for name, value in pins["newer"].items()}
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
    parser.add_argument("--newer", type=Path, required=True, help="tables of a later, smaller Atlas view")
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--counties", type=Path, required=True, help="output of tools/build_county_succession_view.py")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--without", nargs="*", default=[], metavar="LIST", help="leave these lists out, by slug")
    args = parser.parse_args()
    pins = check_inputs(args.atlas, args.newer, args.release)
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
    # The later view covers fewer lists. It only adds records that the full view lacks.
    for view, key in (("labels", "resource"), ("releases", "id"), ("resources", "id")):
        old, late = in_quotes(args.atlas / f"{view}.parquet"), in_quotes(args.newer / f"{view}.parquet")
        lacks = (
            ""
            if view == "releases"
            else f"AND {key} NOT IN (SELECT id FROM read_parquet({in_quotes(args.atlas / 'resources.parquet')}))"
        )
        db.execute(f"DROP VIEW {view}")
        db.execute(f"""CREATE TABLE {view} AS SELECT * FROM read_parquet({old})
            UNION ALL BY NAME SELECT * FROM read_parquet({late}) n
            WHERE n.id NOT IN (SELECT id FROM read_parquet({old})) {lacks}""")
    if args.without:
        keep = ", ".join(f"'{SCHEME}{row['scheme']}'" for row in lists.values())
        db.execute(f"CREATE TABLE kept AS SELECT * FROM resources WHERE scheme IN ({keep})")
        db.execute("DROP TABLE resources")
        db.execute("ALTER TABLE kept RENAME TO resources")
    dates = dict(db.execute("SELECT scheme, max(issued) FROM releases WHERE scheme IS NOT NULL GROUP BY 1").fetchall())
    extra = {
        "law": "2026-12-27",
        "congress-glossary": "2026-08-04",
        "budget-glossary": "2026-08-04",
        "eo": ARCHIVES_DATE,
        "omb-form": "2026-11-29",
        "county": "2026-12-20",
        "us-state": "2026-12-29",
        "us-county": "2026-12-29",
        "usc": CODE_DATE,
        "usc-title": CODE_DATE,
        "id": "",
        "agency": "2026-12-05",
        "cfr": max(row["edition"] for row in read_rows(PARTS)),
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
    read_references(db, records, sources)
    read_definitions(records)
    read_orders(records, sources)
    read_authorities(records, sources)
    read_forms(records, sources)
    read_counties(args.counties, pins["counties"], records)
    if "us-state" in lists:
        read_state_roster(records)
    if "us-county" in lists:
        read_county_roster(records, sources, include_states="us-state" in lists)
    read_closures(records)
    speak_plainly(records)
    read_writers(records, sources)
    print("Reading links")
    read_subjects(records, sources)
    read_rule_subjects(records, sources)
    read_atlas_links(db, records, lists, sources)
    read_other_names(records)
    version = build_version(pins, args.without)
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
    (args.out / MANIFEST_FILE).write_bytes(orjson.dumps(manifest))
    add_ideas(args.out)
    add_ties(args.out)
    files = [p for p in args.out.rglob("*") if p.is_file()]
    print(f"{len(files):,} files, {sum(p.stat().st_size for p in files) / 1e6:.0f} MB, version {version}")


def graduated_source_paths() -> list[Path]:
    """Shared Python sources that affect the files served by Explorer."""
    return [
        PACKAGE / "text_norm.py",
        PACKAGE / "atlas/agency_history.py",
        *sorted((PACKAGE / "civic").glob("*.py")),
        PACKAGE / "section_laws.py",
        PACKAGE / "subdivided_headings.py",
    ]


def build_version(pins, without):
    """Hash the pinned inputs, local sources and excluded lists that determine the site."""
    stamp = sha256(json.dumps(pins, sort_keys=True).encode())
    for path in [
        *sorted(HERE.glob("*.py")),
        *graduated_source_paths(),
        counties_roster.EVIDENCE / "sources.json",
        *(
            counties_roster.EVIDENCE / f"{name}.gz"
            for name in (
                counties_roster.STATE,
                counties_roster.COUNTY,
                counties_roster.ANSI,
            )
        ),
        HERE / "lists.tsv",
        HERE / "usc-titles.json",
        HERE / "plain.json",
        MATCHES,
        VERIFIED,
        HEADING_BUNDLE,
        SPINE_MATCHES,
        SPINE_BUNDLE,
        AGENCY_MATCHES,
        PLACE_MATCHES,
        *CROSSWALK_FILES,
        *AGROVOC_EVIDENCE_FILES,
        *sorted(DEFINITIONS.glob("*.json")),
        AGENCIES,
        PARTS,
        REUSED,
        SUBJECTS,
        EVIDENCE / "review.jsonl",
        NAMES / "former-sections.tsv",
        NAMES / "headings.parquet",
        NAMES / "standing.tsv",
        NAMES / "title5-acts.tsv",
        LAWS / "laws.tsv.xz",
        LAWS / "recent.tsv",
        LAWS / "placements.tsv",
        REFERENCES,
        ACT_NAMES,
        SHORT_TITLES,
        CREDITS,
        *(PACKAGE / path for path, _ in HISTORY_FILES),
        *sorted((PACKAGE / executive_orders.RESOURCE).glob("*.tsv")),
        PACKAGE / omb_inventory.AGENCY_RESOURCE,
        PACKAGE / section_laws.RESOURCE,
    ]:
        # Distinguish same-named shims and readers without hashing the checkout location.
        label = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        stamp.update(f"\0{label}\0".encode())
        stamp.update(path.read_bytes())
    stamp.update(" ".join(sorted(without)).encode())
    return stamp.hexdigest()[:12]


if __name__ == "__main__":
    main()
