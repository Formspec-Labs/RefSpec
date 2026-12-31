"""Offline additions to the US civic pack, never to the Atlas RDF distribution."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from json import dumps
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from refspec.atlas.agency_projection import ATLAS_SAME_ENTITY_AS
from refspec.atlas.parquet_tables import (
    AGENCY_PROJECTION_ROLE,
    AGENCY_REGISTRY_ALIAS_ROLE,
    AGENCY_REGISTRY_BRIDGE_ROLE,
    AGENCY_REGISTRY_EVENT_ROLE,
    AGENCY_REGISTRY_ORGANIZATION_ROLE,
)
from refspec.atlas.parquet_view import read_pinned_agency_registry_tables
from refspec.atlas.us_civic_publisher import POPULAR_NAMES_CAPTURE, POPULAR_NAMES_SCHEME
from refspec.atlas.vocabulary_protocols import VocabularyPackError, normalize_text
from refspec.input_pin import read_verified_file_pin
from refspec.registry.act_resolution import _pinned_digests
from refspec.registry.citation_grammar import normalize_popular_name
from refspec.registry.congress_legislative_glossary import (
    GLOSSARY_2026_11_14,
    parse_legislative_glossary,
)

SCHEME_PREFIX = "urn:ref:atlas-resource-scheme:"
GLOSSARY = SCHEME_PREFIX + "congress-legislative-glossary"
ACTS = POPULAR_NAMES_SCHEME
BUDGET = SCHEME_PREFIX + "congressional-budget-procedures"
GAO_BUDGET_GLOSSARY = "https://www.govinfo.gov/content/pkg/GAOREPORTS-GAO-05-734SP/html/GAOREPORTS-GAO-05-734SP.htm"
GAO_BUDGET_GLOSSARY_SHA256 = "sha256:94d64940f46e008783394046a182d9eb363746727c2bbd03642b2faa8d70c8f3"
AGENCIES = SCHEME_PREFIX + "us-civic-agencies"
SCHEME_LABELS = {GLOSSARY: "Congress.gov Legislative Glossary", ACTS: "U.S. Code Popular Names", BUDGET: "Congressional Budget Procedures", AGENCIES: "U.S. Federal Agencies"}
# Authoritative human labels for the 26 Atlas schemes selected by US_CIVIC_CORE_SCHEMES,
# matching deploy/explorer/data/lists.tsv.
CORE_SCHEME_LABELS: dict[str, str] = {
    SCHEME_PREFIX + "cfr-subject-index": "CFR parts",
    SCHEME_PREFIX + "congress-billstatus-native-controls": "Bill types, actions and summary versions",
    SCHEME_PREFIX + "courtlistener-jurisdictions": "Courts",
    SCHEME_PREFIX + "crs-legislative-subject-terms": "Legislative subject terms",
    SCHEME_PREFIX + "crs-policy-areas": "Congress.gov policy areas",
    SCHEME_PREFIX + "ecfr-cfr-structure": "CFR titles",
    SCHEME_PREFIX + "federal-register-api-topics": "Federal Register topics",
    SCHEME_PREFIX + "federal-register-thesaurus-2025": "Federal Register Thesaurus",
    SCHEME_PREFIX + "ferc-elibrary-identifiers": "FERC docket prefixes",
    SCHEME_PREFIX + "ferc-elibrary-native-controls": "FERC document classes",
    SCHEME_PREFIX + "gao-cra-submission-form-controls": "Rule types reported to Congress",
    SCHEME_PREFIX + "gao-topics": "GAO topics",
    SCHEME_PREFIX + "governmentwide-spending-data-model": "Federal spending data fields",
    SCHEME_PREFIX + "governmentwide-spending-data-model:domain-values": "Federal spending data codes",
    SCHEME_PREFIX + "govinfo-collections": "GovInfo collections",
    SCHEME_PREFIX + "lda-filing-types": "Lobbying filing types",
    SCHEME_PREFIX + "lda-general-issue-codes": "Lobbying issue codes",
    SCHEME_PREFIX + "nature-of-suit": "Nature of suit codes",
    SCHEME_PREFIX + "omb-a11-budget-codes": "Budget codes (Circular A-11)",
    SCHEME_PREFIX + "oversight-report-types": "Inspector general report types",
    SCHEME_PREFIX + "sam-assistance-listing-controls": "Federal assistance listing codes",
    SCHEME_PREFIX + "treasury-account-symbol-structure": "Treasury accounts",
    SCHEME_PREFIX + "treasury-fast-book:fund-groups": "Treasury fund groups",
    SCHEME_PREFIX + "unified-agenda-legal-authority-citations": "Unified Agenda legal authority types",
    SCHEME_PREFIX + "unified-agenda-native-controls": "Unified Agenda fields",
    SCHEME_PREFIX + "usaspending-award-type-codes": "Award types",
}
ALL_SCHEME_LABELS: dict[str, str] = {**CORE_SCHEME_LABELS, **SCHEME_LABELS}
OLRC = POPULAR_NAMES_CAPTURE
# The one view version the civic pack and its release bundle accept (REF-090).
US_CIVIC_AGENCY_VIEW_VERSION = "1.9"
_DATED_ACT = re.compile(r"(.+\sAct)\s+of\s+[0-9]{4}", re.IGNORECASE)


@dataclass(frozen=True)
class Card:
    id: str
    scheme: str
    label: str
    source: str
    definition: str | None = None
    aliases: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()


def _distinct(values: Iterable[str | None], exclude: str = "") -> tuple[str, ...]:
    seen = {normalize_text(exclude)}
    result = []
    for value in values:
        if value and (key := normalize_text(value)) not in seen:
            result.append(value)
            seen.add(key)
    return tuple(result)


def glossary_cards(path: Path) -> tuple[str, list[Card]]:
    pin = GLOSSARY_2026_11_14
    glossary = parse_legislative_glossary(read_verified_file_pin(
        path, expected_sha256=pin.expected_sha256, expected_byte_length=pin.expected_byte_length, logical_path="Congress.gov glossary",
    ))
    return pin.expected_sha256, [
        Card(
            entry.source_url, GLOSSARY, entry.term, entry.source_url, entry.definition_text,
            citations=_distinct(
                url for link in entry.links if urlsplit(url := urljoin(entry.source_url, link.href)).scheme in {"http", "https"}
            ),
        )
        for entry in glossary.entries
    ]


def budget_procedure_cards() -> list[Card]:
    """The GAO glossary's reconciliation entries, paraphrased and kept distinct."""
    return [
        Card("urn:ref:gao-budget-glossary:reconciliation", BUDGET, "Reconciliation", GAO_BUDGET_GLOSSARY,
             "A congressional procedure for bringing federal revenue, spending and debt legislation into line with a budget resolution.",
             ("Budget reconciliation",), ("2 U.S.C. 641",)),
        Card("urn:ref:gao-budget-glossary:reconciliation-bill", BUDGET, "Reconciliation bill", GAO_BUDGET_GLOSSARY,
             "A bill proposing changes to law to meet a congressional budget resolution's targets.",
             citations=("2 U.S.C. 641",)),
        Card("urn:ref:gao-budget-glossary:reconciliation-instruction", BUDGET, "Reconciliation instruction",
             GAO_BUDGET_GLOSSARY, "A direction in a congressional budget resolution for committees to recommend changes to law.",
             citations=("2 U.S.C. 641",)),
        Card("urn:ref:gao-budget-glossary:reconciliation-resolution", BUDGET, "Reconciliation resolution",
             GAO_BUDGET_GLOSSARY, "A concurrent resolution proposing changes to legislation awaiting enrollment.",
             citations=("2 U.S.C. 641",)),
    ]


