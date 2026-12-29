"""Build the DDK court and nature-of-suit tables and describe their catalog entries."""

from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa

from refspec.civic.courts import read_courtlistener_courts, read_nature_of_suit_authorities
from refspec.registry.courtlistener_codes import COURTLISTENER_JURISDICTIONS_GAPS, COURTLISTENER_JURISDICTIONS_URL
from refspec.registry.nature_of_suit_codes import NATURE_OF_SUIT_CODE_DESCRIPTIONS_URL

COURTS = "courtlistener-courts"
AUTHORITIES = "nature-of-suit-authorities"
COURT_ID = "urn:ddk:judicial:concept:courtlistener-court-id"


@dataclass(frozen=True)
class Table:
    title: str
    description: str
    row: str
    technical_notes: str
    keys: str


COURTS_NOS_TABLES = {
    COURTS: Table(
        title="CourtListener courts",
        description="Find courts by the name, jurisdiction type, and abbreviation CourtListener publishes.",
        row="One court or jurisdiction in the pinned CourtListener snapshot.",
        technical_notes="Court IDs are case-sensitive CourtListener abbreviations. Unknown dates are empty.",
        keys="court_id",
    ),
    AUTHORITIES: Table(
        title="Authorities cited by nature-of-suit code",
        description="Find U.S. Code sections, public laws, and Statutes at Large pages explicitly cited on JS-044.",
        row="One distinct citation per nature-of-suit code, authority type, and source field.",
        technical_notes="The shared citation grammar scans all 93 codes. The U.S. Code section oracle checks each "
        "matched section and both endpoints of explicit ranges. Only the first occurrence per field is kept.",
        keys="nos_code authority_type canonical_ref source_field",
    ),
}

COURTS_NOS_DERIVED_TABLES = frozenset({AUTHORITIES})
COURTS_NOS_LINKING_TABLES = frozenset({AUTHORITIES})

COURTS_NOS_LOOKUPS = [
    {"dataset": dataset, "fields": fields.split(), "cardinality": "one-to-many"}
    for dataset, fields in (
        (COURTS, "court_id"),
        (COURTS, "jurisdiction_type"),
        (AUTHORITIES, "nos_code"),
        (AUTHORITIES, "usc_title usc_section"),
        (AUTHORITIES, "public_law"),
    )
]

COURTS_NOS_CONCEPTS = {
    (COURTS, "court_id"): COURT_ID,
    (COURTS, "jurisdiction_type"): "urn:refspec:concept:courtlistener-jurisdiction-type",
    (AUTHORITIES, "nos_code"): "urn:refspec:concept:nature-of-suit-code",
    (AUTHORITIES, "usc_title"): "urn:refspec:concept:usc-citation-title",
    (AUTHORITIES, "usc_section"): "urn:refspec:concept:usc-citation-section",
    (AUTHORITIES, "usc_section_end"): "urn:refspec:concept:usc-citation-section",
    (AUTHORITIES, "public_law"): "urn:ddk:legislative:concept:public-law",
}
# Classify by table and column so laws.law can use the same concept as an identifier.
COURTS_NOS_ATTRIBUTE_CONCEPTS = set(COURTS_NOS_CONCEPTS) - {(COURTS, "court_id")}

