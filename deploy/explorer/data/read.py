"""Read RefSpec tables into plain records and the links between them."""

import csv
import json
import lzma
import re
import sqlite3
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote

from agency_crosswalks import SHARED_CGAC, account_matches, account_symbol, opm_parent, read_agency_crosswalks
from text import tokens

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
from refspec.section_laws import section_laws
from refspec.subdivided_headings import narrower_heading

USC = ROOT / "research/evidence/usc-section-oracle-2026-08-24"
ACTS = ROOT / "portfolio/distributions/usc-act-index-2026-08-22"
DISPOSITIONS = ROOT / "research/evidence"
NAMES = ROOT / "research/evidence/usc-names-and-rewrites-2026-12-26"
LAWS = ROOT / "research/evidence/public-laws-2026-12-27"
ACT_NAMES = ROOT / "research/evidence/law-names-and-house-rules-2026-12-29/names.tsv"
REFERENCES = ROOT / "research/evidence/usc-section-references-2026-12-27/references.parquet"
# The day of the House's files, which run through Public Law 119-102.
CODE_DATE = "2026-08-24"
DEFINITIONS = ROOT / "src/refspec/resources/spicyentities/definitions"
SCHEME = "urn:ref:atlas-resource-scheme:"

# predicate -> (group seen from the subject, group seen from the object)
GROUPS = {
    "core#broader": ("broader", "narrower"),
    "core#narrower": ("narrower", "broader"),
    "core#related": ("related", "related"),
    "v3#thesaurusRelated": ("related", "related"),
    "core#exactMatch": ("same", "same"),
    "v3#sameEntityAs": ("same", "same"),
    "v3#equivalentValue": ("same", "same"),
    "core#closeMatch": ("close", "close"),
    "core#broadMatch": ("wider", "tighter"),
    "core#narrowMatch": ("tighter", "wider"),
    "core#relatedMatch": ("nearby", "nearby"),
    "v3#hasSchemeMember": ("members", "group"),
    "v3#thesaurusUse": ("use", "usedfor"),
    "v3#thesaurusUsedFor": ("usedfor", "use"),
    "v3#hasIndexedSubject": ("subjects", "regulations"),
    "v3#referencesLegalIdentity": ("cfrtitles", "writers"),
    "v3#parentEntity": ("parent", "children"),
    "v3#relatedEntity": ("accounts", "holders"),
}
RULES = {
    "eurovoc-microthesaurus-domain-notation-prefix": "The group's number starts with the domain's number.",
    "fr-thesaurus-api-topic-label-equality": "Both lists use the same words, apart from case and punctuation.",
    "fr-thesaurus-compound-head-broader": "The first part of a compound term names the broader term.",
    "gcmd-science-keywords-csv-column-nesting": "The publisher's table nests this keyword under the other.",
    "mesh-tree-number-broader": "The MeSH tree number sits directly under the other term's number.",
}
SPEAKERS = {
    ("lcsh", None): "Library of Congress",
    ("fast", None): "OCLC",
    ("mesh", "lcsh"): "Galter Library, Northwestern University",
    ("eurovoc", None): "Publications Office of the European Union",
    ("eurovoc-domain", None): "Publications Office of the European Union",
    ("gemet", None): "European Environment Agency",
}
# LCSH and FAST build a narrower heading by adding a subdivision, so the words can settle a direction (REF-107).
SUBDIVIDED = {"lcsh", "fast", "fast-old", "fast-lc"}
AS_PUBLISHED = "The heading with the extra subdivision is the narrower one."
TURNED_ROUND = (
    "The heading with the extra subdivision is the narrower one, though the publisher has it the other way round."
)
RETIRED = {
    "deprecated": "Retired by its publisher",
    "deprecatedAlignmentEndpoint": "Retired by its publisher",
    "retired": "Retired by its publisher",
    "inactive": "No longer active",
    "discontinued": "Discontinued",
    "reserved": "Reserved",
}
WORDS = {
    "id": "ID", "fips": "FIPS", "icpsr": "ICPSR", "cd": "Congressional district,", "cik": "CIK", "ein": "EIN",
    "uei": "UEI", "lei": "LEI", "npi": "NPI", "rin": "Regulation Identifier Number (RIN)", "cgac": "CGAC", "frec": "FREC", "fec": "FEC", "sec": "SEC",
    "lda": "LDA", "omb": "OMB", "fpds": "FPDS", "fdic": "FDIC", "ocd": "OCD", "cfr": "CFR", "qid": "QID", "ct": "Connecticut",
    "ipeds": "IPEDS", "unitid": "UNITID", "opeid": "OPEID", "lcnaf": "LCNAF", "lis": "LIS", "ror": "ROR", "scdb": "SCDB",
    "pacer": "PACER", "pcl": "PCL", "fjc": "FJC", "nid": "NID", "cog": "COG", "cspan": "C-SPAN", "zcta5": "ZIP Code area (ZCTA5)",
    "sldl": "State house district (SLDL)", "sldu": "State senate district (SLDU)", "abbr": "abbreviation", "rid": "RID",
    "govinfo": "GovInfo", "govtrack": "GovTrack", "gov": "government", "regulations.gov": "Regulations.gov", "opensecrets": "OpenSecrets",
    "votesmart": "Vote Smart", "maplight": "MapLight", "courtlistener": "CourtListener", "thomas": "THOMAS",
    "google": "Google", "wikidata": "Wikidata", "wikipedia": "Wikipedia", "ballotpedia": "Ballotpedia", "bonica": "Bonica",
    "federal": "Federal", "register": "Register", "house": "House", "senate": "Senate", "treasury": "Treasury",
}  # fmt: skip


def slug(text):
    return "-".join(tokens(text)) or "x"


def in_quotes(path):
    return "'" + str(path).replace("'", "''") + "'"


class Records:
    """Every record, before ranking. `ids` maps a RefSpec identifier to a row."""

    def __init__(self):
        self.rows, self.ids, self.keys, self.edges = [], {}, {}, []
        self.lists = set()
        self.blocked_pairs, self.blocked_agencies, self.blocked_sources = set(), set(), set()
        self.blocked_alias_names = set()
        # The published tables have no fields for title citations or ranges between Code sections.
        # Keep those out of the CFR tables until the explorer assembles its graph.
        self.explorer_edges = []

    def add(self, list_, local, label, *, ids=(), code=None, **more):
        key = f"{list_}/{local}"
        if key in self.keys:
            raise SystemExit(f"Two records share the key {key}")
        self.lists.add(list_)
        row = {"list": list_, "local": local, "label": label, "code": code, "alts": [], "also": [], "x": {}, **more}
        self.keys[key] = len(self.rows)
        for item in ids:
            self.ids[item] = len(self.rows)
        self.rows.append(row)
        return row

    def at(self, key):
        return self.rows[self.keys[key]] if key in self.keys else None

    def key(self, index):
        row = self.rows[index]
        return f"{row['list']}/{row['local']}"


