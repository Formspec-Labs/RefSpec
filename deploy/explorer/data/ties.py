"""Write the one file that says what each CFR part connects to, from the files that write.py made.

    uv run --with orjson python deploy/explorer/data/ties.py SITE_DATA

build.py runs this last. Like ideas.py, it can also run on a folder that is already built.

The site finds how two records connect by looking for a regulation that both lead to, so it needs
every part at once. Asking for the records one at a time would take hundreds of requests. The file holds:
  things  [address, name, optional agency code] of agencies, laws, Code sections, orders and subjects
  parts   [number, name, positions of its things, positions of Code sections inside a range it cites], without
          the parts that are no longer in the CFR
  up      [agency, parent or reviewed identity in the Federal Register], by position
  writers [eCFR office, Federal Register writer] when the two records are distinct
  wide    positions of the things that are too common to say much when two records share them, such as
          the Freedom of Information Act and the subject "Penalties"
"""

import gzip
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import orjson
from write import MANIFEST_FILE, pack
from writers import read_review

GROUPS = {"writtenby", "authority", "subjects"}
AGENCIES = {"agency", "ecfr-agency"}
GEOGRAPHY_SLUGS = frozenset({"county", "us-county", "us-state"})
DEPARTMENTS = 8
# A common subject can still describe a narrow field, such as water pollution control.
SUBJECT_PARTS = 150
SUBJECT_DEPARTMENTS = 25


def top(agency, up):
    """The department that an agency belongs to. The lists name a few agencies as each other's parent."""
    seen = {}
    while agency in up:
        if agency in seen:
            return min(list(seen)[seen[agency] :])
        seen[agency] = len(seen)
        agency = up[agency]
    return agency


def wide(parts, up):
    """Count both lists' versions of an office under its department."""
    users, uses = defaultdict(set), Counter()
    for named in parts:
        writers = {top(thing, up) for thing in named if thing.split("/")[0] in AGENCIES}
        for thing in named:
            users[thing] |= writers
            uses[thing] += 1

    def common(thing):
        slug = thing.split("/")[0]
        if slug in GEOGRAPHY_SLUGS:
            return True
        return (
            uses[thing] > SUBJECT_PARTS and len(users[thing]) > SUBJECT_DEPARTMENTS
            if slug == "fr-topic"
            else slug not in AGENCIES and len(users[thing]) > DEPARTMENTS
        )

    return {thing for thing in users if common(thing)}


def add_ties(out):
    path = out / MANIFEST_FILE
    if not path.exists():  # Standalone runs also support older folders.
        path = out / "manifest-2.json"
    manifest = orjson.loads(path.read_bytes())
    folder = out / manifest["version"]
    slugs = [entry["slug"] for entry in manifest["lists"]]
    names, parts, up, agencies, codes = {}, [], {}, {}, {}
    for n in range(len(manifest["firsts"])):
        for row in orjson.loads(gzip.decompress((folder / f"d/{n}.bin").read_bytes())):
            slug = slugs[row["l"]]
            if slug in GEOGRAPHY_SLUGS:
                continue
            if (slug != "cfr" and slug not in AGENCIES) or row.get("x", {}).get("gone"):
                continue
            # A shared location alone cannot connect unrelated rules or agencies.
            links = [
                (group, f"{slugs[to[0]]}/{to[1]}", to[2])
                for group, _, near in row.get("e", ())
                for to in near
                if slugs[to[0]] not in GEOGRAPHY_SLUGS
            ]
            if slug == "cfr":
                named = {key: name for group, key, name in links if group in GROUPS}
                inside = {key: name for group, key, name in links if group == "spans"}
                names |= named | inside
                parts.append((row["k"], row["n"], sorted(named), sorted(inside)))
                continue
            agency = f"{slug}/{row['k']}"
            agencies[agency] = row["n"]
            if row.get("c"):
                codes[agency] = row["c"]
            for group, key, name in links:
                if group == "parent" and key.split("/")[0] in AGENCIES:
                    names |= {agency: row["n"], key: name}
                    up[agency] = key
    # Only an identity has a record edge that can replace the eCFR parent in a path.
    writers = {}
    for slug, entry in read_review().items():
        target = entry["same"] or entry["writer"]
        if not target:
            continue
        agency, home = f"ecfr-agency/{slug}", f"agency/{target}"
        if agency in agencies and home in agencies:
            names |= {agency: agencies[agency], home: agencies[home]}
            if entry["same"]:
                up[agency] = home
            else:
                writers[agency] = home
    things = sorted(names)
    at = {key: n for n, key in enumerate(things)}
    data = orjson.dumps({
        "things": [[key, names[key], codes[key]] if key in codes else [key, names[key]] for key in things],
        "parts": [[local, name, *([at[key] for key in some] for some in links)] for local, name, *links in sorted(parts)],
        "up": sorted([at[key], at[parent]] for key, parent in up.items()),
        "writers": sorted([at[key], at[writer]] for key, writer in writers.items()),
        "wide": sorted(at[key] for key in wide((set(named).union(inside) for _, _, named, inside in parts), up | writers)),
    })  # fmt: skip
    for old in folder.glob("ties-*.bin"):
        old.unlink()
    manifest["ties"] = f"ties-{sha256(data).hexdigest()[:8]}"
    pack(folder / f"{manifest['ties']}.bin", data)
    path.write_bytes(orjson.dumps(manifest))
    size = (folder / f"{manifest['ties']}.bin").stat().st_size
    print(f"{len(parts):,} parts tied to {len(things):,} things, {size / 1e3:.0f} KB, in {manifest['ties']}")


if __name__ == "__main__":
    add_ties(Path(sys.argv[1]))
