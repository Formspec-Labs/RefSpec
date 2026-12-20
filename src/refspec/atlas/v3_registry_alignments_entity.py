"""E4 entity-identity mappings for the regulations.gov agency roster.

REF-038 keeps each identity claim in an asserted entity-ring mapping release.
The release uses only ``atlas:sameEntityAs`` and asserts each regulations.gov
resource to one held Federal Register, eCFR, or Federal Hierarchy resource.
Candidate decisions in release metadata account for every regulations.gov id,
including the values for which no held roster contains the same entity.

REF-072's agency registry release sits beside it, never revising it: the
owner's batch decisions become Federal Register identity bridges in REF-038's
shape, dated organization change events, and recorded non-emissions, read by
digest from the committed candidates and decisions and refused whole if any
decision is missing or stale.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, NamedTuple, cast
from urllib.parse import quote

from refspec.atlas import agency_projection
from refspec.atlas.v3_source_data import (
    RegistryChangeEvent,
    RegistryInputPin,
    RegistryMapping,
    RegistryMappingEvidence,
    RegistryMappingRelease,
    RegistryRelease,
    RegistryResource,
    canonical_digest,
    mapping_triple_digest,
)
from refspec.immutable import deep_freeze_json
from refspec.input_pin import read_verified_file_pin

REGULATIONS_GOV_AGENCY_IDENTITY_RELEASE_KEY = (
    "regulations-gov-agency-identity-2026-08-16"
)
REGULATIONS_GOV_AGENCY_IDENTITY_RESOURCE_ID = (
    "regulations-gov-agency-identity"
)
AGENCY_REGISTRY_RELEASE_KEY = agency_projection.AGENCY_REGISTRY_RELEASE_KEY
ENTITY_REGISTRY_MAPPING_RELEASE_KEYS = frozenset(
    {REGULATIONS_GOV_AGENCY_IDENTITY_RELEASE_KEY, AGENCY_REGISTRY_RELEASE_KEY}
)
REGULATIONS_GOV_AGENCY_IDENTITY_ASSERTED_AT = "2026-08-16T00:00:00+00:00"
REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI = (
    "urn:ref:reviewer:refspec-owner"
)
REGULATIONS_GOV_AGENCY_IDENTITY_DECISION_RECORD = (
    "docs/decisions.md#ref-038"
)
EXPECTED_IDENTITY_MAPPING_COUNT = 321
EXPECTED_IDENTITY_ABSTENTION_COUNT = 10
EXPECTED_IDENTITY_CANDIDATE_COUNT = 331

_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_ADJUDICATION_LOGICAL_PATH = (
    "research/evidence/agency-identifier-census-2026-08-16/census.json"
)
_ADJUDICATION_SHA256 = (
    "sha256:11c58cf263496e9c0a320ab4fb1985ff7e17214d6a43996b6722336164143339"
)
_ADJUDICATION_BYTE_LENGTH = 370_256
_ADJUDICATION_SOURCE_IRI = (
    "urn:ref:source-artifact:11c58cf263496e9c0a320ab4fb1985ff7e17214d6a43996b6722336164143339"
)

ATLAS_SAME_ENTITY_AS = agency_projection.ATLAS_SAME_ENTITY_AS

AgencyDecisionBasis = Literal[
    "federalRegisterShortNameEqualsRegulationsGovAgencyId",
    "ecfrAgencyShortNameEqualsRegulationsGovAgencyId",
    "exactPublisherNameEquality",
    "obviousPublisherNameVariant",
    "publisherNameWithParentContext",
    "acronymExpansionWithNameAndParentContext",
]
AbstentionReason = Literal[
    "genuineCollisionNamesCannotBreak",
    "noCounterpartInHeldRosters",
]

AGENCY_DECISION_BASES = frozenset(
    {
        "federalRegisterShortNameEqualsRegulationsGovAgencyId",
        "ecfrAgencyShortNameEqualsRegulationsGovAgencyId",
        "exactPublisherNameEquality",
        "obviousPublisherNameVariant",
        "publisherNameWithParentContext",
        "acronymExpansionWithNameAndParentContext",
    }
)
AGENCY_ABSTENTION_REASONS = frozenset(
    {
        "genuineCollisionNamesCannotBreak",
        "noCounterpartInHeldRosters",
    }
)


@dataclass(frozen=True, slots=True)
class ResidueAdoption:
    """One owner-adjudicated identity from the original 52-value residue."""

    source_value: str
    source_name: str
    target_release_key: str
    target_resource: str
    target_name: str
    basis: AgencyDecisionBasis
    reasoning: str
    non_emitted_candidates: tuple[Mapping[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ResidueAbstention:
    """One residue value for which no defensible identity target exists."""

    source_value: str
    source_name: str
    reason: AbstentionReason
    reasoning: str
    closest_candidate: Mapping[str, str] | None = None


def _adopt(
    source_value: str,
    source_name: str,
    target_release_key: str,
    target_resource: str,
    target_name: str,
    basis: AgencyDecisionBasis,
    reasoning: str,
    *,
    non_emitted_candidates: tuple[Mapping[str, str], ...] = (),
) -> ResidueAdoption:
    return ResidueAdoption(
        source_value=source_value,
        source_name=source_name,
        target_release_key=target_release_key,
        target_resource=target_resource,
        target_name=target_name,
        basis=basis,
        reasoning=reasoning,
        non_emitted_candidates=non_emitted_candidates,
    )


def _abstain(
    source_value: str,
    source_name: str,
    reasoning: str,
    *,
    closest_candidate: Mapping[str, str] | None = None,
) -> ResidueAbstention:
    return ResidueAbstention(
        source_value=source_value,
        source_name=source_name,
        reason="noCounterpartInHeldRosters",
        reasoning=reasoning,
        closest_candidate=closest_candidate,
    )


FR = agency_projection.FR_RELEASE_KEY
FH = agency_projection.FH_RELEASE_KEY
ECFR = agency_projection.ECFR_RELEASE_KEY


RESIDUE_ADOPTIONS: tuple[ResidueAdoption, ...] = (
    _adopt(
        "ACL",
        "Administration for Community Living",
        FH,
        "urn:ref:federal-hierarchy-org:100525875",
        "ADMINISTRATION FOR COMMUNITY LIVING (ACL)",
        "obviousPublisherNameVariant",
        "Federal Hierarchy adds only the regulations.gov acronym ACL to the same full publisher name.",
    ),
    _adopt(
        "ADF",
        "African Development Foundation",
        ECFR,
        "urn:ref:ecfr-agency:african-development-foundation",
        "African Development Foundation",
        "exactPublisherNameEquality",
        "regulations.gov and eCFR publish the same name, African Development Foundation.",
    ),
    _adopt(
        "AID",
        "U.S. Agency for International Development",
        FR,
        "urn:ref:federal-register-agency:6",
        "Agency for International Development",
        "obviousPublisherNameVariant",
        "The Federal Register name omits only the U.S. qualifier from the regulations.gov name.",
    ),
    _adopt(
        "ASC",
        "Appraisal Subcommittee",
        FR,
        "urn:ref:federal-register-agency:621",
        "Appraisal Subcommittee of the Federal Financial Institutions Examination Council",
        "obviousPublisherNameVariant",
        "The Federal Register expands Appraisal Subcommittee with its parent council and names no competing subcommittee.",
    ),
    _adopt(
        "ATR",
        "Antitrust Division",
        FR,
        "urn:ref:federal-register-agency:23",
        "Antitrust Division",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same name, Antitrust Division.",
    ),
    _adopt(
        "CDFIF",
        "Community Development Financial Institutions Fund Np",
        FR,
        "urn:ref:federal-register-agency:78",
        "Community Development Financial Institutions Fund",
        "obviousPublisherNameVariant",
        "The regulations.gov name adds only the stray suffix Np to the complete Federal Register name.",
    ),
    _adopt(
        "CISA",
        "Cybersecurity and Infrastructure Security Agency",
        FH,
        "urn:ref:federal-hierarchy-org:500044551",
        "Cybersecurity and Infrastructure Security Agency",
        "exactPublisherNameEquality",
        "regulations.gov and Federal Hierarchy publish the same name for CISA.",
    ),
    _adopt(
        "CNCS",
        "Corporation for National and Community Service",
        FR,
        "urn:ref:federal-register-agency:91",
        "Corporation for National and Community Service",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same corporation name.",
    ),
    _adopt(
        "COFA",
        "Commission of Fine Arts",
        FR,
        "urn:ref:federal-register-agency:57",
        "Commission of Fine Arts",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same commission name.",
    ),
    _adopt(
        "CORP",
        "Corporation for National and Community Service",
        FR,
        "urn:ref:federal-register-agency:91",
        "Corporation for National and Community Service",
        "exactPublisherNameEquality",
        "The separate regulations.gov id CORP carries the same full publisher name as the Federal Register corporation record.",
    ),
    _adopt(
        "CROMFS",
        "Commission on Review of Overseas Military Facility Structure of the United States",
        FR,
        "urn:ref:federal-register-agency:67",
        "Commission on Review of Overseas Military Facility Structure of the United States",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same complete commission name.",
    ),
    _adopt(
        "DBCRC",
        "Defense Base Closure and Realignment Commission",
        FR,
        "urn:ref:federal-register-agency:99",
        "Defense Base Closure and Realignment Commission",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same commission name.",
    ),
    _adopt(
        "DEPO",
        "Disability Employment Policy Office",
        FR,
        "urn:ref:federal-register-agency:115",
        "Disability Employment Policy Office",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same office name.",
    ),
    _adopt(
        "EERE",
        "Energy Efficiency and Renewable Energy Office",
        FR,
        "urn:ref:federal-register-agency:137",
        "Energy Efficiency and Renewable Energy Office",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same office name.",
    ),
    _adopt(
        "EIB",
        "Export Import Bank of the United States",
        ECFR,
        "urn:ref:ecfr-agency:export-import-bank",
        "Export-Import Bank of the United States",
        "obviousPublisherNameVariant",
        "The two names differ only by the publisher's hyphenation of Export-Import.",
    ),
    _adopt(
        "ESA",
        "Employment Standards Administration",
        FR,
        "urn:ref:federal-register-agency:134",
        "Employment Standards Administration",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same administration name.",
    ),
    _adopt(
        "FINCEN",
        "Financial Crimes Enforcement Network",
        FR,
        "urn:ref:federal-register-agency:194",
        "Financial Crimes Enforcement Network",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same network name.",
    ),
    _adopt(
        "FIRSTNET",
        "First Responder Network Authority",
        FR,
        "urn:ref:federal-register-agency:584",
        "First Responder Network Authority",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same authority name.",
    ),
    _adopt(
        "FISCAL",
        "Fiscal Service",
        FR,
        "urn:ref:federal-register-agency:585",
        "Fiscal Service",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same service name.",
    ),
    _adopt(
        "FPAC",
        "Farm Production and Conservation Business Center",
        FR,
        "urn:ref:federal-register-agency:619",
        "Farm Production and Conservation Business Center",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same business-center name.",
    ),
    _adopt(
        "FPPO",
        "Federal Procurement Policy Office",
        FR,
        "urn:ref:federal-register-agency:184",
        "Federal Procurement Policy Office",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same office name.",
    ),
    _adopt(
        "FR",
        "Office of Federal Register",
        ECFR,
        "urn:ref:ecfr-agency:federal-register-office",
        "Office of Federal Register",
        "exactPublisherNameEquality",
        "regulations.gov and eCFR publish the same office name.",
    ),
    _adopt(
        "FS",
        "Forest Service",
        FR,
        "urn:ref:federal-register-agency:209",
        "Forest Service",
        "publisherNameWithParentContext",
        "The regulations.gov name Forest Service and Agriculture parent select the Federal Register Forest Service, not Fiscal Service.",
        non_emitted_candidates=(
            {
                "resource": "urn:ref:federal-register-agency:585",
                "publisherName": "Fiscal Service",
                "reason": "same acronym but different publisher name",
            },
            {
                "resource": "urn:ref:ecfr-agency:fiscal-service",
                "publisherName": "Fiscal Service",
                "reason": "same acronym but different publisher name",
            },
            {
                "resource": "urn:ref:ecfr-agency:forest-service",
                "publisherName": "Forest Service",
                "reason": "same entity in another roster; one target is emitted",
            },
        ),
    ),
    _adopt(
        "GCERC",
        "Gulf Coast Ecosystem Restoration Council",
        FR,
        "urn:ref:federal-register-agency:583",
        "Gulf Coast Ecosystem Restoration Council",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same council name.",
    ),
    _adopt(
        "GEO",
        "Government Ethics Office",
        FR,
        "urn:ref:federal-register-agency:215",
        "Government Ethics Office",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same office name.",
    ),
    _adopt(
        "HHSIG",
        "Inspector General Office, Health and Human Services Department",
        FH,
        "urn:ref:federal-hierarchy-org:100004455",
        "OFFICE OF THE INSPECTOR GENERAL",
        "acronymExpansionWithNameAndParentContext",
        "HHSIG expands to the inspector-general office named by regulations.gov, and Federal Hierarchy places that office under Health and Human Services.",
    ),
    _adopt(
        "HPAC",
        "Historic Preservation, Advisory Council",
        FR,
        "urn:ref:federal-register-agency:225",
        "Advisory Council on Historic Preservation",
        "obviousPublisherNameVariant",
        "The Federal Register uses the ordinary word order for the same advisory council named by regulations.gov.",
    ),
    _adopt(
        "ICEB",
        "Immigration and Customs Enforcement Bureau",
        FH,
        "urn:ref:federal-hierarchy-org:100012075",
        "U.S. IMMIGRATION AND CUSTOMS ENFORCEMENT",
        "acronymExpansionWithNameAndParentContext",
        "ICEB expands to Immigration and Customs Enforcement, and both records place the entity under Homeland Security.",
    ),
    _adopt(
        "MCRMC",
        "Military Compensation and Retirement Modernization Commission",
        FR,
        "urn:ref:federal-register-agency:582",
        "Military Compensation and Retirement Modernization Commission",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same commission name.",
    ),
    _adopt(
        "MEXICO",
        "U.S. International Boundary and Water Commission",
        ECFR,
        "urn:ref:ecfr-agency:international-boundary-and-water-commission-united-states-and-mexico",
        "United States Section United States and Mexico International Boundary and Water Commission",
        "obviousPublisherNameVariant",
        "The regulations.gov id MEXICO and U.S. qualifier identify the United States Section that eCFR names in full; the commission's official two-section description only corroborates that publisher-name decision.",
    ),
    _adopt(
        "MKU",
        "Morris K. Udall Scholarship and Excellence in National Environmental Policy Foundation",
        FH,
        "urn:ref:federal-hierarchy-org:300000070",
        "MORRIS K. UDALL SCHOLARSHIP AND EXCELLENCE IN NATIONAL ENVIRONMENTAL POLICY FOUNDATION",
        "obviousPublisherNameVariant",
        "The publishers give the same complete foundation name with only letter case differing.",
        non_emitted_candidates=(
            {
                "resource": "urn:ref:federal-hierarchy-org:300000385",
                "publisherName": "MORRIS K. UDALL SCHOLARSHIP AND EXCELLENCE IN NATIONAL ENVIRONMENTAL POLICY FOUNDATION",
                "reason": "Federal Hierarchy marks this duplicate-name resource as a Sub-Tier under the selected entity",
            },
        ),
    ),
    _adopt(
        "MPAC",
        "Medicare Payment Advisory Commission",
        FR,
        "urn:ref:federal-register-agency:284",
        "Medicare Payment Advisory Commission",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same commission name.",
    ),
    _adopt(
        "NCC",
        "National Counterintelligence Center",
        FR,
        "urn:ref:federal-register-agency:334",
        "National Counterintelligence Center",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same center name.",
    ),
    _adopt(
        "NEO",
        "Nuclear Energy Office",
        FR,
        "urn:ref:federal-register-agency:382",
        "Nuclear Energy Office",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same office name.",
    ),
    _adopt(
        "NRPC",
        "National Railroad Passenger Corporation",
        FR,
        "urn:ref:federal-register-agency:365",
        "National Railroad Passenger Corporation",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same corporation name.",
    ),
    _adopt(
        "NSPC",
        "National Space Council",
        FR,
        "urn:ref:federal-register-agency:612",
        "National Space Council",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same council name.",
    ),
    _adopt(
        "RUF",
        "Reagan Udall Foundation",
        FR,
        "urn:ref:federal-register-agency:445",
        "Reagan-Udall Foundation for the Food and Drug Administration",
        "obviousPublisherNameVariant",
        "The Federal Register supplies the hyphen and the foundation's FDA qualifier; no other Reagan-Udall entity appears in the held rosters.",
    ),
    _adopt(
        "SS",
        "Secret Service",
        FR,
        "urn:ref:federal-register-agency:465",
        "Secret Service",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same service name.",
    ),
    _adopt(
        "TRADE",
        "Trade and Development Agency",
        FR,
        "urn:ref:federal-register-agency:490",
        "Trade and Development Agency",
        "exactPublisherNameEquality",
        "regulations.gov and the Federal Register publish the same agency name.",
    ),
    _adopt(
        "USDAIG",
        "Inspector General Office, Agriculture Department",
        FH,
        "urn:ref:federal-hierarchy-org:100006936",
        "OFFICE OF INSPECTOR GENERAL",
        "acronymExpansionWithNameAndParentContext",
        "USDAIG expands to the inspector-general office named by regulations.gov, and Federal Hierarchy places that office under Agriculture.",
    ),
    _adopt(
        "USEIB",
        "Export-import Bank",
        FR,
        "urn:ref:federal-register-agency:151",
        "Export-Import Bank",
        "obviousPublisherNameVariant",
        "The two publisher names differ only in the capitalization of Import.",
    ),
    _adopt(
        "WCPO",
        "Workers Compensation Programs Office",
        FR,
        "urn:ref:federal-register-agency:530",
        "Workers' Compensation Programs Office",
        "obviousPublisherNameVariant",
        "The Federal Register adds only the possessive apostrophe to the same office name.",
    ),
)


RESIDUE_ABSTENTIONS: tuple[ResidueAbstention, ...] = (
    _abstain(
        "ARCTICGAS",
        "Office of the Federal Coordinator for Alaska Natural Gas Transportation Projects",
        "No held roster contains the Federal Coordinator office; Federal Hierarchy's Federal Inspector office is a different entity.",
        closest_candidate={
            "resource": "urn:ref:federal-hierarchy-org:300000035",
            "publisherName": "OFF OF THE FED INSPECTOR FOR THE AK NATURAL GAS TRANSPORT",
            "reason": "different office and role",
        },
    ),
    _abstain(
        "BSC",
        "Business Standards Council",
        "No Federal Register, Federal Hierarchy, OPM, or eCFR resource names this council.",
    ),
    _abstain(
        "EOA",
        "Energy Office, Agriculture Department",
        "No held roster contains this Agriculture office; the Energy Policy and New Uses Office is a differently named office.",
        closest_candidate={
            "resource": "urn:ref:federal-register-agency:536",
            "publisherName": "Energy Policy and New Uses Office",
            "reason": "same department but different office name",
        },
    ),
    _abstain(
        "GAPFAC",
        "Gsa Acquisition Policy Federal Advisory Committee",
        "No held roster contains this GSA federal advisory committee.",
    ),
    _abstain(
        "MMA",
        "Marine Minerals Administration",
        "The held rosters contain predecessor bureaus but no Marine Minerals Administration resource.",
        closest_candidate={
            "resource": "urn:ref:federal-register-agency:289",
            "publisherName": "Minerals Management Service",
            "reason": "predecessor organization, not the same roster entity",
        },
    ),
    _abstain(
        "NCRIRS",
        "National Commission on Restructuring the Internal Revenue Service",
        "No held roster contains this temporary commission; the Internal Revenue Service is the commission's subject, not the commission.",
        closest_candidate={
            "resource": "urn:ref:federal-register-agency:254",
            "publisherName": "Internal Revenue Service",
            "reason": "reviewed organization, not the reviewing commission",
        },
    ),
    _abstain(
        "OIRA",
        "Office of Information and Regulatory Affairs",
        "No held roster contains an OIRA resource; its Office of Management and Budget parent is not the same entity.",
        closest_candidate={
            "resource": "urn:ref:federal-register-agency:391",
            "publisherName": "Management and Budget Office",
            "reason": "parent office, not the OIRA subunit",
        },
    ),
    _abstain(
        "PCSCOTUS",
        "Presidential Commission on the Supreme Court of the United States",
        "No held roster contains this presidential commission; Supreme Court resources are the commission's subject, not the commission.",
        closest_candidate={
            "resource": "urn:ref:federal-hierarchy-org:300000011",
            "publisherName": "SUPREME COURT OF THE UNITED STATES",
            "reason": "reviewed institution, not the presidential commission",
        },
    ),
    _abstain(
        "PRES",
        "Presidential Documents",
        "Presidential Documents is a special docket grouping, and no held entity roster contains a same-entity resource.",
        closest_candidate={
            "resource": "urn:ref:federal-hierarchy-org:100525435",
            "publisherName": "PRESIDENT OF THE UNITED STATES",
            "reason": "document issuer, not the docket grouping",
        },
    ),
    _abstain(
        "USC",
        "United States Courts",
        "The held rosters separate the Judicial Branch, courts, and their Administrative Office; none is a same-entity counterpart to this umbrella name.",
        closest_candidate={
            "resource": "urn:ref:federal-register-agency:3",
            "publisherName": "Administrative Office of United States Courts",
            "reason": "administrative support agency, not the United States Courts collectively",
        },
    ),
)


def _frozen_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    frozen = deep_freeze_json(value)
    if not isinstance(frozen, Mapping):
        raise TypeError("agency identity metadata row must remain an object")
    return cast(Mapping[str, Any], frozen)


def _releases_by_key(releases: Sequence[RegistryRelease]) -> dict[str, RegistryRelease]:
    by_key: dict[str, RegistryRelease] = {}
    for release in releases:
        if release.key in by_key:
            raise ValueError(f"agency identity input repeats release key {release.key!r}")
        by_key[release.key] = release
    missing = sorted(set(agency_projection.AGENCY_ROSTER_RELEASE_KEYS) - set(by_key))
    if missing:
        raise ValueError(f"agency identity release is missing required rosters: {missing!r}")
    for key, expected in zip(
        agency_projection.AGENCY_ROSTER_RELEASE_KEYS,
        agency_projection.EXPECTED_AGENCY_ROSTER_COUNTS.values(),
        strict=True,
    ):
        if len(by_key[key].resources) != expected:
            raise ValueError(f"agency identity roster count drifted for {key}")
    for key, expected in agency_projection.REFRESH_ROSTER_COUNTS.items():
        if key in by_key and len(by_key[key].resources) != expected:
            raise ValueError(f"agency identity roster count drifted for {key}")
    return by_key


def _resources_by_iri(release: RegistryRelease) -> dict[str, RegistryResource]:
    resources = {resource.iri: resource for resource in release.resources}
    if len(resources) != len(release.resources):
        raise ValueError(f"agency identity release {release.key} repeats a resource IRI")
    return resources


def publisher_name(release_key: str, resource: RegistryResource) -> tuple[str, str]:
    """The sealed publisher-name field and its value for one agency roster resource."""

    if release_key in (agency_projection.REGULATIONS_GOV_RELEASE_KEY, agency_projection.REGULATIONS_GOV_REFRESH_RELEASE_KEY):
        return "name", str(resource.native_payload["name"])
    if release_key in agency_projection.FR_RELEASE_KEYS:
        return "name", str(resource.native_payload["name"])
    if release_key == FH:
        return "fhorgname", str(resource.native_payload["fhorgname"])
    if release_key == ECFR:
        return "name", str(resource.native_payload["name"])
    if release_key == agency_projection.OPM_RELEASE_KEY:
        return "publisherName", str(resource.native_payload["publisherName"])
    raise ValueError(f"unsupported agency publisher-name release {release_key!r}")


def _publisher_label(release_key: str) -> str:
    return {
        agency_projection.REGULATIONS_GOV_RELEASE_KEY: "regulations.gov",
        agency_projection.REGULATIONS_GOV_REFRESH_RELEASE_KEY: "regulations.gov",
        FR: "Federal Register",
        agency_projection.FR_REFRESH_RELEASE_KEY: "Federal Register",
        FH: "Federal Hierarchy",
        ECFR: "eCFR",
        agency_projection.OPM_RELEASE_KEY: "OPM EHRI",
    }[release_key]


def _pin_for_resource(
    release: RegistryRelease,
    resource: RegistryResource,
) -> RegistryInputPin:
    matches = [pin for pin in release.inputs if pin.sha256 == resource.source_digest]
    if len(matches) != 1:
        raise ValueError(
            f"agency identity resource {resource.iri} does not select one input pin"
        )
    return matches[0]


def _source_record_payload(
    *,
    release: RegistryRelease,
    resource: RegistryResource,
    field: str,
    value: str,
    publisher_name: str,
) -> dict[str, Any]:
    return {
        "field": field,
        "publisher": _publisher_label(release.key),
        "publisherName": publisher_name,
        "releaseDigest": release.source_release_digest,
        "releaseKey": release.key,
        "resourceIri": resource.iri,
        "sourceDigest": resource.source_digest,
        "sourceLocator": resource.source_locator,
        "value": value,
    }


def _mapping_evidence(
    *,
    source_release: RegistryRelease,
    source_resource: RegistryResource,
    source_value: str,
    source_name: str,
    target_release: RegistryRelease,
    target_resource: RegistryResource,
    target_field: str,
    target_value: str,
    target_name: str,
    basis: AgencyDecisionBasis,
    reasoning: str,
    mapping_subject: str,
    mapping_object: str,
    source_field: str = "attributes.id",
    decided_at: str = REGULATIONS_GOV_AGENCY_IDENTITY_ASSERTED_AT,
    decision_record: str = REGULATIONS_GOV_AGENCY_IDENTITY_DECISION_RECORD,
    shared_extra: Mapping[str, Any] | None = None,
) -> tuple[RegistryMappingEvidence, RegistryMappingEvidence]:
    """Two E4 human-review records, one per publisher record, sharing one decision.

    The defaults are REF-038's; the agency registry passes its own decision
    record, day, subject name field and the owner's decision fields.
    """

    triple = {
        "subjectIri": mapping_subject,
        "predicateIri": ATLAS_SAME_ENTITY_AS,
        "objectIri": mapping_object,
    }
    shared_payload: dict[str, Any] = {
        **triple,
        **(shared_extra or {}),
        "decidedAt": decided_at,
        "decision": "adopted",
        "decisionBasis": basis,
        "decisionRecord": decision_record,
        "evidenceTier": "E4",
        "mappingTripleDigest": mapping_triple_digest(
            subject_iri=mapping_subject,
            predicate_iri=ATLAS_SAME_ENTITY_AS,
            object_iri=mapping_object,
        ),
        "nameSimilarityUsed": False,
        "publisherNames": {
            "object": target_name,
            "subject": source_name,
        },
        "reasoning": reasoning,
        "reviewerIri": REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI,
    }
    endpoints = (
        (
            "subject",
            source_release,
            source_resource,
            _source_record_payload(
                release=source_release,
                resource=source_resource,
                field=source_field,
                value=source_value,
                publisher_name=source_name,
            ),
        ),
        (
            "object",
            target_release,
            target_resource,
            _source_record_payload(
                release=target_release,
                resource=target_resource,
                field=target_field,
                value=target_value,
                publisher_name=target_name,
            ),
        ),
    )
    rows: list[RegistryMappingEvidence] = []
    for endpoint_role, release, resource, endpoint_record in endpoints:
        pin = _pin_for_resource(release, resource)
        rows.append(
            RegistryMappingEvidence(
                source_locator=(
                    pin.source_iri
                    + "#agency-identity-resource="
                    + quote(resource.iri, safe="")
                ),
                source_digest=pin.sha256,
                native_payload={
                    **shared_payload,
                    "endpointRecord": endpoint_record,
                    "endpointRole": endpoint_role,
                },
                review_warrant="humanReview",
                reviewer_iri=REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI,
                attested_at=decided_at,
            )
        )
    return rows[0], rows[1]


def _mapping_and_decision(
    *,
    source_release: RegistryRelease,
    source_resource: RegistryResource,
    source_value: str,
    source_name: str,
    target_release: RegistryRelease,
    target_resource: RegistryResource,
    target_field: str,
    target_value: str,
    target_name: str,
    basis: AgencyDecisionBasis,
    reasoning: str,
    source_parents: Mapping[str, str],
    non_emitted_candidates: Sequence[Mapping[str, str]] = (),
    source_field: str = "attributes.id",
    decided_at: str = REGULATIONS_GOV_AGENCY_IDENTITY_ASSERTED_AT,
    decision_record: str = REGULATIONS_GOV_AGENCY_IDENTITY_DECISION_RECORD,
    shared_extra: Mapping[str, Any] | None = None,
    decision_extra: Mapping[str, Any] | None = None,
) -> tuple[RegistryMapping, Mapping[str, Any]]:
    if basis not in AGENCY_DECISION_BASES:
        raise ValueError(f"agency identity basis is outside the closed vocabulary: {basis}")
    evidence = _mapping_evidence(
        source_release=source_release,
        source_resource=source_resource,
        source_value=source_value,
        source_name=source_name,
        target_release=target_release,
        target_resource=target_resource,
        target_field=target_field,
        target_value=target_value,
        target_name=target_name,
        basis=basis,
        reasoning=reasoning,
        mapping_subject=source_resource.iri,
        mapping_object=target_resource.iri,
        source_field=source_field,
        decided_at=decided_at,
        decision_record=decision_record,
        shared_extra=shared_extra,
    )
    mapping = RegistryMapping(
        subject=source_resource.iri,
        predicate=ATLAS_SAME_ENTITY_AS,
        object=target_resource.iri,
        subject_atlas_release_iri=source_release.atlas_release_iri,
        object_atlas_release_iri=target_release.atlas_release_iri,
        asserted_at=decided_at,
        evidence=evidence,
    )
    decision: dict[str, Any] = {
        **(decision_extra or {}),
        "basis": basis,
        "decidedAt": decided_at,
        "decision": "adopted",
        "objectPublisherName": target_name,
        "objectReleaseKey": target_release.key,
        "objectResource": target_resource.iri,
        "predicateIri": ATLAS_SAME_ENTITY_AS,
        "reasoning": reasoning,
        "reviewerIri": REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI,
        "sourcePublisherName": source_name,
        "sourceResource": source_resource.iri,
        "sourceValue": source_value,
    }
    # The caller derives the source roster's parent map once and passes it in:
    # rebuilding it here walked the whole roster once per mapping.
    source_parent_resource = source_parents.get(source_resource.iri)
    if source_parent_resource is not None:
        decision["sourceParentResource"] = source_parent_resource
    if non_emitted_candidates:
        decision["nonEmittedCandidates"] = [dict(row) for row in non_emitted_candidates]
    return mapping, _frozen_mapping(decision)


def _mapping_inputs(
    by_key: Mapping[str, RegistryRelease],
) -> tuple[RegistryInputPin, ...]:
    inputs: list[RegistryInputPin] = []
    for release_index, release_key in enumerate(
        agency_projection.AGENCY_ROSTER_RELEASE_KEYS,
        start=1,
    ):
        for pin_index, pin in enumerate(by_key[release_key].inputs, start=1):
            inputs.append(
                replace(
                    pin,
                    role=f"agencyRoster{release_index:02d}Input{pin_index:02d}",
                )
            )
    inputs.append(
        RegistryInputPin(
            path=_REPOSITORY_ROOT / _ADJUDICATION_LOGICAL_PATH,
            logical_path=_ADJUDICATION_LOGICAL_PATH,
            sha256=_ADJUDICATION_SHA256,
            byte_length=_ADJUDICATION_BYTE_LENGTH,
            source_iri=_ADJUDICATION_SOURCE_IRI,
            role="ownerAdjudication",
        )
    )
    return tuple(inputs)


def _candidate_resources(
    claims: Mapping[str, Mapping[str, set[str]]],
    source_value: str,
) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                *claims["federalRegisterShortName"].get(source_value, set()),
                *claims["ecfrAgencyShortName"].get(source_value, set()),
            }
        )
    )


def load_regulations_gov_agency_identity_mapping_release(
    releases: Sequence[RegistryRelease],
) -> RegistryMappingRelease:
    """Build the complete 331-value E4 decision release from pinned rosters."""

    by_key = _releases_by_key(releases)
    resources = {
        key: _resources_by_iri(by_key[key])
        for key in agency_projection.AGENCY_ROSTER_RELEASE_KEYS
    }
    claims = agency_projection.extract_agency_identifier_claims(releases)
    regs_release = by_key[agency_projection.REGULATIONS_GOV_RELEASE_KEY]
    regs_parents = agency_projection.parent_by_subject(regs_release)
    fr_release = by_key[FR]
    ecfr_release = by_key[ECFR]
    residue_adoptions = {row.source_value: row for row in RESIDUE_ADOPTIONS}
    residue_abstentions = {row.source_value: row for row in RESIDUE_ABSTENTIONS}
    if set(residue_adoptions) & set(residue_abstentions):
        raise ValueError("agency identity residue resolves and abstains on one value")

    mappings: list[RegistryMapping] = []
    candidate_decisions: list[Mapping[str, Any]] = []
    regs_claims = claims["regulationsGovAgencyId"]
    fr_claims = claims["federalRegisterShortName"]
    ecfr_claims = claims["ecfrAgencyShortName"]
    original_residue: set[str] = set()

    for source_value in sorted(regs_claims):
        source_iris = sorted(regs_claims[source_value])
        if len(source_iris) != 1:
            raise ValueError(f"regulations.gov agency id {source_value!r} is not unique")
        source_resource = resources[agency_projection.REGULATIONS_GOV_RELEASE_KEY][
            source_iris[0]
        ]
        _, source_name = publisher_name(regs_release.key, source_resource)
        fr_candidates = sorted(fr_claims.get(source_value, set()))
        ecfr_candidates = sorted(ecfr_claims.get(source_value, set()))
        target_release: RegistryRelease | None = None
        target_resource: RegistryResource | None = None
        target_field = ""
        basis: AgencyDecisionBasis | None = None
        if len(fr_candidates) == 1:
            target_release = fr_release
            target_resource = resources[FR][fr_candidates[0]]
            target_field = "short_name"
            basis = "federalRegisterShortNameEqualsRegulationsGovAgencyId"
        elif len(ecfr_candidates) == 1:
            target_release = ecfr_release
            target_resource = resources[ECFR][ecfr_candidates[0]]
            target_field = "short_name"
            basis = "ecfrAgencyShortNameEqualsRegulationsGovAgencyId"

        if target_release is not None and target_resource is not None and basis is not None:
            _, target_name = publisher_name(target_release.key, target_resource)
            other_candidates = [
                {
                    "resource": iri,
                    "publisherName": publisher_name(
                        FR if iri in resources[FR] else ECFR,
                        resources[FR].get(iri, resources[ECFR].get(iri)),  # type: ignore[arg-type]
                    )[1],
                    "reason": "not selected by the deterministic acronym target order",
                }
                for iri in _candidate_resources(claims, source_value)
                if iri != target_resource.iri
            ]
            reasoning = (
                f"regulations.gov id {source_value} equals the publisher acronym "
                f"on the {_publisher_label(target_release.key)} record; "
                f"regulations.gov names {source_name!r} and the target publisher "
                f"names {target_name!r}."
            )
            mapping, decision = _mapping_and_decision(
                source_release=regs_release,
                source_resource=source_resource,
                source_value=source_value,
                source_name=source_name,
                target_release=target_release,
                target_resource=target_resource,
                target_field=target_field,
                target_value=source_value,
                target_name=target_name,
                basis=basis,
                reasoning=reasoning,
                source_parents=regs_parents,
                non_emitted_candidates=other_candidates,
            )
            mappings.append(mapping)
            candidate_decisions.append(decision)
            continue

        original_residue.add(source_value)
        adoption = residue_adoptions.get(source_value)
        abstention = residue_abstentions.get(source_value)
        if adoption is not None:
            if adoption.source_name != source_name:
                raise ValueError(
                    f"agency identity source name drifted for {source_value}: {source_name!r}"
                )
            target_release = by_key[adoption.target_release_key]
            target_resource = resources[adoption.target_release_key][
                adoption.target_resource
            ]
            target_field, target_name = publisher_name(
                target_release.key,
                target_resource,
            )
            if target_name != adoption.target_name:
                raise ValueError(
                    f"agency identity target name drifted for {source_value}: {target_name!r}"
                )
            mapping, decision = _mapping_and_decision(
                source_release=regs_release,
                source_resource=source_resource,
                source_value=source_value,
                source_name=source_name,
                target_release=target_release,
                target_resource=target_resource,
                target_field=target_field,
                target_value=target_name,
                target_name=target_name,
                basis=adoption.basis,
                reasoning=adoption.reasoning,
                source_parents=regs_parents,
                non_emitted_candidates=adoption.non_emitted_candidates,
            )
            mappings.append(mapping)
            candidate_decisions.append(decision)
            continue
        if abstention is None:
            raise ValueError(f"agency identity residue lacks a decision for {source_value}")
        if abstention.source_name != source_name:
            raise ValueError(
                f"agency identity abstention name drifted for {source_value}: {source_name!r}"
            )
        decision = {
            "decidedAt": REGULATIONS_GOV_AGENCY_IDENTITY_ASSERTED_AT,
            "decision": "abstained",
            "reason": abstention.reason,
            "reasoning": abstention.reasoning,
            "reviewerIri": REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI,
            "sourcePublisherName": source_name,
            "sourceResource": source_resource.iri,
            "sourceValue": source_value,
        }
        source_parent_resource = regs_parents.get(source_resource.iri)
        if source_parent_resource is not None:
            decision["sourceParentResource"] = source_parent_resource
        if abstention.closest_candidate is not None:
            decision["closestNonAdoptedCandidate"] = dict(
                abstention.closest_candidate
            )
        candidate_decisions.append(_frozen_mapping(decision))

    expected_residue = set(residue_adoptions) | set(residue_abstentions)
    if original_residue != expected_residue:
        raise ValueError(
            "agency identity 52-value residue drifted: "
            f"expected={sorted(expected_residue)!r}, observed={sorted(original_residue)!r}"
        )
    if len(mappings) != EXPECTED_IDENTITY_MAPPING_COUNT:
        raise ValueError(
            f"agency identity expected {EXPECTED_IDENTITY_MAPPING_COUNT} mappings; "
            f"built {len(mappings)}"
        )
    abstention_count = sum(
        decision["decision"] == "abstained" for decision in candidate_decisions
    )
    if abstention_count != EXPECTED_IDENTITY_ABSTENTION_COUNT:
        raise ValueError("agency identity abstention count drifted")
    if len(candidate_decisions) != EXPECTED_IDENTITY_CANDIDATE_COUNT:
        raise ValueError("agency identity candidate accounting is incomplete")

    inputs = _mapping_inputs(by_key)
    input_roles = tuple(pin.role for pin in inputs)
    source_release_digest = canonical_digest(
        [
            {
                "byteLength": pin.byte_length,
                "role": pin.role,
                "sha256": pin.sha256,
                "sourceIri": pin.source_iri,
            }
            for pin in inputs
        ]
    )
    basis_counts: dict[str, int] = defaultdict(int)
    for decision in candidate_decisions:
        if decision["decision"] == "adopted":
            basis_counts[str(decision["basis"])] += 1
    mapping_triples = {
        (mapping.subject, mapping.predicate, mapping.object)
        for mapping in mappings
    }
    inverse_assertion_count = sum(
        (object_iri, predicate, subject_iri) in mapping_triples
        for subject_iri, predicate, object_iri in mapping_triples
    )
    return RegistryMappingRelease(
        key=REGULATIONS_GOV_AGENCY_IDENTITY_RELEASE_KEY,
        resource_id=REGULATIONS_GOV_AGENCY_IDENTITY_RESOURCE_ID,
        source_module="refspec.registry.regulations_gov_agencies",
        ring="entity",
        scope="captureSubset",
        issued="2026-08-16",
        source_release_iri=(
            "urn:ref:registry-mapping-release:regulations-gov-agency-identity:"
            + source_release_digest.removeprefix("sha256:")
        ),
        source_release_digest=source_release_digest,
        source_release_input_roles=input_roles,
        inputs=inputs,
        mappings=tuple(mappings),
        editorial_policy={
            "admission": (
                "assert one regulations.gov-to-held-roster atlas:sameEntityAs "
                "claim when exact acronym evidence or per-value publisher-name "
                "adjudication gives a defensible identity"
            ),
            "abstention": (
                "abstain only for an unbroken collision or when no held roster "
                "contains the same entity"
            ),
            "candidateAccounting": "record all 331 decisions and every non-emitted candidate",
            "direction": "regulations.gov subject to one FR, eCFR, or Federal Hierarchy object",
            "evidence": "E4 humanReview with both publisher records and a specific reasoning sentence",
            "predicate": ATLAS_SAME_ENTITY_AS,
            "version": "ref-038-agency-identity-adjudication-v2",
        },
        metadata={
            "adoptedAssertionCount": len(mappings),
            "abstentionCount": abstention_count,
            "basisCounts": dict(sorted(basis_counts.items())),
            "candidateDecisions": candidate_decisions,
            "candidateDecisionCount": len(candidate_decisions),
            "decisionRecord": REGULATIONS_GOV_AGENCY_IDENTITY_DECISION_RECORD,
            "evidenceRecordCount": sum(len(mapping.evidence) for mapping in mappings),
            "inverseAssertionCount": inverse_assertion_count,
            "reviewedRosterReleaseKeys": list(
                agency_projection.AGENCY_ROSTER_RELEASE_KEYS
            ),
            "subunitPredicateEmitted": False,
        },
    )


# ---------------------------------------------------------------------------
# REF-072: the agency registry, batch 1 -- the owner's decisions become
# assertions. The contract below is the one tools/assemble_agency_registry_batch_1.py
# renders the adjudication sheet from, so the sheet and the release read one
# file the same way.
# ---------------------------------------------------------------------------

AGENCY_REGISTRY_RESOURCE_ID = "agency-registry"
# The release's subject roster is the Federal Register's, as REF-038's is the
# regulations.gov roster's.
AGENCY_REGISTRY_SOURCE_MODULE = "refspec.registry.federal_register_native_controls"
AGENCY_REGISTRY_REVIEWER_IRI = REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI
AGENCY_REGISTRY_DECISION_RECORD = "docs/decisions.md#ref-072"
# What the owner decided on: plans/agency-registry-batch-1-candidates.json's
# candidates_digest, recomputed here, never read off the file.
AGENCY_REGISTRY_CANDIDATES_DIGEST = "sha256:7fe88a9167a9363f5c2bfdcd3911953b7323abe1564d40586991c9612f95f4bc"
AGENCY_REGISTRY_CANDIDATES_PATH = "plans/agency-registry-batch-1-candidates.json"
AGENCY_REGISTRY_DECISIONS_PATH = "plans/agency-registry-batch-1-decisions.json"
_AGENCY_REGISTRY_CANDIDATES_SHA256 = "sha256:6bb7c2d4dc818b24cb92b1e220704b9d9acb9afc6be6fc400c0daccde14b71d2"
_AGENCY_REGISTRY_CANDIDATES_BYTE_LENGTH = 191_706
_AGENCY_REGISTRY_DECISIONS_SHA256 = "sha256:a454ea277d533ce25a331a996a676d58f0bd2573700a43893a1f52b6c8938098"
_AGENCY_REGISTRY_DECISIONS_BYTE_LENGTH = 6_744
# The succession batch (plans/agency-registry-design.md section 7): dated
# successions decided after batch 1, read the same way and released in the same
# release, where they ride with batch 1's bridges (a mapping release needs one).
AGENCY_REGISTRY_SUCCESSION_CANDIDATES_DIGEST = "sha256:4d29ffd7c936159dbff13d9b228845e50d134a567a8ff6b60a3d9e2f7f7921cc"
AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PATH = "plans/agency-registry-succession-batch-candidates.json"
AGENCY_REGISTRY_SUCCESSION_DECISIONS_PATH = "plans/agency-registry-succession-batch-decisions.json"
_AGENCY_REGISTRY_SUCCESSION_CANDIDATES_SHA256 = "sha256:92c7ef5e74b236498062034b6f71fb8e72a18309629b5de310d521ee644c9afd"
_AGENCY_REGISTRY_SUCCESSION_CANDIDATES_BYTE_LENGTH = 9_527
_AGENCY_REGISTRY_SUCCESSION_DECISIONS_SHA256 = "sha256:4ac49dcab3de07c31c9ba79a43f859d3ce44aa0455eeca8bf58d1480e1a9b060"
_AGENCY_REGISTRY_SUCCESSION_DECISIONS_BYTE_LENGTH = 665
# The alias batch (plans/agency-registry-alias-plan.md, REF-075): free-text strings the owner decided name
# an organization. Its aliases ride in this release as decided items, beside the non-emissions; an alias
# the owner has not yet decided is held, not refused, because one alias's meaning never depends on another's.
AGENCY_REGISTRY_ALIAS_CANDIDATES_DIGEST = "sha256:f27a8b66b414ed8c75153340997623b589c5fe1820d75e60ec73953d361c0b82"
AGENCY_REGISTRY_ALIAS_CANDIDATES_PATH = "plans/agency-registry-alias-batch-candidates.json"
AGENCY_REGISTRY_ALIAS_DECISIONS_PATH = "plans/agency-registry-alias-batch-decisions.json"
_AGENCY_REGISTRY_ALIAS_CANDIDATES_SHA256 = "sha256:a29add9b4ef3047658099fdc983b556183b9c7af6540516bdae72d97b0f8cb3c"
_AGENCY_REGISTRY_ALIAS_CANDIDATES_BYTE_LENGTH = 134_315
_AGENCY_REGISTRY_ALIAS_DECISIONS_SHA256 = "sha256:c74edd516f4a0f8b89d6b809455f0dbf5741c42f9a1a1bc2f28b4c4ad2507e0d"
_AGENCY_REGISTRY_ALIAS_DECISIONS_BYTE_LENGTH = 35_499
# Alias batch 2 (REF-077, RefSpec 1.4): remaining verified federal sub-units, institutes, banks, and statutory name variants.
AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_DIGEST = "sha256:0cb4bfbf239d4b2f8bb555f944484b4c47ad18d9df1dd6a1d505ff442953766d"
AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_PATH = "plans/agency-registry-alias-batch-2-candidates.json"
AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_PATH = "plans/agency-registry-alias-batch-2-decisions.json"
_AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_SHA256 = "sha256:a431bdaed24652cb6519a3d41187b869467c0b9e6dc7c34e6d08b9efda1a30de"
_AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_BYTE_LENGTH = 193_712
_AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_SHA256 = "sha256:152d34006077ea717cb67720ea3a050438e9a0a0f1ce47e41255ba9179ee16d6"
_AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_BYTE_LENGTH = 51_917
# REF-081 is standalone View 1.5 input, not part of the sealed Atlas 3.1 release.
AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH = "plans/agency-registry-batch-2-candidates.json"
AGENCY_REGISTRY_BATCH_2_DECISIONS_PATH = "plans/agency-registry-batch-2-decisions.json"
AGENCY_REGISTRY_BATCH_2_CANDIDATES_DIGEST = "sha256:8be768e3ee4a11f288e168cc037bc04f01dc8311429727be329e0ef270fd778a"

# REF-083 (View 1.6): the gov-bodies batch -- the MMA and OA bridges to the refreshed regulations.gov
# roster, the MMA merger and the GovMan succession events -- decided in the G1 owner round 2026-12-04.
AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH = "plans/agency-registry-batch-3-candidates.json"
AGENCY_REGISTRY_BATCH_3_DECISIONS_PATH = "plans/agency-registry-batch-3-decisions.json"
AGENCY_REGISTRY_BATCH_3_DECISION_RECORD = "docs/decisions.md#ref-083"
# The succession batch re-issued with the four events the owner approved 2026-11-30 (plans/agency-succession-four/).
AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_PATH = "plans/agency-succession-four/candidates.json"
AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_PATH = "plans/agency-succession-four/decisions.json"
AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_DIGEST = "sha256:d20e366581fb9739b5a364cc57b847987535b8f9cf369620169c6fd18d5fa281"

_AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_SHA256 = "sha256:8cc64fa8043cb1316d32cc4dc0b60035387ec372bd19128dbe1364c892d9ed23"
_AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_BYTE_LENGTH = 25_400
_AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_SHA256 = "sha256:3a8f56e53f7dd6e7a1110230ea520606eb3adc465812bc4f67363a1a2c3a4e4f"
_AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_BYTE_LENGTH = 1_918
AGENCY_REGISTRY_BATCH_3_CANDIDATES_DIGEST = "sha256:fe62ca9922dd9c3fb7cc9c6a83fa32f10597bb9b026b0db25134cf7c375351bb"
_AGENCY_REGISTRY_BATCH_3_CANDIDATES_SHA256 = "sha256:a23f6cb46909a5b5a1a7aedf1d669170b860533083ac670162d747b957e02723"
_AGENCY_REGISTRY_BATCH_3_CANDIDATES_BYTE_LENGTH = 50_717
_AGENCY_REGISTRY_BATCH_3_DECISIONS_SHA256 = "sha256:319ca9796db486563f166f51cf7d56acfdb2a849f145768953352eb9bd71864f"
_AGENCY_REGISTRY_BATCH_3_DECISIONS_BYTE_LENGTH = 4_893
#: Two bridges, the MMA merger and nine GovMan successions, no non-emission.
AGENCY_REGISTRY_BATCH_3_PARITY = (2, 10, 0)

# REF-084 (View 1.7): the G2 owner round (2026-12-05) -- OTS split four ways, NCLIS into IMLS and TDPOB's
# Refcorp duties into the Treasury, each result naming the functions it took. Batch 3's files are not touched.
AGENCY_REGISTRY_BATCH_4_CANDIDATES_PATH = "plans/agency-registry-batch-4-candidates.json"
AGENCY_REGISTRY_BATCH_4_DECISIONS_PATH = "plans/agency-registry-batch-4-decisions.json"
AGENCY_REGISTRY_BATCH_4_DECISION_RECORD = "docs/decisions.md#ref-084"
AGENCY_REGISTRY_BATCH_4_CANDIDATES_DIGEST = "sha256:438181086a7220208264008b8a40c7b4aa42ddf8bd6281264fc9009493b9c01f"
_AGENCY_REGISTRY_BATCH_4_CANDIDATES_SHA256 = "sha256:ee77c2ead3da0408162502749fea97749854aece0d54b93819fd1c461951ac9b"
_AGENCY_REGISTRY_BATCH_4_CANDIDATES_BYTE_LENGTH = 24_001
_AGENCY_REGISTRY_BATCH_4_DECISIONS_SHA256 = "sha256:75d9f053b5fef65d863aadda0eaa45c0e4ec1215fa0799c44d8a35c0f652c7fb"
_AGENCY_REGISTRY_BATCH_4_DECISIONS_BYTE_LENGTH = 987
#: No bridge, three events, no non-emission.
AGENCY_REGISTRY_BATCH_4_PARITY = (0, 3, 0)

# REF-089 records the exact Group A questions reviewed by the owner.
AGENCY_REGISTRY_BATCH_5_CANDIDATES_PATH = "plans/agency-registry-batch-5-candidates.json"
AGENCY_REGISTRY_BATCH_5_DECISIONS_PATH = "plans/agency-registry-batch-5-decisions.json"
AGENCY_REGISTRY_BATCH_5_DECISION_RECORD = "docs/decisions.md#ref-089"
AGENCY_REGISTRY_BATCH_5_CANDIDATES_DIGEST = "sha256:d9016af5c177efe4463a4b6c8a919d108a8c590d2a83bd613d6147d70d694088"
_AGENCY_REGISTRY_BATCH_5_CANDIDATES_SHA256 = "sha256:ace05902fda3c68bd9aafbf1242090da80a3d086e305ee84a68fe10f1f444426"
_AGENCY_REGISTRY_BATCH_5_CANDIDATES_BYTE_LENGTH = 145_139
_AGENCY_REGISTRY_BATCH_5_DECISIONS_SHA256 = "sha256:3768d1a1a0c2a1ed8a927e3ecbe6c85ab700409674309cf7ed0bc37ed003a453"
_AGENCY_REGISTRY_BATCH_5_DECISIONS_BYTE_LENGTH = 8_752
AGENCY_REGISTRY_BATCH_5_PARITY = (29, 0, 0)

# Where an alias's cited public records are retained, with the manifest that pins their bytes.
AGENCY_ALIAS_RECORDS_DIR = "research/evidence/agency-alias-records-2026-11-08"
# The adjudicable content; replay-derived counts sit outside it on purpose.
CANDIDATES_DIGEST_COVERS = ("candidates", "events", "non_emissions", "no_fr_bridge")
ALIAS_CANDIDATES_DIGEST_COVERS = ("aliases",)
# The release's parity over every batch: batch 1's 13 + 9 + 4, and the succession batch's one event.
EXPECTED_AGENCY_REGISTRY_BRIDGE_COUNT = 13
EXPECTED_AGENCY_REGISTRY_EVENT_COUNT = 10
EXPECTED_AGENCY_REGISTRY_NON_EMISSION_COUNT = 4
EXPECTED_AGENCY_REGISTRY_DECISION_COUNT = 27
DECISIONS_SCHEMA_VERSION = "refspec-agency-registry-batch-1-decisions/2"
DECISION_CHANNELS = ("questionTool", "decisionsFile")
# A public record states its own date by enactment or publication; a roster
# description does not. An event rests on at least one dated record.
DATED_PUBLIC_RECORD_KINDS = frozenset({"statute", "reorganizationPlan", "frNotice", "frDocument"})

# What each answer the owner gave does. The generic answers mean the same on
# every item; a numbered option means what its text says, and that text is
# inside the item's content_digest, so a reworded option stales the decision
# before this table can misread it. An answer with no row here -- no, wrong-date,
# not-a-succession, overrule, another option -- refuses the release: it needs a
# release change, never a guess.
_ANSWER_OUTCOMES = {"yes": "bridge", "accept": "event", "accept-every-row": "event", "confirm": "nonEmission"}
_OPTION_OUTCOMES: Mapping[tuple[str, str], tuple[str, agency_projection.AgencyRegistryNonEmissionReason | None]] = {
    ("same:fr151:ecfr:export-import-bank", "2"): ("nonEmission", "sameOrganizationReverseLookupCostRejected"),
    ("same:fr296:fh:300000070", "1"): ("nonEmission", "heldForStatutoryRenameBasis"),
    ("event:fr564", "1"): ("event", None),
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class Decisions(NamedTuple):
    """The owner's recorded answers: bound to the current candidates, or stale (kept, never dropped)."""

    current: Mapping[str, Mapping[str, Any]]
    stale: Mapping[str, Mapping[str, Any]]


