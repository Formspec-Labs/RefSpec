"""The explorer's legal records, agency links, subjects and county changes as plain tables.

The tables come from the readers that build the explorer, so a release and the site say the same thing.
They need only this checkout. deploy/ddk publishes them.
"""

import json
from collections import defaultdict
from csv import DictReader

import duckdb
import pyarrow as pa

from refspec.civic.cfr import AGENCIES, GONE, PARTS, REPO_ROOT, SUBJECTS, read_rows
from refspec.civic.counties import county_rows
from refspec.civic.extra import (
    BETWEEN,
    BY_PAGE,
    MISPRINT,
    agency_codes,
    history,
    read_authorities,
    read_control_numbers,
    read_orders,
)
from refspec.civic.laws import read_code_sections, read_laws, read_moves, read_references
from refspec.civic.records import Records, official
from refspec.civic.subjects import read_civic_spine, read_matches
from refspec.civic.writers import CHAPTER_BASIS, CHAPTER_IS, chapter_agency, load, read_agencies
from refspec.section_laws import section_laws

BASIS = {
    ("authority", "stated"): "cited",
    ("spans", BETWEEN): "inside a cited range",
    ("authority", BY_PAGE): "cited by page",
    ("authority", MISPRINT): "misprinted number",
}
REVIEW = "Two blind reviewers, both Claude models, gave the same answer."

TOPIC_RESOURCE = "urn:ref:source-concept:v2:federal-register-api:"


def text(*names):
    return [pa.field(name, pa.string()) for name in names]


def needed(*names):
    return [pa.field(name, pa.string(), nullable=False) for name in names]


def number(name, *, nullable=False):
    return pa.field(name, pa.int32(), nullable=nullable)


def many(name, item=None):
    return pa.field(name, pa.list_(pa.string() if item is None else item), nullable=False)


SCHEMAS = {
    "laws": [*needed("law"), *text("table3_key"), *needed("name"), *text("citation", "official_title", "enacted_on", "statutes_page", "url")],
    "law-code-sections": [
        *needed("law"), *text("act_section"), number("title"), *needed("section", "link"),
        *text("table_status", "former_citation"), number("former_section_went_to", nullable=True),
    ],
    "usc-section-laws": [number("title"), *needed("section", "law"), *text("act_section", "name", "other_name", "whole_law")],
    "usc-section-names": [number("title"), *needed("section", "citation"), *text("heading"), *needed("state"), *text("url")],
    "usc-section-moves": [
        *needed("former_title", "former_section"), number("first_year", nullable=True), number("last_year"),
        *text("now_at"), number("title", nullable=True), *text("section"),
    ],
    "usc-section-references": [number("title"), *needed("section"), number("cited_title"), *needed("cited_section")],
    "cfr-parts": [
        number("cfr_title"), *needed("cfr_part", "resource", "citation", "heading", "state", "edition"),
        *text("subtitle", "chapter", "subchapter", "authority_note", "authority_note_covers", "source_note", "url"),
    ],
    "cfr-part-authorities": [
        number("cfr_title"), *needed("cfr_part"), *text("law"), number("usc_title", nullable=True),
        *text("usc_section", "executive_order"), *needed("basis"),
    ],
    "cfr-part-citations": [number("cfr_title"), *needed("cfr_part"), number("cited_title"), *needed("cited_part")],
    "cfr-subjects": [number("cfr_title"), *needed("cfr_part", "topic", "topic_resource", "rule", "date")],
    "subject-headings": [*needed("topic_resource", "topic", "relation", "heading", "heading_name", "match_basis")],
    "civic-hub-policy-spine": needed(
        "candidate_id", "source_scheme", "source_resource", "source_label", "relation", "target_scheme",
        "target_resource", "target_label", "match_basis", "eligibility",
    ),
    "county-succession": [
        *needed("county_fips", "name"), many("predecessors"), many("successors"),
        # Keep each date and its sources together for row display. Look up the row by county_fips.
        many("events", pa.struct([
            *needed("original", "kind", "effective_on", "date_basis", "recorded_at"), many("results"), many("sources"),
        ])),
    ],
    "ecfr-agencies": [*needed("ecfr_agency", "name"), *text("short_name", "parent", "same_agency", "belongs_to", "match_basis")],
    "cfr-part-agencies": [
        number("cfr_title"), *needed("cfr_part", "ecfr_agency"), *text("agency", "agency_is", "match_basis"),
    ],
    "executive-orders": [
        *needed("executive_order", "name"), *text("title", "signed_on", "president", "citation"), *needed("state"), *text("url"),
    ],
    "executive-order-changes": [*needed("later_order", "earlier_order", "change")],
    "omb-control-numbers": [
        *needed("control_number"), *text("title", "latest_request", "request_status", "approved_through"),
        *needed("agency_code"), pa.field("in_2001_inventory", pa.bool_(), nullable=False), *needed("url"),
    ],
    "omb-agency-codes": [*needed("agency_code", "name"), *text("short_name", "agency", "agency_is", "match_basis")],
}  # fmt: skip


