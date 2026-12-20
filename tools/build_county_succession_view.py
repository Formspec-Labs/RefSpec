"""Rebuild the pin for the publisher's county changes and Connecticut town assignments (ss-3z3v)."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from refspec.atlas.county_succession import county_successors
from refspec.atlas.v3_source_data import RegistryChangeEvent, RegistryMappingEvidence
from refspec.input_pin import read_verified_file_pin
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from refspec.spicyentities.keys import CountyFips2020Key, CountyFips2022Key, CtTownFipsKey

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research/evidence/county-succession-2026-12-20"
SOURCES_PIN = "sha256:ceaabc9cedc75043be180c72b8e45cecc88201518f6fda3a83b5335dfeea0d52"
VIEW_PIN = "sha256:70b903178cdce1bb2bd82bfab8891dad524200899ffc86095f7e660613784b34"
MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December",
)
EARLY = "county-changes.2000.html"
LATE = "county-changes.2010.html"
CURRENT = "county-changes.html"
NOTICE = "2022-12063.htm"
CROSSWALK = "ct_cou_to_cousub_crosswalk.txt"

# Exact lines of the retained notices. Distinct dates apply to parts of 02201:
# the Wrangell creation record dates the Meyers Chuck transfer to June 1.
RETIRED = (
    (EARLY, 2280, "2001-07-01", "merge", "51560", ("51005",)),
    (EARLY, 2276, "2007-06-20", "split", "02232", ("02105", "02230")),
    (EARLY, 2274, "2008-05-19", "split", "02201", ("02130", "02198")),
    (EARLY, 2267, "2008-06-01", "split", "02201", ("02275",)),
    (EARLY, 2278, "2008-06-01", "split", "02280", ("02195", "02275")),
    (LATE, 2270, "2013-07-01", "merge", "51515", ("51019",)),
    (LATE, 2283, "2015-05-01", "rename", "46113", ("46102",)),
    (LATE, 2277, "2015-07-01", "rename", "02270", ("02158",)),
    (LATE, 2268, "2019-01-02", "split", "02261", ("02063", "02066")),
)
# A territory exchange or partial transfer must not create a successor of the continuing county.
ADJUSTMENTS = (
    (EARLY, 2269, "2001-11-15", "creationFromParts", ("08001", "08013", "08059", "08123"), ("08014",)),
    (EARLY, 2304, "2007-07-01", "exchange", ("51199",), ("51700",)),
    (LATE, 2288, "2013-01-03", "transferPart", ("02105",), ("02195",)),
    (LATE, 2290, "2013-01-03", "transferPart", ("02195",), ("02198",)),
)


def _sources(directory: Path) -> tuple[dict, dict[str, str]]:
    manifest = json.loads(read_verified_file_pin(
        directory / "sources.json", expected_sha256=SOURCES_PIN, expected_byte_length=2056,
    ))
    texts = {}
    for name, entry in manifest.items():
        raw = gzip.decompress(read_verified_file_pin(
            directory / (name + ".gz"), expected_sha256=entry.pop("gzipSha256"),
            expected_byte_length=entry.pop("gzipBytes"),
        ))
        if len(raw) != entry["bytes"] or sha256_digest(raw) != entry["sha256"]:
            raise ValueError(f"Original source changed: {name}")
        texts[name] = raw.decode("utf-8-sig")
    return manifest, texts


def _towns(text: str) -> tuple[list[dict], list[int]]:
    reader = csv.reader(io.StringIO(text), delimiter="|")
    next(reader)
    towns, undefined = [], []
    for row in reader:
        if not row:
            break
        state, old, _, new, _, town, before, after, name, ns, lsad, status, feature = row
        if (lsad, status, feature, town, ns) == ("00", "F", "Z9", "00000", "00000000"):
            undefined.append(reader.line_num)
            continue
        if (
            state != "09" or lsad != "43" or (status, feature) not in {("A", "T1"), ("C", "T5")}
            or CtTownFipsKey.parse(before).ct_town_fips != state + old + town
            or CtTownFipsKey.parse(after).ct_town_fips != state + new + town
        ):
            raise ValueError(f"Invalid Connecticut town at line {reader.line_num}")
        towns.append({"before": before, "after": after, "name": name, "ns": ns, "line": reader.line_num})
    if len(towns) != 169 or len(undefined) != 5 or any(
        len({town[k] for town in towns}) != 169 for k in ("before", "after", "ns")
    ):
        raise ValueError("Expected each Connecticut town exactly once")
    return towns, undefined


def build(directory: Path = EVIDENCE) -> bytes:
    sources, texts = _sources(directory)
    towns, undefined = _towns(texts[CROSSWALK])
    regions = defaultdict(set)
    for town in towns:
        regions[town["before"][:5]].add(town["after"][:5])
    if (len(regions), len(set().union(*regions.values())), sum(map(len, regions.values()))) != (8, 9, 19):
        raise ValueError("Connecticut county-to-region coverage changed")
    if ("geospatial data referenced to 2022" not in texts[NOTICE]
            or "January 1 of the reference year" not in texts[CURRENT]):
        raise ValueError("Unverified Census statistical reference date")

    def change(kind, day, origins, results, locators, *, reference=False):
        for old in origins:
            CountyFips2020Key.parse(old)
        for new in results:
            CountyFips2022Key.parse(new)
        evidence = []
        for file, start, end in locators:
            source = sources[file]
            if not reference:
                passage = " ".join(texts[file].splitlines()[start - 1:end])
                effect = date.fromisoformat(day)
                # Source spelling uses both '02' and '2' for a day.
                if not all(f"({code[:2]}-{code[2:]})" in passage for code in (*origins, *results)) or not any(
                    f"{MONTHS[effect.month - 1]} {d}, {effect.year}" in passage for d in (str(effect.day), f"{effect.day:02}")
                ):
                    raise ValueError(f"County codes or date missing from {file} line {start}")
            evidence.append(RegistryMappingEvidence(
                source_locator=f"{source['url']}#L{start}-L{end}", source_digest=source["sha256"],
                native_payload={"kind": kind, "lines": [start, end]},
                review_warrant="deterministicTransformation",
                reviewer_iri="urn:ref:transform:county-succession:1.0",
                attested_at=source["capturedAt"],
            ))
        release = f"urn:ref:county-change-notices:{SOURCES_PIN}"
        originals, successors = [[release + "#" + code for code in codes] for codes in (origins, results)]
        event = RegistryChangeEvent(
            originals=originals, results=successors,
            release_iris=dict.fromkeys((*originals, *successors), release), effective_date=day,
            asserted_at=max(item.attested_at for item in evidence), evidence=evidence,
        )
        return {
            "kind": kind, "effective_on": event.effective_date, "recorded_at": event.asserted_at,
            "date_basis": "censusReferenceYear" if reference else "statedEffectiveDate",
            "sources": [{"file": f, "lines": [s, e]} for f, s, e in locators],
            "results": list(results),
        }

    events = [
        {"original": old, **change(kind, day, [old], new, [(file, line, line + 1)])}
        for file, line, day, kind, old, new in RETIRED
    ]
    for old, new in sorted(regions.items()):
        # Preserve precisely the pairs the towns support, including one-result rows of the M:N change.
        ct = change("planningRegion", "2022-01-01", [old], sorted(new),
                    [(NOTICE, 141, 143), (CURRENT, 2136, 2136), (CROSSWALK, 6, 179)], reference=True)
        events.append({"original": old, **ct})
    adjustments = [
        {"origins": list(old), **change(kind, day, old, new, [(file, line, line + 1)])}
        for file, line, day, kind, old, new in ADJUSTMENTS
    ]
    view = {
        "recordType": "CountySuccessionView", "schemaVersion": "1.0", "sourceManifest": SOURCES_PIN,
        "sources": sources, "events": events, "adjustments": adjustments,
        "ctTowns": towns, "ctUndefinedLines": undefined,
    }
    view["currentSuccessors"] = county_successors(view, as_of=date.max, known_at=datetime.max.replace(tzinfo=UTC))
    return canonical_json_bytes(view)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--output", type=Path)
    target.add_argument("--check", action="store_true")
    args = parser.parse_args()
    payload = build()
    if sha256_digest(payload) != VIEW_PIN:
        raise SystemExit(f"Unexpected county view digest: {sha256_digest(payload)}")
    if args.output:
        with args.output.open("xb") as handle:
            handle.write(payload)
    print(f"{VIEW_PIN} {len(payload)} bytes")


if __name__ == "__main__":
    main()
