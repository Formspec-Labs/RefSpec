"""Rebuild structure.tsv and review.jsonl.

    python derive.py structure RAW     RAW holds the title-N.json files that fetch.jsonl names
    python derive.py review            from the keys and verdicts here
"""

import json
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEVELS = ("subtitle", "chapter", "subchapter")


def structure(raw):
    """One line for each title, subtitle, chapter and subchapter, with the parts in force directly under it."""
    lines = ["title\tedition\tsubtitle\tchapter\tsubchapter\theading\tparts"]
    for entry in map(json.loads, (HERE / "fetch.jsonl").read_text().splitlines()):
        if not entry["file"].startswith("title-"):
            continue
        data = (raw / entry["file"]).read_bytes()
        if sha256(data).hexdigest() != entry["sha256"]:
            raise SystemExit(f"{entry['file']} is not the file that was fetched")
        edition = entry["url"].split("/")[-2]

        def walk(node, title, path, edition=edition):
            if node["type"] in LEVELS:
                path = {**path, node["type"]: node["identifier"]}
            kids = node.get("children", [])
            parts = [k["identifier"] for k in kids if k["type"] == "part" and not k["reserved"]]
            if not node["reserved"]:
                heading = " ".join((node.get("label_description") or "").split())
                lines.append("\t".join([title, edition, *(path.get(x, "") for x in LEVELS), heading, ",".join(parts)]))
            for kid in kids:
                if kid["type"] in LEVELS:
                    walk(kid, title, path)

        tree = json.loads(data)
        walk(tree, tree["identifier"], {})
    (HERE / "structure.tsv").write_text("\n".join(lines) + "\n")


def verdicts(name):
    return {v["row"]: v for v in map(json.loads, (HERE / "verdicts" / name).read_text().splitlines())}


def review():
    """Keep the blind decisions and identify the subsequent FAR attribution separately."""
    first = json.loads((HERE / "key/round-1.json").read_text())
    second = json.loads((HERE / "key/round-2.json").read_text())
    one = [verdicts(f"round-1-reviewer-{n}.jsonl") for n in (1, 2)]
    two = [verdicts(f"round-2-reviewer-{n}.jsonl") for n in (1, 2)]
    agency = [None, *second["agencies"]]
    later = {ecfr: row for row, _, ecfr in second["rows"]}
    out = []
    for item in first:
        same = {item["options"].get(v[item["row"]]["same"]) for v in one}
        writer = {None}
        if row := later.get(item["ecfr"]):
            writer = {agency[v[row]["writer"] or 0] for v in two}
            same |= {agency[v[row]["same"] or 0] for v in two}
        agreed = [found.pop() if len(found) == 1 else None for found in (same, writer)]
        entry = {"ecfr": item["ecfr"], "same": agreed[0], "writer": agreed[1]}
        if item["ecfr"] == "federal-acquisition-regulation":
            # The Council and the System are distinct. Attribute the chapter without equating them.
            entry["writer"] = "federal-acquisition-regulation-system"
            entry["basis"] = "RefSpec matched 48 CFR chapter 1 to the Federal Register's FAR entry and OMB code 9000."
        out.append(entry)
    out.sort(key=lambda r: r["ecfr"])
    (HERE / "review.jsonl").write_text("".join(json.dumps(r) + "\n" for r in out))


if __name__ == "__main__":
    structure(Path(sys.argv[2])) if sys.argv[1] == "structure" else review()
