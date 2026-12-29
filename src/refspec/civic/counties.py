"""Read Census state codes, active counties and county change history."""

import json
from collections import defaultdict

from refspec.atlas.county_succession import read_county_view
from refspec.civic.cfr import EXPLORER_DATA, REPO_ROOT, load_script, read_rows
from refspec.civic.counties_roster import build_rosters, state_roster
from refspec.registry.infrastructure.artifact_serialization import sha256_digest

COUNTIES = REPO_ROOT / "research/evidence/county-succession-2026-12-20/sources.json"


def read_state_roster(records):
    _add_states(records, state_roster())


def _add_states(records, states):
    for row in states:
        code = row["state_fips"]
        records.add("us-state", code, row["state_name"], code=code, also=[row["state_abbr"], code, f"FIPS {code}"])


def read_county_roster(records, sources=None, *, include_states=True):
    """Load after states and any county history. Pass Explorer's shared sources when combining lists.

    A standalone build can use the returned source index directly with the writer.
    """
    if sources is None:
        if records.edges:
            raise ValueError("Pass the shared Explorer sources when adding county links to existing links")
        sources = {}
    rosters = build_rosters()
    if include_states and "us-state" not in records.lists:
        _add_states(records, rosters["us-states"])
    if include_states:
        parent = sources.setdefault(("stated", "Census Bureau", "2026-12-29"), len(sources))
    for row in rosters["us-counties"]:
        code, name = row["county_fips"], row["county_name"]
        records.add(
            "us-county",
            code,
            row["county_name_full"],
            code=code,
            also=[name, f"{name}, {row['state_abbr']}", code, f"FIPS {code}"],
        )
        here = records.keys[f"us-county/{code}"]
        if include_states:
            state = records.keys[f"us-state/{row['state_fips']}"]
            records.edges.append((here, state, "parent", "children", parent))
        if row["in_county_succession"] and "county" in records.lists:
            why = "This code appears in the Census record of county changes."
            history = sources.setdefault(("rule", why, "2026-12-20"), len(sources))
            records.edges.append((here, records.keys[f"county/{code}"], "related", "related", history))
    return sources


def read_counties(path, pin, records):
    view = read_county_view(path, sha256=pin["sha256"], byte_length=pin["bytes"])
    pages = json.loads(COUNTIES.read_text())
    names = {row["code"]: row["name"] for row in read_rows(EXPLORER_DATA / "county-names.tsv")}
    for code, name in names.items():
        records.add("county", code, name, code=code)["x"]["events"] = []

    def ref(code):
        return [f"county/{code}", names[code]]

    # The notices list each piece of a split on its own; a reader wants one dated change.
    changes = {}
    for event in view["events"]:
        change = changes.setdefault(
            (event["effective_on"], event["original"]), {"to": [], "kind": event["kind"], "files": {}}
        )
        change["to"] += event["results"]
        change["files"] |= {s["file"]: pages[s["file"]]["url"] for s in event["sources"]}
    for (date, code), change in sorted(changes.items()):
        story = {
            "date": date,
            "from": [ref(code)],
            "to": [[*ref(c), None] for c in change["to"]],
            "why": [],
            "basis": "Connecticut's regions replaced its counties in Census data. They are not the same areas."
            if change["kind"] == "planningRegion"
            else None,
            "records": [
                [f"Census Bureau notice {n}" if len(change["files"]) > 1 else "Census Bureau notice", url]
                for n, url in enumerate(change["files"].values(), 1)
            ],
        }
        for each in [code, *change["to"]]:
            records.at(f"county/{each}")["x"]["events"].append(story)
        records.at(f"county/{code}")["status"] = "Code no longer used"


def county_view_builder():
    return load_script(REPO_ROOT / "tools/build_county_succession_view.py")


def county_rows():
    """One row for each end of a replacement. Keep split dates and Census reference dates distinct."""
    builder = county_view_builder()
    payload = builder.build()
    if sha256_digest(payload) != builder.VIEW_PIN:
        raise ValueError("County succession view changed")
    view = json.loads(payload)
    before, after, events = defaultdict(list), defaultdict(list), defaultdict(list)
    for pair in view["currentSuccessors"]:
        before[pair["successor"]].append(pair["original"])
        after[pair["original"]].append(pair["successor"])
    for event in view["events"]:
        event["sources"] = [
            f"{view['sources'][ref['file']]['url']}#L{ref['lines'][0]}-L{ref['lines'][1]}" for ref in event["sources"]
        ]
        for code in [event["original"], *event["results"]]:
            events[code].append(event)
    names = read_rows(EXPLORER_DATA / "county-names.tsv")
    if {row["code"] for row in names} != events.keys():
        raise ValueError("County names and replacement events disagree")
    for row in names:
        code = row["code"]
        yield code, row["name"], before[code], after[code], events[code]
