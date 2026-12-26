"""Read what RefSpec holds outside the Atlas: legal authorities, orders, forms and county changes."""

import bz2
import json
import re
import sys
from csv import DictReader

from cfr import INDEX, PARTS, SUBJECTS, read_rows
from read import HERE, ROOT, section_order, slug

sys.path.insert(0, str(ROOT / "src"))
from refspec.atlas.county_succession import read_county_view
from refspec.registry.cfr_authority_notes import read_note_citations
from refspec.registry.omb_inventory import HISTORICAL_RESOURCE, RESOURCE
from refspec.registry.usc_section_oracle import UscSectionOracle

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


# The eCFR sets the letters l, o and i of a section number in italics, which leaves "78 o -4" for 78o-4.
APART = re.compile(r"(?<=\d) ?((?:[ilo]{1,2}|[ax](?=-\d)))(?![a-z])(?: ?- ?(?=\d))?(?: (?=\())?", re.IGNORECASE)
CODE = re.compile(r"\b(\d+)\s*(?:App\.?\s*)?U\.?\s?S\.?\s?C\b", re.IGNORECASE)
ASIDE = re.compile(r"\((?![^()]*U\.?\s?S\.?\s?C)[^()]*\)", re.IGNORECASE)
ELSEWHERE = re.compile(
    r"\bPub\b|Public|\bStat\.|\bFR\b|\bF\.\s?R|\bCFR|Order|\bE\.\s?O|\bL\.|\bsecs?\.|\bsections?\b|\bAct\b|Plan|Title|\bparts?\b|D\.C|Appendix",
    re.IGNORECASE,
)


def closed_up(text):
    return APART.sub(lambda m: m[1] + ("-" if "-" in m[0] else ""), text)


def code_lists(text):
    """Title -> the runs of section numbers printed right after it. A run ends where the note turns to anything else.

    Without this, a page of the Statutes at Large, a Secretary's Order such as 9-83 or a section of an act
    reads as a section of the last title named.
    """
    text = ASIDE.sub(" ", text)
    heads = list(CODE.finditer(text))
    ends = [head.start() for head in heads[1:]] + [len(text)]
    runs = {}
    for head, end in zip(heads, ends, strict=False):
        run = text[head.end() : end]
        turn = ELSEWHERE.search(run)
        runs.setdefault(head[1], []).append(run[: turn.start()] if turn else run)
    return runs


def in_run(citation, runs):
    title, _, section = citation.identity.partition(":")
    word = re.compile(rf"(?<![\w.-]){re.escape(section)}(?!\w)", re.IGNORECASE)
    return any(word.search(run) for run in runs.get(title.rstrip("A"), ()))


def read_authorities(records, sources):
    """Every CFR part as the eCFR has it now, with the law it says it rests on.

    A range leads to every section in force between its ends. "Et seq." has no stated end, so it leads to its first
    section only. A part that has left the eCFR keeps its record, because older rules still cite it.
    """
    in_force = {}
    for index, row in enumerate(records.rows):
        if row["list"] == "usc" and row["x"]["state"] == "current":
            title, section = row["local"].split("-", 1)
            in_force.setdefault(title, []).append((section_order(section), index))
    oracle = UscSectionOracle.from_repository(ROOT)
    acts = {}
    for index, row in enumerate(records.rows):
        if row["list"] == "law":
            for name in [row["label"], *(a[0] for a in row["alts"])]:
                acts.setdefault(slug(name), set()).add(index)
    found = lost = stray = 0
    for part in read_rows(PARTS):
        key = f"{part['title']}-{part['part']}"
        row = records.at(f"cfr/{key}")
        if row is None:
            row = records.add("cfr", key, part["heading"], code=f"{part['title']} CFR Part {part['part']}")
        elif slug(row["label"]) != slug(part["heading"]):
            row["alts"].append([row["label"]])
            row["label"] = part["heading"]
        date = part["edition"]
        if part["state"]:
            row["status"], row["x"]["gone"] = "Not in the CFR now", date
            row["x"]["indexed"] = part["state"] == INDEX
        if not part["authority"]:
            continue
        text = part["authority"]
        row["x"]["authority"] = [text, part["scope"] or None, part["source"] or None, date]
        text = closed_up(text)
        here = records.keys[f"cfr/{key}"]
        source = sources[("stated", "Code of Federal Regulations", date)]
        targets, within, runs = set(), set(), code_lists(text)
        for citation in read_note_citations(text, oracle=oracle):
            if citation.family == "cfr":
                continue
            if citation.family == "usc" and not in_run(citation, runs):
                stray += 1
                continue
            title, _, start = citation.identity.partition(":")
            # 18 CFR 300 prints 16 U.S.C. 832-832l, with a letter l, as "832-8321".
            misprint = len(start) > 2 and re.fullmatch(rf"{start}1", citation.span_end or "")
            if citation.span_end and not misprint:
                first, last = section_order(start), section_order(citation.span_end)
                within.update(index for at, index in in_force.get(title, ()) if first <= at <= last)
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
        # The note names the ends of a range and not the sections between them, so those links say so.
        for target in within - targets:
            records.edges.append((here, target, "spans", "spanned", source))
    print(f"  {found:,} cited laws and sections found, {lost:,} not held, {stray:,} stray numbers left out")


def read_rule_subjects(records, sources):
    """Subjects of the CFR parts that the Office of the Federal Register's index lacks, from the rules that wrote them."""
    topics = {row["label"].casefold(): i for i, row in enumerate(records.rows) if row["list"] == "fr-topic"}
    if not topics:  # The list was left out of this build.
        return
    for row in read_rows(SUBJECTS):
        source = sources[("stated", "Office of the Federal Register", row["date"])]
        part = records.keys[f"cfr/{row['title']}-{row['part']}"]
        records.edges.append((part, topics[row["topic"].casefold()], "subjects", "regulations", source))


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