def read_code(list_, id_, notations):
    """The code a person would recognise, the field it belongs to, and spare notations."""
    notes = list(notations or [])
    if list_ == "opm" and len(notes) == 2:
        field = next((n for n in notes if n in read_code.fields), notes[1])
        notes.remove(field)
        return notes[0], field.capitalize(), []
    if list_ == "spending-code":
        return (notes or [None])[0], unquote(id_.split(":domain-value:")[1].split(":")[0]), []
    if list_ == "court":
        short = [n for n in notes if re.fullmatch(r"[a-z0-9]+", n)]
        return (short or [None])[0], None, [n for n in notes if n not in short]
    if list_ == "nasa-tech":
        return next((n for n in notes if n.startswith("TX")), None), None, []
    if list_ == "mesh":
        return id_.rsplit("/", 1)[1], None, notes
    if list_ == "cfr-title":
        return f"{notes[0]} CFR", None, [f"CFR Title {notes[0]}", f"Title {notes[0]} CFR"]
    if list_ == "treasury-account":
        return unquote(id_.rsplit(":", 1)[1]), None, []
    if list_ in {
        "fast",
        "gcmd",
        "fr-topic",
        "gao-topic",
        "gemet",
        "ecfr-agency",
        "agency",
        "unified-agenda",
        "regsgov-type",
    }:
        return None, None, []
    if list_ == "lcsh":
        return id_.rsplit("/", 1)[1], None, []
    return (notes or [None])[0], None, notes[1:]


def read_local(list_, id_):
    """The shortest tail of an identifier that is unique within its list."""
    if list_ == "cfr":
        return id_.removeprefix("urn:ref:cfr-part:").replace(":", "-")
    if list_ == "spending-code":
        return id_.split(":domain-value:")[1].replace(":default:", ":").replace(":", ".")
    if list_ == "audit-field":
        return ".".join(id_.split(":")[-2:])
    pieces = re.split(r"[/#]" if id_.startswith("http") else ":", id_)
    return ".".join(pieces[-2:]) if list_ == "gemet" and pieces[-2] != "concept" else pieces[-1]


def read_atlas(db, records, lists):
    """Atlas resources, except the agencies that the newer registry replaces."""
    counts = Counter()
    for (notes,) in db.execute(
        f"SELECT notations FROM resources WHERE scheme='{SCHEME}opm-ehri-workforce-codes'"
    ).fetchall():
        counts.update(notes or [])
    read_code.fields = {name for name, n in counts.items() if n > 5 and not re.fullmatch(r"[0-9]+|.{1,3}", name)}
    by_scheme = {SCHEME + row["scheme"]: row for row in lists.values()}
    parts = {}
    for id_, name in db.execute("SELECT id, identifier FROM releases").fetchall():
        parts[id_] = name
    split = {
        s
        for (s,) in db.execute("SELECT scheme FROM resources GROUP BY 1 HAVING count(DISTINCT release) > 1").fetchall()
    }
    cursor = db.execute("""
        SELECT r.id, r.scheme, r.release, r.definition, r.notes, r.notations, r.record_status, l.names
        FROM resources r LEFT JOIN (
            SELECT resource, list({v: value, r: label_role, g: language} ORDER BY label_role DESC, value) AS names
            FROM labels GROUP BY 1
        ) l ON l.resource = r.id ORDER BY r.id""")
    while batch := cursor.fetchmany(20_000):
        for id_, scheme, release, definition, notes, notations, status, names in batch:
            entry = by_scheme[scheme]
            list_ = entry["slug"]
            names = names or []
            preferred = next((n for n in names if n["r"] == "preferred"), names[0] if names else None)
            code, part, spare = read_code(list_, id_, notations)
            local = read_local(list_, id_)
            if ":source-concept:v2:" in id_ and code:
                local = slug(f"{part} {code}" if part else code)
                if scheme in split:
                    local = f"{slug(parts[release])}.{local}"
                if f"{list_}/{local}" in records.keys:
                    local += "-" + id_.rsplit("-", 1)[1]
            if scheme in split:
                part = (
                    parts[release]
                    .removeprefix(entry["scheme"].split("-native")[0] + "-")
                    .replace("-", " ")
                    .capitalize()
                )
            row = records.add(
                list_,
                unquote(local).replace(" ", "_"),
                preferred["v"] if preferred else local,
                ids=[id_],
                code=code,
                part=part,
                about=definition if definition and definition != (preferred or {}).get("v") else None,
                notes=[" ".join(n.split()) for n in notes or []],
                status=RETIRED.get(status),
                lang=preferred["g"] if preferred and preferred["g"] != "en" else None,
                uri=id_ if id_.startswith("http") else None,
            )
            row["alts"] = [
                [n["v"], n["g"]] if n["g"] != "en" else [n["v"]]
                for n in names
                if n is not preferred and n["r"] != "hidden"
            ]
            row["also"] = spare + [n["v"] for n in names if n["r"] == "hidden"]


def rows_of(cursor):
    while batch := cursor.fetchmany(50_000):
        yield from batch


def read_atlas_links(db, records, lists, sources):
    records.edges.extend(records.explorer_edges)
    records.explorer_edges.clear()
    slugs = {SCHEME + row["scheme"]: row["slug"] for row in lists.values()}
    # Two queries, because DuckDB 1.5.5 never answers when they are one UNION ALL.
    for query in (
        """SELECT s.subject, s.object, s.predicate, s.statement_type, a.scheme, b.scheme, left(s.asserted_at, 10), NULL
        FROM statements s JOIN resources a ON a.id = s.subject JOIN resources b ON b.id = s.object""",
        """SELECT d.subject, d.object, d.predicate, 'Derived', a.scheme, b.scheme, left(d.generated_at, 10),
        d.derivation_rule
        FROM derived d JOIN resources a ON a.id = d.subject JOIN resources b ON b.id = d.object""",
    ):
        for subject, object_, predicate, kind, sa, sb, date, rule in rows_of(db.execute(query)):
            a, b = slugs[sa], slugs[sb]
            # The registry has newer parents for these agencies.
            if a == b == "agency":
                continue
            out, back = GROUPS[predicate.rsplit("/", 1)[1]]
            if out == "subjects" and records.rows[records.ids[subject]]["x"].get("gone"):
                continue
            if kind == "Derived":
                source = ("rule", RULES[rule.rsplit(":", 1)[1]], date)
            elif predicate.endswith(("sameEntityAs", "equivalentValue")):
                source = ("review", "RefSpec", date)
            else:
                who = SPEAKERS.get((a, b)) or (SPEAKERS.get((a, None)) if a != b else None) or lists[a]["publisher"]
                source = ("stated", who, date)
            here, there = records.ids[subject], records.ids[object_]
            if out in ("wider", "tighter") and a != b and {a, b} <= SUBDIVIDED:
                way = worded_direction(records.rows[here]["label"], records.rows[there]["label"])
                if way:
                    how = AS_PUBLISHED if way == (out, back) else TURNED_ROUND
                    out, back = way
                    records.edges.append((here, there, out, back, sources[("rule", how, date)]))
            records.edges.append((here, there, out, back, sources[source]))
    read_agency_crosswalks(records, sources)
    link_agencies(records, sources, lists)


def worded_direction(here, there):
    """The groups that two subdivided headings belong in, seen from each, or None when their words don't say."""
    narrower = narrower_heading(here, there)
    if narrower is None:
        return None
    return ("wider", "tighter") if narrower == here else ("tighter", "wider")


