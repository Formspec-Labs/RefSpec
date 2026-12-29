import gzip
import json
import os
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from ties import DEPARTMENTS, SUBJECT_DEPARTMENTS, SUBJECT_PARTS, add_ties, top, wide
from write import FORMAT, MANIFEST_FILE, pack, write
from writers import read_review

from refspec.civic.cfr import EXPLORER_DATA, read_rows
from refspec.civic.counties import read_county_roster
from refspec.civic.records import Records


def test_the_top_of_a_line_is_its_department_even_when_the_line_loops():
    up = {
        "agency/office": "agency/bureau",
        "agency/bureau": "agency/department",
        "agency/a": "agency/b",
        "agency/b": "agency/a",
    }
    assert top("agency/office", up) == "agency/department"
    assert top("agency/alone", up) == "agency/alone"
    assert top("agency/a", up) == top("agency/b", up) == "agency/a"


def test_a_law_is_wide_by_departments_and_not_by_parts():
    many = [[f"agency/{n}", "usc/5-552", "usc/33-1251"] for n in range(DEPARTMENTS + 1)]
    many = [part if n < DEPARTMENTS else part[:2] for n, part in enumerate(many)]
    one = [["agency/0", "usc/42-7401"]] * 50
    assert wide(many + one, {}) == {"usc/5-552"}
    # Offices of one department count once.
    assert wide(many, {f"agency/{n}": "agency/top" for n in range(DEPARTMENTS + 1)}) == set()


def old_wide(parts, up):
    """Original department and part cutoffs, before combining eCFR writers and including ranges."""
    users, uses = defaultdict(set), Counter()
    for named in parts:
        writers = set()
        for agency in named:
            if not agency.startswith(("agency/", "ecfr-agency/")):
                continue
            seen = set()
            while agency in up and agency not in seen:
                seen.add(agency)
                agency = up[agency]
            writers.add(agency)
        for thing in named:
            users[thing] |= writers
            uses[thing] += 1
    return {
        thing
        for thing in users
        if not thing.startswith(("agency/", "ecfr-agency/"))
        and (uses[thing] > 150 if thing.startswith("fr-topic/") else len(users[thing]) > 8)
    }


def test_the_same_writers_count_once_for_landmark_authorities():
    # The six departments behind EO 13559 include four offices also named by the eCFR.
    departments = ["justice", "labor", "homeland-security", "housing-and-urban-development", "education", "agriculture"]
    offices = [
        None,
        "office-of-secretary-of-labor",
        "office-of-the-secretary-of-homeland-security",
        "office-of-secretary",
        None,
        "office-of-secretary-of-agriculture",
    ]
    parts = [
        [f"agency/{dept}-department", "eo/13559", "usc/5-552"] + ([f"ecfr-agency/{office}"] if office else [])
        for dept, office in zip(departments, offices, strict=True)
    ]
    parts += [[f"agency/{i}", "law/89-665", "usc/5-552"] for i in range(7)]
    parts += [
        [
            "agency/agriculture-department",
            "ecfr-agency/office-of-environmental-quality",
            "agency/forest-service",
            "law/89-665",
        ]
    ]
    up = {"agency/forest-service": "agency/agriculture-department"}
    assert wide(parts, up) == old_wide(parts, up) == {"eo/13559", "law/89-665", "usc/5-552"}
    homes = up | {
        f"ecfr-agency/{slug}": f"agency/{home}"
        for slug, row in read_review().items()
        if (home := row["same"] or row["writer"])
    }
    assert wide(parts, homes) == {"usc/5-552"}
    assert "law/89-665" in wide([*parts, ["agency/another", "law/89-665"]], homes)


def test_subjects_must_exceed_both_cutoffs():
    water = "fr-topic/019fc4eb-9000-78f6-b73b-43f0eee18a85"  # Water pollution control
    parts = [[f"agency/{n % SUBJECT_DEPARTMENTS}", water, "fr-topic/penalties"] for n in range(SUBJECT_PARTS + 1)]
    assert old_wide(parts, {}) == {water, "fr-topic/penalties"}
    assert wide(parts, {}) == set()
    parts[-1] = ["agency/another", "fr-topic/penalties"]
    assert wide(parts, {}) == {"fr-topic/penalties"}
    assert not wide(parts[1:], {})


