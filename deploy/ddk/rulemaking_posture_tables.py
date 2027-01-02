"""Build the DDK agency-rulemaking-posture table and describe its catalog entry."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from refspec.civic.rulemaking_posture import read_rulemaking_posture

RULEMAKING_POSTURE = "agency-rulemaking-posture"
ORG = "agency-registry-organizations"
COMPONENTS = "agency-registry-components"
FR_RESOURCE = "urn:refspec:concept:federal-register-agency-resource"
FR_AGENCY = "urn:ddk:regulatory:concept:federal-register-agency"
AGENCY_CODE = "urn:ddk:regulatory:concept:agency-code"


@dataclass(frozen=True)
class Table:
    title: str
    description: str
    row: str
    technical_notes: str
    keys: str


RULEMAKING_POSTURE_TABLES = {
    RULEMAKING_POSTURE: Table(
        title="Agency rulemaking posture and off-FDMS portals",
        description=(
            "Shows where each federal agency collects public rulemaking comments, which statutory or executive-order "
            "exemptions apply to OIRA and CRA review, state-delegation caveats, and official sub-regulatory guidance "
            "portals across all 19 Cabinet domains."
        ),
        row="One agency or sub-office rulemaking posture record joined to the RefSpec agency registry.",
        technical_notes=(
            "Each row binds via agency_resource_iri and agency_registry_table to agency-registry-organizations or "
            "agency-registry-components (CISA). Lookup precedence: filter sub_office_name IS NULL for an org-level "
            "default row (unique per IRI and per non-null regulations_gov_code); match posture_id, agency_code, or "
            "search_aliases for sub-office overrides (such as dos-ddtc or dod-dha). Historical EO 12866 § 3(b) "
            "exemptions for 44 U.S.C. § 3502(5) independent agencies are annotated alongside Executive Order 14215 "
            "(Feb. 18, 2025). Treasury/IRS tax regulations use treasury_omb_moa_conditional reflecting the 2018 -> "
            "June 9, 2023 -> July 2025 Treasury–OMB MOA timeline. Check current_successor_iris for reorganized "
            "agencies (such as FNS -> FNA and BOEM/BSEE -> MMA)."
        ),
        keys="posture_id",
    ),
}

RULEMAKING_POSTURE_DERIVED_TABLES = frozenset({RULEMAKING_POSTURE})

RULEMAKING_POSTURE_LOOKUPS = [
    {"dataset": RULEMAKING_POSTURE, "fields": [field], "cardinality": "one-to-many"}
    for field in (
        "posture_id",
        "agency_resource_iri",
        "agency_slug",
        "agency_code",
        "regulations_gov_code",
        "cabinet_domain",
        "collector_type",
        "submit_target_kind",
    )
]

RULEMAKING_POSTURE_CONCEPTS = {
    (RULEMAKING_POSTURE, "agency_slug"): FR_AGENCY,
    (RULEMAKING_POSTURE, "parent_resource_iri"): FR_RESOURCE,
    (RULEMAKING_POSTURE, "regulations_gov_code"): AGENCY_CODE,
}
RULEMAKING_POSTURE_ATTRIBUTE_CONCEPTS = {FR_AGENCY, AGENCY_CODE}

RULEMAKING_POSTURE_COLUMNS = {
    RULEMAKING_POSTURE: {
        "posture_id": "Stable lowercase identifier for this agency or sub-office rulemaking posture row.",
        "agency_registry_table": "Target RefSpec table for agency_resource_iri: agency-registry-organizations or agency-registry-components.",
        "agency_resource_iri": "Exact resource IRI in agency-registry-organizations (FR agency) or agency-registry-components (CISA).",
        "agency_slug": "Federal Register agency slug in agency-registry-organizations. Null only for component rows such as CISA.",
        "parent_resource_iri": "Parent Federal Register agency resource IRI, matching the RefSpec agency registry.",
        "agency_code": "Canonical uppercase agency or sub-office display code.",
        "regulations_gov_code": "Exact Regulations.gov agency code from the RefSpec registry, or null when absent.",
        "org_name": "Exact organization name from the RefSpec agency registry.",
        "sub_office_name": "Specific sub-office or bureau covered when it has no standalone Federal Register roster entry.",
        "current_successor_iris": "Current successor Federal Register IRIs from agency-registry-organizations (empty when active).",
        "search_aliases": "Recognized alternate acronyms or display codes (for example FED for FRS, USITC for ITC).",
        "branch": "Constitutional/organizational branch: executive, independent_regulatory, independent_establishment, judicial, or legislative.",
        "cabinet_domain": "Policy domain grouping covering all 19 Cabinet domains plus independent and judicial regimes.",
        "collector_type": "Primary public comment collector regime (FDMS, off-FDMS agency portal, email-only, judicial portal, or mixed).",
        "indexed_status": "Default public comment index status so apps never render empty off-FDMS portals as zero comments.",
        "fdms_participant": "True when formal notice-and-comment rulemaking dockets are collected on Regulations.gov (FDMS).",
        "oira_exempt": "True when rules are exempt from standard EO 12866 OIRA review logs; check oira_posture for EO 14215 scope notes.",
        "oira_posture": "Structured OIRA review posture distinguishing statutory, judicial, foreign-affairs, conditional Treasury–OMB MOA, and EO 14215 updates.",
        "cra_exempt": "True when the entity is exempt from the Congressional Review Act (USSC under 5 U.S.C. § 804(1); USPS under 39 U.S.C. § 410(a)).",
        "submit_target_kind": "Official public comment destination kind: regulations_gov, reginfo_omb_30day, agency_portal, or email_only_per_notice.",
        "exemption_basis": "Statutory, Executive Order, GAO decision, or MOA citation explaining any exemption.",
        "portal_url": "Primary official HTTPS .gov/.mil (or pe.usps.com) rulemaking or comment portal URL.",
        "comment_email": "Official .gov/.mil submission email when notices accept comments by email (for example DDTCPublicComments@state.gov).",
        "rin_prefixes": "Verified 4-digit OMB/RIN agency prefixes ending in a hyphen (for example 2590- for FHFA).",
        "docket_id_hints": "Human-readable regulatory docket and guidance identifier shapes associated with this agency.",
        "state_delegation_flag": "Machine-readable flag for delegated state regimes (OSHA State Plans, EPA primacy/SIPs, Medicaid 1115, USACE 404).",
        "state_delegation_note": "Plain-English note explaining delegated state/territory enforcement or comment portals.",
        "morning_pi_parent_tag_only": "True when morning Federal Register Public Inspection filings often tag only the parent agency.",
        "has_airworthiness_noise_toggle": "True when hub views should offer a toggle to hide routine high-volume filings (FAA 14 CFR Part 39 ADs).",
        "routine_noise_note": "Explanation of routine high-volume filings flagged for optional UI filtering.",
        "sub_regulatory_portals": "Structured list of official HTTPS .gov/.mil sub-regulatory guidance portals (label, url, doc_types, note).",
        "scope_note": "Plain-English scope, freshness, and practitioner caveat note for this agency.",
        "source_urls": "Official HTTPS .gov/.mil provenance URLs supporting this posture record.",
        "verified_as_of": "ISO date (YYYY-MM-DD) when the statutory citations and official portal URLs were verified.",
        "source_sha256": "SHA-256 digest of the committed agency_rulemaking_posture.v1.json source file.",
    },
}

RULEMAKING_POSTURE_PUBLISHERS = {
    RULEMAKING_POSTURE: [
        {"name": "Office of the Federal Register (agency list)", "url": "https://www.federalregister.gov/agencies"},
        {"name": "Office of Information and Regulatory Affairs (RegInfo.gov)", "url": "https://www.reginfo.gov/"},
        {"name": "Regulations.gov", "url": "https://www.regulations.gov/"},
        {"name": "U.S. Government Accountability Office", "url": "https://www.gao.gov/"},
        {"name": "Formspec Labs LLC (RefSpec)", "url": "https://github.com/Formspec-Labs/RefSpec"},
    ],
}

RULEMAKING_POSTURE_TERMS = {
    RULEMAKING_POSTURE: [
        {
            "label": "Underlying U.S. federal statutory, agency, and portal facts (public domain under 17 U.S.C. § 105)",
            "scope": "data",
            "url": "https://www.law.cornell.edu/uscode/text/17/105",
        },
        {
            "label": "RefSpec curated rulemaking posture registry and annotations (CC BY 4.0)",
            "scope": "derivedView",
            "url": "https://creativecommons.org/licenses/by/4.0/",
        },
    ],
}

RULEMAKING_POSTURE_CAUTIONS = {
    RULEMAKING_POSTURE: [
        {
            "summary": "Independent-agency OIRA status reflects both EO 12866 § 3(b) and EO 14215 (Feb. 18, 2025).",
            "details": (
                "Agencies listed in 44 U.S.C. § 3502(5) were historically excluded from EO 12866 OIRA review "
                "(1993–Feb. 2025). EO 14215 directed extension of EO 12866 review to independent regulatory agencies "
                "except Federal Reserve monetary policy. Read oira_exempt together with oira_posture and exemption_basis."
            ),
        },
        {
            "summary": "Treasury/IRS tax-rule OIRA status follows a three-era MOA timeline (2018, June 2023, July 2025).",
            "details": (
                "The April 11, 2018 MOA subjected significant tax rules (>= $100M non-revenue annual effect, "
                "interagency inconsistency, or novel legal/policy issues) to OIRA review. The June 9, 2023 MOA "
                "broadly exempted tax rules (2023–July 2025). In July 2025, Treasury and OMB rescinded the 2023 "
                "MOA and reinstated OIRA review for significant tax regulations meeting those triggers."
            ),
        },
        {
            "summary": "Portal URLs and exemption flags reflect a dated review snapshot.",
            "details": (
                "Individual notices can override default submission channels (for example joint interagency rules "
                "or emergency waivers). Always verify the ADDRESSES section of the Federal Register notice. "
                "Partial 5-month FCC ECFS archives (Aug–Dec 2026) are marked partial_withheld."
            ),
        },
    ],
}

RULEMAKING_POSTURE_RELATIONSHIPS = [
    {
        "id": f"urn:refspec:rel:{RULEMAKING_POSTURE}:agency_resource_iri:local:{ORG}",
        "source": {
            "dataset": RULEMAKING_POSTURE,
            "paths": [[{"field": "agency_resource_iri"}]],
            "when": {"field": "agency_registry_table", "equals": ORG},
        },
        "target": {"dataset": ORG, "paths": [[{"field": "resource_iri"}]]},
        "match": "equal",
        "cardinality": "many_to_one",
        "nulls": "reject",
        "scope": "same_release",
        "meaning": "Open the Federal Register agency record in agency-registry-organizations.",
        "resolution": "required",
    },
    {
        "id": f"urn:refspec:rel:{RULEMAKING_POSTURE}:agency_resource_iri:local:{COMPONENTS}",
        "source": {
            "dataset": RULEMAKING_POSTURE,
            "paths": [[{"field": "agency_resource_iri"}]],
            "when": {"field": "agency_registry_table", "equals": COMPONENTS},
        },
        "target": {"dataset": COMPONENTS, "paths": [[{"field": "resource_iri"}]]},
        "match": "equal",
        "cardinality": "many_to_one",
        "nulls": "reject",
        "scope": "same_release",
        "meaning": "Open the Federal Hierarchy component record (CISA) in agency-registry-components.",
        "resolution": "required",
    },
    {
        "id": f"urn:refspec:rel:{RULEMAKING_POSTURE}:agency_slug:local:{ORG}",
        "source": {"dataset": RULEMAKING_POSTURE, "paths": [[{"field": "agency_slug"}]]},
        "target": {"dataset": ORG, "paths": [[{"field": "slug"}]]},
        "match": "equal",
        "cardinality": "many_to_many",
        "nulls": "skip",
        "scope": "same_release",
        "meaning": "Join by Federal Register agency slug when present.",
        "resolution": "unresolved_allowed",
        "unresolvedReason": "scope_boundary",
    },
    {
        "id": f"urn:refspec:rel:{RULEMAKING_POSTURE}:parent_resource_iri:local:{ORG}",
        "source": {"dataset": RULEMAKING_POSTURE, "paths": [[{"field": "parent_resource_iri"}]]},
        "target": {"dataset": ORG, "paths": [[{"field": "resource_iri"}]]},
        "match": "equal",
        "cardinality": "many_to_one",
        "nulls": "skip",
        "scope": "same_release",
        "meaning": "Open the parent Federal Register department or agency.",
        "resolution": "unresolved_allowed",
        "unresolvedReason": "scope_boundary",
    },
]

_PORTAL_STRUCT = pa.struct(
    [
        pa.field("label", pa.string(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("doc_types", pa.string(), nullable=False),
        pa.field("note", pa.string(), nullable=False),
    ]
)

RULEMAKING_POSTURE_SCHEMAS = {
    RULEMAKING_POSTURE: pa.schema(
        [
            pa.field("posture_id", pa.string(), nullable=False),
            pa.field("agency_registry_table", pa.string(), nullable=False),
            pa.field("agency_resource_iri", pa.string(), nullable=False),
            pa.field("agency_slug", pa.string()),
            pa.field("parent_resource_iri", pa.string()),
            pa.field("agency_code", pa.string(), nullable=False),
            pa.field("regulations_gov_code", pa.string()),
            pa.field("org_name", pa.string(), nullable=False),
            pa.field("sub_office_name", pa.string()),
            pa.field("current_successor_iris", pa.list_(pa.string()), nullable=False),
            pa.field("search_aliases", pa.list_(pa.string()), nullable=False),
            pa.field("branch", pa.string(), nullable=False),
            pa.field("cabinet_domain", pa.string(), nullable=False),
            pa.field("collector_type", pa.string(), nullable=False),
            pa.field("indexed_status", pa.string(), nullable=False),
            pa.field("fdms_participant", pa.bool_(), nullable=False),
            pa.field("oira_exempt", pa.bool_(), nullable=False),
            pa.field("oira_posture", pa.string(), nullable=False),
            pa.field("cra_exempt", pa.bool_(), nullable=False),
            pa.field("submit_target_kind", pa.string(), nullable=False),
            pa.field("exemption_basis", pa.string()),
            pa.field("portal_url", pa.string()),
            pa.field("comment_email", pa.string()),
            pa.field("rin_prefixes", pa.list_(pa.string()), nullable=False),
            pa.field("docket_id_hints", pa.list_(pa.string()), nullable=False),
            pa.field("state_delegation_flag", pa.string()),
            pa.field("state_delegation_note", pa.string()),
            pa.field("morning_pi_parent_tag_only", pa.bool_(), nullable=False),
            pa.field("has_airworthiness_noise_toggle", pa.bool_(), nullable=False),
            pa.field("routine_noise_note", pa.string()),
            pa.field("sub_regulatory_portals", pa.list_(_PORTAL_STRUCT), nullable=False),
            pa.field("scope_note", pa.string(), nullable=False),
            pa.field("source_urls", pa.list_(pa.string()), nullable=False),
            pa.field("verified_as_of", pa.string(), nullable=False),
            pa.field("source_sha256", pa.string(), nullable=False),
        ]
    ),
}


def rulemaking_posture_tables(
    path: Path | None = None,
    *,
    organizations: Sequence[Mapping[str, Any]] | None = None,
    components: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, pa.Table]:
    """Build the validated agency-rulemaking-posture Arrow table."""
    _, rows = read_rulemaking_posture(path, organizations=organizations, components=components)
    return {
        RULEMAKING_POSTURE: pa.Table.from_pylist(rows, schema=RULEMAKING_POSTURE_SCHEMAS[RULEMAKING_POSTURE]),
    }