def read_all():
    """The explorer's records for laws, Code sections, orders and CFR parts, without the Atlas."""
    db, records, sources = duckdb.connect(), Records(), defaultdict(lambda: len(sources))
    laws = read_laws(db, records)
    read_code_sections(db, records, laws)
    read_references(db, records, sources)
    read_orders(records, sources)
    read_authorities(records, sources)
    return db, records, {number: source for source, number in sources.items()}, laws


def code_place(row):
    return row["local"].split("-", 1)[0], row["x"]["section"]


def cfr_place(row):
    title, part = row["local"].split("-", 1)
    return int(title), part


def law_rows(laws):
    for key, row in laws.items():
        enacted, page = row["x"].get("act") or (None, None)
        # A law that the House's index names without saying which act it is has no code.
        yield (
            row["local"],
            key if row["code"] else None,
            row["label"],
            row["code"],
            row.get("about") or None,
            enacted or None,
            page or None,
            row.get("uri"),
        )


def law_places(sections):
    """Every place a law has in the Code. Table III repeats some rows for the pages they stand on, so each counts once."""
    seen = {}
    for row in sections:
        title, section = code_place(row)
        for ref, _, _, act, note, state in row["x"]["laws"]:
            seen[ref.removeprefix("law/"), act, int(title), section, note or "section", state, None, None] = None
        for ref, _, _, act, was, ways in row["x"].get("before", ()):
            seen[ref.removeprefix("law/"), act, int(title), section, "moved", None, was, ways] = None
    return seen


def section_law_rows(sections):
    """The act that each section is part of. An empty name stays empty, where a page falls back on the law's number."""
    for row in sections:
        if of := row["x"].get("of"):
            title, section = code_place(row)
            act = section_laws()[title, section.lower()]
            yield (
                int(title),
                section,
                of[0].removeprefix("law/"),
                *(one or None for one in (act.act_section, act.name, act.also, act.within)),
            )


def section_rows(sections):
    for row in sections:
        title, section = code_place(row)
        cite, _, heading = row["label"].partition(": ")
        yield int(title), section, cite, heading or None, row["x"]["state"], row["uri"]


def move_rows(db, sections):
    """Where a rewritten title put each old section, for laws of the years that can have used the old number."""
    # Annual editions also provide historical names. Keep their citations in now_at,
    # but only link individual numbers listed at the release point.
    listed = (row for row in sections if row["x"]["state"] != "gone")
    held = {(title, section.lower()): (int(title), section) for title, section in map(code_place, listed)}
    for (title, section), moves in read_moves(db).items():
        for (first, last), places in moves:
            # None among the places means that some of the text has no section now, or none that the sources name.
            for place in places:
                at = held.get(place, (None, None))
                cite = place and f"{place[0]} U.S.C. § {at[1] or place[1]}".replace("App. U.S.C.", "U.S.C. App.")
                yield title, section, first or None, last, cite, *at