def link_agencies(records, sources, lists):
    """Join the registry, eCFR review and Atlas only after all three have supplied their matches."""
    rows = records.rows
    same, accounts = defaultdict(set), defaultdict(set)
    parents = defaultdict(set)
    identities = {"agency", "regsgov", "ecfr-agency", "sam-org"}
    for a, b, group, _, _ in records.edges:
        if group in ("parent", "children"):
            child, parent = (a, b) if group == "parent" else (b, a)
            if rows[child]["list"] in ("agency", "sam-org"):
                parents[child].add(parent)
        elif group == "accounts" and rows[b]["list"] == "treasury-account":
            accounts[a].add(b)
        elif group == "same" and rows[a]["list"] in identities and rows[b]["list"] in identities:
            same[a].add(b)
            same[b].add(a)

    # Atlas gives every SAM sub-tier a parent. Count each root once per
    # fiscal code, including roots without a registry match.
    codes = {i: {account_symbol(rows[j])[:3] for j in held} for i, held in accounts.items()}
    claims = Counter()
    for index, cgacs in codes.items():
        if index not in parents and rows[index]["list"] == "sam-org":
            claims.update(cgacs)

    def agencies(index):
        return {i for i in same[index] if rows[i]["list"] == "agency"}

    def rule(why, via):
        return sources[("rule", why, lists[via]["date"])]

    for index in sorted(same, key=lambda i: rows[i]["local"]):
        kind = rows[index]["list"]
        if kind == "sam-org" and index not in parents and len(matches := agencies(index)) == 1:
            (agency,) = matches
            # A registry umbrella can contain independent SAM roots. Only a
            # dedicated code absent from the parent can cross that boundary.
            parent_codes = set()
            for parent in parents.get(agency, ()):
                parent_codes.update(codes.get(parent, ()))
                for source in same.get(parent, ()):
                    parent_codes.update(codes.get(source, ()))
            why = "The Treasury account shares a fiscal code via SAM.gov. The code alone cannot establish who administers it."
            for account in sorted(accounts[index] - accounts[agency]):
                cgac = account_symbol(rows[account])[:3]
                shared = claims[cgac] > 1
                if agency in parents and (shared or cgac in SHARED_CGAC or cgac in parent_codes):
                    continue
                if not account_matches(rows[index], rows[agency], rows[account], shared=shared):
                    continue
                records.edges.append((agency, account, "accounts", "holders", rule(why, kind)))
                accounts[agency].add(account)
        if kind != "regsgov":
            continue
        matches = agencies(index)
        if not matches:
            # A direct decision wins. Otherwise all reviewed two-step paths must agree.
            via = {i for i in same[index] if rows[i]["list"] in ("ecfr-agency", "sam-org")}
            matches = {agency for i in via for agency in agencies(i)}
            if len(matches) != 1:
                continue
            (agency,) = matches
            publisher = min(rows[i]["list"] for i in via if agency in same[i])
            why = f"Both records match the same organization in {lists[publisher]['publisher']}."
            records.edges.append((index, agency, "same", "same", rule(why, publisher)))
        for agency in matches:
            pairs = rows[agency]["x"].setdefault("codes", [])
            if (pair := ["Regulations.gov", rows[index]["local"]]) not in pairs:
                pairs.append(pair)

    fcc = records.keys.get("agency/federal-communications-commission")
    for index, row in enumerate(rows):
        kind = row["list"]
        if kind == "fcc-office" and fcc is not None:
            source = sources[("stated", lists[kind]["publisher"], lists[kind]["date"])]
            records.edges.append((index, fcc, "parent", "children", source))
        elif kind == "opm-agency":
            parent = opm_parent(records, row["local"])
            if parent is not None:
                why = "The first two characters of this OPM subelement code identify its parent agency."
                records.edges.append((index, parent, "parent", "children", rule(why, kind)))


# The registry says of this change that it closed neither agency: both still publish while their work moves.
STILL_OPEN = {"event:fr575+fr576"}


def read_registry(db, folder, records, sources):
    """Agency Registry View: the current agency list, its history and its reviewed links."""

    def table(name):
        cursor = db.execute(f"SELECT * FROM {in_quotes(folder / f'{name}.parquet')}")
        columns = [c[0] for c in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]

    def decided(row):
        return (row["decision"]["decided_on"] or "")[:10]

    old = {id_: records.rows[i] for id_, i in records.ids.items() if id_.startswith("urn:ref:federal-register-agency:")}
    rows = {}
    for org in table("agency-registry-organizations") if "agency" in records.lists else ():
        id_ = org["resource_iri"]
        before = old.get(id_)
        if before:
            row = before
            records.keys.pop(f"agency/{row['local']}")
            row["local"] = org["slug"]
            records.keys[f"agency/{org['slug']}"] = records.ids[id_]
            row["label"] = org["name"]
        else:
            row = records.add("agency", org["slug"], org["name"], ids=[id_])
        row |= {
            "code": org["short_name"],
            "uri": f"https://www.federalregister.gov/agencies/{org['slug']}",
            "part": None,
        }
        row["alts"] = [a for a in row["alts"] if a[0] not in {org["name"], org["short_name"]}]
        row["x"] = {"fr": org["fr_id"], "events": [], "names": [], "no": [], "codes": []}
        row["parent"] = org["parent"]
        rows[id_] = row
    if stale := set(old) - set(rows):
        raise SystemExit(f"The registry dropped agencies the Atlas still has: {sorted(stale)}")

    def ref(id_):
        row = records.rows[records.ids[id_]]
        return [f"{row['list']}/{row['local']}", row["label"]]

    listed = sources[("stated", "Office of the Federal Register", "2026-12-05")]
    for id_, row in rows.items():
        if parent := row.pop("parent"):
            records.edges.append((records.ids[id_], records.ids[parent], "parent", "children", listed))
    basis = {
        "federalRegisterShortNameEqualsRegulationsGovAgencyId": "The code is the agency's Federal Register short name.",
        "exactPublisherNameEquality": "Both lists use the same name.",
        "obviousPublisherNameVariant": "The two names are plainly the same name written differently.",
        "ecfrAgencyShortNameEqualsRegulationsGovAgencyId": "The code is the agency's short name in the eCFR.",
        "acronymExpansionWithNameAndParentContext": "The code abbreviates the name, and both have the same parent agency.",
        "publisherNameWithParentContext": "The names agree once the parent agency is considered.",
    }
    for match in table("agency-projection"):
        code = records.at(f"regsgov/{match['source_value']}")
        code["x"]["basis"] = basis.get(match["basis"])
    for item in table("agency-projection-unresolved"):
        code = records.at(f"regsgov/{item['source_value']}")
        code["x"]["unmatched"] = item["reasoning"]
    holders = defaultdict(list)
    names = {"cgac": "Treasury (CGAC)", "frec": "Financial reporting (FREC)", "fpds": "Contracts (FPDS)"}
    for item in table("agency-registry-fiscal-codes"):
        space = next((v for k, v in names.items() if item["namespace"].startswith(k)), item["namespace"])
        pair = [space, item["value"].rsplit(":", 1)[1]]
        if pair not in holders[item["holder"]]:
            holders[item["holder"]].append(pair)
    for id_, pairs in holders.items():
        if id_ in records.ids:
            records.rows[records.ids[id_]]["x"]["codes"] = pairs
    withheld_codes = set()
    for item in table("agency-registry-non-emissions"):
        subject, target = item["subject"], item["object"]
        if subject in rows:
            rows[subject]["x"]["no"].append([item["subject_value"] or item["item_id"], item["reasoning"]])
            agency = records.key(records.ids[subject])
            if not target:
                records.blocked_agencies.add(agency)
            elif target in records.ids:
                records.blocked_pairs.add((agency, records.key(records.ids[target])))
        elif item["item_id"].startswith("no-fr-bridge:regs:"):
            withheld_codes.add(item["subject_value"])
    for item in table("agency-registry-components"):
        # Components such as CISA live on their SAM record, even without the agency list.
        if "sam-org" not in records.lists:
            continue
        index = records.ids[item["resource_iri"]]
        row = records.rows[index]
        row["label"], row["code"] = item["name"], item["regulations_gov_code"]
        row["also"].append(item["former_name"])
        row["about"] = f"Called the {item['former_name']} until {item['renamed_on']}."
        if row["code"] in withheld_codes:
            records.blocked_sources.add(records.key(index))
        if rows:
            records.edges.append((index, records.ids[item["parent"]], "parent", "children", listed))
    bridge_lists = {
        "federal-hierarchy-org": "sam-org",
        "opm-ehri-agency-subelement": "opm-agency",
        "ecfr-agency": "ecfr-agency",
        "regulations-gov-agency": "regsgov",
    }
    for bridge in table("agency-registry-bridges"):
        if not bridge["relation"].endswith("#sameEntityAs"):
            continue
        target = bridge["object"]
        kind = bridge_lists[target.split(":")[2]]
        if kind not in records.lists:
            continue
        if kind == "regsgov" and target not in records.ids:  # New code since the Atlas release.
            code = target.rsplit(":", 1)[1]
            records.add(kind, code, bridge["object_publisher_name"], ids=[target], code=code)
        if not rows:
            continue
        if target not in records.ids:
            raise SystemExit(f"Missing registry bridge target {target}")
        source = sources[("review", "RefSpec", decided(bridge))]
        records.edges.append((records.ids[bridge["subject"]], records.ids[target], "same", "same", source))
        for pair in holders.get(target, []):
            if pair not in rows[bridge["subject"]]["x"]["codes"]:
                rows[bridge["subject"]]["x"]["codes"].append(pair)
    if not rows:
        return  # --without agency
    for link in table("agency-registry-lcnaf-links"):
        rows[link["fr_resource"]]["x"]["lcnaf"] = [link["lcnaf_id"], link["wikidata_item"]]
    events = defaultdict(list)
    for event in table("agency-registry-events"):
        events[(event["event_id"], event["effective_date"])].append(event)
    for (id_, date), group in events.items():
        story = {
            **({"open": True} if id_ in STILL_OPEN else {}),
            "date": date,
            "from": [ref(i) for i in dict.fromkeys(i for e in group for i in e["originals"])],
            "to": [[*ref(i), f] for i, f in dict.fromkeys((e["result"], e["functions_taken"]) for e in group)],
            "why": list(dict.fromkeys(e["reasoning"] for e in group)),
            "basis": group[0]["date_basis"],
            "records": list(
                {r["citation"]: [r["citation"], r["url"]] for e in group for r in e["public_records"] or []}.values()
            ),
        }
        for id_ in dict.fromkeys(i for e in group for i in [*e["originals"], e["result"]]):
            rows[id_]["x"]["events"].append(story)
    for item in table("agency-registry-aliases"):
        if item["fr_resource"] not in rows:
            continue
        if item["fr_relation"] == "partOf":
            agency = records.key(records.ids[item["fr_resource"]])
            target = item["target"]
            if target is None:
                records.blocked_alias_names.add((agency, item["name_key"]))
            elif target in records.ids:
                records.blocked_pairs.add((agency, records.key(records.ids[target])))
        name = item["alias_id"].removeprefix("alias:")
        cite = [[r["citation"], r["url"]] for r in item["records"] or []]
        row = rows[item["fr_resource"]]
        row["x"]["names"].append([item["name_key"], item["fr_relation"], item["reasoning"], cite])
        # Only a reviewed identity makes this an exact name of the agency.
        aliases = [item["name_key"], name.replace("-", " ")]
        if item["fr_relation"] == "same":
            row["also"].extend(aliases)
        else:
            row.setdefault("partof", []).extend(aliases)
    for row in rows.values():
        row["x"]["events"].sort(key=lambda e: e["date"])
        successors = [
            s
            for e in row["x"]["events"]
            if not e.get("open")
            for s in e["to"]
            if any(f[0] == f"agency/{row['local']}" for f in e["from"])
        ]
        row["status"] = "Replaced by another agency" if successors else None


