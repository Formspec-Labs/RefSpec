"""Verify county succession data and dates independently with only the Python standard library."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "research/evidence/county-succession-2026-12-20"

# Direct reading of the Census county changes by decade. No partial boundary transfer
# may appear here unless the original code retired (the two dates for 02201).
REPLACEMENTS = {
    ("51560", "2001-07-01", "merge"): {"51005"},
    ("02232", "2007-06-20", "split"): {"02230", "02105"},
    ("02201", "2008-05-19", "split"): {"02198", "02130"},
    ("02201", "2008-06-01", "split"): {"02275"},
    ("02280", "2008-06-01", "split"): {"02275", "02195"},
    ("51515", "2013-07-01", "merge"): {"51019"},
    ("02270", "2015-07-01", "rename"): {"02158"},
    ("46113", "2015-05-01", "rename"): {"46102"},
    ("02261", "2019-01-02", "split"): {"02066", "02063"},
}


def check(payload: bytes, expected_pin: str) -> None:
    if "sha256:" + sha256(payload).hexdigest() != expected_pin:
        raise ValueError("Wrong view digest")
    view = json.loads(payload)
    if view["recordType"] != "CountySuccessionView" or view["schemaVersion"] != "1.0":
        raise ValueError("Unsupported county view")
    manifest = (ROOT / "sources.json").read_bytes()
    if "sha256:" + sha256(manifest).hexdigest() != view["sourceManifest"]:
        raise ValueError("Wrong source manifest")
    sources = {}
    for name, source in json.loads(manifest).items():
        raw = gzip.decompress((ROOT / (name + ".gz")).read_bytes())
        if ("sha256:" + sha256(raw).hexdigest() != source["sha256"]
                or view["sources"][name] != {k: v for k, v in source.items() if not k.startswith("gzip")}):
            raise ValueError(f"Wrong source {name}")
        sources[name] = raw.decode("utf-8-sig").splitlines()

    towns, excluded = [], []
    expected = dict(REPLACEMENTS)
    for line, raw in enumerate(sources["ct_cou_to_cousub_crosswalk.txt"], 1):
        if not raw.startswith("09|"):
            continue
        fields = raw.split("|")
        if fields[8] == "County subdivisions not defined":
            excluded.append(line)
            continue
        code = fields[5]
        before, after = "09" + fields[1], "09" + fields[3]
        towns.append({"before": before + code, "after": after + code, "name": fields[8],
                      "line": line, "ns": fields[9]})
        expected.setdefault((before, "2022-01-01", "planningRegion"), set()).add(after)
    if len(towns) != 169 or view["ctTowns"] != towns or view["ctUndefinedLines"] != excluded:
        raise ValueError("Wrong county subdivision assignments")
    changes = {"date_basis", "effective_on", "kind", "recorded_at", "results", "sources"}
    ct_sources = [
        {"file": "2022-12063.htm", "lines": [141, 143]},
        {"file": "county-changes.html", "lines": [2136, 2136]},
        {"file": "ct_cou_to_cousub_crosswalk.txt", "lines": [6, 179]},
    ]
    for event in [*view["events"], *view["adjustments"]]:
        retired = "original" in event
        if set(event) != changes | {"original" if retired else "origins"}:
            raise ValueError("Wrong event fields")
        origins = [event["original"]] if retired else event["origins"]
        ct = origins[0].startswith("09")
        if event["date_basis"] != ("censusReferenceYear" if ct else "statedEffectiveDate"):
            raise ValueError("Wrong date basis")
        if ct:
            if event["sources"] != ct_sources:
                raise ValueError("Wrong planning region evidence")
        else:
            [locator] = event["sources"]
            start, end = locator["lines"]
            if start < 1 or end != start + 1 or locator["file"] not in sources:
                raise ValueError("Wrong notice locator")
            source_text = " ".join(sources[locator["file"]][start - 1:end])
            for code in [*origins, *event["results"]]:
                if "(" + code[:2] + "-" + code[2:] + ")" not in source_text:
                    raise ValueError(f"Wrong cited county for {code}")
        if event["recorded_at"] != max(view["sources"][s["file"]]["capturedAt"] for s in event["sources"]):
            raise ValueError("Wrong observation date")
    graph = defaultdict(set)
    for event in view["events"]:
        old, day, kind = event["original"], event["effective_on"], event["kind"]
        if event["results"] != sorted(expected.pop((old, day, kind), set())) or not event["results"]:
            raise ValueError(f"Wrong replacements for {old}")
        graph[old].update(event["results"])
    if expected:
        raise ValueError("Missing retired county")
    terminals = {}
    for node in TopologicalSorter(graph).static_order():
        terminals[node] = set().union(*(terminals[n] for n in graph[node])) if node in graph else {node}
    rows = [{"original": k, "successor": v} for k in sorted(graph) for v in sorted(terminals[k])]
    if rows != view["currentSuccessors"]:
        raise ValueError("Successor walk differs")
    transfers = [(r["effective_on"], r["kind"], r["origins"], r["results"]) for r in view["adjustments"]]
    if transfers != [
        ("2001-11-15", "creationFromParts", ["08001", "08013", "08059", "08123"], ["08014"]),
        ("2007-07-01", "exchange", ["51199"], ["51700"]),
        ("2013-01-03", "transferPart", ["02105"], ["02195"]),
        ("2013-01-03", "transferPart", ["02195"], ["02198"]),
    ]:
        raise ValueError("Wrong continuing county changes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    check(args.view.read_bytes(), args.sha256)
    print("County changes, town assignments and succession walks verified")
