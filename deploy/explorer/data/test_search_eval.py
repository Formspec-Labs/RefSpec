"""Frozen search judgments. Run the actual browser reader on the Python writer's gzip files.

The agency rows come through read_registry with the reviewed aliases. Small controlled
competitors isolate the ranking and threshold decisions from changes in the full Atlas.
"""

import csv
import json
import shutil
import subprocess

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from build import FORMAT, MANIFEST_FILE
from read import HERE, SCHEME, Records, law_address, read_atlas, read_section_laws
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
    "public health zqvxx", "water quality blorf", "federal agency florp", "brimbleton", "florpian regulation",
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
  const { exact, all, corrected, partial, soft } = await search(text);
  const rows = await titles(all.slice(0, 60));
  results[text] = {
    keys: rows.map(t => manifest.lists[t.list].slug + '/' + t.local),
    count: all.length, exact: exact.length, unique: new Set(all).size,
    parts: rows.map(t => t.part), corrected, partial, soft,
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


def test_only_reviewed_identity_aliases_name_the_agency(registry, tmp_path):
    tables = shutil.copytree(registry, tmp_path / "registry")
    path = tables / "agency-registry-aliases.parquet"
    example = next(
        row for row in pq.read_table(path).to_pylist() if row["fr_resource"] and row["fr_relation"] == "same"
    )
    rows = [
        dict(example, name_key=f"office {i}", alias_id=f"alias:alias-{i}", fr_relation=relation)
        for i, relation in enumerate(("same", "partOf", None, "unknown"))
    ]
    pq.write_table(pa.Table.from_pylist(rows), path)
    records = _registry_records(tables)
    agency = records.rows[records.ids[example["fr_resource"]]]
    assert set(agency["also"]) == {"office 0", "alias 0"}
    assert set(agency["partof"]) == {f"{name} {i}" for name in ("office", "alias") for i in (1, 2, 3)}


@pytest.fixture(scope="module")
def index(tmp_path_factory, registry):
    folder = tmp_path_factory.mktemp("search")
    records = Records()
    agencies = _registry_records(registry)
    for key in (CFPB, FED, OSHA):
        row = agencies.at(key)
        records.add("agency", row["local"], row["label"]).update(row)
    records.add("agency", "national-shipping-authority", "National Shipping Authority", code="NSA")
    records.add("regsgov", "NSA", "National Security Agency/central Security Service", code="NSA")
    records.blocked_pairs.add(("agency/national-shipping-authority", "regsgov/NSA"))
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
    laws = {}
    for title, section, label in (
        ("47", "230", "Protection for private blocking and screening of offensive material"),
        ("20", "1681", "Sex"),
        ("20", "1682", "Federal administrative enforcement"),
    ):
        act = section_laws()[title, section]
        if act.law not in laws:
            laws[act.law] = records.add("law", law_address(act.law), act.name)
        records.add("usc", f"{title}-{section}", f"{title} U.S.C. § {section}: {label}")
    read_section_laws(records, laws)
    records.add("law", "114-94", "Fixing America's Surface Transportation Act", alts=[["FAST Act"]])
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
    records.add("fr-topic", "two-common", "Public health orchard")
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


def test_examples_use_current_house_parts_without_promoting_generic_labels(tmp_path):
    records = Records()
    for part, name in [
        ("1-1", "Fees"),
        ("1-2", "Forms"),
        ("16-1512", "Requirements for Bicycles"),
        ("21-1030", "Performance Standards for Microwave and Radio Frequency Emitting Products"),
    ]:
        records.add("cfr", part, name, code=part)
    records.add("cfr", "7-1215", "Old popcorn rule", status="Not in the CFR now")
    with (HERE / "lists.tsv").open() as source:
        entry = next(r for r in csv.DictReader(source, delimiter="\t") if r["slug"] == "cfr")
    manifest = write(records, {"cfr": dict(entry, source="", date="")}, [], tmp_path, {})
    assert [row[0] for row in manifest["lists"][0]["best"]] == ["16-1512", "21-1030"]


def test_split_crs_groups_and_older_getty_labels_reach_the_reader():
    records = Records()
    lists = {
        "crs-subject": {"slug": "crs-subject", "scheme": "crs-legislative-subject-terms"},
        "aat": {"slug": "aat", "scheme": "lc-external-getty-aat-endpoints"},
    }
    with duckdb.connect() as db:
        db.execute("CREATE TABLE releases(id VARCHAR, identifier VARCHAR)")
        db.execute(
            "CREATE TABLE resources(id VARCHAR, scheme VARCHAR, release VARCHAR, definition VARCHAR, "
            "notes VARCHAR[], notations VARCHAR[], record_status VARCHAR)"
        )
        db.execute("CREATE TABLE labels(resource VARCHAR, value VARCHAR, label_role VARCHAR, language VARCHAR)")
        for key, name in [("a", "crs-legislative-subjects"), ("b", "crs-legislative-entities")]:
            db.execute("INSERT INTO releases VALUES (?, ?)", [key, name])
            db.execute(
                "INSERT INTO resources VALUES (?, ?, ?, NULL, [], [], NULL)",
                [key, SCHEME + lists["crs-subject"]["scheme"], key],
            )
        for number, first, second in [
            ("300312159", "IEEE 80211@en-us", "IEEE 802.11"),
            ("300014024", "fiber", "fiber@en-us"),
        ]:
            iri = "http://vocab.getty.edu/aat/" + number
            db.execute(
                "INSERT INTO resources VALUES (?, ?, 'aat', NULL, [], [], NULL)", [iri, SCHEME + lists["aat"]["scheme"]]
            )
            db.execute(
                "INSERT INTO labels VALUES (?, ?, 'preferred', 'en'), (?, ?, 'alternate', 'en')",
                [iri, first, iri, second],
            )
        read_atlas(db, records, lists)
    assert records.at("crs-subject/a")["part"] == "CRS legislative subjects"
    assert records.at("crs-subject/b")["part"] == "CRS legislative entities"
    for key, label in [("aat/300312159", "IEEE 802.11"), ("aat/300014024", "fiber")]:
        row = records.at(key)
        assert (row["label"], row["lang"], row["alts"]) == (label, "en-us", [])


def test_exact_controls(index):
    want = {
        "consumer financial protection": CFPB,
        "CFPB": CFPB,
        "NSA": "regsgov/NSA",
        "Housing": HOUSING,
        "OSHA": OSHA,
        "Mannite": "bncf/34785",
        "sh99005716": SUBDIVISION,
        "Section 230": "usc/47-230",
        "Sec. 230": "usc/47-230",
        "Title IX": "usc/20-1681",
        "FAST Act": "law/114-94",
        "Marine spill prevention": "fr-topic/preferred",
    }
    found = evaluate(index, list(want))
    assert {q: r["keys"][0] for q, r in found.items()} == want
    for q in ("Section 230", "Sec. 230", "FAST Act", "Marine spill prevention", "CFPB", "OSHA"):
        assert found[q]["exact"] == 1, q
    assert "agency/national-shipping-authority" in found["NSA"]["keys"]
    assert found["Title IX"]["exact"] == 2
    assert found["Title IX"]["keys"][:2] == ["usc/20-1681", "law/92-318"]
    assert "usc/47-230" not in evaluate(index, ["SEC 230"])["SEC 230"]["keys"]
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
            "orchard permit review",
            "orchard permit review zqvxx",
            "public health orchard zqvxx",
            "public health and orchard",
            "public health and orchard zqvxx",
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
    assert found["marine spi"]["keys"][0] == "fr-topic/preferred"
    assert not found["marine and zqvxx"]["keys"] and not found["marine spill zqvxx"]["keys"]
    soft = found["marine spill zqvxx yxxqz"]
    # Two independent rare terms in a 4-word query recover via soft matches (below 60% quorum).
    assert soft["partial"] and soft["soft"] and soft["exact"] == 0
    assert set(soft["keys"]) == {"agency/alias", "agency/parent", "fr-topic/preferred", "fr-topic/long"}
    assert not found["spxll"]["keys"]  # One edit from spill, but only two shared bigrams.
    assert found["orchard permit review"]["count"] == 10
    assert "partial" not in found["orchard permit review"]
    partial = found["orchard permit review zqvxx"]
    assert partial["partial"] and "soft" not in partial and partial["exact"] == 0 and partial["count"] == 10
    assert not found["public health orchard zqvxx"]["keys"]  # Three hits, but only one rare term.
    # Stop words drop out of phrases, so all three content words match strictly without partial fallback.
    assert found["public health and orchard"]["keys"] == ["fr-topic/two-common"]
    assert "partial" not in found["public health and orchard"]
    assert not found["public health and orchard zqvxx"]["keys"]  # A stopword still cannot bypass the rare-term guard.
    assert found["orchad"]["count"] == 12 and found["orchad permit"]["count"] == 11
    assert found["orchad"]["corrected"] == "orchard" and found["orchad"]["exact"] == 0
    assert found["orchad permit"]["corrected"] == "orchard permit"
    assert "corrected" not in found["orchard orchad"]
    assert not found["orchard orchad"]["keys"]


def test_nonsense_abstains(index):
    assert len(NONSENSE) == len(set(NONSENSE)) == 55
    assert {q: r["keys"] for q, r in evaluate(index, NONSENSE).items() if r["count"]} == {}