def read_glossaries(path, records):
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as pack:
        found = pack.execute("""SELECT r.id, r.pref_label, r.definition, s.uri FROM resources r JOIN schemes s USING (sid)
            WHERE s.uri LIKE '%:congress-legislative-glossary' OR s.uri LIKE '%:congressional-budget-procedures' ORDER BY 1""").fetchall()
        alts = pack.execute(
            "SELECT r.id, l.value FROM labels l JOIN resources r USING (rid) WHERE l.role <> 'preferred'"
        ).fetchall()
    for id_, label, definition, scheme in found:
        list_ = "congress-glossary" if scheme.endswith("glossary") else "budget-glossary"
        records.add(list_, slug(label), label, ids=[id_], about=definition, uri=id_ if id_.startswith("http") else None)
    for id_, value in alts:
        if id_ in records.ids and records.rows[records.ids[id_]]["list"].endswith("-glossary"):
            records.rows[records.ids[id_]]["alts"].append([value])


def law_name(key):
    year, _, chapter = key.partition(":")
    if not chapter:
        return f"Public Law {key}"
    return f"Act of {year}, {chapter}" if "." in chapter else f"Act of {year}, chapter {chapter}"


def bases(places):
    """The sections that one row of Table III names, such as "403, 442" or "101 nt", without the note mark."""
    return [place.split(" ")[0] for place in (places or "").split(", ") if place]


def shorter(title, most=120):
    """The start of an official title, whole if it is short. The longest runs to 1,188 letters."""
    title = title.removesuffix(", and for other purposes")
    return title if len(title) <= most else title[:most].rpartition(" ")[0].rstrip(",;") + " …"


def quoted(text):
    """GovInfo and the House print a quotation mark as "" or as in ``Buck''."""
    return re.sub(r'""|``|\'\'', '"', text)


def read_enacted():
    """Every public law since 1957 that GovInfo lists, by number. The newest have only their bill's page so far."""
    laws = {}
    with (
        (LAWS / "recent.tsv").open(encoding="utf8") as new,
        lzma.open(LAWS / "laws.tsv.xz", "rt", encoding="utf8") as old,
    ):
        for file in (new, old):
            for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
                row |= {field: quoted(row[field]) for field in ("title", "short_title")}
                laws[row["law"]] = row
    return laws


def read_placements():
    """Where the newest laws went, from the table that the House fills before Table III, in the words of Table III."""
    with (LAWS / "placements.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            what = row["what"].split()
            if "ed" in what:  # An editor's change, not the law's.
                continue
            place = ("prec. " if "prec" in what else "") + row["section"] + (" nt" if "nt" in what else "")
            state = "removed by this law" if {"repealed", "omitted"} & {*what} else None
            yield row["law"], row["act_section"] or None, row["title"], place, state


UNPRINTED = 10**9  # The index gives no volume or page.
LAST_CHAPTERS = 70  # The last volume of the Statutes at Large whose laws go by chapter, from 1956.


def law_address(key):
    return key.replace(":", "-ch").replace(" ", "")


def own_name(names, start, title, first):
    """The popular name of a whole law, or None where the sources do not single one out.

    ``names`` are (volume, page, division, name, its places in the Code). Later laws, and the inner sections of the law
    itself, also give names, so a name counts only from the page where the law begins. Where that page has none, a
    table of contents may come first. Then a name counts from a few pages on if GovInfo gives it as the title too, or if
    every other is a division's, and from the next page if it is the only one. A name given later counts if it is the
    only one and is filed where section 1 went. Of several, these go first: the title that GovInfo gives, one filed
    where section 1 went, and one spelled out. Those left stay side by side if they can be names for one thing, as
    "Robinson-Patman Act / Robinson-Patman Antidiscrimination Act". Where they went to different places in the Code they
    are parts, and the whole is the one with no place of its own.
    """

    def bare(name):
        return slug(re.sub(r"(,| of) \d{4}$", "", name))

    def titled(one):
        return title and bare(one[3]) == bare(title)

    def ahead(one):
        return one[1] - start[1] if one[0] == start[0] else -1

    names = [(*one[:4], {tuple(place) for place in one[4] if place[1] != "note"}) for one in names]
    whole = [one for one in names if one[2] is None]
    if start:
        found = [one for one in whole if one[:2] == start] or [one for one in whole if titled(one) and 0 < ahead(one) <= 6]  # fmt: skip
        if not found and len(whole) == 1:
            near = 0 < ahead(whole[0]) <= (1 if len(names) == 1 else 6)
            found = whole if near or whole[0][0] == UNPRINTED or first & whole[0][4] else []
        whole = found
    elif whole:
        whole = [one for one in whole if one[:2] == min(one[:2] for one in names)]

    for better in (
        titled,
        lambda one: first & one[4],
        lambda one: not re.search(r"\b[A-Z]{3,}\b", one[3]),
        lambda one: not re.match(r"Part [IVX]+ of ", one[3]),
    ):
        whole = [one for one in whole if better(one)] or whole
    if len({frozenset(one[4]) for one in whole if one[4]}) > 1:
        whole = [one for one in whole if not one[4]]
    if len(whole) > 1 and any("ppropriation" in one[3] for one in whole):  # Bills passed as one law, each with a name.
        return None
    return " / ".join(one[3] for one in whole) or None


def clean_popular_section(section):
    """Strip only unmatched trailing closing parentheses (e.g. '2201)' -> '2201', keeping '220501(a)')."""
    while section.endswith(")") and section.count(")") > section.count("("):
        section = section[:-1]
    return section


def read_act_names():
    """Names of acts that a reader checked. Each row covers a whole law, one of its titles, or some of its sections."""
    with ACT_NAMES.open(encoding="utf8") as file:
        return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))