COURTS_NOS_COLUMNS = {
    COURTS: {
        "court_id": "Case-sensitive abbreviation CourtListener uses to identify the court.",
        "name": "Court or jurisdiction name as published by CourtListener.",
        "jurisdiction_type": "CourtListener jurisdiction type as published. A blank cell is recorded as null.",
        "jurisdiction_type_is_malformed": "True when a populated cell falls outside the 20 jurisdiction types.",
        "citation_abbreviation": "CourtListener's abbreviation for citing the court, when supplied.",
        "start_date": "Published date the court came into existence, in YYYY-MM-DD format. Unknown dates are null.",
        "end_date": "Published date the court was abolished, in YYYY-MM-DD format. Unknown dates are null.",
        "in_use": "Whether CourtListener marks the court as in use on its platform.",
        "modified_at": "Last modification timestamp as published by CourtListener.",
        "source_ordinal": "Zero-based row position in the pinned HTML table, excluding the header.",
        "source_sha256": "SHA-256 digest of the pinned CourtListener HTML snapshot.",
        "resource_url": "CourtListener search address scoped to this court ID.",
    },
    AUTHORITIES: {
        "nos_code": "Three-digit nature-of-suit code assigned on JS-044.",
        "nos_title": "Published title of the nature-of-suit code, with wrapped lines joined.",
        "authority_type": "Citation family. Values are usc_section, usc_range, public_law, and statute_at_large.",
        "canonical_ref": "Normalized citation within its authority type, such as 31:3729(a), 15:12-27, 94-455, or 46-Stat-21.",
        "usc_title": "U.S. Code title number when the citation is to the Code.",
        "usc_section": "Verified U.S. Code section number, or the first section of a cited range.",
        "usc_section_end": "Verified last U.S. Code section of an explicit range.",
        "pinpoint": "Subsection suffix on the first or only section, such as (a) or (e)(3).",
        "public_law": "Public law number in Congress-number form, such as 94-455.",
        "statute_volume": "Volume number for a Statutes at Large citation.",
        "statute_page": "Page number for a Statutes at Large citation.",
        "open_ended": "True when the cited section starts an unresolved reference such as et seq.",
        "parser_refusal": "Reason the citation grammar left part of a recognized citation unresolved, when applicable.",
        "oracle_verdict": "Section-existence verdict for the cited U.S. Code section or range endpoints. Null for other citation types.",
        "source_field": "JS-044 field containing the citation, either title or description.",
        "source_text": "Exact citation substring of the parsed field, with wrapped lines joined by the source reader.",
        "char_start": "Zero-based inclusive character offset within the parsed source field.",
        "char_end": "Zero-based exclusive character offset within the parsed source field.",
        "source_sha256": "SHA-256 digest of the pinned JS-044 layout text.",
    },
}

COURTS_NOS_PUBLISHERS = {
    COURTS: [
        {
            "name": "Free Law Project (CourtListener)",
            "url": COURTLISTENER_JURISDICTIONS_URL,
        }
    ],
    AUTHORITIES: [
        {
            "name": "Administrative Office of the U.S. Courts",
            "url": NATURE_OF_SUIT_CODE_DESCRIPTIONS_URL,
        },
        {"name": "RefSpec", "url": "https://ref.formspec.org"},
    ],
}

COURTS_NOS_TERMS = {
    COURTS: [
        {
            "label": "Free Law Project has not stated reuse terms for this CourtListener snapshot.",
            "scope": "data",
            "url": COURTLISTENER_JURISDICTIONS_URL,
        },
    ],
    AUTHORITIES: [
        {
            "label": "Administrative Office of the U.S. Courts source text (public domain under 17 U.S.C. § 105)",
            "scope": "data",
            "url": "https://www.law.cornell.edu/uscode/text/17/105",
        },
        {
            "label": "RefSpec citation extraction (CC BY 4.0)",
            "scope": "derivedView",
            "url": "https://creativecommons.org/licenses/by/4.0/",
        },
    ],
}

COURTS_NOS_UNKNOWNS = {
    COURTS: [
        {
            "fact": "Reuse terms for the CourtListener jurisdictions snapshot",
            "reason": "Free Law Project does not explicitly state reuse terms for this snapshot. "
            "RefSpec records rightsStatus='notStated'.",
        },
    ],
}

COURTLISTENER_GAP_SUMMARIES = {
    "officialCourtIdentifierUnavailable": "CourtListener supplies its own court identifiers.",
    "opinionTypeListUnavailable": "Opinion type and status codes are unavailable here.",
    "volatileWholePagePin": "Counts and modification times reflect one capture.",
    "malformedJurisdictionCellsObserved": "Some jurisdiction types are missing or malformed.",
}