NO_DECISIONS = Decisions({}, {})
_DECISION_REQUIRED = {"answer", "decided_on", "content_digest", "channel"}
_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NEEDS_NOTE = frozenset({"wrong-date", "wrong-functions"})


def _bridge_rows(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Adapt the frozen, yes/no Group A questions without rewriting the evidence the owner decided."""

    if report.get("candidates_digest") != AGENCY_REGISTRY_BATCH_5_CANDIDATES_DIGEST:
        return [row for row in report["candidates"] if row["relation"] == "sameEntityAs"]

    rows = []
    for row in report["candidates"]:
        source, target = row["source"], row["target"]
        _require(
            row["group"] == "A" and row["proposed_relation"] == "sameEntityAs"
            and row["parents"] is None and source["parent_id"] is None
            and target["fhorgtype"] == "Department/Ind. Agency" and target["fhorgid"] == target["fhdeptindagencyorgid"]
            and source["resource_iri"] == f"urn:ref:federal-register-agency:{source['id']}"
            and target["resource_iri"] == f"urn:ref:federal-hierarchy-org:{target['fhorgid']}"
            and row["candidate_id"] == f"same:fr{source['id']}:fh:{target['fhorgid']}",
            f"{row['candidate_id']} is not a Group A top-level agency pair",
        )
        rows.append({
            **row, "owner_question": None, "reasoning": row["corroboration"],
            "source": {**source, "name_field": "name", "publisher_name": source["name"],
                       "release_key": agency_projection.FR_REFRESH_RELEASE_KEY},
            "target": {**target, "name_field": "fhorgname", "publisher_name": target["fhorgname"], "release_key": FH},
        })
    return rows


def decision_digests(report: Mapping[str, Any]) -> dict[str, str]:
    """Every decidable id and the content digest its decisions bind to."""

    entries = _bridge_rows(report)
    entries += [*report["non_emissions"], *report["events"]]
    digests = {entry.get("candidate_id") or entry["event_id"]: entry["content_digest"] for entry in entries}
    digests.update({row["value_id"]: row["content_digest"] for row in report["no_fr_bridge"]})
    digests.update({row["alias_id"]: row["content_digest"] for row in report.get("aliases", ())})
    return digests


def decision_answers(report: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """Every decidable id and the answers the sheet offers for it; event rows are never decided alone."""

    answers: dict[str, tuple[str, ...]] = {}
    for row in _bridge_rows(report):
        question = row.get("owner_question")
        answers[row["candidate_id"]] = (
            ("yes", "no") if question is None else tuple(str(n) for n in range(1, len(question["options"]) + 1))
        )
    for row in report["non_emissions"]:
        answers[row["candidate_id"]] = ("confirm", "overrule")
    for row in report["no_fr_bridge"]:
        answers[row["value_id"]] = ("confirm", "overrule")
    for row in report.get("aliases", ()):
        question = row.get("owner_question")
        answers[row["alias_id"]] = (
            ("yes", "no") if question is None else tuple(str(n) for n in range(1, len(question["options"]) + 1))
        )
    for event in report["events"]:
        question = event.get("owner_question")
        if question is not None:
            answers[event["event_id"]] = tuple(str(n) for n in range(1, len(question["options"]) + 1))
        elif event["group"] == "C":
            answers[event["event_id"]] = ("accept", "wrong-date", "not-a-succession")
        else:
            answers[event["event_id"]] = ("accept-every-row", "wrong-date", "wrong-functions", "not-a-succession")
    return answers


def load_decisions(path: Path, report: Mapping[str, Any]) -> Decisions:
    """Read the owner's decisions file; an absent file is no decisions.

    Each decision names a decidable id and is bound to the ``content_digest`` of
    that row or event as it stood when decided. When its own row or event changes,
    the decision is stale: returned and rendered as stale, never dropped. A change
    to any other row leaves it current. An id that names no decidable row or
    event is refused, so a removed or re-keyed row is reconciled by hand. A
    current decision must give one of the answers the sheet offers.
    """

    if not path.is_file():
        return NO_DECISIONS
    return decisions_from_json(json.loads(path.read_text()), report, label=str(path))


def decisions_from_json(data: Any, report: Mapping[str, Any], *, label: str) -> Decisions:
    """Bind one parsed decisions document to the candidates it decides; ``load_decisions`` without the read."""

    _require(isinstance(data, dict) and set(data) == {"schema_version", "reviewer_iri", "decisions"}, "decisions file fields differ")
    _require(data["schema_version"] == DECISIONS_SCHEMA_VERSION, f"decisions file is not {DECISIONS_SCHEMA_VERSION}")
    _require(data["reviewer_iri"] == AGENCY_REGISTRY_REVIEWER_IRI, "decisions come only from the owner's reviewer IRI")
    _require(isinstance(data["decisions"], dict), "decisions must be an object keyed by candidate or event id")
    answers = decision_answers(report)
    digests = decision_digests(report)
    unknown = sorted(set(data["decisions"]) - set(answers))
    if unknown:
        event_of = {row["candidate_id"]: row["event_id"] for row in report["candidates"] if "event_id" in row}
        named = [f"{key} (a row of {event_of[key]}; decide the event)" if key in event_of else key for key in unknown]
        raise ValueError(
            f"{label}: decisions for unknown ids {', '.join(named)}; a removed or re-keyed row is reconciled by hand"
        )
    current: dict[str, Mapping[str, Any]] = {}
    stale: dict[str, Mapping[str, Any]] = {}
    for key, decision in sorted(data["decisions"].items()):
        _require(isinstance(decision, dict), f"decision {key!r} must be an object")
        fields = set(decision)
        _require(_DECISION_REQUIRED <= fields <= _DECISION_REQUIRED | {"note"}, f"decision {key!r} fields differ")
        _require(bool(_DIGEST_RE.fullmatch(str(decision["content_digest"]))), f"decision {key!r} digest malformed")
        _require(bool(_DATE_RE.fullmatch(str(decision["decided_on"]))), f"decision {key!r} date is not YYYY-MM-DD")
        _require(decision["channel"] in DECISION_CHANNELS, f"decision {key!r} channel is not one of {DECISION_CHANNELS}")
        _require("note" not in decision or (isinstance(decision["note"], str) and decision["note"]), f"decision {key!r} note is empty")
        if decision["content_digest"] != digests[key]:
            stale[key] = decision
            continue
        _require(decision["answer"] in answers[key], f"decision {key!r} answers {decision['answer']!r}, not one of {answers[key]}")
        _require(decision["answer"] not in _NEEDS_NOTE or "note" in decision, f"decision {key!r} needs a note saying what is wrong")
        current[key] = decision
    return Decisions(current, stale)


def record_text(data: bytes) -> str:
    """A retained record's readable text: tags and scripts dropped, entities decoded, whitespace collapsed."""

    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", data.decode("utf-8", errors="replace"), flags=re.DOTALL | re.IGNORECASE)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def alias_record_is_read(record: Mapping[str, Any], root: Path = _REPOSITORY_ROOT) -> bool:
    """Whether a cited record is retained and read: its bytes still hash as recorded and hold the passage read."""

    records_dir = root / str(record.get("records_dir") or AGENCY_ALIAS_RECORDS_DIR)
    path = records_dir / str(record.get("file", ""))
    if (
        not record.get("file")
        or not record.get("passage")
        or path.is_symlink()
        or not path.is_file()
        or not path.resolve().is_relative_to(records_dir.resolve())
    ):
        return False
    data = path.read_bytes()
    return (
        "sha256:" + hashlib.sha256(data).hexdigest() == record.get("sha256")
        and " ".join(str(record["passage"]).split()) in record_text(data)
    )


class AgencyRegistryOutcome(NamedTuple):
    """What one owner-decided item became: a bridge, an event, an alias, or a recorded non-emission."""

    item_id: str
    outcome: Literal["bridge", "event", "alias", "nonEmission"]
    reason: str | None
    decision: Mapping[str, Any]


def _plan_pin(logical_path: str, sha256: str, byte_length: int, role: str) -> RegistryInputPin:
    return RegistryInputPin(
        path=_REPOSITORY_ROOT / logical_path,
        logical_path=logical_path,
        sha256=sha256,
        byte_length=byte_length,
        source_iri="urn:ref:source-artifact:" + sha256.removeprefix("sha256:"),
        role=role,
    )


_AGENCY_REGISTRY_CANDIDATES_PIN = _plan_pin(
    AGENCY_REGISTRY_CANDIDATES_PATH,
    _AGENCY_REGISTRY_CANDIDATES_SHA256,
    _AGENCY_REGISTRY_CANDIDATES_BYTE_LENGTH,
    "ownerCandidates",
)
_AGENCY_REGISTRY_DECISIONS_PIN = _plan_pin(
    AGENCY_REGISTRY_DECISIONS_PATH,
    _AGENCY_REGISTRY_DECISIONS_SHA256,
    _AGENCY_REGISTRY_DECISIONS_BYTE_LENGTH,
    "ownerDecisions",
)
_AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PIN = _plan_pin(
    AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PATH,
    _AGENCY_REGISTRY_SUCCESSION_CANDIDATES_SHA256,
    _AGENCY_REGISTRY_SUCCESSION_CANDIDATES_BYTE_LENGTH,
    "successionOwnerCandidates",
)
_AGENCY_REGISTRY_SUCCESSION_DECISIONS_PIN = _plan_pin(
    AGENCY_REGISTRY_SUCCESSION_DECISIONS_PATH,
    _AGENCY_REGISTRY_SUCCESSION_DECISIONS_SHA256,
    _AGENCY_REGISTRY_SUCCESSION_DECISIONS_BYTE_LENGTH,
    "successionOwnerDecisions",
)
_AGENCY_REGISTRY_ALIAS_CANDIDATES_PIN = _plan_pin(
    AGENCY_REGISTRY_ALIAS_CANDIDATES_PATH,
    _AGENCY_REGISTRY_ALIAS_CANDIDATES_SHA256,
    _AGENCY_REGISTRY_ALIAS_CANDIDATES_BYTE_LENGTH,
    "aliasOwnerCandidates",
)
_AGENCY_REGISTRY_ALIAS_DECISIONS_PIN = _plan_pin(
    AGENCY_REGISTRY_ALIAS_DECISIONS_PATH,
    _AGENCY_REGISTRY_ALIAS_DECISIONS_SHA256,
    _AGENCY_REGISTRY_ALIAS_DECISIONS_BYTE_LENGTH,
    "aliasOwnerDecisions",
)
_AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_PIN = _plan_pin(
    AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_PATH,
    _AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_SHA256,
    _AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_BYTE_LENGTH,
    "aliasBatch2OwnerCandidates",
)
_AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_PIN = _plan_pin(
    AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_PATH,
    _AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_SHA256,
    _AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_BYTE_LENGTH,
    "aliasBatch2OwnerDecisions",
)


class AgencyRegistryBatch(NamedTuple):
    """One owner-adjudicated batch the release reads by digest, and the parity its decisions must give."""

    candidates: RegistryInputPin
    decisions: RegistryInputPin
    candidates_digest: str
    #: Bridges, events and recorded non-emissions.
    parity: tuple[int, int, int]
    #: Adopted aliases (the alias batch only).
    aliases: int = 0
    #: The candidate keys the decided digest covers.
    covers: tuple[str, ...] = CANDIDATES_DIGEST_COVERS
    #: Whether an undecided item is held rather than refused (the alias batch only).
    partial: bool = False


AGENCY_REGISTRY_BATCH_4 = AgencyRegistryBatch(
    _plan_pin(
        AGENCY_REGISTRY_BATCH_4_CANDIDATES_PATH, _AGENCY_REGISTRY_BATCH_4_CANDIDATES_SHA256,
        _AGENCY_REGISTRY_BATCH_4_CANDIDATES_BYTE_LENGTH, "frBatch4OwnerCandidates",
    ),
    _plan_pin(
        AGENCY_REGISTRY_BATCH_4_DECISIONS_PATH, _AGENCY_REGISTRY_BATCH_4_DECISIONS_SHA256,
        _AGENCY_REGISTRY_BATCH_4_DECISIONS_BYTE_LENGTH, "frBatch4OwnerDecisions",
    ),
    AGENCY_REGISTRY_BATCH_4_CANDIDATES_DIGEST, AGENCY_REGISTRY_BATCH_4_PARITY,
)
AGENCY_REGISTRY_BATCH_5 = AgencyRegistryBatch(
    _plan_pin(
        AGENCY_REGISTRY_BATCH_5_CANDIDATES_PATH, _AGENCY_REGISTRY_BATCH_5_CANDIDATES_SHA256,
        _AGENCY_REGISTRY_BATCH_5_CANDIDATES_BYTE_LENGTH, "frBatch5OwnerCandidates",
    ),
    _plan_pin(
        AGENCY_REGISTRY_BATCH_5_DECISIONS_PATH, _AGENCY_REGISTRY_BATCH_5_DECISIONS_SHA256,
        _AGENCY_REGISTRY_BATCH_5_DECISIONS_BYTE_LENGTH, "frBatch5OwnerDecisions",
    ),
    AGENCY_REGISTRY_BATCH_5_CANDIDATES_DIGEST, AGENCY_REGISTRY_BATCH_5_PARITY,
)


def agency_registry_batches(
    *, include_fr_batch_2: bool = False, include_view_1_6: bool = False, include_view_1_7: bool = False,
    include_view_1_9: bool = False,
) -> tuple[AgencyRegistryBatch, ...]:
    """Select the sealed Atlas batches, or append the standalone view adjudications.

    View 1.6 (REF-083) reads batch 2 too, re-issues the succession batch with the four events approved
    2026-11-30 (plans/agency-succession-four/), and appends batch 3. View 1.7 (REF-084) is View 1.6's
    batches with batch 4 appended. View 1.9 (REF-089) appends the Group A decisions.
    """

    if include_view_1_9:
        return (*agency_registry_batches(include_view_1_7=True), AGENCY_REGISTRY_BATCH_5)
    if include_view_1_7:
        return (*agency_registry_batches(include_view_1_6=True), AGENCY_REGISTRY_BATCH_4)

    batches = (
        AgencyRegistryBatch(
            _AGENCY_REGISTRY_CANDIDATES_PIN, _AGENCY_REGISTRY_DECISIONS_PIN, AGENCY_REGISTRY_CANDIDATES_DIGEST, (13, 9, 4)
        ),
        AgencyRegistryBatch(
            _AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PIN,
            _AGENCY_REGISTRY_SUCCESSION_DECISIONS_PIN,
            AGENCY_REGISTRY_SUCCESSION_CANDIDATES_DIGEST,
            (0, 1, 0),
        ),
        AgencyRegistryBatch(
            _AGENCY_REGISTRY_ALIAS_CANDIDATES_PIN,
            _AGENCY_REGISTRY_ALIAS_DECISIONS_PIN,
            AGENCY_REGISTRY_ALIAS_CANDIDATES_DIGEST,
            (0, 0, 7),
            aliases=63,
            covers=ALIAS_CANDIDATES_DIGEST_COVERS,
            partial=True,
        ),
        AgencyRegistryBatch(
            _AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_PIN,
            _AGENCY_REGISTRY_ALIAS_BATCH_2_DECISIONS_PIN,
            AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_DIGEST,
            (0, 0, 0),
            aliases=94,
            covers=ALIAS_CANDIDATES_DIGEST_COVERS,
            partial=True,
        ),
    )

    if include_view_1_6:
        succession_four = AgencyRegistryBatch(
            _plan_pin(
                AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_PATH,
                _AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_SHA256,
                _AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_BYTE_LENGTH,
                "successionOwnerCandidates",
            ),
            _plan_pin(
                AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_PATH,
                _AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_SHA256,
                _AGENCY_REGISTRY_SUCCESSION_FOUR_DECISIONS_BYTE_LENGTH,
                "successionOwnerDecisions",
            ),
            AGENCY_REGISTRY_SUCCESSION_FOUR_CANDIDATES_DIGEST,
            (0, 5, 0),
        )
        batch_3 = AgencyRegistryBatch(
            _plan_pin(
                AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH,
                _AGENCY_REGISTRY_BATCH_3_CANDIDATES_SHA256,
                _AGENCY_REGISTRY_BATCH_3_CANDIDATES_BYTE_LENGTH,
                "frBatch3OwnerCandidates",
            ),
            _plan_pin(
                AGENCY_REGISTRY_BATCH_3_DECISIONS_PATH,
                _AGENCY_REGISTRY_BATCH_3_DECISIONS_SHA256,
                _AGENCY_REGISTRY_BATCH_3_DECISIONS_BYTE_LENGTH,
                "frBatch3OwnerDecisions",
            ),
            AGENCY_REGISTRY_BATCH_3_CANDIDATES_DIGEST,
            AGENCY_REGISTRY_BATCH_3_PARITY,
        )
        batches = (batches[0], succession_four, *batches[2:])
        return (*batches, *agency_registry_batches(include_fr_batch_2=True)[len(batches):], batch_3)
    if not include_fr_batch_2:
        return batches
    return (*batches, AgencyRegistryBatch(
        _plan_pin(
            AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH,
            "sha256:2e4e2ce2d4d4c35fa1b726bea976fedf71955c9fe5753c0f37b2f37f916e7ead", 153_550, "frBatch2OwnerCandidates",
        ),
        _plan_pin(
            AGENCY_REGISTRY_BATCH_2_DECISIONS_PATH,
            "sha256:57a07e3d83c44d929916a274092739d6f9854937e8e10f51a26cf6755698d9dd", 11_750, "frBatch2OwnerDecisions",
        ),
        AGENCY_REGISTRY_BATCH_2_CANDIDATES_DIGEST,
        (29, 0, 19),
    ))


def _read_plan(pin: RegistryInputPin) -> Any:
    return json.loads(
        read_verified_file_pin(
            pin.path,
            expected_sha256=pin.sha256,
            expected_byte_length=pin.byte_length,
            logical_path=pin.logical_path,
        )
    )


def agency_registry_outcomes(
    candidates: Mapping[str, Any],
    decisions_document: Any,
    *,
    decided_digest: str = AGENCY_REGISTRY_CANDIDATES_DIGEST,
    label: str = AGENCY_REGISTRY_DECISIONS_PATH,
    covers: Sequence[str] = CANDIDATES_DIGEST_COVERS,
    partial: bool = False,
) -> tuple[AgencyRegistryOutcome, ...]:
    """Every owner-decided item of one batch and what it becomes, or a refusal; decides nothing itself.

    Refuses candidates whose recomputed digest is not ``decided_digest``, the one
    the owner decided on, any decision that is stale or missing, and any answer
    the release has no rule for. The parity is exact: every decidable item has
    one outcome. A ``partial`` batch (the alias batch) holds an undecided item
    instead, and an alias's answer means what the alias's own ``answer_effects``
    say, inside its content digest.
    """

    covered = {key: candidates[key] for key in covers}
    observed = canonical_digest(covered)
    _require(
        observed == decided_digest == candidates.get("candidates_digest"),
        f"agency registry candidates digest {observed} is not the decided {decided_digest}",
    )
    decisions = decisions_from_json(decisions_document, candidates, label=label)
    _require(not decisions.stale, f"stale decisions refuse the release: {', '.join(sorted(decisions.stale))}")
    missing = sorted(set(decision_digests(candidates)) - set(decisions.current))
    _require(partial or not missing, f"undecided items refuse the release: {', '.join(missing)}")
    alias_effects = {row["alias_id"]: row["answer_effects"] for row in candidates.get("aliases", ())}
    outcomes = []
    for item_id, decision in sorted(decisions.current.items()):
        answer = str(decision["answer"])
        if item_id in alias_effects:
            effect = alias_effects[item_id].get(answer, {})
            outcome, reason = effect.get("outcome"), ("aliasRejectedByOwner" if effect.get("outcome") == "nonEmission" else None)
        else:
            outcome, reason = _OPTION_OUTCOMES.get((item_id, answer), (_ANSWER_OUTCOMES.get(answer), None))
        _require(outcome is not None, f"{item_id} answer {answer!r} has no rule in this release; change the release")
        outcomes.append(AgencyRegistryOutcome(item_id, outcome, reason, _frozen_mapping(dict(decision))))
    return tuple(outcomes)


def _owner_decision(
    item_id: str,
    decision: Mapping[str, Any],
    content_digest: str,
    decisions_pin: RegistryInputPin,
) -> dict[str, Any]:
    """The owner's decision as the evidence cites it: the answer, when, how, and the file it lives in."""

    return {
        "answer": decision["answer"],
        "channel": decision["channel"],
        "contentDigest": content_digest,
        "decidedOn": decision["decided_on"],
        "decisionsFile": decisions_pin.logical_path,
        "decisionsFileSha256": decisions_pin.sha256,
        "itemId": item_id,
        **({"note": decision["note"]} if "note" in decision else {}),
    }


def _decided_at(decision: Mapping[str, Any]) -> str:
    """The instant an item's evidence attests: the first instant, UTC, of the day the owner decided it."""

    return f"{decision['decided_on']}T00:00:00+00:00"


def _roster_record(
    by_key: Mapping[str, RegistryRelease],
    resources: Mapping[str, Mapping[str, RegistryResource]],
    parents: Mapping[str, Mapping[str, str]],
    record: Mapping[str, Any],
) -> tuple[RegistryRelease, RegistryResource, str, str]:
    """Re-derive one candidate endpoint from its pinned roster; refuse a drifted name or parent."""

    release_key = str(record["release_key"])
    resource = resources[release_key].get(str(record["resource_iri"]))
    _require(resource is not None, f"{record['resource_iri']} is absent from {release_key}")
    assert resource is not None
    field, name = publisher_name(release_key, resource)
    _require(
        (field, name) == (record["name_field"], record["publisher_name"]),
        f"{resource.iri} sealed publisher name drifted from the decided {record['publisher_name']!r}",
    )
    decided_parent = record["parent"]["resource_iri"] if record.get("parent") else None
    _require(
        parents[release_key].get(resource.iri) == decided_parent,
        f"{resource.iri} publisher parent drifted from the decided {decided_parent!r}",
    )
    return by_key[release_key], resource, field, name


def _bridge_endpoints(
    item: Mapping[str, Any],
    by_key: Mapping[str, RegistryRelease],
    resources: Mapping[str, Mapping[str, RegistryResource]],
    parents: Mapping[str, Mapping[str, str]],
    *,
    allow_opm: bool = False,
    refreshed_target: str | None = None,
) -> tuple[tuple[RegistryRelease, RegistryResource, str, str], tuple[RegistryRelease, RegistryResource, str, str]]:
    """Both re-derived endpoints of an accepted Federal Register bridge.

    Batch 2 may also name an OPM object; batch 3 bridges the refreshed FR roster to the refreshed
    regulations.gov roster, settling codes REF-038's August census could not (MMA) or did not hold (OA).
    Batch 5 bridges the refreshed FR roster to the original Federal Hierarchy roster.
    """

    source = _roster_record(by_key, resources, parents, item["source"])
    target = _roster_record(by_key, resources, parents, item["target"])
    if refreshed_target is not None:
        _require(
            (source[0].key, target[0].key) == (agency_projection.FR_REFRESH_RELEASE_KEY, refreshed_target),
            f"{item['candidate_id']} is not a refreshed Federal Register-to-{_publisher_label(refreshed_target)} bridge",
        )
        return source, target
    _require(
        source[0].key == FR and (
            target[0].key in {ECFR, FH} or (allow_opm and target[0].key == agency_projection.OPM_RELEASE_KEY)
        ),
        f"{item['candidate_id']} is not a Federal Register-to-eCFR or Federal Hierarchy bridge"
        + (" (or a batch-2 OPM bridge)" if allow_opm else ""),
    )
    return source, target


def _parent_record(record: Mapping[str, Any]) -> dict[str, str] | None:
    parent = record.get("parent")
    return None if not parent else {"publisherName": parent["publisher_name"], "resourceIri": parent["resource_iri"]}


def _change_event(
    event: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    decision: Mapping[str, Any],
    *,
    by_key: Mapping[str, RegistryRelease],
    resources: Mapping[str, Mapping[str, RegistryResource]],
    parents: Mapping[str, Mapping[str, str]],
    decisions_pin: RegistryInputPin,
    candidates_sha256: str = _AGENCY_REGISTRY_CANDIDATES_SHA256,
) -> tuple[RegistryChangeEvent, dict[str, Any]]:
    """One accepted event: its originals, every result with the functions it took, and one E4 record per public record.

    Every organization an event names must be a Federal Register roster record:
    the rename rule (design note section 3) makes a succession link two records
    one roster holds, and batch 1's are all the Register's. Anything else is
    refused, never silently pinned to the Register's release.
    """

    named = (*event["originals"], *(row[side] for row in rows for side in ("source", "target")))
    for record in named:
        _require(
            record["release_key"] in agency_projection.FR_RELEASE_KEYS and record["release_key"] in by_key,
            f"{event['event_id']} names {record['resource_iri']}, which is not a Federal Register roster record",
        )
        _roster_record(by_key, resources, parents, record)
    # One event reads one Federal Register roster release: the August pin, or the refresh beside it (REF-083).
    fr_keys = {record["release_key"] for record in named}
    _require(len(fr_keys) == 1, f"{event['event_id']} names records from two Federal Register roster releases")
    (fr_key,) = fr_keys
    originals = [str(record["resource_iri"]) for record in event["originals"]]
    # A merger's rows share one result (one row per original, each naming the functions it took).
    results = list(dict.fromkeys(str(row["target"]["resource_iri"]) for row in rows))
    records = list(event["public_records"])
    _require(
        any(record["kind"] in DATED_PUBLIC_RECORD_KINDS for record in records),
        f"{event['event_id']} rests on no dated public record",
    )
    _require(all(str(record["url"]).startswith("https://") for record in records), f"{event['event_id']} cites a non-https record")
    event_payload = {
        "dateBasis": event["date_basis"],
        "effectiveDate": event["effective_date"],
        "eventId": event["event_id"],
        "originals": [
            {"publisherName": record["publisher_name"], "resourceIri": record["resource_iri"]} for record in event["originals"]
        ],
        # A rename names no functions: the key is absent rather than null, so
        # the payload and the release metadata carry no null anywhere.
        "results": [
            {
                **({"functionsTaken": row["functions_taken"]} if row["functions_taken"] is not None else {}),
                "publisherName": row["target"]["publisher_name"],
                "reasoning": row["reasoning"],
                "resourceIri": row["target"]["resource_iri"],
                "rowId": row["candidate_id"],
            }
            for row in rows
        ],
    }
    owner_decision = _owner_decision(str(event["event_id"]), decision, str(event["content_digest"]), decisions_pin)
    decided_at = _decided_at(decision)
    evidence = tuple(
        RegistryMappingEvidence(
            source_locator=str(record["url"]),
            source_digest=candidates_sha256,
            native_payload={
                "decidedAt": decided_at,
                "decision": "adopted",
                "decisionRecord": AGENCY_REGISTRY_DECISION_RECORD,
                "event": event_payload,
                "evidenceTier": "E4",
                "ownerDecision": owner_decision,
                "publicRecord": dict(record),
                "reviewerIri": AGENCY_REGISTRY_REVIEWER_IRI,
            },
            review_warrant="humanReview",
            reviewer_iri=AGENCY_REGISTRY_REVIEWER_IRI,
            attested_at=decided_at,
        )
        for record in records
    )
    fr_release = by_key[fr_key]
    change = RegistryChangeEvent(
        originals=tuple(originals),
        results=tuple(results),
        release_iris=dict.fromkeys((*originals, *results), fr_release.atlas_release_iri),
        effective_date=str(event["effective_date"]),
        asserted_at=decided_at,
        evidence=evidence,
    )
    metadata = {
        **event_payload,
        "decision": "event",
        # Each original's roster parent, as a bridge's decision carries its
        # subject's: sealed in the candidates and re-derived from the roster
        # above, which refuses drift. Metadata only, so the evidence the owner
        # reviewed is unchanged; a top-level original has no key, never a null.
        "originalParents": {
            str(record["resource_iri"]): parent
            for record in event["originals"]
            if (parent := _parent_record(record)) is not None
        },
        "ownerDecision": owner_decision,
        "publicRecords": records,
    }
    return change, metadata


def _non_emission(
    outcome: AgencyRegistryOutcome,
    item: Mapping[str, Any],
    owner_decision: Mapping[str, Any],
) -> Mapping[str, Any]:
    """One decided item that emits nothing, with the reason in the owner's own terms.

    A numbered option's text is its reasoning; a confirmed withdrawal keeps the
    reason it was proposed with and its closest alternative, and a confirmed
    no-bridge value its reason code and reasoning.
    """

    if outcome.reason is not None:
        reason = outcome.reason
        reasoning = item["owner_question"]["options"][int(outcome.decision["answer"]) - 1]
    elif "value_id" in item:
        reason, reasoning = item["reason"], item["reasoning"]
    else:
        reason, reasoning = item.get("reason_code", "withdrawn"), item["reason"]
    _require(
        reason in agency_projection.AGENCY_REGISTRY_NON_EMISSION_REASONS,
        f"{outcome.item_id} non-emission reason {reason!r} is outside the closed vocabulary",
    )
    row: dict[str, Any] = {
        "candidateId": outcome.item_id,
        "decision": "nonEmission",
        "ownerDecision": dict(owner_decision),
        "reason": reason,
        "reasoning": reasoning,
    }
    if "source" in item:
        row["sourceResource"] = item["source"]["resource_iri"]
        if "target" in item:
            row["objectResource"] = item["target"]["resource_iri"]
    else:
        row["sourceValue"] = item["value"]
    if "closest_alternative" in item:
        row["closestAlternative"] = dict(item["closest_alternative"])
    return _frozen_mapping(row)


def _resource_by_iri(
    resources: Mapping[str, Mapping[str, RegistryResource]], iri: str
) -> tuple[str, RegistryResource]:
    for release_key, by_iri in resources.items():
        if iri in by_iri:
            return release_key, by_iri[iri]
    raise ValueError(f"{iri} is in no pinned agency roster")


def _alias(
    outcome: AgencyRegistryOutcome,
    item: Mapping[str, Any],
    owner_decision: Mapping[str, Any],
    resources: Mapping[str, Mapping[str, RegistryResource]],
) -> Mapping[str, Any]:
    """One adopted alias: the string's key, what it names, the FR record it resolves to and how, and its records.

    Every publisher name is re-derived from the pinned rosters and refused on
    drift, and every cited record must still be retained and read
    (``alias_record_is_read``): an unread citation refuses the release.
    """

    effect = item["answer_effects"][str(outcome.decision["answer"])]
    unread = [record["citation"] for record in item["records"] if not record.get("read") or not alias_record_is_read(record)]
    _require(not unread, f"{outcome.item_id} cites unread records, which refuse the release: {', '.join(unread)}")
    row: dict[str, Any] = {
        "candidateId": outcome.item_id,
        "decision": "alias",
        "nameKey": item["name_key"],
        "basis": list(item["basis"]),
        "reasoning": item["reasoning"],
        "records": [dict(record) for record in item["records"]],
        "ownerDecision": dict(owner_decision),
    }
    # Metadata carries no null: an alias with no FR record has no FR keys, one naming no held record no target keys.
    if effect["fr_relation"] is not None:
        row["frRelation"] = effect["fr_relation"]
    for side, record in (("target", item["target"]), ("fr", item.get("fr_record"))):
        if record is None:
            continue
        release_key, resource = _resource_by_iri(resources, record["resource_iri"])
        _require(
            (release_key, publisher_name(release_key, resource)[1]) == (record["release_key"], record["publisher_name"]),
            f"{outcome.item_id} {side} name drifted from its pinned roster",
        )
        row[f"{side}Resource"] = record["resource_iri"]
        row[f"{side}ReleaseKey"] = release_key
        row[f"{side}PublisherName"] = record["publisher_name"]
    _require(("frResource" in row) == ("frRelation" in row), f"{outcome.item_id} states an FR relation without an FR record")
    return _frozen_mapping(row)


def _alias_non_emission(outcome: AgencyRegistryOutcome, item: Mapping[str, Any], owner_decision: Mapping[str, Any]) -> Mapping[str, Any]:
    """An alias the owner answered no: recorded with the string and the reason the sheet gave."""

    return _frozen_mapping(
        {
            "candidateId": outcome.item_id,
            "decision": "nonEmission",
            "ownerDecision": dict(owner_decision),
            "reason": "aliasRejectedByOwner",
            "reasoning": item["why"],
            "sourceValue": item["name_key"],
        }
    )


def load_agency_registry_mapping_release(
    releases: Sequence[RegistryRelease],
    batches: Sequence[AgencyRegistryBatch] | None = None,
) -> RegistryMappingRelease:
    """Emit the owner's decisions from the selected batches, without inferring new claims.

    Candidates never enter the release: it reads each batch's decisions and the
    candidate content they are bound to, both by digest, and re-derives every
    publisher name and parent from the pinned rosters. Bridges keep REF-038's
    shape -- one way, Federal Register subject, a typed basis, both sealed
    names, both parents, two E4 records -- and cite their decisions file. The
    succession batch's events ride with batch 1's bridges, since a mapping
    release carries at least one mapping. ``batches`` defaults to the Atlas 3.1 inputs;
    batch 1 alone rebuilds the release the 1.0 and 1.1 views were sealed from.
    Nothing here revises REF-038's release or feeds its projection.
    """

    batches = agency_registry_batches() if batches is None else tuple(batches)
    has_fr_batch_2 = any(batch.candidates.logical_path == AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH for batch in batches)
    has_batch_3 = any(batch.candidates.logical_path == AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH for batch in batches)
    by_key = _releases_by_key(releases)
    refresh_keys = tuple(key for key in agency_projection.REFRESH_ROSTER_COUNTS if key in by_key)
    _require(not has_batch_3 or len(refresh_keys) == 2, "batch 3 reads the refreshed FR and regulations.gov rosters")
    roster_keys = (*agency_projection.AGENCY_ROSTER_RELEASE_KEYS, *refresh_keys)
    resources = {key: _resources_by_iri(by_key[key]) for key in roster_keys}
    parents = {key: agency_projection.parent_by_subject(by_key[key]) for key in roster_keys}
    mappings: list[RegistryMapping] = []
    events: list[RegistryChangeEvent] = []
    item_decisions: list[Mapping[str, Any]] = []
    decided_on: list[str] = []
    # A refreshed source is allowed only with its batch's reviewed target roster.
    bridge_sources = {
        AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH: (None, "docs/decisions.md#ref-081"),
        AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH: (
            agency_projection.REGULATIONS_GOV_REFRESH_RELEASE_KEY, AGENCY_REGISTRY_BATCH_3_DECISION_RECORD,
        ),
        AGENCY_REGISTRY_BATCH_5_CANDIDATES_PATH: (FH, AGENCY_REGISTRY_BATCH_5_DECISION_RECORD),
    }
    for batch in batches:
        path = batch.candidates.logical_path
        refreshed_target, decision_record = bridge_sources.get(path, (None, AGENCY_REGISTRY_DECISION_RECORD))
        candidates = _read_plan(batch.candidates)
        outcomes = agency_registry_outcomes(
            candidates,
            _read_plan(batch.decisions),
            decided_digest=batch.candidates_digest,
            label=batch.decisions.logical_path,
            covers=batch.covers,
            partial=batch.partial,
        )
        items: dict[str, Mapping[str, Any]] = {
            **{row["alias_id"]: row for row in candidates.get("aliases", ())},
            **{row["candidate_id"]: row for row in _bridge_rows(candidates)},
            **{row["candidate_id"]: row for row in candidates["non_emissions"]},
            **{row["value_id"]: row for row in candidates["no_fr_bridge"]},
            **{row["event_id"]: row for row in candidates["events"]},
        }
        rows_by_event: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in candidates["candidates"]:
            if "event_id" in row:
                rows_by_event[row["event_id"]].append(row)
        before = (len(mappings), len(events), len(item_decisions))
        for outcome in outcomes:
            item = items[outcome.item_id]
            owner_decision = _owner_decision(outcome.item_id, outcome.decision, str(item["content_digest"]), batch.decisions)
            decided_on.append(str(outcome.decision["decided_on"]))
            if outcome.outcome == "bridge":
                (
                    (source_release, source_resource, source_field, source_name),
                    (target_release, target_resource, target_field, target_name),
                ) = _bridge_endpoints(
                    item, by_key, resources, parents,
                    allow_opm=path == AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH, refreshed_target=refreshed_target,
                )
                # A top-level organization has no parent key, never a null one.
                both_parents = {
                    side: parent
                    for side, parent in (("object", _parent_record(item["target"])), ("subject", _parent_record(item["source"])))
                    if parent is not None
                }
                mapping, decision = _mapping_and_decision(
                    source_release=source_release,
                    source_resource=source_resource,
                    source_value=source_name,
                    source_name=source_name,
                    target_release=target_release,
                    target_resource=target_resource,
                    target_field=target_field,
                    target_value=target_name,
                    target_name=target_name,
                    basis=item["proposed_basis"],
                    reasoning=str(item["reasoning"]),
                    source_parents=parents[source_release.key],
                    source_field=source_field,
                    decided_at=_decided_at(outcome.decision),
                    decision_record=decision_record,
                    shared_extra={"ownerDecision": owner_decision, "parents": both_parents},
                    decision_extra={
                        "candidateId": outcome.item_id,
                        "ownerDecision": owner_decision,
                        "parents": both_parents,
                    },
                )
                mappings.append(mapping)
                item_decisions.append(decision)
            elif outcome.outcome == "event":
                _require(outcome.item_id in rows_by_event, f"{outcome.item_id} is not an event")
                change, metadata = _change_event(
                    item,
                    sorted(rows_by_event[outcome.item_id], key=lambda row: row["candidate_id"]),
                    outcome.decision,
                    by_key=by_key,
                    resources=resources,
                    parents=parents,
                    decisions_pin=batch.decisions,
                    candidates_sha256=batch.candidates.sha256,
                )
                events.append(change)
                item_decisions.append(_frozen_mapping(metadata))
            elif outcome.outcome == "alias":
                item_decisions.append(_alias(outcome, item, owner_decision, resources))
            elif "alias_id" in item:
                item_decisions.append(_alias_non_emission(outcome, item, owner_decision))
            else:
                if "reason_code" in item:
                    _roster_record(by_key, resources, parents, item["source"])
                item_decisions.append(_non_emission(outcome, item, owner_decision))
        added = item_decisions[before[2]:]
        parity = (
            len(mappings) - before[0],
            len(events) - before[1],
            sum(row["decision"] == "nonEmission" for row in added),
        )
        adopted_aliases = sum(row["decision"] == "alias" for row in added)
        _require(
            parity == batch.parity
            and adopted_aliases == batch.aliases
            and sum(parity) + adopted_aliases == len(added) == len(outcomes),
            f"agency registry parity of {batch.decisions.logical_path} differs: {parity} over {len(added)} decided items",
        )

    keys = [str(row.get("candidateId") or row.get("eventId")) for row in item_decisions]
    _require(len(keys) == len(set(keys)), "an item is decided in two agency registry batches")
    counts = {
        "bridge": len(mappings),
        "event": len(events),
        "nonEmission": sum(row["decision"] == "nonEmission" for row in item_decisions),
    }
    # Only a release that reads the alias batch states an alias count, so the 1.2 and older views'
    # releases (batch 1, then the succession batch) rebuild digest for digest.
    alias_count = (
        {"aliasCount": sum(row["decision"] == "alias" for row in item_decisions)}
        if any(batch.covers == ALIAS_CANDIDATES_DIGEST_COVERS for batch in batches)
        else {}
    )
    claims = {(mapping.subject, mapping.predicate, mapping.object) for mapping in mappings}
    # The five roster pins REF-038 reads, then each batch's two owner artifacts in place of its census adjudication.
    # A release reading the refreshed rosters (View 1.6) pins them after REF-038's five, beside, never instead.
    refresh_inputs = tuple(
        replace(pin, role=f"agencyRosterRefresh{index:02d}Input{pin_index:02d}")
        for index, key in enumerate(refresh_keys, start=1)
        for pin_index, pin in enumerate(by_key[key].inputs, start=1)
    ) if has_batch_3 else ()
    inputs = (
        *_mapping_inputs(by_key)[:-1],
        *refresh_inputs,
        *(pin for batch in batches for pin in (batch.candidates, batch.decisions)),
    )
    source_release_digest = canonical_digest(
        [
            {"byteLength": pin.byte_length, "role": pin.role, "sha256": pin.sha256, "sourceIri": pin.source_iri}
            for pin in inputs
        ]
    )
    return RegistryMappingRelease(
        key=AGENCY_REGISTRY_RELEASE_KEY,
        resource_id=AGENCY_REGISTRY_RESOURCE_ID,
        source_module=AGENCY_REGISTRY_SOURCE_MODULE,
        ring="entity",
        scope="captureSubset",
        # Each item attests the day the owner decided it, and a mapping release
        # refuses evidence older than its issue day, so the release is issued
        # on its earliest decision day (2026-09-26, batch 1's).
        issued=min(decided_on),
        source_release_iri=(
            "urn:ref:registry-mapping-release:agency-registry:" + source_release_digest.removeprefix("sha256:")
        ),
        source_release_digest=source_release_digest,
        source_release_input_roles=tuple(pin.role for pin in inputs),
        inputs=inputs,
        mappings=tuple(mappings),
        change_events=tuple(events),
        editorial_policy={
            "admission": (
                "emit exactly the owner's current decisions on each adjudicated batch's candidates, bound to each "
                "item's content digest; refuse the release while any decision is missing or stale"
            ),
            "direction": (
                "Federal Register subject to held eCFR, Federal Hierarchy, OPM or refreshed regulations.gov objects; no inverse"
                if has_batch_3
                else "Federal Register subject to held eCFR, Federal Hierarchy or OPM objects; no inverse"
                if has_fr_batch_2 else "Federal Register subject to one eCFR or Federal Hierarchy object; no inverse"
            ),
            "events": (
                "one dated atlas:OrganizationChangeEvent per accepted succession, never folded into identity, "
                "with one E4 human-review record per public record"
            ),
            "evidence": "E4 humanReview by the owner, citing the decisions file and the channel",
            "nonEmission": "record every decided item that emits nothing, with the owner's reason",
            "predicate": ATLAS_SAME_ENTITY_AS,
            "version": "ref-072-agency-registry-batches-v1",
        },
        metadata={
            "bridgeCount": counts["bridge"],
            # Each batch's candidates file and the candidates digest the owner decided on, in release order.
            "candidatesDigests": {batch.candidates.logical_path: batch.candidates_digest for batch in batches},
            "decisionRecord": AGENCY_REGISTRY_DECISION_RECORD,
            "decisions": sorted(item_decisions, key=lambda row: str(row.get("candidateId") or row.get("eventId"))),
            "decidedItemCount": len(item_decisions),
            "eventCount": counts["event"],
            "evidenceRecordCount": sum(len(row.evidence) for row in (*mappings, *events)),
            "inverseAssertionCount": sum(
                (mapping.object, mapping.predicate, mapping.subject) in claims for mapping in mappings
            ),
            "nonEmissionCount": counts["nonEmission"],
            "reviewedRosterReleaseKeys": list(agency_projection.AGENCY_ROSTER_RELEASE_KEYS),
            **alias_count,
        },
    )


__all__ = [
    "AGENCY_ABSTENTION_REASONS",
    "AGENCY_ALIAS_RECORDS_DIR",
    "AGENCY_DECISION_BASES",
    "AGENCY_REGISTRY_ALIAS_CANDIDATES_DIGEST",
    "AGENCY_REGISTRY_ALIAS_CANDIDATES_PATH",
    "AGENCY_REGISTRY_ALIAS_DECISIONS_PATH",
    "AGENCY_REGISTRY_CANDIDATES_DIGEST",
    "AGENCY_REGISTRY_CANDIDATES_PATH",
    "AGENCY_REGISTRY_DECISIONS_PATH",
    "AGENCY_REGISTRY_DECISION_RECORD",
    "AGENCY_REGISTRY_RELEASE_KEY",
    "AGENCY_REGISTRY_RESOURCE_ID",
    "AGENCY_REGISTRY_REVIEWER_IRI",
    "AGENCY_REGISTRY_SUCCESSION_CANDIDATES_DIGEST",
    "AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PATH",
    "AGENCY_REGISTRY_SUCCESSION_DECISIONS_PATH",
    "ALIAS_CANDIDATES_DIGEST_COVERS",
    "ATLAS_SAME_ENTITY_AS",
    "CANDIDATES_DIGEST_COVERS",
    "DATED_PUBLIC_RECORD_KINDS",
    "DECISIONS_SCHEMA_VERSION",
    "DECISION_CHANNELS",
    "ENTITY_REGISTRY_MAPPING_RELEASE_KEYS",
    "EXPECTED_AGENCY_REGISTRY_BRIDGE_COUNT",
    "EXPECTED_AGENCY_REGISTRY_DECISION_COUNT",
    "EXPECTED_AGENCY_REGISTRY_EVENT_COUNT",
    "EXPECTED_AGENCY_REGISTRY_NON_EMISSION_COUNT",
    "EXPECTED_IDENTITY_ABSTENTION_COUNT",
    "EXPECTED_IDENTITY_CANDIDATE_COUNT",
    "EXPECTED_IDENTITY_MAPPING_COUNT",
    "NO_DECISIONS",
    "REGULATIONS_GOV_AGENCY_IDENTITY_ASSERTED_AT",
    "REGULATIONS_GOV_AGENCY_IDENTITY_DECISION_RECORD",
    "REGULATIONS_GOV_AGENCY_IDENTITY_RELEASE_KEY",
    "REGULATIONS_GOV_AGENCY_IDENTITY_RESOURCE_ID",
    "REGULATIONS_GOV_AGENCY_IDENTITY_REVIEWER_IRI",
    "RESIDUE_ABSTENTIONS",
    "RESIDUE_ADOPTIONS",
    "AgencyDecisionBasis",
    "AgencyRegistryBatch",
    "AgencyRegistryOutcome",
    "Decisions",
    "ResidueAbstention",
    "ResidueAdoption",
    "agency_registry_batches",
    "agency_registry_outcomes",
    "alias_record_is_read",
    "decision_answers",
    "decision_digests",
    "decisions_from_json",
    "load_agency_registry_mapping_release",
    "load_decisions",
    "load_regulations_gov_agency_identity_mapping_release",
    "publisher_name",
    "record_text",
]