def read_laws(db, records):
    """Every public law since 1957, older laws from the popular names index and Table III, and the U.S. Code they fill.

    The index files names given by later laws, and names of one part, under the same law. own_name() finds the law's own.
    """
    names = db.execute(f"""SELECT name, name_key, content_type, table3_key, usc_title, usc_section, see_also_key,
        division, try_cast(statutes_at_large_volume AS INTEGER), try_cast(statutes_at_large_page AS INTEGER) FROM {in_quotes(ACTS / "usc-popular-names.parquet")} ORDER BY name""").fetchall()
    placed = db.execute(f"""SELECT table3_key, act_section, usc_title, usc_section, status
        FROM {in_quotes(ACTS / "usc-act-sections.parquet")}""").fetchall()
    # The index answers "where did section 5 of this law go", so it sets aside the rows for a law with no sections.
    for key, row in db.execute(f"""SELECT table3_key, raw_value FROM {in_quotes(ACTS / "quarantine.parquet")}
        WHERE reason = 'record_without_act_section' ORDER BY ALL""").fetchall():
        row = json.loads(row)
        placed.append((key, None, row["usc_title"], row["usc_section"], row["status"]))
    # Two sessions of Congress in one year can each have a chapter 6. The act whose sections the table lists has the page.
    starts = {}
    for key, volume, page in db.execute(f"""SELECT table3_key, try_cast(statutes_at_large_volume AS INTEGER) AS v,
        min(try_cast(statutes_at_large_page AS INTEGER))
        FROM {in_quotes(ACTS / "usc-act-sections.parquet")} WHERE act_section IN ('1', '1(a)') AND v IS NOT NULL GROUP BY ALL ORDER BY ALL""").fetchall():
        starts[key] = None if key in starts or page is None else (volume, page)
    where, owners, called, loose = defaultdict(list), defaultdict(set), defaultdict(list), {}
    names = [(quoted(name), *rest) for name, *rest in names]
    for name, name_key, kind, key, title, section, _, division, volume, page in names:
        cleaned = clean_popular_section(section) if section else section
        if title and cleaned and [title, cleaned] not in where[name_key]:
            where[name_key].append([title, cleaned])
        if key:
            owners[name_key].add(key)
            called[key].append((volume or UNPRINTED, page or UNPRINTED, division, name, name_key))
        elif kind == "short-title-ref":
            loose[name_key] = name
    sections = defaultdict(list)
    for key, act, title, section, status in placed:
        sections[key].append([act, title, section, status])
    newest = defaultdict(list)
    for key, *place in read_placements():
        newest[key].append(place)
    sections |= {key: places for key, places in newest.items() if key not in sections}
    enacted = read_enacted()
    checked = {row["law"]: row for row in read_act_names() if row["name"] and not row["part"]}
    row_of = {}
    for key in sorted(set(sections) | set(called) | set(enacted)):
        first = {(t, base) for act, t, s, _ in sections.get(key, []) if act in ("1", "1(a)") for base in bases(s)}
        known = sorted(called.get(key, []), key=lambda one: (*one[:2], one[2] is not None, one[3]))
        # Two sessions of Congress in one year can each have a chapter 53, and the index files both under one key.
        twice = ":" in key and any(one[0] == known[0][0] + 1 for one in known)
        law = enacted.get(key)
        page = re.match(r"(\d+) Stat\. (\d+)$", (law and law["page"]) or "")
        start = (int(page[1]), int(page[2])) if page else starts.get(key)
        # An act that goes by its chapter begins at its enacting words, a page or more ahead of section 1.
        if start and not page:
            start = max((one[:2] for one in known if one[0] == start[0] and one[1] <= start[1]), default=start)
        own = (law["short_title"] or law["title"]) if law else None
        # A name from a later volume says nothing of a chapter that the table does not list, and little beside others.
        dated = [one for one in known if ":" not in key or one[0] <= LAST_CHAPTERS or one[0] == UNPRINTED]
        named = [(*one[:4], where[one[4]]) for one in dated or (known if key in sections else ())]
        title = checked[key]["name"] if key in checked else (None if twice else own_name(named, start, own, first))
        # One short title is printed whole, as 'Guiding … Act" or the "GENIUS Act'.
        title = title or (law and law["short_title"].partition('"')[0]) or law_name(key)
        # For some laws GovInfo gives the title of an inner part.
        if law and title == law_name(key) and law["title"] not in {one[3] for one in known}:
            title += f": {shorter(law['title'])}"
        local = law_address(key)
        row = records.add("law", local, title, code=law_name(key))
        # One act of 1956 is "1956:78-80", a chapter and not a public law.
        congress, _, number = key.partition("-") if ":" not in key else ("", "", "")
        if law and law["govinfo"].startswith("https:"):
            row["uri"] = law["govinfo"]
        elif number and int(congress) >= 104:
            row["uri"] = f"https://www.govinfo.gov/link/plaw/{congress}/public/{number}"
        elif law:
            row["uri"] = f"https://www.govinfo.gov/app/details/{law['govinfo'].partition('-Pg')[0]}/{law['govinfo']}"
        row["alts"] = [[n] for n in dict.fromkeys(one[3] for one in known) if n != row["label"]]
        row["also"] = [f"Pub. L. {key}", f"P.L. {key}", f"PL {key}"] if number else []
        if key in checked and checked[key]["also"]:
            row["also"].append(checked[key]["also"])
        row["x"] = {
            "names": [[n, where[k], [v, p] if max(v, p) < UNPRINTED else None] for v, p, _, n, k in known],
            "sections": sections.get(key, []),
        }
        if law:
            row["about"], row["x"]["act"] = law["title"] or None, [law["date"], law["page"]]
        row_of[key] = row
    for name_key, name in loose.items():
        if name_key not in owners:
            local = slug(name)
            if f"law/{local}" not in records.keys:
                row_of[name_key] = records.add("law", local, name)
                row_of[name_key]["x"] = {"names": [[name, where[name_key], None]], "sections": []}
                owners[name_key].add(name_key)
    lost = 0
    for name, _, _, key, title, _, see, *_ in names:
        targets = owners.get(see, ()) if see else ()
        for target in targets:
            row_of[target]["alts"].append([name])
        lost += not (key or title or targets)
    print(f"  {lost} popular names point nowhere in the source and are left out")
    return row_of