def _build_ties(path):
    add_ties(path.parent)
    manifest = json.loads(path.read_text())
    binary = path.parent / manifest["version"] / (manifest["ties"] + ".bin")
    return json.loads(gzip.decompress(binary.read_bytes()))


def test_geography_never_connects_unrelated_agencies(tmp_path):
    slugs = ("cfr", "agency", "us-state", "us-county", "county")
    path = tmp_path / MANIFEST_FILE
    lists = [{"slug": name} for name in slugs]
    path.write_text(json.dumps({"version": "v", "format": FORMAT, "firsts": [0], "lists": lists}))
    places = [[2, "51", "Virginia"], [3, "51059", "Fairfax County, Virginia"], [4, "51019", "Bedford County"]]
    blocked = {f"{slugs[number]}/{code}" for number, code, _ in places}
    rows = [{"l": number, "k": code, "n": name} for number, code, name in places]
    parts = []
    for local, writer in (("7-1", "agriculture"), ("14-1", "aviation")):
        rows.append({"l": 1, "k": writer, "n": writer})
        rows.append(
            {
                "l": 0,
                "k": local,
                "n": writer,
                "e": [
                    ["writtenby", [0], [[1, writer, writer]]],
                    ["subjects", [0], places],
                    ["spans", [0], places],
                ],
            }
        )
        parts.append({f"agency/{writer}", *blocked})
    assert wide(parts, {}) == blocked
    assert wide([blocked], {}) == blocked  # No writers and no threshold to meet.
    pack(tmp_path / "v/d/0.bin", json.dumps(rows).encode())
    data = _build_ties(path)
    things = [thing[0] for thing in data["things"]]
    assert things == ["agency/agriculture", "agency/aviation"]
    assert data["parts"] == [["14-1", "aviation", [1], []], ["7-1", "agriculture", [0], []]]
    assert data["wide"] == []


@pytest.mark.skipif(not shutil.which("node"), reason="Explorer's search reader needs Node")
def test_blocked_geography_remains_searchable(tmp_path):
    from test_search_eval import evaluate

    records = Records()
    sources = read_county_roster(records)
    lists = {
        row["slug"]: dict(row, source="", date="")
        for row in read_rows(EXPLORER_DATA / "lists.tsv")
        if row["slug"] in records.lists
    }
    manifest = write(records, lists, sources, tmp_path / "v", {"format": FORMAT, "version": "v"})
    path = tmp_path / MANIFEST_FILE
    path.write_text(json.dumps(manifest))
    data = _build_ties(path)
    assert data["things"] == data["parts"] == []
    results = evaluate(tmp_path, ["Fairfax County 51059", "Fairfax city 51600"])
    assert results["Fairfax County 51059"]["keys"] == ["us-county/51059"]
    assert results["Fairfax city 51600"]["keys"] == ["us-county/51600"]


@pytest.mark.parametrize(("filename", "format_number"), [(MANIFEST_FILE, FORMAT), ("manifest-2.json", 2)])
def test_the_binary_counts_range_members_but_keeps_them_out_of_named_links(tmp_path, filename, format_number):
    manifest = {
        "version": "v",
        "format": format_number,
        "avgLength": 1,
        "firsts": [0],
        "lists": [{"slug": name} for name in ("cfr", "agency", "usc")],
    }
    rows = [
        {
            "l": 0,
            "k": str(i),
            "n": "Claims",
            "e": [
                ["writtenby", [0], [[1, str(i), "Department"]]],
                ["spans", [1], [[2, "31-3802", "False claims"]]],
            ],
        }
        for i in range(DEPARTMENTS + 1)
    ]
    path = tmp_path / filename
    path.write_text(json.dumps(manifest))
    pack(tmp_path / "v/d/0.bin", json.dumps(rows).encode())
    data = _build_ties(path)
    [index] = data["wide"]
    assert data["things"][index][0] == "usc/31-3802"
    assert all(index not in named and inside == [index] for _, _, named, inside in data["parts"])


