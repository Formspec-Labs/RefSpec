"""Read what RefSpec holds outside the Atlas: legal authorities, orders, forms and county changes."""

import bz2
import json
import re
import sys
from csv import DictReader

from read import HERE, ROOT, slug

sys.path.insert(0, str(ROOT / "src"))
from refspec.atlas.county_succession import read_county_view
from refspec.registry.cfr_authority_notes import CfrAuthorityNotes
from refspec.registry.omb_inventory import HISTORICAL_RESOURCE, RESOURCE

ORDERS = ROOT / "research/evidence/eo-roster-2026-08-31/derived"
COUNTIES = ROOT / "research/evidence/county-succession-2026-12-20/sources.json"
HISTORY = ROOT / "src/refspec/resources/agency_history"
PACKAGE = ROOT / "src/refspec"
# "E.O. 13026", "Executive Order. 12,600" and "Executive Orders No. 11478".
ORDER = re.compile(r"\b(?:E\.\s?O\.?|Executive Orders?\.?|EO)\s*(?:Nos?\.\s*)?(\d{1,2},\d{3}|\d{4,5})(?!\d)")


def read_orders(records):
    with (ORDERS / "fr-api-numbers.csv").open() as file:
        titled = {row["eo_number"]: row for row in DictReader(file)}
    with (ORDERS / "roster.csv").open() as file:
        numbers = [row["eo_number"] for row in DictReader(file)]
    for number in numbers:
        order = titled.get(number)
        name = f"Executive Order {number}"
        # The Federal Register files a later correction under some orders in place of the order.
        titled_here = order and order["title"] != "Correction"
        row = records.add("eo", number, order["title"] if titled_here else name, code=f"E.O. {number}")
        row["also"] = [name, f"EO {number}"]
        if order:
            row["uri"] = f"https://www.federalregister.gov/executive-order/{number}"
            row["x"] = {"signed": order["signing_date"], "president": order["president"], "cite": order["citation"]}


def read_authorities(records, sources):
    """The law that each CFR part says it rests on. Links go to the first section of a range."""
    notes = CfrAuthorityNotes.from_repository(ROOT)
    acts = {}
    for index, row in enumerate(records.rows):
        if row["list"] == "law":
            for name in [row["label"], *(a[0] for a in row["alts"])]:
                acts.setdefault(slug(name), set()).add(index)
    found = lost = 0
    for note in notes.records:
        title, part = note.cfr_title, note.cfr_part
        date = note.fetched[:10]
        key = f"{title}-{part}"
        row = records.at(f"cfr/{key}")
        if row is None:
            heading = re.sub(r"^PART \S+?—\s*", "", note.part_head).rstrip(".")
            row = records.add("cfr", key, heading or f"Part {part}", code=f"{title} CFR Part {part}")
        text = re.sub(r"^Authority:\s*", "", " ".join(note.authority_note.split()))
        origin = re.sub(r"^Source:\s*", "", " ".join((note.source_note or "").split()))
        scope = note.authority_scope if note.authority_level == "subdivision" else None
        row["x"]["authority"] = [text, scope.capitalize() if scope else None, origin or None, date]
        here = records.keys[f"cfr/{key}"]
        source = sources[("stated", "Code of Federal Regulations", date)]
        targets = set()
        for citation in note.citations:
            if citation.family == "cfr":
                continue
            if citation.family == "act":
                named = acts.get(slug(citation.identity), ())
                hit = next(iter(named)) if len(named) == 1 else None
            else:
                prefix = "usc" if citation.family == "usc" else "law"
                hit = records.keys.get(f"{prefix}/{citation.identity.replace(':', '-')}")
            found, lost = found + (hit is not None), lost + (hit is None)
            targets.add(hit)
        for match in ORDER.finditer(text):
            targets.add(records.keys.get(f"eo/{match[1].replace(',', '')}"))
        for target in targets - {None}:
            records.edges.append((here, target, "authority", "allows", source))
    print(f"  {found:,} cited laws and sections found, {lost:,} not held")


def read_forms(records):
    held = json.loads(bz2.decompress((PACKAGE / RESOURCE).read_bytes()))["numbers"]
    before = set((PACKAGE / HISTORICAL_RESOURCE).read_text().split())
    for number in sorted(held.keys() | before):
        requests = sorted(
            held.get(number, []), key=lambda r: (r["request"]["status"] != "Active", r["request"]["reference"])
        )
        name = f"OMB control number {number}"
        row = records.add("omb-form", number, requests[0]["request"]["title"] if requests else name, code=number)
        row["also"] = [f"OMB {number}", f"OMB No. {number}"]
        row["uri"] = f"https://www.reginfo.gov/public/do/PRAOMBHistory?ombControlNumber={number}"
        row["status"] = None if requests else "Only in the 2001 inventory"
        titles = [title for request in requests for title, _ in request["collections"]]
        row["alts"] = [
            [t] for t in dict.fromkeys([r["request"]["title"] for r in requests] + titles) if t != row["label"]
        ]
        fields = ("reference", "status", "concluded_date", "expiration_date")
        row["x"] = {"requests": [[r["request"][f] for f in fields] for r in requests], "in2001": number in before}


def read_counties(path, pin, records):
    view = read_county_view(path, sha256=pin["sha256"], byte_length=pin["bytes"])
    pages = json.loads(COUNTIES.read_text())
    with (HERE / "county-names.tsv").open() as file:
        names = {row["code"]: row["name"] for row in DictReader(file, delimiter="\t")}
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


def read_closures(records):
    """Agencies that ended with no successor."""
    agencies = {row["x"]["fr"]: row for row in records.rows if row["list"] == "agency"}
    for path in sorted(HISTORY.glob("*.json")):
        for fact in json.loads(path.read_text())["facts"]:
            if fact["kind"] == "termination" and fact["recipient"] is None:
                row = agencies[fact["agency"]]
                row["x"]["closed"] = [fact["effective"], fact["scope"], fact["source"]["url"]]
                row["status"] = row["status"] or "Closed"