def part_rows(records):
    for part in read_rows(PARTS):
        row = records.at(f"cfr/{part['title']}-{part['part']}")
        yield (
            int(part["title"]), part["part"], f"urn:ref:cfr-part:{part['title']}:{part['part']}", row["code"], part["heading"],
            {"": "in force", GONE: "gone"}.get(part["state"], "only in the subject index"), part["edition"],
            *(part[k] or None for k in ("subtitle", "chapter", "subchapter", "authority", "scope", "source")),
            official(row, None),
        )  # fmt: skip


def link_rows(records, sources):
    """The links between records, sorted into the tables that hold them."""
    found = {
        "usc-section-references": [],
        "cfr-part-authorities": [],
        "cfr-part-citations": [],
        "executive-order-changes": [],
    }
    for a, b, group, _, source in records.edges:
        here, there = records.rows[a], records.rows[b]
        if group in ("changed", "ended", "restored"):
            found["executive-order-changes"].append((here["local"], there["local"], group))
            continue
        if group == "cites" and here["list"] == "usc":
            (title, section), (to_title, to_section) = code_place(here), code_place(there)
            found["usc-section-references"].append((int(title), section, int(to_title), to_section))
        elif group == "cites":
            found["cfr-part-citations"].append((*cfr_place(here), *cfr_place(there)))
        else:
            kind, who, _ = sources[source]
            target = {
                "law": lambda row: (row["local"], None, None, None),
                "usc": lambda row: (None, int(code_place(row)[0]), code_place(row)[1], None),
                "eo": lambda row: (None, None, None, row["local"]),
            }[there["list"]](there)
            basis = BASIS[group, who if kind == "rule" else kind]
            found["cfr-part-authorities"].append((*cfr_place(here), *target, basis))
    return found


def subject_rows():
    """Use the earlier index only for topic IDs. Each assignment comes from the rule's own subject list."""
    topics = {}
    with (REPO_ROOT / "research/evidence/cfr-part-subjects-2026-08-20/part-subjects.csv").open(newline="") as file:
        for row in DictReader(file):
            name, resource = row["topic"].casefold(), row["atlas_concept"]
            if topics.setdefault(name, resource) != resource:
                raise ValueError(f"Ambiguous Federal Register topic: {name}")
    for row in read_rows(SUBJECTS):
        topic = row["topic"]
        yield int(row["title"]), row["part"], topic, topics[topic.casefold()], row["rule"], row["date"]


def heading_rows():
    """The Library of Congress headings that reviewers matched to each Federal Register topic, read from the topic."""
    for match in read_matches():
        heading = f"http://id.loc.gov/authorities/subjects/{match['heading']}"
        yield (
            TOPIC_RESOURCE + match["topic"], match["topic_name"], match["relation"], heading, match["heading_name"],
            "Anthropic and OpenAI blind cross-model agreement (REF-092 v2)",
        )  # fmt: skip


def civic_spine_rows():
    """Search links from congressional, audit and lobbying vocabularies to topics, headings and agencies."""
    for match in read_civic_spine():
        yield (
            match["candidate_id"],
            match["source_scheme"],
            match["source_resource"],
            match["source_label"],
            match["relation"],
            match["target_scheme"],
            match["target_resource"],
            match["target_label"],
            "OpenAI and Google Gemini blind cross-model agreement (REF-112)",
            match["eligibility"],
        )


def agency_rows():
    """Every agency in the eCFR's list, with the Federal Register agencies that the reviewers matched to it."""
    _, _, review = load()

    def walk(agencies, parent=None):
        for agency in agencies:
            match = review.get(agency["slug"], {"same": None, "writer": None})
            basis = match.get("basis", REVIEW) if match["same"] or match["writer"] else None
            yield (
                agency["slug"],
                agency["name"],
                agency["short_name"] or None,
                parent,
                match["same"],
                match["writer"],
                basis,
            )
            yield from walk(agency.get("children", []), agency["slug"])

    return walk(json.loads(AGENCIES.read_text())["agencies"])