# Each table that says where a rewritten title's sections went: the first and last year a law can have used the old
# numbers. Title 10 was also renumbered in 1956, and title 49 in 1978 and 1983, so an older law means another section.
REWRITES = {
    "usc-1994-title31-disposition": (0, 1982),
    "usc-1994-title49-disposition": (0, 1994),
    "usc-1994-title49-positivelaw-disposition": (1983, 1994),
    "usc-1996-title10-ropma-disposition": (1957, 1996),
    "usc-2006-title46-disposition": (0, 2006),
    "usc-2010-title51-disposition": (0, 2010),
    "usc-2011-title41-disposition": (0, 2011),
    "usc-2014-title54-disposition": (0, 2014),
    "usc-2017-title34-disposition": (0, 2017),
    # The House's Table I, for the titles that no table above covers. Title 6 has since been emptied and used for
    # another subject, and the table for title 11 only lists new sections on similar subjects.
    "1-1": (0, 1947),
    "3-1": (0, 1948),
    "4-1": (0, 1947),
    "5A-1": (0, 1966),
    "9-1": (0, 1947),
    "10A-1": (0, 1956),
    "10B-1": (0, 1956),
    "13-1": (0, 1954),
    "14-1": (0, 1949),
    "17-1": (0, 1947),
    "17-2": (1948, 1976),
    "18-1": (0, 1948),
    "23-1": (0, 1958),
    "26-1": (1939, 1954),  # Date of the rewrite. Later retroactive amendments are handled in moved().
    "28-1": (0, 1948),
    "32-1": (0, 1956),
    "35-1": (0, 1952),
    "36-1": (0, 1998),
    "37-1": (0, 1962),
    "38-1": (0, 1958),
    "38-2": (1959, 1991),
    "39-1": (0, 1960),
    "39-2": (1961, 1970),
    "40-1": (0, 2002),
    "44-1": (0, 1968),
}


def law_year(key):
    """The last year of the law's Congress, or the year of an act that goes by its chapter."""
    left, _, _ = key.partition("-")
    return int(left) if len(left) == 4 else 1788 + 2 * int(left)