def test_reviewed_writers_and_acronyms_are_in_the_current_manifest_only(tmp_path):
    path = tmp_path / MANIFEST_FILE
    old = tmp_path / "manifest-2.json"
    old.write_text("stale")
    slugs = ("agency", "ecfr-agency", "cfr")
    manifest = {
        "version": "v",
        "format": FORMAT,
        "avgLength": 1,
        "firsts": [0],
        "lists": [{"slug": name} for name in slugs],
    }
    path.write_text(json.dumps(manifest))
    epa = "environmental-protection-agency"
    office = "office-of-secretary-of-labor"
    name = "Environmental Protection Agency"
    rows = [
        {"l": 0, "k": epa, "n": name, "c": "EPA"},
        {
            "l": 1,
            "k": epa,
            "n": name,
            "e": [["parent", [0], [[1, "other", "Old parent"]]], ["same", [1], [[0, epa, name]]]],
        },
        {"l": 0, "k": "labor-department", "n": "Labor Department", "c": "DOL"},
        {
            "l": 1,
            "k": office,
            "n": "Office of Secretary of Labor",
            "e": [
                ["parent", [0], [[1, "labor-department", "Department of Labor"]]],
            ],
        },
        {"l": 1, "k": "federal-aviation-administration", "n": "Federal Aviation Administration"},
        {"l": 2, "k": "40-112", "n": "Oil pollution prevention", "e": [["writtenby", [0], [[1, epa, name]]]]},
    ]
    pack(tmp_path / "v/d/0.bin", json.dumps(rows).encode())
    data = _build_ties(path)
    things = data["things"]
    assert old.read_text() == "stale"
    assert len(data["up"]) == len(dict(data["up"])) == 2
    assert {(things[a][0], things[b][0]) for a, b in data["up"]} == {
        (f"ecfr-agency/{epa}", f"agency/{epa}"),
        (f"ecfr-agency/{office}", "ecfr-agency/labor-department"),
    }
    assert [(things[a][0], things[b][0]) for a, b in data["writers"]] == [
        (f"ecfr-agency/{office}", "agency/labor-department")
    ]
    assert [f"agency/{epa}", "Environmental Protection Agency", "EPA"] in things
    assert ["agency/labor-department", "Labor Department", "DOL"] in things
    assert things[data["parts"][0][2][0]] == [f"ecfr-agency/{epa}", "Environmental Protection Agency"]
    assert not any("aviation" in key for key, *_ in things)  # No invented endpoint for a list omitted at build time.


@pytest.mark.skipif(not os.getenv("EXPLORER_DATA"), reason="Set EXPLORER_DATA to the full index")
def test_every_published_parent_is_a_record_edge():
    out = Path(os.environ["EXPLORER_DATA"])
    manifest = json.loads((out / MANIFEST_FILE).read_bytes())
    folder = out / manifest["version"]

    def read(name):
        return gzip.decompress((folder / f"{name}.bin").read_bytes())

    slugs = [entry["slug"] for entry in manifest["lists"]]
    agencies = {slugs.index(slug) for slug in ("agency", "ecfr-agency")}
    lists = read("lists")
    starts = [*manifest["firsts"], len(lists)]
    parents, identities = {}, set()
    for i, start in enumerate(starts[:-1]):
        if agencies.isdisjoint(lists[start : starts[i + 1]]):
            continue
        for row in json.loads(read(f"d/{i}")):
            if row["l"] not in agencies:
                continue
            key = f"{slugs[row['l']]}/{row['k']}"
            for group, _, links in row.get("e", []):
                for number, local, *_ in links:
                    if number not in agencies:
                        continue
                    target = f"{slugs[number]}/{local}"
                    if group == "parent":
                        assert key not in parents
                        parents[key] = target
                    elif group == "same":
                        identities.add((key, target))

    data = json.loads(read(manifest["ties"]))
    keys = [key for key, *_ in data["things"]]
    review = read_review()
    same, writers = (
        {f"ecfr-agency/{k}": f"agency/{row[field]}" for k, row in review.items() if row[field]}
        for field in ("same", "writer")
    )
    assert len(parents) == 389 and len(parents.keys() - same.keys()) == 264
    assert len(same) == 261 and same.items() <= identities
    assert len(data["up"]) == 525 and len(data["writers"]) == len(writers) == 42
    assert {keys[a]: keys[b] for a, b in data["up"]} == parents | same
    assert {keys[a]: keys[b] for a, b in data["writers"]} == writers