def writer_rows():
    """Which agency writes each part in force. The eCFR's own record holds the rules, as in writers.read_writers."""
    parts, references, review = load()
    chapters = {(row["title"], row["part"]): row["chapter"] for row in parts}
    for (title, part), slugs in read_agencies(parts, references).items():
        for slug in sorted(slugs):
            if dept := chapter_agency(title, chapters[(title, part)], slug):
                yield int(title), part, slug, dept, CHAPTER_IS, CHAPTER_BASIS
                continue
            same, writer = review[slug]["same"], review[slug]["writer"]
            is_ = (
                "the same agency" if same and writer in (None, same) else "the agency it belongs to" if writer else None
            )
            basis = review[slug].get("basis", REVIEW) if is_ else None
            yield int(title), part, slug, (writer or same) if is_ else None, is_, basis


def order_rows(records):
    for row in records.rows:
        if row["list"] == "eo":
            signed, president, cite = (row["x"].get(k) or None for k in ("signed", "president", "cite"))
            title = row["label"] if president else None
            state = "revoked or replaced" if row.get("status") else "not noted as revoked by another executive order"
            yield row["local"], row["also"][0], title, signed, president, cite, state, row.get("uri")


def control_number_rows():
    """Each control number with its latest request. The forms are read apart, because their agencies need the Atlas."""
    for number, requests, code, before in read_control_numbers():
        latest = requests[0] if requests else {}
        fields = (latest.get(k) or None for k in ("title", "reference", "status", "expiration_date"))
        yield number, *fields, code, before, history(number)


def agency_code_rows():
    said = {"same": "the same agency", "part": "the agency it belongs to"}
    # The OMB evidence README distinguishes these corrections from the original name matching.
    corrections = {
        "0584": "RefSpec followed the Food and Nutrition Service rename for current forms.",
        "0608": "RefSpec matched the economic analysis office within Commerce.",
        "0712": "RefSpec matched the Marine Corps to its parent, the Department of the Navy.",
        "0750": "RefSpec checked the active requests for the Defense acquisition regulation supplement.",
        "0915": "RefSpec matched the health services office within Health and Human Services.",
        "1293": "RefSpec matched the veterans’ employment and training office within Labor.",
        "1515": "RefSpec used the Customs Service for forms from the 2001 inventory.",
    }
    for row in agency_codes().values():
        basis = corrections.get(row.code, "One Claude model matched the name against the Federal Register list.")
        yield (
            row.code,
            row.name,
            row.acronym or None,
            row.agency or None,
            said.get(row.match),
            basis if row.agency else None,
        )


def read_tables():
    """Table name -> its rows as an Arrow table, in a fixed order."""
    db, records, sources, laws = read_all()
    sections = [row for row in records.rows if row["list"] == "usc"]
    rows = {
        "laws": law_rows(laws),
        "law-code-sections": law_places(sections),
        "usc-section-laws": section_law_rows(sections),
        "usc-section-names": section_rows(sections),
        "usc-section-moves": move_rows(db, sections),
        "cfr-parts": part_rows(records),
        "cfr-subjects": subject_rows(),
        "subject-headings": heading_rows(),
        "civic-hub-policy-spine": civic_spine_rows(),
        "county-succession": county_rows(),
        "ecfr-agencies": agency_rows(),
        "cfr-part-agencies": writer_rows(),
        "executive-orders": order_rows(records),
        "omb-control-numbers": control_number_rows(),
        "omb-agency-codes": agency_code_rows(),
        **link_rows(records, sources),
    }
    return {name: as_table(rows[name], schema) for name, schema in SCHEMAS.items()}


def as_table(rows, schema):
    ordered = sorted(rows, key=lambda row: [(value is not None, value) for value in row])
    columns = zip(*ordered, strict=True)
    table = pa.table(
        [pa.array(column, field.type) for column, field in zip(columns, schema, strict=True)], schema=pa.schema(schema)
    )
    table.validate(full=True)
    for field in schema:
        if not field.nullable and table[field.name].null_count:
            raise ValueError(f"Missing {field.name}")
    return table
