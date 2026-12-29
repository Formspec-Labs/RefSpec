"""Frozen search judgments. Run the actual browser reader on the Python writer's gzip files.

The agency rows come through read_registry with the reviewed aliases. Small controlled
competitors isolate the ranking and threshold decisions from changes in the full Atlas.
"""

import csv
import json
import subprocess

import pytest
from build import FORMAT, MANIFEST_FILE
from read import HERE, Records
from test_agency_crosswalks import _registry_records
from test_agency_crosswalks import registry as registry
from write import write

from refspec.section_laws import section_laws

CFPB = "agency/consumer-financial-protection-bureau"
FED = "agency/federal-reserve-system"
OSHA = "agency/occupational-safety-and-health-administration"
HOUSING = "lcsh/sh85062603"
SUBDIVISION = "lcsh/sh99005716"

# Fixed negatives, including close spellings, duplicates, stopwords, common words,
# plausible codes and rare words without enough independent evidence.
NONSENSE = (
    "qzxvbnm", "jxqzpkv", "zzqkxxz", "vwxqzpt", "kqzxjvv",
    "xqjzqkx", "rxqvzzj", "bqvzxzz", "jqqxzjk", "zvpkqxx",
    "finzxqial", "houzxqng", "prozxxion", "agqzzcy", "seczzon",
    "safzzqy", "burqxzu", "protzzqxn", "envqzxnt", "goxzznt",
    "law zxqvzx", "housing qxzzk", "consumer qvjxz", "water kzzvx", "financial xzxqv",
    "epa qvzzp kzxqv", "osha zxqvv jxkzz", "cfpb kvzzj xqvxz", "irs qqxvz zkqvv", "faa jzzvx qxzvk",
    "the zxqvy and qkkxz", "a jzxvq of qxzzb", "of the law qvvxz", "in the housing zzqvx", "and safety zjqvx",
    "housing housing xzzqv", "law law zxqvj", "water water kjxzz", "consumer consumer qzzvv", "protection protection vqxzz",
    "qzxv 992837491", "zqqx 381749201", "jxzzq 999928437", "xvqzz 937568432", "vvqzx 782371908",
    "zzqv zxqq law", "vxqz kwzz water", "zqxx jvzz housing", "qzxj kqvv safety", "qzxv zzzx consumer",
)  # fmt: skip

# Exercise search(), including its real cache, decompressor, dictionary and title lookup.
READER = """
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { start, search, titles, manifest } from './src/data.ts';
globalThis.fetch = async path => new Response(readFileSync(join(process.argv[1], path.slice('/data/'.length))));
await start();
const results = {};
for (const text of JSON.parse(readFileSync(0, 'utf8'))) {
  const { exact, all } = await search(text);
  const rows = await titles(all.slice(0, 60));
  results[text] = {
    keys: rows.map(t => manifest.lists[t.list].slug + '/' + t.local),
    count: all.length, exact: exact.length, unique: new Set(all).size,
    parts: rows.map(t => t.part),
  };
}
console.log(JSON.stringify(results));
"""


