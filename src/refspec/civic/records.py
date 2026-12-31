"""Read Atlas, agency registry, glossary and identifier records and the links between them."""

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from urllib.parse import unquote

from refspec.civic.agency_history import CONFLICTING_CODE, public_event
from refspec.civic.cfr import REPO_ROOT
from refspec.civic.crosswalks import SHARED_CGAC, account_matches, account_symbol, opm_parent, read_agency_crosswalks
from refspec.registry.lc_external_links import getty_aat_labels
from refspec.subdivided_headings import narrower_heading

DEFINITIONS = REPO_ROOT / "src/refspec/resources/spicyentities/definitions"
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


# Record addresses follow the same word boundaries as Explorer (deploy/explorer/text-cases.json).
_APOSTROPHE = re.compile("['’ʼ`]")
_INITIALS = re.compile(r"(?<![^\W_])([^\W_])\.(?=[^\W_](?:\.|(?![^\W_])))")
_TOKEN = re.compile(r"[^\W_]+")


def tokens(text: str) -> list[str]:
    """Lowercase words without accents. "U.S.C." is one word, and so is "women's"."""
    folded = unicodedata.normalize("NFKD", text)
    if not folded.isascii():
        folded = "".join(c for c in folded if not unicodedata.category(c).startswith("M"))
    folded = _INITIALS.sub(r"\1", _APOSTROPHE.sub("", folded.lower()))
    return _TOKEN.findall(folded)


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
        short = [n for n in notes if re.fullmatch(r"[a-z0-9]+|txctapp13[AB]", n)]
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


def _getty_names(iri, names):
    """Older pinned views still carry the regional tags inside the Getty names."""
    values = {i: n["v"] for i, n in enumerate(names) if n["g"] == "en" and n["r"] != "hidden"}
    paired = set()
    for i, (spelling, language, other) in getty_aat_labels(iri, values).items():
        if other is not None:
            spelling = values[other]
            paired.add(other)
            if names[other]["r"] == "preferred":
                names[i]["r"] = "preferred"
        names[i].update(v=spelling, g=language)
    return [name for i, name in enumerate(names) if i not in paired]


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
            if list_ == "aat":
                names = _getty_names(id_, names)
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
                    .replace("Crs ", "CRS ", 1)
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
            if out == "same" and {a, b} == {"agency", "regsgov"}:
                pair = (here, there) if a == "agency" else (there, here)
                if (records.key(pair[0]), records.key(pair[1])) in records.blocked_pairs:
                    continue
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
        if (match["source_value"], match["org"]) == CONFLICTING_CODE:
            code["x"]["unmatched"] = (
                "Regulations.gov uses NSA for the National Security Agency. The Federal Register also uses "
                "these initials for the National Shipping Authority, a different agency."
            )
            if match["org"] in rows:
                records.blocked_pairs.add((records.key(records.ids[match["org"]]), "regsgov/NSA"))
        else:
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
        events[(event["event_id"], event["effective_date"])].append(public_event(event))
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