def popular_act_cards(path: Path) -> tuple[str, list[Card]]:
    """Use stated OLRC see-references and cite rows; keep distinct named acts in one law separate."""

    from io import BytesIO

    import pyarrow.parquet as pq

    (digest,) = set(_pinned_digests("usc-popular-names.parquet").values())
    data = read_verified_file_pin(
        path, expected_sha256=digest, expected_byte_length=path.lstat().st_size, logical_path="OLRC popular names",
    )
    rows = pq.read_table(BytesIO(data)).to_pylist()
    acts: dict[str, list[dict]] = defaultdict(list)
    crossrefs: dict[str, set[str]] = defaultdict(set)
    names: dict[str, str] = {}
    for row in rows:
        key = normalize_popular_name(row["name"])
        names.setdefault(key, row["name"])
        if row["see_also"]:
            crossrefs[key].add(normalize_popular_name(row["see_also"]))
        if row["usc_title"] or row["table3_key"] or row["statutes_at_large_volume"]:
            acts[key].append(row)

    alternate: dict[str, list[str]] = defaultdict(list)
    for key in sorted(crossrefs.keys() - acts.keys()):
        target = key
        visited = {key}
        while len(crossrefs.get(target, ())) == 1:
            (target,) = crossrefs[target]
            if target in visited:
                break
            if target in acts:
                alternate[target].append(names[key])
                break
            visited.add(target)

    # A yearless short title must not shadow a publisher name or another Act.
    short_titles: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key in acts:
        if (match := _DATED_ACT.fullmatch(names[key])) and len((stem := match[1]).split()) >= 2:
            short_titles[normalize_popular_name(stem)].append((key, stem))
    for short_key, candidates in short_titles.items():
        if short_key not in names and len(candidates) == 1:
            (key, stem), = candidates
            alternate[key].append(stem)

    cards = []
    for key, records in sorted(acts.items()):
        citations = sorted({
            f"{row['usc_title']} U.S.C. {row['usc_section']}"
            for row in records if row["usc_title"] and row["usc_section"]
        })
        stat = sorted({
            f"{row['statutes_at_large_volume']} Stat. {row['statutes_at_large_page']}"
            for row in records if row["statutes_at_large_volume"] and row["statutes_at_large_page"]
        })
        # Keep each enactment reference, even when a lookup name is ambiguous.
        enactments = sorted({(row["table3_key"], row["division"] or "") for row in records if row["table3_key"]})
        definition = "; ".join([*(f"{law}{' division ' + div if div else ''}" for law, div in enactments), *citations, *stat])
        cards.append(Card(
            "urn:ref:usc-popular-name:" + quote(key, safe=""), ACTS, names[key], OLRC,
            definition or None, _distinct(alternate[key], names[key]), tuple(citations),
        ))
    return digest, cards