def evaluate(folder, queries):
    run = subprocess.run(
        ["node", "--input-type=module", "-e", READER, str(folder.resolve())],
        input=json.dumps(queries),
        cwd=HERE.parent / "app",
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    results = json.loads(run.stdout)
    assert all(r["count"] == r["unique"] for r in results.values())
    return results


@pytest.fixture(scope="module")
def index(tmp_path_factory, registry):
    folder = tmp_path_factory.mktemp("search")
    records = Records()
    agencies = _registry_records(registry)
    for key in (CFPB, FED, OSHA):
        row = agencies.at(key)
        records.add("agency", row["local"], row["label"]).update(row)
    fed = records.at(FED)
    assert any("consumer financial protection" in name for name in fed["partof"])
    assert not any("consumer financial protection" in name for name in fed["also"])
    assert (FED, "board of governors of federal reserve system") in agencies.blocked_alias_names
    assert ("agency/air-force-department", "opm-agency/AFGS") in agencies.blocked_pairs

    records.add("lcsh", "sh85062603", "Housing", code="sh85062603")
    records.add("lcsh", "sh99005716", "Housing", code="sh99005716")
    records.add("lcsh", "planning", "City planning")
    records.edges.append((records.keys[HOUSING], records.keys["lcsh/planning"], "broader", "narrower", 0))
    records.add("fast-old", "1007836", "Mannite", status="Retired by its publisher")
    records.add("bncf", "34785", "Mannite")
    for title, section, label in (
        ("47", "230", "Protection for private blocking and screening of offensive material"),
        ("20", "1681", "Sex"),
    ):
        assert (title, section) in section_laws()
        records.add("usc", f"{title}-{section}", f"{title} U.S.C. § {section}: {label}")
    ix = section_laws()["20", "1681"]
    assert ix.also == "Title IX" and ix.law == "92-318"
    records.add("law", ix.law, ix.name)
    records.add(
        "cfr",
        "40-230",
        "Section 404(b)(1) Guidelines for Specification of Disposal Sites for Dredged or Fill Material",
        code="40 CFR Part 230",
    )

    # The short, high-authority competitors would win in static order.
    records.add("agency", "alias", "Harbor Board", alts=[["Marine spill response"]])
    records.add("agency", "parent", "Harbor Department", partof=["Marine spill unit"])
    records.add("fr-topic", "preferred", "Marine spill cleanup", alts=[["Marine spill prevention"]])
    records.add("fr-topic", "a-reverse", "Hazard chemical handling")
    records.add("fr-topic", "ordered", "Chemical hazard handling")
    records.add("fr-topic", "part", "Shipyards", part="under Water quality")
    records.add("fr-topic", "long", "Safety requirements for marine spill cleanup crews")
    # This rider is available only by its complete name. A primary homonym must win.
    records.add("fr-topic", "rider", "Water projects 52")
    records.add(
        "law",
        "116-260",
        "Consolidated Appropriations Act",
        alts=[["Water projects 52"]],
        x={"act": ["2020-12-27", "134 Stat. 1182"], "names": [["Water projects 52", [], [134, 1238]]]},
    )
    for i in range(25):
        records.add("fr-topic", f"law{i}", f"Law report {i}")
    records.add("fr-topic", "prefix", "Lawn care")
    for i in range(24):
        records.add("fr-topic", f"tax{i}", f"Tax report {i}")
    records.add("fr-topic", "taxi", "Taxi permits")
    for i in range(180):
        records.add("fr-topic", f"common{i}", f"Public health {i}")
    for i in range(10):
        records.add("fr-topic", f"permit{i}", f"Orchard permit review {i}")
    records.add("fr-topic", "partial", "Orchard permit")
    # These records would beat their twins by link count alone.
    for i in range(24):
        for key in ("fast-old/1007836", SUBDIVISION):
            records.edges.append((records.keys[key], records.keys[f"fr-topic/law{i}"], "related", "related", 0))

    with (HERE / "lists.tsv").open() as source:
        lists = {
            r["slug"]: dict(r, source="", date="")
            for r in csv.DictReader(source, delimiter="\t")
            if r["slug"] in records.lists
        }
    manifest = write(records, lists, [], folder / "v", {"format": FORMAT, "version": "v"})
    headings = next(entry["best"] for entry in manifest["lists"] if entry["slug"] == "lcsh")
    assert [row[0] for row in headings] == ["sh85062603", "planning", "sh99005716"]
    (folder / MANIFEST_FILE).write_text(json.dumps(manifest))
    return folder


def test_exact_controls(index):
    want = {
        "consumer financial protection": CFPB,
        "CFPB": CFPB,
        "Housing": HOUSING,
        "OSHA": OSHA,
        "Mannite": "bncf/34785",
        "sh99005716": SUBDIVISION,
        "Section 230": "usc/47-230",
        "Sec. 230": "usc/47-230",
        "Title IX": "usc/20-1681",
    }
    found = evaluate(index, list(want))
    assert {q: r["keys"][0] for q, r in found.items()} == want
    assert found["Title IX"]["keys"][:2] == ["usc/20-1681", "law/92-318"]
    assert FED in found["consumer financial protection"]["keys"]
    assert found["Housing"]["parts"][0] is None and SUBDIVISION not in found["Housing"]["keys"]
    assert found["sh99005716"]["parts"][0] == "LCSH subdivision"
    assert found["Mannite"]["keys"] == ["bncf/34785", "fast-old/1007836"]


def test_fields_and_proximity(index):
    found = evaluate(
        index,
        ["marine spill", "marine spill unit", "chemical hazard", "water quality", "water projects 52", "projects"],
    )
    hits = found["marine spill"]["keys"]
    assert hits[0] == "fr-topic/preferred"
    assert {"agency/alias", "agency/parent", "fr-topic/long"} <= set(hits)
    assert found["marine spill unit"]["keys"][0] == "agency/parent"
    assert found["marine spill unit"]["exact"] == 0
    assert found["chemical hazard"]["keys"] == ["fr-topic/ordered", "fr-topic/a-reverse"]
    assert found["water quality"]["keys"] == ["fr-topic/part"]
    assert found["water projects 52"]["exact"] == 1
    assert found["water projects 52"]["keys"] == ["fr-topic/rider", "law/116-260"]
    assert found["projects"]["keys"] == ["fr-topic/rider"]


def test_gates_quorum_and_distinct_term_recovery(index):
    found = evaluate(
        index,
        [
            "law",
            "tax",
            "la",
            "marine spi",
            "marine spill zqvxx",
            "marine and zqvxx",
            "public health zqvxx",
            "orchard permit review",
            "orchad",
            "orchard orchad",
            "orchad permit",
            "marine spill zqvxx yxxqz",
            "spxll",
        ],
    )
    assert found["law"]["count"] == 25 and "fr-topic/prefix" not in found["law"]["keys"]
    assert found["tax"]["keys"][-1] == "fr-topic/taxi" and found["tax"]["count"] == 25
    assert found["la"]["count"] == 0
    for q in ("marine spi", "marine spill zqvxx"):
        assert found[q]["keys"][0] == "fr-topic/preferred"
    assert not found["marine and zqvxx"]["keys"] and not found["public health zqvxx"]["keys"]
    assert not found["marine spill zqvxx yxxqz"]["keys"]  # Two of four falls short of 60%.
    assert not found["spxll"]["keys"]  # One edit from spill, but only two shared bigrams.
    assert found["orchard permit review"]["count"] == 10
    assert found["orchad"]["count"] == found["orchad permit"]["count"] == 11
    assert not found["orchard orchad"]["keys"]


def test_nonsense_abstains(index):
    assert len(NONSENSE) == len(set(NONSENSE)) == 50
    assert {q: r["keys"] for q, r in evaluate(index, NONSENSE).items() if r["count"]} == {}
