import gzip
import json
from collections import Counter, defaultdict

from build import MANIFEST_FILE
from ties import DEPARTMENTS, SUBJECT_DEPARTMENTS, SUBJECT_PARTS, add_ties, top, wide
from write import pack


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
    assert old_wide(parts, up) - wide(parts, up) == {"eo/13559", "law/89-665"}
    assert wide(parts, up) == {"usc/5-552"}
    assert "law/89-665" in wide([*parts, ["agency/another", "law/89-665"]], up)


def test_subjects_must_exceed_both_cutoffs():
    water = "fr-topic/019fc4eb-9000-78f6-b73b-43f0eee18a85"  # Water pollution control
    parts = [[f"agency/{n % SUBJECT_DEPARTMENTS}", water, "fr-topic/penalties"] for n in range(SUBJECT_PARTS + 1)]
    assert old_wide(parts, {}) == {water, "fr-topic/penalties"}
    assert wide(parts, {}) == set()
    parts[-1] = ["agency/another", "fr-topic/penalties"]
    assert wide(parts, {}) == {"fr-topic/penalties"}
    assert not wide(parts[1:], {})


def test_the_binary_counts_range_members_but_keeps_them_out_of_named_links(tmp_path):
    manifest = {"version": "v", "firsts": [0], "lists": [{"slug": name} for name in ("cfr", "agency", "usc")]}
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
    path = tmp_path / "manifest-2.json"
    path.write_text(json.dumps(manifest))
    pack(tmp_path / "v/d/0.bin", json.dumps(rows).encode())
    add_ties(tmp_path)
    data = json.loads(gzip.decompress((tmp_path / "v" / (json.loads(path.read_text())["ties"] + ".bin")).read_bytes()))
    [index] = data["wide"]
    assert data["things"][index][0] == "usc/31-3802"
    assert all(index not in named and inside == [index] for _, _, named, inside in data["parts"])


def test_reviewed_writers_and_acronyms_are_in_the_current_manifest_only(tmp_path):
    path = tmp_path / MANIFEST_FILE
    old = tmp_path / "manifest-2.json"
    old.write_text("stale")
    slugs = ("agency", "ecfr-agency", "cfr")
    path.write_text(json.dumps({"version": "v", "firsts": [0], "lists": [{"slug": name} for name in slugs]}))
    epa = "environmental-protection-agency"
    office = "office-of-secretary-of-labor"
    name = "Environmental Protection Agency"
    rows = [
        {"l": 0, "k": epa, "n": name, "c": "EPA"},
        {"l": 1, "k": epa, "n": name},
        {"l": 0, "k": "labor-department", "n": "Labor Department", "c": "DOL"},
        {
            "l": 1,
            "k": office,
            "n": "Office of Secretary of Labor",
            "e": [
                ["parent", [0], [[1, "department-of-labor", "Department of Labor"]]],
            ],
        },
        {"l": 1, "k": "federal-aviation-administration", "n": "Federal Aviation Administration"},
        {"l": 2, "k": "40-112", "n": "Oil pollution prevention", "e": [["writtenby", [0], [[1, epa, name]]]]},
    ]
    pack(tmp_path / "v/d/0.bin", json.dumps(rows).encode())
    add_ties(tmp_path)
    data = json.loads(gzip.decompress((tmp_path / "v" / (json.loads(path.read_text())["ties"] + ".bin")).read_bytes()))
    things = data["things"]
    assert old.read_text() == "stale"
    assert {(things[a][0], things[b][0]) for a, b in data["up"]} == {
        (f"ecfr-agency/{epa}", f"agency/{epa}"),
        (f"ecfr-agency/{office}", "agency/labor-department"),
        (f"ecfr-agency/{office}", "ecfr-agency/department-of-labor"),
    }
    assert [f"agency/{epa}", "Environmental Protection Agency", "EPA"] in things
    assert ["agency/labor-department", "Labor Department", "DOL"] in things
    assert things[data["parts"][0][2][0]] == [f"ecfr-agency/{epa}", "Environmental Protection Agency"]
    assert not any("aviation" in key for key, *_ in things)  # No invented endpoint for a list omitted at build time.
