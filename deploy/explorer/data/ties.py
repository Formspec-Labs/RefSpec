"""Write the one file that says what each CFR part connects to, from the files that write.py made.

    uv run --with orjson python deploy/explorer/data/ties.py SITE_DATA

build.py runs this last. Like ideas.py, it can also run on a folder that is already built.

The site finds how two records connect by looking for a regulation that both lead to, so it needs
every part at once. Asking for the records one at a time would take hundreds of requests. The file holds:
  things  [address, name] of each agency, law, Code section, order and subject that a part names
  parts   [number, name, positions of its things, positions of Code sections inside a range it cites], without
          the parts that are no longer in the CFR
  up      [agency, the agency it is part of], by position
  wide    positions of the things that are too common to say much when two records share them, such as
          the Freedom of Information Act and the subject "Penalties"
"""

import gzip
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import orjson
from write import pack

GROUPS = {"writtenby", "authority", "subjects"}
AGENCIES = {"agency", "ecfr-agency"}
# 33 U.S.C. 1251, the Clean Water Act, serves 4 departments. 5 U.S.C. 552, on open records, serves 104.
DEPARTMENTS = 8
# Subjects such as "Oil pollution" cross many departments and still say something, so they go by their number of parts.
SUBJECT_PARTS = 150


def top(agency, up):
    """The department that an agency belongs to. The lists name a few agencies as each other's parent."""
    seen = set()
    while agency in up and agency not in seen:
        seen.add(agency)
        agency = up[agency]
    return agency


def wide(parts, up):
    """Laws, sections and orders that too many departments name, and subjects on too many parts."""
    users, uses = defaultdict(set), Counter()
    for named in parts:
        writers = {top(thing, up) for thing in named if thing.split("/")[0] in AGENCIES}
        for thing in named:
            users[thing] |= writers
            uses[thing] += 1

    def common(thing):
        slug = thing.split("/")[0]
        return (
            uses[thing] > SUBJECT_PARTS
            if slug == "fr-topic"
            else slug not in AGENCIES and len(users[thing]) > DEPARTMENTS
        )

    return {thing for thing in users if common(thing)}


def add_ties(out):
    manifest = orjson.loads((out / "manifest-2.json").read_bytes())
    folder = out / manifest["version"]
    slugs = [entry["slug"] for entry in manifest["lists"]]
    names, parts, up = {}, [], {}
    for n in range(len(manifest["firsts"])):
        for row in orjson.loads(gzip.decompress((folder / f"d/{n}.bin").read_bytes())):
            slug = slugs[row["l"]]
            if (slug != "cfr" and slug not in AGENCIES) or row.get("x", {}).get("gone"):
                continue
            links = [(group, f"{slugs[to[0]]}/{to[1]}", to[2]) for group, _, near in row.get("e", ()) for to in near]
            if slug == "cfr":
                named = {key: name for group, key, name in links if group in GROUPS}
                inside = {key: name for group, key, name in links if group == "spans"}
                names |= named | inside
                parts.append((row["k"], row["n"], sorted(named), sorted(inside)))
            for group, key, name in links if slug in AGENCIES else ():
                if group == "parent" and key.split("/")[0] in AGENCIES:
                    names |= {f"{slug}/{row['k']}": row["n"], key: name}
                    up[f"{slug}/{row['k']}"] = key
    things = sorted(names)
    at = {key: n for n, key in enumerate(things)}
    data = orjson.dumps({
        "things": [[key, names[key]] for key in things],
        "parts": [[local, name, *([at[key] for key in some] for some in links)] for local, name, *links in sorted(parts)],
        "up": sorted([at[key], at[parent]] for key, parent in up.items()),
        "wide": sorted(at[key] for key in wide([named for _, _, named, _ in parts], up)),
    })  # fmt: skip
    for old in folder.glob("ties-*.bin"):
        old.unlink()
    manifest["ties"] = f"ties-{sha256(data).hexdigest()[:8]}"
    pack(folder / f"{manifest['ties']}.bin", data)
    (out / "manifest-2.json").write_bytes(orjson.dumps(manifest))
    size = (folder / f"{manifest['ties']}.bin").stat().st_size
    print(f"{len(parts):,} parts tied to {len(things):,} things, {size / 1e3:.0f} KB, in {manifest['ties']}")


if __name__ == "__main__":
    add_ties(Path(sys.argv[1]))