def read_standing():
    """(title, number) -> the sections of today that held that number, each with the years that it held it."""
    standing = defaultdict(list)
    with (NAMES / "standing.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            held = [(law_year(row["first_law"]), row["first_number"])]
            held += [(law_year(law), row["section"]) for law in row["renumbered_by"].split()]
            for (first, number), (until, _) in zip(held, [*held[1:], (10**4, "")], strict=False):
                standing[row["title"], number.lower()].append((first, until, row["section"].lower()))
    return standing


def read_firsts():
    """(title, section of today) -> the laws that first wrote it, by the Code's own source credits.

    Two sections can share a number. Titles 51 and 54 are left out: they held nothing before they were enacted, so
    the House's table can only mean their text of today, also for a law that is older than the title.
    """
    firsts = defaultdict(list)
    with (NAMES / "standing.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["title"] not in ("51", "54"):
                firsts[row["title"], row["section"].lower()].append(row["first_law"])
    return firsts


def passed_before(law, other):
    """Whether one law is older than another. Two acts of one year count as neither."""
    if law_year(law) != law_year(other):
        return law_year(law) < law_year(other)
    (_, _, number), (_, _, later) = law.partition("-"), other.partition("-")
    return number.isdigit() and later.isdigit() and int(number) < int(later)


def read_moves(db):
    """(old title, old section) -> each rewrite's years and where its text is today, with None for text that is lost."""
    tables = {name: defaultdict(set) for name in REWRITES}
    for name in REWRITES:
        for path in DISPOSITIONS.glob(f"usc-disposition-tables-*/{name}.parquet"):
            for a, b, c, d in db.execute(f"""SELECT former_title, former_section, new_title,
                CASE WHEN status = 'restated' THEN new_section END
                FROM {in_quotes(path)} WHERE former_section IS NOT NULL AND former_note IS NULL""").fetchall():
                tables[name][str(a), b.lower()].add(d and (str(c), d.lower()))
    ranges = []
    with (NAMES / "former-sections.tsv").open() as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["table"] not in REWRITES:
                continue
            old, new = (row["old_title"], row["first"]), (row["new_title"], row["new_section"].lower())
            tables[row["table"]][old].add(new if new[1] else None)
            if row["last"]:
                ranges.append((row["table"], *old, row["last"], new if new[1] else None))
    for name, title, first, last, new in ranges:
        for old in [key for key in tables[name] if key[0] == title]:
            if section_order(first) <= section_order(old[1]) <= section_order(last):
                tables[name][old].add(new)
    standing = read_standing()
    rewritten = {title for title, _ in standing}

    def today(place, year):
        """Where text is now that was at this place just after the rewrite of that year."""
        later = [
            (REWRITES[n][1], n) for n in REWRITES if REWRITES[n][0] <= year < REWRITES[n][1] and place in tables[n]
        ]
        if later:
            year, name = min(later)
            return {end for one in tables[name][place] for end in (today(one, year) if one else [None])}
        # A section number can be emptied and used again. Prefer standing.tsv when it already tracks this section
        # directly (e.g. title 38 sections renumbered separately from Table I's later rewrite map).
        if place[0] in rewritten:
            y = year + year % 2
            if found := {(place[0], now) for first, until, now in standing[place] if first <= y < until}:
                return found
        # Otherwise chain into a subsequent rewrite table starting the year after this rewrite ended
        # (e.g. 17-1 ending 1947 -> 17-2 starting 1948, 39-1 ending 1960 -> 39-2 starting 1961).
        next_tables = [
            (REWRITES[n][1], n)
            for n in REWRITES
            if REWRITES[n][0] == year + 1 < REWRITES[n][1] and place in tables[n]
        ]  # fmt: skip
        if next_tables:
            next_year, name = min(next_tables)
            return {end for one in tables[name][place] for end in (today(one, next_year) if one else [None])}
        if place[0] not in rewritten:
            return {place, None}  # Nothing here says whether that section still holds the text.
        return {None}

    moves = defaultdict(list)
    for name, years in REWRITES.items():
        for old, places in tables[name].items():
            moves[old].append((years, {end for one in places for end in (today(one, years[1]) if one else [None])}))
    return moves


TITLE5_ACTS = {
    "FACA": "Federal Advisory Committee Act",
    "IGA": "Inspector General Act",
    "EGA": "Ethics in Government Act",
}


def read_title5_acts():
    """law -> [part of the law, old place, how many sections it went to, title 5 section of today], for three acts.

    They were printed in the Appendix to Title 5 by their own section numbers until 2022. The House's note under each
    section of today names every law that wrote or changed its text.
    """
    with (NAMES / "title5-acts.tsv").open() as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    places = defaultdict(set)
    for row in rows:
        places[row["act"], row["old_section"]].add(row["section"])
    found = defaultdict(list)
    for row in rows:
        old = f"{TITLE5_ACTS[row['act']]} § {row['old_section']} (5 U.S.C. App.)"
        parts = len(places[row["act"], row["old_section"]])
        found[row["law"]].append([row["act_section"] or None, old, parts, row["section"]])
    return found


def moved(moves, key, title, place, state):
    """Where a law's text went when its title was rewritten, by the one table that covers its year."""
    if not title or not (state or "").startswith("Rev. T."):
        return ()
    left, _, _ = key.partition("-")
    year = int(left) if len(left) == 4 else 1787 + 2 * int(left)
    # Table III explicitly marks amendments to the 1939 Code after the 1954 rewrite
    # (1955 ch. 663 and Public Laws 85-319 and 85-866). Never reinterpret ordinary placements.
    if title == "26" and state == "Rev. T." and 1954 < year <= 1958:
        year = 1954
    into = state.removeprefix("Rev. T.").strip()
    old = next((t for t in (title, title.removesuffix(" App.")) if (t, place.lower()) in moves), title)
    fits = [
        new
        for (first, last), new in moves.get((old, place.lower()), ())
        if first <= year <= last and into in ("", *(to[0] for to in new if to))
    ]
    return fits[0] if len(fits) == 1 else ()


def section_order(section):
    """As the Code prints them: 470a, 470a-1, 470b, then 470aa, 470mm, and 470aaa last."""
    parts = re.findall(r"\d+|\D+", section)
    return [(0, int(p), "") if p.isdigit() else (1, len(p.strip("-–")), p.strip("-–")) for p in parts]


def span(place):
    """The two ends of a range such as "101 to 505", or None for one section such as "498c-5"."""
    for ends in re.finditer(r"-| to ", place):
        first, last = place[: ends.start()], place[ends.end() :]
        if first[:1].isdigit() and last[:1].isdigit() and section_order(first) < section_order(last):
            return first, last
    return None


def sections_between(ordered, first, last):
    """Indices between two printed ends, inclusive, in a title sorted by section number."""
    lo = bisect_left(ordered, section_order(first), key=lambda item: item[0])
    hi = bisect_right(ordered, section_order(last), key=lambda item: item[0])
    return (index for _, index in ordered[lo:hi])


def read_references(db, records, sources):
    """The other sections that a section's own text cites, where the House marked the citation.

    Only the text of the Code counts, not the editors' notes under it. The House leaves many citations unmarked, most
    of all in title 26, so a section without links here may still cite others.
    """
    held = {row["local"].lower(): index for index, row in enumerate(records.rows) if row["list"] == "usc"}
    source = sources[("stated", "Office of the Law Revision Counsel, U.S. House", CODE_DATE)]
    linked, ranges, lost = set(), set(), 0
    by_title = defaultdict(list)
    for local, index in held.items():
        title, section = local.split("-", 1)
        by_title[title].append((section_order(section), index))
    for sections in by_title.values():
        sections.sort()
    for title, section, to_title, to_section in db.execute(f"""SELECT title, section, to_title, to_section
        FROM {in_quotes(REFERENCES)}""").fetchall():
        here, there = held.get(f"{title}-{section}"), held.get(f"{to_title}-{to_section}")
        if here is not None and there is not None:
            linked.add((here, there))
            records.edges.append((here, there, "cites", "citedby", source))
        elif here is not None and (ends := span(to_section)) and all(f"{to_title}-{s}" in held for s in ends):
            # A complete hyphenated section wins above. Never complete a clipped href such as 12112-121.
            ranges.update((here, i) for i in sections_between(by_title[str(to_title)], *ends) if i != here)
        else:
            lost += 1
    ranges -= linked
    how = sources[("rule", "The House marked a range of Code sections that includes this one.", CODE_DATE)]
    # The reverse group "spanned" is reserved for regulations and renders its members as CFR parts.
    records.explorer_edges.extend((a, b, "spans", "citedby", how) for a, b in sorted(ranges))
    print(f"  {len(linked):,} direct Code references, {len(ranges):,} by range, {lost:,} unresolved")


def read_section_laws(records, laws):
    """Attach the source act and the reviewed section or title a reader can search by name."""
    for (title, section), found in section_laws().items():
        row, law = records.at(f"usc/{title}-{section.replace(' ', '_')}"), laws.get(found.law)
        if not row or not law:
            continue
        row["x"]["of"] = [f"law/{law['local']}", found.name or law_name(found.law), found.also, found.act_section, found.within]
        # The Communications Decency Act added § 230 to the Communications Act of 1934.
        # The Education Amendments give eight sections the same title. Start at § 901.
        if (found.law, found.act_section) == ("1934:652", "230"):
            row["also"].append(f"Section {found.act_section}")
        if (found.law, found.act_section) == ("92-318", "901") and found.also:
            row["also"].append(found.also)
            law["also"].append(found.also)


def read_code_sections(db, records, laws):
    spans = {}
    for title, section, years in db.execute(f"""SELECT title, section, list(DISTINCT year ORDER BY year)
        FROM {in_quotes(USC / "usc-oracle-annual-sections.parquet")} WHERE NOT appendix GROUP BY 1, 2""").fetchall():
        runs = []
        for year in years:
            if runs and runs[-1][1] == year - 1:
                runs[-1][1] = year
            else:
                runs.append([year, year])
        spans[title, section] = runs
    status = defaultdict(list)
    for title, section, state in db.execute(
        f"SELECT title, section, status FROM {in_quotes(USC / 'usc-oracle-sections.parquet')}"
    ).fetchall():
        status[title, section].append(state)
    subs = defaultdict(list)
    for title, section, sub in db.execute(
        f"SELECT title, section, sub FROM {in_quotes(USC / 'usc-oracle-subsections.parquet')}"
    ).fetchall():
        subs[title, section].append(sub)

    headings = defaultdict(list)
    for (
        title,
        section,
        heading,
    ) in db.execute(f"""SELECT DISTINCT regexp_extract(identifier, '/t(\\d+)/s(.+)$', 1)::INTEGER,
        lower(replace(regexp_extract(identifier, '/t(\\d+)/s(.+)$', 2), '–', '-')), rtrim(heading, '.')
        FROM {in_quotes(NAMES / "headings.parquet")} WHERE coalesce(status, '') = '' ORDER BY ALL""").fetchall():
        headings[title, section].append(heading)

    by_title = defaultdict(list)
    for title, section in sorted(set(status) | set(spans), key=lambda k: (k[0], section_order(k[1]))):
        states = status.get((title, section), ["gone"])
        state = "current" if "current" in states else states[0]
        # Congress has given a few numbers to two sections. Such a number goes by both headings.
        cite, heading = f"{title} U.S.C. § {section}", " / ".join(headings.get((title, section.lower()), ()))
        row = records.add("usc", f"{title}-{section.replace(' ', '_')}", f"{cite}: {heading}" if heading else cite)
        row["also"] = [cite, f"{title} USC {section}"]
        row["uri"] = (
            f"https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title{title}-section{quote(section)}&num=0&edition=prelim"
            if state != "gone"
            else None
        )
        row["x"] = {
            "state": state,
            "subs": sorted(subs[title, section], key=section_order),
            "years": spans.get((title, section), []),
            "laws": [],
            "names": [],
            "from": [],
            "to": [],
        }
        row["status"] = {"current": None, "gone": "Not in the current Code", "unknown": None}.get(state, state.capitalize())
        if by_title[title]:
            before = by_title[title][-1]
            before["x"]["next"], row["x"]["prev"] = section, before["x"]["section"]
        row["x"]["section"] = section
        by_title[title].append(row)

    def find(title, section):
        base = next(iter(bases(section)), "").lower()
        return records.at(f"usc/{title}-{base}")

    held = {str(title): [(section_order(row["x"]["section"]), row) for row in rows] for title, rows in by_title.items()}

    def filled(title, place):
        """The sections that one place in Table III stands for, such as "1711a" or "101 to 505"."""
        if "prec." in place:
            return []  # the table of sections ahead of a chapter
        if row := find(title, place):
            return [row]
        if ends := span(place.lower()):
            first, last = map(section_order, ends)
            return [row for at, row in held.get(title, ()) if first <= at <= last]
        return []

    firsts = read_firsts()

    def could_write(law, passed, target, ranged):
        """A range such as "1-9834" takes in sections that Congress added long after the law, and numbers get reused."""
        # A number whose last edition is older than the law was gone by then. Pub. L. 107-217 wrote title 40 anew as
        # "101-18304" in 2002, and the old 40 U.S.C. 486 is not part of it.
        last = target["x"]["years"][-1][1] if target["x"]["state"] == "gone" and ranged else None
        if last and passed and last < int(passed[:4]):
            return False
        since = firsts.get(tuple(target["local"].lower().split("-", 1)), ())
        return not since or any(not passed_before(law, first) for first in since)

    moves = read_moves(db)
    renamed = defaultdict(list)
    for title, section in moves:
        renamed[title].append((section_order(section), section))

    def before(title, place):
        """The old sections that one place in Table III stands for, such as "283-287"."""
        title = title if title in renamed else (title or "").removesuffix(" App.")
        if (title, place.lower()) in moves or not (ends := span(place.lower())):
            return [place.lower()]
        first, last = map(section_order, ends)
        return [section for at, section in renamed[title] if first <= at <= last]

    read_section_laws(records, laws)

    acts = read_title5_acts()
    for key, row in laws.items():
        ref = [f"law/{row['local']}", row["label"], row["code"]]
        wrote, went, unheld = {}, {}, set()
        for act, old, parts, section in acts.get(key, ()):
            now = find("5", section)
            went.setdefault(now["local"], ((0,), [now["local"], act, old, parts, now["label"]]))
        for act, title, section, state in row["x"]["sections"]:
            for place in (section or "").split(", "):
                note = re.search(r" nts?$", place) and "note"
                old = before(title, place) if (state or "").startswith("Rev. T.") and not note else ()
                for was in old:
                    new = moved(moves, row["local"], title, was, state)
                    for now in filter(None, (one and find(*one) for one in sorted(new, key=str))):
                        # When the old section was split or partly repealed, the law's own words may not be here.
                        # Of two rows that lead here, one that names the old section says more than a range.
                        rank = (len(new), was != place.lower())
                        if now["local"] not in went or rank < went[now["local"]][0]:
                            how = [now["local"], act, f"{title} U.S.C. § {was}", len(new), now["label"]]
                            went[now["local"]] = (rank, how)
                # Those numbers are from before the rewrite. The section that has the number now is another one.
                if (state or "").startswith(("Rev. T.", "I.R.C.")):
                    continue
                name = f"{title}-{re.sub(r' nts?$', '', place).lower()}"
                if title and "prec." not in place and not records.at(f"usc/{name}"):
                    unheld.add(name)
                for target in filled(title, place):
                    if not could_write(row["local"], (row["x"].get("act") or [""])[0], target, not state and not find(title, place)):
                        continue
                    target["x"]["laws"].append([*ref, act, note, state])
                    # A note is not the section. A row with a state is text since repealed or left out, or a number
                    # from before its title was rewritten.
                    if not note and not state:
                        wrote.setdefault(target["local"], [target["local"], act, target["label"]])
        row["x"]["wrote"] = list(wrote.values())
        if unheld:  # Ranges, and sections that no edition here holds. The page links to every other place.
            row["x"]["unheld"] = sorted(unheld)
        row["x"]["moved"] = [how for local, (_, how) in went.items() if local not in wrote]
        for local, *how, _ in row["x"]["moved"]:
            records.at(f"usc/{local}")["x"].setdefault("before", []).append([*ref, *how])
        for name, places, _ in row["x"]["names"]:
            for title, section in places:
                if target := find(title, section):
                    target["x"]["names"].append([name, ref[0]])
    for path in sorted(DISPOSITIONS.glob("usc-disposition-tables-2026-11-18*/*.parquet")):
        for a, b, c, d, *notes in db.execute(
            f"""SELECT former_title, former_section, new_title, new_section, bool_and(former_note IS NOT NULL),
            coalesce(bool_and(new_text LIKE '%note%'), false) FROM {in_quotes(path)}
            GROUP BY ALL ORDER BY ALL"""
        ).fetchall():
            old, new = find(a, b), find(c, d) if c else None
            for here, there, title, section, way in ((old, new, c, d, "to"), (new, old, a, b, "from")):
                # Each is a title, a section, its record if there is one, and whether the text was a note there, and here.
                move = [title, section, there and there["local"], *(notes[::-1] if way == "to" else notes)]
                if here and title and move not in here["x"][way]:
                    here["x"][way].append(move)
    chapters = defaultdict(list)
    for title, chapter in db.execute(
        f"SELECT title, chapter FROM {in_quotes(USC / 'usc-oracle-chapters.parquet')}"
    ).fetchall():
        chapters[title].append(chapter)
    yearly = defaultdict(dict)
    for (
        title,
        year,
        count,
    ) in db.execute(f"""SELECT title, year, count(DISTINCT section) FROM {in_quotes(USC / "usc-oracle-annual-sections.parquet")}
        WHERE NOT appendix GROUP BY 1, 2""").fetchall():
        yearly[title][year] = count
    names = json.loads((HERE / "usc-titles.json").read_text())
    for title in sorted(by_title):
        row = records.add("usc-title", str(title), names[str(title)], code=f"{title} U.S.C.")
        row["also"] = [f"Title {title}", f"USC Title {title}", f"U.S. Code Title {title}"]
        row["uri"] = f"https://uscode.house.gov/browse/prelim@title{title}&edition=prelim"
        row["x"] = {
            "title": title,
            "chapters": sorted(chapters[title], key=section_order),
            "sections": [[r["x"]["section"], r["x"]["state"]] for r in by_title[title]],
            "years": sorted(yearly[title].items()),
        }


def read_definitions(records):
    for path in sorted(DEFINITIONS.glob("*.json")):
        item = json.loads(path.read_text())
        more = {(p["vendor"], p["property"]): p["value"] for p in item["customProperties"]}
        words = [WORDS.get(w, w) for w in path.stem.replace("regulations-gov", "regulations.gov").split("-")]
        label = " ".join(w for w in words if w)
        row = records.add("id", path.stem, label[0].upper() + label[1:], about=item.get("description"))
        row["x"] = {
            "pattern": item.get("logicalTypeOptions", {}).get("pattern"),
            "examples": item.get("examples", []),
            "usage": more.get(("refspec", "usageNote")),
            "sources": [d["url"] for d in item.get("authoritativeDefinitions", [])],
        }
        row["also"] = [path.stem]


def official(row, lists):
    """The publisher's own page for a record, where the address follows a known form."""
    if row.get("uri"):
        return row["uri"]
    code = row["code"]
    if row["list"] == "cfr":
        title, part = row["local"].split("-", 1)
        if row["x"].get("indexed"):  # The eCFR has no page for it, then or now.
            return None
        if date := row["x"].get("gone"):
            return f"https://www.ecfr.gov/on/{date}/title-{title}/part-{part}"
        return f"https://www.ecfr.gov/current/title-{title}/part-{part}"
    if row["list"] == "cfr-title":
        return f"https://www.ecfr.gov/current/title-{code.split()[0]}"
    if row["list"] == "naics":
        return f"https://www.census.gov/naics/?input={code}&year=2022&details={code}"
    if row["list"] == "court" and code:
        return f"https://www.courtlistener.com/?court={code}"
    return None