@dataclass
class AgencyData:
    cards: list[Card]
    projections: list[tuple]
    events: list[tuple]


def agency_successions(events: list[dict]) -> list[tuple]:
    """One row for each former agency and successor.

    A merger has an event row per former agency, and each names all of them, so the same pair repeats.
    """

    return list(dict.fromkeys(
        (
            f"{row['event_id']}:{original.rsplit(':', 1)[-1]}:{row['result'].rsplit(':', 1)[-1]}",
            original, "agencySuccession", row["effective_date"],
            dumps([record["url"] for record in row["public_records"]], separators=(",", ":")),
            None, None, row["result"], row["result_publisher_name"],
        )
        for row in events
        for original in row["originals"]
    ))


def agency_cards(directory: Path, digest: str, roster: dict[str, tuple[str | None, str]]) -> AgencyData:
    """Collapse only approved identity edges, not similar names or dated successions."""

    manifest, tables = read_pinned_agency_registry_tables(directory, expected_manifest_digest=digest)
    if manifest["schemaVersion"] != US_CIVIC_AGENCY_VIEW_VERSION:
        raise VocabularyPackError(
            "invalid_view", f"us-civic-core requires Agency Registry View {US_CIVIC_AGENCY_VIEW_VERSION}",
        )

    def rows(role: str) -> list[dict]:
        return tables[role].read().to_pylist()

    organizations = {row["resource_iri"]: row for row in rows(AGENCY_REGISTRY_ORGANIZATION_ROLE)}
    bridges = rows(AGENCY_REGISTRY_BRIDGE_ROLE)
    projected = rows(AGENCY_PROJECTION_ROLE)
    neighbors: dict[str, set[str]] = defaultdict(set)
    labels: dict[str, list[str | None]] = defaultdict(list)
    for row in bridges:
        neighbors[row["subject"]].add(row["object"])
        neighbors[row["object"]].add(row["subject"])
        labels[row["subject"]].append(row["subject_publisher_name"])
        labels[row["object"]].append(row["object_publisher_name"])
    codes = {row["source_value"]: row for row in projected}
    projection_label = {row["org"]: row["pref_label"] for row in projected}
    for row in projected:
        labels[row["org"]].extend([row["pref_label"], row["source_value"], *row["abbreviations"], *row["aliases"]])

    canonical: dict[str, str] = {}
    for seed in sorted(organizations.keys() | labels.keys()):
        if seed in canonical:
            continue
        component = {seed}
        todo = [seed]
        while todo:
            unseen = neighbors[todo.pop()] - component
            component.update(unseen)
            todo.extend(unseen)
        fr = sorted(component & organizations.keys())
        if len(fr) > 1:
            raise VocabularyPackError("invalid_view", "agency identity component has multiple Federal Register anchors")
        canonical.update(dict.fromkeys(component, fr[0] if fr else min(component)))

    aliases = rows(AGENCY_REGISTRY_ALIAS_ROLE)
    accepted_aliases = []
    for row in aliases:
        target = row["target"]
        if row["fr_relation"] == "same":
            target = row["fr_resource"] or target
        if target in canonical:
            labels[target].extend([row["name_key"], row["target_publisher_name"]])
            accepted_aliases.append((row, canonical[target]))

    # Use registry data for official names and codes. Raw roster descriptions
    # fill the definition but never join two agency identities by text.
    members: dict[str, list[str]] = defaultdict(list)
    for uri, org in canonical.items():
        members[org].append(uri)
    cards = []
    preferences = {}
    for org, uris in sorted(members.items()):
        identity = organizations.get(org)
        if identity:
            preferred = identity["name"]
            short_name = identity["short_name"]
        else:
            preferred = projection_label[org]
            short_name = None
        preferences[org] = preferred
        description, source = roster.get(org, (None, org))
        merged = [short_name, *(value for uri in sorted(uris) for value in labels[uri])]
        cards.append(Card(org, AGENCIES, preferred, source, description, _distinct(merged, preferred)))

    def projection(kind, value, org, abbreviations, names, parent, relation, tier, warrant, basis, count):
        canonical_org = canonical.get(org, org)
        return (
            kind, value, canonical_org, preferences[canonical_org],
            dumps(abbreviations, separators=(",", ":")), dumps(names, separators=(",", ":")),
            parent, relation, tier, warrant, basis, count,
        )

    mappings = [
        projection(
            row["source_value_kind"], code, row["org"], row["abbreviations"], row["aliases"], row["parent_org"],
            row["relation"], row["evidence_tier"], row["warrant"], row["basis"], len(row["evidence_records"]),
        )
        for code, row in sorted(codes.items())
    ]
    mappings.extend(
        projection(
            "rosterResource", row["object"], row["subject"], [], [row["object_publisher_name"]],
            row["subject_parent"], row["relation"], row["evidence_tier"], row["warrant"], row["basis"], 2,
        )
        for row in bridges
    )
    mappings.extend(
        projection(
            "agencyAlias", row["name_key"], org, [], [row["name_key"]], None, row["fr_relation"] or "alias",
            "E4", "humanReview", "; ".join(row["basis"]), len(row["records"]),
        )
        for row, org in accepted_aliases
    )
    mappings.extend(
        projection(
            "federalRegisterAgencyId", str(row["fr_id"]), org, [row["short_name"]] if row["short_name"] else [],
            [], row["parent"], ATLAS_SAME_ENTITY_AS, "E4", "publisherAssertion", "publisherIdentifier", 1,
        )
        for org, row in organizations.items()
    )
    return AgencyData(cards, mappings, agency_successions(rows(AGENCY_REGISTRY_EVENT_ROLE)))