# Each list fits the catalog's discovery cautions for the named dataset.
COURTS_NOS_CAUTIONS: dict[str, list[dict[str, str]]] = {
    COURTS: [
        *(
            {"summary": COURTLISTENER_GAP_SUMMARIES[gap["kind"]], "details": gap["reason"]}
            for gap in COURTLISTENER_JURISDICTIONS_GAPS
        ),
        {
            "summary": "Parent court information is unavailable.",
            "details": "The Available Jurisdictions table has no parent-court column.",
        },
    ],
    AUTHORITIES: [
        {
            "summary": "This table covers explicit citations recognized by the shared grammar.",
            "details": "The grammar leaves out the continuation '& 3602' after 42 U.S.C. § 3601 in code 443, "
            "colon shorthand such as 29:621:634, 42:2000E, and 5:4303 in code 442, the bare '(405(g))' "
            "in code 863, and '50 STAT 551' in code 690. Act names alone yield no section links.",
        },
        {
            "summary": "An open-ended citation identifies its starting section.",
            "details": "The table preserves the printed qualifiers in code 330 ('45 U.S.C. § 51, et. seq.') and "
            "code 448 ('20 U.S.C. § 1681 et seq.'). Section checks establish existence for the starting section "
            "and for both endpoints of explicit ranges.",
        },
    ],
}

COURTS_NOS_RELATIONSHIPS = [
    {
        "id": f"urn:refspec:rel:{AUTHORITIES}:{source_fields.replace(' ', '-')}:local:{target}",
        "source": {"dataset": AUTHORITIES, "paths": [[{"field": field}] for field in source_fields.split()]},
        "target": {"dataset": target, "paths": [[{"field": field}] for field in target_fields.split()]},
        "match": "equal",
        "cardinality": "many_to_one",
        "nulls": "skip",
        "scope": "same_release",
        "meaning": meaning,
        "resolution": "unresolved_allowed",
        "unresolvedReason": "scope_boundary",
    }
    for source_fields, target, target_fields, meaning in (
        ("usc_title usc_section", "usc-section-names", "title section", "Open the cited U.S. Code section."),
        ("public_law", "laws", "law", "Open the cited public law."),
    )
]

COURTS_NOS_SCHEMAS = {
    COURTS: pa.schema(
        [
            pa.field("court_id", pa.string(), nullable=False),
            pa.field("name", pa.string(), nullable=False),
            pa.field("jurisdiction_type", pa.string()),
            pa.field("jurisdiction_type_is_malformed", pa.bool_(), nullable=False),
            pa.field("citation_abbreviation", pa.string()),
            pa.field("start_date", pa.string()),
            pa.field("end_date", pa.string()),
            pa.field("in_use", pa.bool_(), nullable=False),
            pa.field("modified_at", pa.string()),
            pa.field("source_ordinal", pa.int32(), nullable=False),
            pa.field("source_sha256", pa.string(), nullable=False),
            pa.field("resource_url", pa.string(), nullable=False),
        ]
    ),
    AUTHORITIES: pa.schema(
        [
            pa.field("nos_code", pa.string(), nullable=False),
            pa.field("nos_title", pa.string(), nullable=False),
            pa.field("authority_type", pa.string(), nullable=False),
            pa.field("canonical_ref", pa.string(), nullable=False),
            pa.field("usc_title", pa.int32()),
            pa.field("usc_section", pa.string()),
            pa.field("usc_section_end", pa.string()),
            pa.field("pinpoint", pa.string()),
            pa.field("public_law", pa.string()),
            pa.field("statute_volume", pa.int32()),
            pa.field("statute_page", pa.int32()),
            pa.field("open_ended", pa.bool_(), nullable=False),
            pa.field("parser_refusal", pa.string()),
            pa.field("oracle_verdict", pa.string()),
            pa.field("source_field", pa.string(), nullable=False),
            pa.field("source_text", pa.string(), nullable=False),
            pa.field("char_start", pa.int32(), nullable=False),
            pa.field("char_end", pa.int32(), nullable=False),
            pa.field("source_sha256", pa.string(), nullable=False),
        ]
    ),
}


def courts_nos_tables(sources_dir: Path | None = None) -> dict[str, pa.Table]:
    """Build both tables, refusing missing or changed pinned sources."""
    return {
        COURTS: pa.Table.from_pylist(read_courtlistener_courts(sources_dir), schema=COURTS_NOS_SCHEMAS[COURTS]),
        AUTHORITIES: pa.Table.from_pylist(read_nature_of_suit_authorities(), schema=COURTS_NOS_SCHEMAS[AUTHORITIES]),
    }
