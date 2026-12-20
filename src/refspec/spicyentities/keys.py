"""Canonical cross-product typed identifier parsers, formatters, and ODCS definitions.

Shared Python keys for SpicyEntities, SpicyCongress, and SpicyGov:
- Canonical entities: `PersonKey` (`person:<slug/uuid>`), `OrganizationKey` (`org:<slug/uuid>`) and `GovernmentUnitKey`
- Legislative measures & votes: `CongressBillKey` (`119-hr-1`), `RollCallKey` (`119-house-2-99`),
  `BioguideKey` (`P000197`), `GovInfoPackageKey` (`BILLS-119hr1ih`),
  `SenateNominationIdKey` (`117-pn-1783`)
- Regulatory actions: `RinKey` (`0970-AD30`), `DocketKey` / `RegulatoryDocketKey` (`ACF-2026-0595`),
  `RegulatoryDocumentKey`, `RegulatoryCommentKey`, `FederalRegisterDocKey` (`2026-16134`)
- Campaign finance, lobbying, procurement, corporate, healthcare & judicial registries:
  `FecCandidateKey`, `FecCommitteeKey`, `LdaLobbyistIdKey`, `UeiKey`, `EinKey`, `SecCikKey`,
  `NpiKey`, `FjcJudgeKey`, `CourtListenerDocketIdKey`, `CourtListenerPersonIdKey`, `ScdbJusticeIdKey`
- U.S. civic geography & election divisions:
  `StateAbbrKey`, `StateFipsKey`, `CountyFips2020Key`, `CountyFips2022Key`, `CtTownFipsKey`,
  `Cd118Key`, `Cd119Key`, `Cd120Key`, `SlduKey`, `SldlKey`, `CensusCogIdKey`, `Zcta5Key`, `OcdDivisionIdKey`
- congressional-tech witness appearances: `WitnessAppearanceKey` (`df92b930964b5e43`)
- Cross-stack bridges: `RegulatoryLegislativeBridgeKey` (`ACF-2026-0595:119-hr-1:statutory_authority`)

Registry keys reuse maintained validators and regulatory IRI minters. Patterns and
concept URNs come from the packaged JSON definitions, which stay the single source
shared with SpicyGov and SpicyCongress; a Python key that accepts more than its JSON
pattern (GovInfo FR issue packages) says so beside the extra pattern. Entity keys
validate identifiers; they never mint one from a display name — ID issuance is
population policy and lives with the entity catalog, not here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Literal, Self

from spicy_docs.interpretation.iri_minting import (
    _publication_day,
    is_a_refused_federal_register_collision,
    mint_federal_register_document_iri,
    mint_regulations_gov_docket_iri,
    mint_rin_iri,
)

from refspec.registry.census_geo_codes import (
    CENSUS_GEOID_GUIDANCE_URL,
    CENSUS_TIGER_GEOGRAPHY_AUTHORITY_URI,
)
from refspec.registry.govinfo_shapes import (
    GovInfoBodySourceError,
    collection_of,
    known_collections,
    parse_package_id,
)
from refspec.registry.identifier_shapes import (
    _DASHES,
    fr_document_form,
    is_federal_register_document_number,
    normalize_docket_reference,
    normalize_regsgov_identifier,
    normalize_rin,
)
from refspec.spicyentities.definitions import (
    definition_concept_urn,
    load_all_definitions,
)

__all__ = [
    "AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE",
    "BILL_DEFINITION",
    "BIOGUIDE_DEFINITION",
    "BIOGUIDE_PATTERN",
    "CANONICAL_BILL_DEFINITION",
    "CANONICAL_BILL_PATTERN",
    "CD_118_PATTERN",
    "CD_119_PATTERN",
    "CD_120_PATTERN",
    "CENSUS_COG_ID_PATTERN",
    "CENSUS_GEOID_GUIDANCE_URL",
    "CENSUS_STATE_ABBR_TO_FIPS",
    "CENSUS_STATE_FIPS_TO_ABBR",
    "CENSUS_TIGER_GEOGRAPHY_AUTHORITY_URI",
    "CFR_REFERENCE_PATTERN",
    "CONCEPT_BILL_ID",
    "CONCEPT_BIOGUIDE_ID",
    "CONCEPT_CD_118",
    "CONCEPT_CD_119",
    "CONCEPT_CD_120",
    "CONCEPT_CENSUS_COG_ID",
    "CONCEPT_CFR_REFERENCE",
    "CONCEPT_COMMITTEE_CODE",
    "CONCEPT_COUNTY_FIPS_2020",
    "CONCEPT_COUNTY_FIPS_2022",
    "CONCEPT_COURTLISTENER_CLUSTER_ID",
    "CONCEPT_COURTLISTENER_COURT_ID",
    "CONCEPT_COURTLISTENER_DOCKET_ID",
    "CONCEPT_COURTLISTENER_PERSON_ID",
    "CONCEPT_CT_TOWN_FIPS",
    "CONCEPT_EIN",
    "CONCEPT_EVENT_ID",
    "CONCEPT_FEC_CANDIDATE_ID",
    "CONCEPT_FEC_COMMITTEE_ID",
    "CONCEPT_FEDERAL_REGISTER_DOC",
    "CONCEPT_FJC_NID",
    "CONCEPT_GOVINFO_PACKAGE_ID",
    "CONCEPT_GOV_UNIT_ID",
    "CONCEPT_LDA_CLIENT_ID",
    "CONCEPT_LDA_LOBBYIST_ID",
    "CONCEPT_LDA_REGISTRANT_ID",
    "CONCEPT_NPI",
    "CONCEPT_OCD_DIVISION_ID",
    "CONCEPT_ORG_ID",
    "CONCEPT_PERSON_ID",
    "CONCEPT_PUBLISHER_DATE_TEXT",
    "CONCEPT_REGULATORY_AGENCY_CODE",
    "CONCEPT_REGULATORY_COMMENT_ID",
    "CONCEPT_REGULATORY_DOCKET_ID",
    "CONCEPT_REGULATORY_DOCUMENT_ID",
    "CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE",
    "CONCEPT_RIN",
    "CONCEPT_ROLL_CALL_ID",
    "CONCEPT_RULEMAKING_ID",
    "CONCEPT_SCDB_JUSTICE_ID",
    "CONCEPT_SEC_CIK",
    "CONCEPT_SENATE_NOMINATION_ID",
    "CONCEPT_SLDL",
    "CONCEPT_SLDU",
    "CONCEPT_STATE_ABBR",
    "CONCEPT_STATE_FIPS",
    "CONCEPT_UEI",
    "CONCEPT_WITNESS_KEY",
    "CONCEPT_ZCTA5",
    "COUNTY_FIPS_2020_PATTERN",
    "COUNTY_FIPS_2022_PATTERN",
    "COURTLISTENER_CLUSTER_ID_PATTERN",
    "COURTLISTENER_COURT_ID_PATTERN",
    "COURTLISTENER_DOCKET_ID_PATTERN",
    "COURTLISTENER_PERSON_ID_PATTERN",
    "CT_LEGACY_COUNTY_FIPS",
    "CT_PLANNING_REGION_FIPS",
    "CT_TOWN_FIPS_PATTERN",
    "EAVS_STATE_ABBRS",
    "EIN_PATTERN",
    "FEC_CANDIDATE_DEFINITION",
    "FEC_CANDIDATE_PATTERN",
    "FEC_COMMITTEE_DEFINITION",
    "FEC_COMMITTEE_PATTERN",
    "FEDERAL_REGISTER_DOC_DEFINITION",
    "FEDERAL_REGISTER_DOC_PATTERN",
    "FJC_NID_PATTERN",
    "GOVINFO_ISSUE_PACKAGE_PATTERN",
    "GOVINFO_PACKAGE_DEFINITION",
    "GOVINFO_PACKAGE_PATTERN",
    "GOV_UNIT_ID_DEFINITION",
    "GOV_UNIT_ID_PATTERN",
    "HOUSE_COMMITTEE_CODE_PATTERN",
    "HOUSE_EVENT_ID_PATTERN",
    "INVERTED_BILL_DEFINITION",
    "INVERTED_BILL_PATTERN",
    "LDA_CLIENT_ID_PATTERN",
    "LDA_LOBBYIST_ID_PATTERN",
    "LDA_REGISTRANT_ID_PATTERN",
    "NONVOTING_CONGRESSIONAL_STATE_FIPS",
    "NPI_PATTERN",
    "OCD_DIVISION_ID_PATTERN",
    "ORG_ID_DEFINITION",
    "ORG_ID_PATTERN",
    "PERSON_ID_DEFINITION",
    "PERSON_ID_PATTERN",
    "PUBLISHER_DATE_TEXT_PATTERN",
    "REGULATORY_AGENCY_CODE_PATTERN",
    "REGULATORY_COMMENT_DEFINITION",
    "REGULATORY_COMMENT_PATTERN",
    "REGULATORY_DOCKET_DEFINITION",
    "REGULATORY_DOCKET_PATTERN",
    "REGULATORY_DOCUMENT_DEFINITION",
    "REGULATORY_DOCUMENT_PATTERN",
    "REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION",
    "RIN_DEFINITION",
    "RIN_PATTERN",
    "ROLL_CALL_DEFINITION",
    "ROLL_CALL_PATTERN",
    "RULEMAKING_ID_PATTERN",
    "SAM_STRICT_UEI_PATTERN",
    "SCDB_JUSTICE_ID_PATTERN",
    "SEC_CIK_PATTERN",
    "SENATE_NOMINATION_ID_PATTERN",
    "SLDL_PATTERN",
    "SLDU_PATTERN",
    "STATE_ABBR_PATTERN",
    "STATE_FIPS_PATTERN",
    "UEI_DEFINITION",
    "UEI_PATTERN",
    "URI_PREFIX_BILL",
    "URI_PREFIX_EIN",
    "URI_PREFIX_FEC_CANDIDATE",
    "URI_PREFIX_FEC_COMMITTEE",
    "URI_PREFIX_FEDERAL_REGISTER_DOC",
    "URI_PREFIX_FJC_JUDGE",
    "URI_PREFIX_GPO_PACKAGE",
    "URI_PREFIX_MEMBER",
    "URI_PREFIX_NPI",
    "URI_PREFIX_ORG",
    "URI_PREFIX_PERSON",
    "URI_PREFIX_REGULATORY_LEGISLATIVE_BRIDGE",
    "URI_PREFIX_RIN",
    "URI_PREFIX_ROLL_CALL",
    "URI_PREFIX_SEC_CIK",
    "URI_PREFIX_SPICYGOV_COMMENT",
    "URI_PREFIX_SPICYGOV_DOCKET",
    "URI_PREFIX_SPICYGOV_DOCUMENT",
    "URI_PREFIX_UEI",
    "USPS_MILITARY_STATE_ABBRS",
    "VALID_BILL_TYPES",
    "VALID_CHAMBERS",
    "VALID_STATE_ABBRS",
    "WIKIDATA_BIOGUIDE_ID",
    "WITNESS_KEY_PATTERN",
    "ZCTA5_PATTERN",
    "BillKey",
    "BioguideKey",
    "Cd118Key",
    "Cd119Key",
    "Cd120Key",
    "CensusCogIdKey",
    "CongressBillKey",
    "CountyFips2020Key",
    "CountyFips2022Key",
    "CourtListenerDocketIdKey",
    "CourtListenerPersonIdKey",
    "CtTownFipsKey",
    "DocketKey",
    "EinKey",
    "FecCandidateKey",
    "FecCommitteeKey",
    "FederalRegisterDocKey",
    "FjcJudgeKey",
    "GovInfoPackageKey",
    "GovernmentUnitKey",
    "KeyErrorDiagnostic",
    "LdaLobbyistIdKey",
    "NpiKey",
    "OcdDivisionIdKey",
    "OrganizationKey",
    "PersonKey",
    "RegulatoryCommentKey",
    "RegulatoryDocketKey",
    "RegulatoryDocumentKey",
    "RegulatoryLegislativeBridgeKey",
    "RinKey",
    "RollCallKey",
    "ScdbJusticeIdKey",
    "SecCikKey",
    "SenateNominationIdKey",
    "SldlKey",
    "SlduKey",
    "StateAbbrKey",
    "StateFipsKey",
    "UeiKey",
    "WitnessAppearanceKey",
    "Zcta5Key",
]

_DEFINITIONS = load_all_definitions()


def _pattern(name: str) -> str:
    """Read a definition's canonical regex pattern from its packaged JSON."""
    return _DEFINITIONS[name]["logicalTypeOptions"]["pattern"]


# Standard ODCS shared property definition objects for canonical keys
PERSON_ID_DEFINITION = _DEFINITIONS["person-id"]
ORG_ID_DEFINITION = _DEFINITIONS["org-id"]
GOV_UNIT_ID_DEFINITION = _DEFINITIONS["gov-unit-id"]
BILL_DEFINITION = _DEFINITIONS["bill-id"]
CANONICAL_BILL_DEFINITION = BILL_DEFINITION
ROLL_CALL_DEFINITION = _DEFINITIONS["roll-call-id"]
BIOGUIDE_DEFINITION = _DEFINITIONS["bioguide-id"]
GOVINFO_PACKAGE_DEFINITION = _DEFINITIONS["govinfo-package-id"]
RIN_DEFINITION = _DEFINITIONS["rin"]
FEDERAL_REGISTER_DOC_DEFINITION = _DEFINITIONS["federal-register-document-number"]
FEC_CANDIDATE_DEFINITION = _DEFINITIONS["fec-candidate-id"]
FEC_COMMITTEE_DEFINITION = _DEFINITIONS["fec-committee-id"]
UEI_DEFINITION = _DEFINITIONS["uei"]
REGULATORY_DOCKET_DEFINITION = _DEFINITIONS["regulations-gov-docket-id"]
REGULATORY_DOCUMENT_DEFINITION = _DEFINITIONS["regulations-gov-document-id"]
REGULATORY_COMMENT_DEFINITION = _DEFINITIONS["regulations-gov-comment-id"]

# Canonical regex patterns, read from spicyentities/definitions/*.json
# (DataFusion & JSON Schema safe); the JSONs stay the single source.
PERSON_ID_PATTERN = _pattern("person-id")
ORG_ID_PATTERN = _pattern("org-id")
GOV_UNIT_ID_PATTERN = _pattern("gov-unit-id")
CANONICAL_BILL_PATTERN = _pattern("bill-id")
ROLL_CALL_PATTERN = _pattern("roll-call-id")
BIOGUIDE_PATTERN = _pattern("bioguide-id")
HOUSE_COMMITTEE_CODE_PATTERN = _pattern("house-committee-code")
HOUSE_EVENT_ID_PATTERN = _pattern("house-event-id")
GOVINFO_PACKAGE_PATTERN = _pattern("govinfo-package-id")
RIN_PATTERN = _pattern("rin")
RULEMAKING_ID_PATTERN = _pattern("rulemaking-id")
CFR_REFERENCE_PATTERN = _pattern("cfr-reference")
FEDERAL_REGISTER_DOC_PATTERN = _pattern("federal-register-document-number")
REGULATORY_AGENCY_CODE_PATTERN = _pattern("regulations-gov-agency-code")
REGULATORY_DOCKET_PATTERN = _pattern("regulations-gov-docket-id")
REGULATORY_DOCUMENT_PATTERN = _pattern("regulations-gov-document-id")
REGULATORY_COMMENT_PATTERN = _pattern("regulations-gov-comment-id")
FEC_CANDIDATE_PATTERN = _pattern("fec-candidate-id")
FEC_COMMITTEE_PATTERN = _pattern("fec-committee-id")
LDA_CLIENT_ID_PATTERN = _pattern("lda-client-id")
LDA_LOBBYIST_ID_PATTERN = _pattern("lda-lobbyist-id")
LDA_REGISTRANT_ID_PATTERN = _pattern("lda-registrant-id")
UEI_PATTERN = _pattern("uei")
EIN_PATTERN = _pattern("ein")
NPI_PATTERN = _pattern("npi")
SEC_CIK_PATTERN = _pattern("sec-cik")
FJC_NID_PATTERN = _pattern("fjc-nid")
COURTLISTENER_CLUSTER_ID_PATTERN = _pattern("courtlistener-cluster-id")
COURTLISTENER_COURT_ID_PATTERN = _pattern("courtlistener-court-id")
COURTLISTENER_DOCKET_ID_PATTERN = _pattern("courtlistener-docket-id")
COURTLISTENER_PERSON_ID_PATTERN = _pattern("courtlistener-person-id")
SCDB_JUSTICE_ID_PATTERN = _pattern("scdb-justice-id")
SENATE_NOMINATION_ID_PATTERN = _pattern("senate-nomination-id")
PUBLISHER_DATE_TEXT_PATTERN = _pattern("publisher-date-text")
WITNESS_KEY_PATTERN = _pattern("ct-witness-appearance-key")
STATE_ABBR_PATTERN = _pattern("state-abbr")
STATE_FIPS_PATTERN = _pattern("state-fips")
COUNTY_FIPS_2020_PATTERN = _pattern("county-fips-2020")
COUNTY_FIPS_2022_PATTERN = _pattern("county-fips-2022")
CT_TOWN_FIPS_PATTERN = _pattern("ct-town-fips")
CD_118_PATTERN = _pattern("cd-118")
CD_119_PATTERN = _pattern("cd-119")
CD_120_PATTERN = _pattern("cd-120")
CENSUS_COG_ID_PATTERN = _pattern("census-cog-id")
SLDL_PATTERN = _pattern("sldl")
SLDU_PATTERN = _pattern("sldu")
ZCTA5_PATTERN = _pattern("zcta5")
OCD_DIVISION_ID_PATTERN = _pattern("ocd-division-id")

# Patterns with no packaged JSON definition. The legacy inverted bill form is
# Python-only. The GovInfo Python key is deliberately WIDER than the pinned
# JSON pattern: besides FR issue packages, the collection grammars accept
# canonical IDs the schema pattern rejects (compound prefixes such as
# GPO-CDOC-119sdoc3, uppercase suffixes such as BUDGET-2027-APP and
# CPRT-118HPRT57104, and 2-letter FR issue prefixes) —
# `test_govinfo_python_key_wider_than_json_pattern` pins the exact sets, and
# SQL/JSON-Schema consumers must treat the JSON pattern as the narrower gate.
# The strict SAM form restates
# `refspec.registry.uei_cage_identifiers.validate_uei_syntax`
# (12 uppercase alphanumerics excluding I and O) for SQL/JSON-Schema consumers.
INVERTED_BILL_PATTERN = r"^(hr|s|hjres|sjres|hconres|sconres|hres|sres)[0-9]+-[0-9]+$"
GOVINFO_ISSUE_PACKAGE_PATTERN = r"^FR-[0-9]{4}-[0-9]{2}-[0-9]{2}$"
SAM_STRICT_UEI_PATTERN = r"^[A-HJ-NP-Z0-9]{12}$"

_UUID_SLUG_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_COURTLISTENER_DOCKET_ID_RE = re.compile(COURTLISTENER_DOCKET_ID_PATTERN)
_STATE_ABBR_RE = re.compile(STATE_ABBR_PATTERN)
_STATE_FIPS_RE = re.compile(STATE_FIPS_PATTERN)
_COUNTY_FIPS_2020_RE = re.compile(COUNTY_FIPS_2020_PATTERN)
_COUNTY_FIPS_2022_RE = re.compile(COUNTY_FIPS_2022_PATTERN)
_CT_TOWN_FIPS_RE = re.compile(CT_TOWN_FIPS_PATTERN)
_CD_118_RE = re.compile(CD_118_PATTERN)
_CD_119_RE = re.compile(CD_119_PATTERN)
_CD_120_RE = re.compile(CD_120_PATTERN)
_CENSUS_COG_ID_RE = re.compile(CENSUS_COG_ID_PATTERN)
_ZCTA5_RE = re.compile(ZCTA5_PATTERN)
_OCD_DIVISION_ID_RE = re.compile(OCD_DIVISION_ID_PATTERN)

# Concept URNs, read from the packaged definitions, and external authority links
WIKIDATA_BIOGUIDE_ID = "https://www.wikidata.org/entity/P1157"


def _concept(name: str) -> str:
    urn = definition_concept_urn(_DEFINITIONS[name])
    if urn is None:
        raise ValueError(f"Definition {name!r} declares no ddk concept URN")
    return urn


CONCEPT_PERSON_ID = _concept("person-id")
CONCEPT_ORG_ID = _concept("org-id")
CONCEPT_GOV_UNIT_ID = _concept("gov-unit-id")
CONCEPT_UEI = _concept("uei")
CONCEPT_EIN = _concept("ein")
CONCEPT_SEC_CIK = _concept("sec-cik")
CONCEPT_NPI = _concept("npi")
CONCEPT_FJC_NID = _concept("fjc-nid")
CONCEPT_COURTLISTENER_CLUSTER_ID = _concept("courtlistener-cluster-id")
CONCEPT_COURTLISTENER_COURT_ID = _concept("courtlistener-court-id")
CONCEPT_COURTLISTENER_DOCKET_ID = _concept("courtlistener-docket-id")
CONCEPT_COURTLISTENER_PERSON_ID = _concept("courtlistener-person-id")
CONCEPT_SCDB_JUSTICE_ID = _concept("scdb-justice-id")
CONCEPT_SENATE_NOMINATION_ID = _concept("senate-nomination-id")
CONCEPT_WITNESS_KEY = _concept("ct-witness-appearance-key")
CONCEPT_STATE_ABBR = _concept("state-abbr")
CONCEPT_STATE_FIPS = _concept("state-fips")
CONCEPT_COUNTY_FIPS_2020 = _concept("county-fips-2020")
CONCEPT_COUNTY_FIPS_2022 = _concept("county-fips-2022")
CONCEPT_CT_TOWN_FIPS = _concept("ct-town-fips")
CONCEPT_CD_118 = _concept("cd-118")
CONCEPT_CD_119 = _concept("cd-119")
CONCEPT_CD_120 = _concept("cd-120")
CONCEPT_CENSUS_COG_ID = _concept("census-cog-id")
CONCEPT_SLDL = _concept("sldl")
CONCEPT_SLDU = _concept("sldu")
CONCEPT_ZCTA5 = _concept("zcta5")
CONCEPT_OCD_DIVISION_ID = _concept("ocd-division-id")
CONCEPT_BILL_ID = _concept("bill-id")
CONCEPT_ROLL_CALL_ID = _concept("roll-call-id")
CONCEPT_BIOGUIDE_ID = _concept("bioguide-id")
CONCEPT_COMMITTEE_CODE = _concept("house-committee-code")
CONCEPT_EVENT_ID = _concept("house-event-id")
CONCEPT_GOVINFO_PACKAGE_ID = _concept("govinfo-package-id")
CONCEPT_FEC_CANDIDATE_ID = _concept("fec-candidate-id")
CONCEPT_FEC_COMMITTEE_ID = _concept("fec-committee-id")
CONCEPT_LDA_CLIENT_ID = _concept("lda-client-id")
CONCEPT_LDA_LOBBYIST_ID = _concept("lda-lobbyist-id")
CONCEPT_LDA_REGISTRANT_ID = _concept("lda-registrant-id")
CONCEPT_RIN = _concept("rin")
CONCEPT_RULEMAKING_ID = _concept("rulemaking-id")
CONCEPT_CFR_REFERENCE = _concept("cfr-reference")
CONCEPT_FEDERAL_REGISTER_DOC = _concept("federal-register-document-number")
CONCEPT_REGULATORY_AGENCY_CODE = _concept("regulations-gov-agency-code")
CONCEPT_REGULATORY_DOCKET_ID = _concept("regulations-gov-docket-id")
CONCEPT_REGULATORY_DOCUMENT_ID = _concept("regulations-gov-document-id")
CONCEPT_REGULATORY_COMMENT_ID = _concept("regulations-gov-comment-id")
CONCEPT_PUBLISHER_DATE_TEXT = _concept("publisher-date-text")
# No packaged JSON exists for the bridge concept; it stays Python-declared.
CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE = "urn:ddk:bridge:concept:regulatory-legislative"

# Formal URI namespace prefixes. One canonical namespace per identifier:
# UEI and NPI adopt the namespaces of RefSpec's sealed entity registry release
# (`refspec.registry.entity_registry_release`); the earlier `urn:sam:uei:` and
# `urn:cms:npi:` spellings are accepted on parse as aliases only.
URI_PREFIX_PERSON = "urn:spicyentities:person:"
URI_PREFIX_ORG = "urn:spicyentities:org:"
URI_PREFIX_BILL = "urn:congress:bill:"
URI_PREFIX_ROLL_CALL = "urn:congress:rollcall:"
URI_PREFIX_MEMBER = "urn:congress:member:bioguide:"
URI_PREFIX_GPO_PACKAGE = "urn:gpo:package:"
URI_PREFIX_RIN = "urn:regulatory:rin:"
URI_PREFIX_FEDERAL_REGISTER_DOC = "urn:federalregister:document:"
URI_PREFIX_FEC_CANDIDATE = "urn:fec:candidate:"
URI_PREFIX_FEC_COMMITTEE = "urn:fec:committee:"
URI_PREFIX_UEI = "urn:ref:sam-entity:uei:"
URI_PREFIX_EIN = "urn:irs:ein:"
URI_PREFIX_SEC_CIK = "urn:sec:cik:"
URI_PREFIX_NPI = "urn:ref:nppes-provider:"
URI_PREFIX_FJC_JUDGE = "urn:fjc:judge:"
URI_PREFIX_SPICYGOV_DOCKET = "urn:spicygov:docket:"
URI_PREFIX_SPICYGOV_DOCUMENT = "urn:spicygov:document:"
URI_PREFIX_SPICYGOV_COMMENT = "urn:spicygov:comment:"
URI_PREFIX_REGULATORY_LEGISLATIVE_BRIDGE = "urn:ddk:bridge:reg-leg:"
_UEI_ALIAS_PREFIX = "urn:sam:uei:"
_NPI_ALIAS_PREFIX = "urn:cms:npi:"

_RIN_OWNER_PREFIX = "urn:rkaf:us:rin:"
_DOCKET_OWNER_PREFIX = "urn:rkaf:us:regsgov:"
_FRDOC_LEGACY_PREFIX = "urn:rkaf:us:frdoc-legacy:"
_FRDOC_OWNER_PREFIXES = (
    _FRDOC_LEGACY_PREFIX,
    "urn:rkaf:us:frdoc:",
    "urn:rkaf:us:frdoc-x:",
    "urn:rkaf:partner:refspec:frdoc:",
)
_FRDOC_PREFIXES = (*_FRDOC_OWNER_PREFIXES, URI_PREFIX_FEDERAL_REGISTER_DOC, "urn:spicygov:frdoc:")

VALID_BILL_TYPES = frozenset({"hr", "s", "hjres", "sjres", "hconres", "sconres", "hres", "sres"})
VALID_CHAMBERS = frozenset({"house", "senate"})

# Closed Census/ANSI INCITS 38 state/territory codes and USPS military postal
# abbreviations (zero bulk county/district entity rows, preserving REF-030).
CENSUS_STATE_FIPS_TO_ABBR: dict[str, str] = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT",
    "10": "DE", "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL",
    "18": "IN", "19": "IA", "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD",
    "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT", "31": "NE",
    "32": "NV", "33": "NH", "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND",
    "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD",
    "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA", "54": "WV",
    "55": "WI", "56": "WY",
    "60": "AS", "64": "FM", "66": "GU", "68": "MH", "69": "MP", "70": "PW", "72": "PR",
    "74": "UM", "78": "VI",
}
CENSUS_STATE_ABBR_TO_FIPS: dict[str, str] = {abbr: fips for fips, abbr in CENSUS_STATE_FIPS_TO_ABBR.items()}
_FREELY_ASSOCIATED_AND_UM_ABBRS = frozenset({"FM", "MH", "PW", "UM"})
EAVS_STATE_ABBRS: frozenset[str] = frozenset(CENSUS_STATE_ABBR_TO_FIPS) - _FREELY_ASSOCIATED_AND_UM_ABBRS
USPS_MILITARY_STATE_ABBRS: frozenset[str] = frozenset({"AA", "AE", "AP"})
VALID_STATE_ABBRS: frozenset[str] = frozenset(CENSUS_STATE_ABBR_TO_FIPS) | USPS_MILITARY_STATE_ABBRS

CT_LEGACY_COUNTY_FIPS: frozenset[str] = frozenset({
    "09001", "09003", "09005", "09007", "09009", "09011", "09013", "09015",
})
CT_PLANNING_REGION_FIPS: frozenset[str] = frozenset({
    "09110", "09120", "09130", "09140", "09150", "09160", "09170", "09180", "09190",
})
_CT_ALL_COUNTY_PREFIXES = CT_LEGACY_COUNTY_FIPS | CT_PLANNING_REGION_FIPS
# Pre-2020 county/equivalent FIPS codes retired before Census 2022 (AK/FL/MT/SD/VA).
_RETIRED_PRE_2020_COUNTY_FIPS: frozenset[str] = frozenset({
    "02201",  # AK Prince of Wales-Outer Ketchikan Census Area (retired 2008)
    "02232",  # AK Skagway-Hoonah-Angoon Census Area (retired 2007)
    "02261",  # AK Valdez-Cordova Census Area (split into 02063 / 02066 in 2019)
    "02270",  # AK Wade Hampton Census Area (renamed Kusilvak 02158 in 2015)
    "02280",  # AK Wrangell-Petersburg Census Area (retired 2008)
    "12025",  # FL Dade County (renamed Miami-Dade 12086 in 1997)
    "30113",  # MT Yellowstone National Park part (dissolved 1997)
    "46113",  # SD Shannon County (renamed Oglala Lakota 46102 in 2015)
    "51515",  # VA Bedford City (reverted to Bedford County 51019 in 2013)
    "51560",  # VA Clifton Forge City (reverted to Alleghany County 51005 in 2001)
})
_CONGRESSIONAL_STATE_FIPS: frozenset[str] = frozenset(
    fips for fips, abbr in CENSUS_STATE_FIPS_TO_ABBR.items() if abbr in EAVS_STATE_ABBRS
)
NONVOTING_CONGRESSIONAL_STATE_FIPS: frozenset[str] = frozenset({"11", "60", "66", "69", "72", "78"})
AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE: frozenset[str] = frozenset({"02", "10", "38", "46", "50", "56"})
# Closed 44-entry 2020-apportionment-cycle multi-district seat caps (429 + 6 at-large = 435).
_CD_2020_CYCLE_MAX_DISTRICT: dict[str, int] = {
    "01": 7, "04": 9, "05": 4, "06": 52, "08": 8, "09": 5, "12": 28, "13": 14,
    "15": 2, "16": 2, "17": 17, "18": 9, "19": 4, "20": 4, "21": 6, "22": 6,
    "23": 2, "24": 8, "25": 9, "26": 13, "27": 8, "28": 4, "29": 8, "30": 2,
    "31": 3, "32": 4, "33": 2, "34": 12, "35": 3, "36": 26, "37": 14, "39": 15,
    "40": 5, "41": 6, "42": 17, "44": 2, "45": 7, "47": 9, "48": 38, "49": 4,
    "51": 11, "53": 10, "54": 2, "55": 8,
}


def _split_prefix(raw: str, prefixes: tuple[str, ...]) -> tuple[str, str]:
    """Trim the input and strip at most one recognized URN prefix."""
    text = raw.strip()
    folded = text.lower()
    for prefix in prefixes:
        if folded.startswith(prefix):
            return prefix, text[len(prefix):]
    return "", text


class KeyErrorDiagnostic(ValueError):
    """A key refusal with a machine-readable code and the original value."""

    __slots__ = ("code", "key_value")

    def __init__(self, code: str, message: str, key_value: str) -> None:
        super().__init__(f"[{code}] {message}: {key_value!r}")
        self.code = code
        self.key_value = key_value


@dataclass(frozen=True, slots=True)
class PersonKey:
    """Canonical cross-stack person identifier (`person:<slug/uuid>`).

    Validates an identifier the entity catalog has already issued; display
    names never mint keys here (ID issuance is the catalog's population policy).
    """

    person_id: str

    def __post_init__(self) -> None:
        prefix, cleaned = _split_prefix(self.person_id.translate(_DASHES), (URI_PREFIX_PERSON,))
        if prefix:
            cleaned = f"person:{cleaned}"
        norm = cleaned.lower()
        if not re.fullmatch(PERSON_ID_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-PERSON-FORMAT",
                "Person ID must match 'person:<lowercase-slug-or-uuid>'",
                self.person_id,
            )
        object.__setattr__(self, "person_id", norm)

    @property
    def slug(self) -> str:
        """Slug or UUID body after `person:`."""
        return self.person_id.split(":", 1)[1]

    @property
    def is_uuid(self) -> bool:
        """True when the body after `person:` is a canonical 36-character UUID."""
        return bool(_UUID_SLUG_RE.fullmatch(self.slug))

    @property
    def canonical_id(self) -> str:
        """Canonical format: `person:<slug/uuid>`."""
        return self.person_id

    @property
    def uri(self) -> str:
        """Formal URI: `urn:spicyentities:person:<slug/uuid>`."""
        return f"{URI_PREFIX_PERSON}{self.slug}"

    @classmethod
    def parse(cls, raw: str) -> PersonKey:
        return cls(person_id=raw)


@dataclass(frozen=True, slots=True)
class OrganizationKey:
    """Canonical cross-stack organization identifier (`org:<slug/uuid>`).

    Validates an identifier the entity catalog has already issued; display
    names never mint keys here (ID issuance is the catalog's population policy).
    """

    org_id: str

    def __post_init__(self) -> None:
        prefix, cleaned = _split_prefix(self.org_id.translate(_DASHES), (URI_PREFIX_ORG,))
        if prefix:
            cleaned = f"org:{cleaned}"
        norm = cleaned.lower()
        if not re.fullmatch(ORG_ID_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-ORG-FORMAT",
                "Organization ID must match 'org:<lowercase-slug-or-uuid>'",
                self.org_id,
            )
        object.__setattr__(self, "org_id", norm)

    @property
    def slug(self) -> str:
        """Slug or UUID body after `org:`."""
        return self.org_id.split(":", 1)[1]

    @property
    def is_uuid(self) -> bool:
        """True when the body after `org:` is a canonical 36-character UUID."""
        return bool(_UUID_SLUG_RE.fullmatch(self.slug))

    @property
    def canonical_id(self) -> str:
        """Canonical format: `org:<slug/uuid>`."""
        return self.org_id

    @property
    def uri(self) -> str:
        """Formal URI: `urn:spicyentities:org:<slug/uuid>`."""
        return f"{URI_PREFIX_ORG}{self.slug}"

    @classmethod
    def parse(cls, raw: str) -> OrganizationKey:
        return cls(org_id=raw)


_UNIT_LINK_PREFIX = next(
    prop["value"].removesuffix("$1")
    for prop in GOV_UNIT_ID_DEFINITION["customProperties"]
    if prop["vendor"] == "refspec" and prop["property"] == "resolver"
)


@dataclass(frozen=True, slots=True)
class GovernmentUnitKey:
    """Validate a ledger key without inferring government identity from a name or code."""

    gov_unit_id: str

    def __post_init__(self) -> None:
        raw = self.gov_unit_id
        value = ("gov_unit:" + raw.removeprefix(_UNIT_LINK_PREFIX)
                 if isinstance(raw, str) and raw.startswith(_UNIT_LINK_PREFIX) else raw)
        if not isinstance(value, str) or not re.fullmatch(GOV_UNIT_ID_PATTERN, value):
            raise KeyErrorDiagnostic("KEY-GOV-UNIT-FORMAT", "Expected gov_unit: and 16 lowercase hex digits", raw)
        object.__setattr__(self, "gov_unit_id", value)

    @property
    def canonical_id(self) -> str:
        return self.gov_unit_id

    @property
    def uri(self) -> str:
        return _UNIT_LINK_PREFIX + self.gov_unit_id.removeprefix("gov_unit:")

    @classmethod
    def parse(cls, raw: str) -> GovernmentUnitKey:
        return cls(raw)


@dataclass(frozen=True, slots=True)
class CongressBillKey:
    """Canonical federal bill key representing a legislative measure in a specific Congress."""

    congress: int
    bill_type: str
    bill_number: int

    def __post_init__(self) -> None:
        if self.congress < 1:
            raise KeyErrorDiagnostic("KEY-BILL-CONGRESS-INVALID", "Congress must be positive", str(self.congress))
        norm_type = self.bill_type.lower()
        if norm_type not in VALID_BILL_TYPES:
            raise KeyErrorDiagnostic(
                "KEY-BILL-TYPE-INVALID",
                f"Bill type must be one of {sorted(VALID_BILL_TYPES)}",
                self.bill_type,
            )
        if self.bill_number < 1:
            raise KeyErrorDiagnostic("KEY-BILL-NUMBER-INVALID", "Bill number must be positive", str(self.bill_number))
        object.__setattr__(self, "bill_type", norm_type)

    @property
    def canonical_id(self) -> str:
        """Canonical format: `<congress>-<bill_type>-<bill_number>` (e.g. `119-hr-1`)."""
        return f"{self.congress}-{self.bill_type}-{self.bill_number}"

    @property
    def legacy_inverted_id(self) -> str:
        """Legacy inverted format: `<bill_type><bill_number>-<congress>` (e.g. `hr1-119`)."""
        return f"{self.bill_type}{self.bill_number}-{self.congress}"

    @property
    def uri(self) -> str:
        """Formal URI: `urn:congress:bill:<congress>-<bill_type>-<bill_number>`."""
        return f"{URI_PREFIX_BILL}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> CongressBillKey:
        """Parse canonical (`119-hr-1`), inverted (`hr1-119`), or formal URI (`urn:congress:bill:119-hr-1`)."""
        _, cleaned = _split_prefix(raw, (URI_PREFIX_BILL,))
        cleaned = cleaned.translate(_DASHES).lower()

        canonical_match = re.fullmatch(r"([0-9]+)-([a-z]+)-([0-9]+)", cleaned)
        if canonical_match:
            cong, btype, bnum = canonical_match.groups()
            return cls(congress=int(cong), bill_type=btype, bill_number=int(bnum))

        inverted_match = re.fullmatch(r"([a-z]+)([0-9]+)-([0-9]+)", cleaned)
        if inverted_match:
            btype, bnum, cong = inverted_match.groups()
            return cls(congress=int(cong), bill_type=btype, bill_number=int(bnum))

        raise KeyErrorDiagnostic("KEY-BILL-FORMAT", "Unrecognized bill identifier format", raw)


# Backwards-compatible alias for callers importing BillKey
BillKey = CongressBillKey


@dataclass(frozen=True, slots=True)
class RollCallKey:
    """Canonical roll-call vote key scoped by Congress, Chamber, Session, and Roll number.

    Roll call numbers restart at 1 in each legislative session (calendar year) in both
    chambers; omitting session collides Session 1 and Session 2 votes.
    """

    congress: int
    chamber: Literal["house", "senate"]
    session: int
    roll_number: int

    def __post_init__(self) -> None:
        if self.congress < 1:
            raise KeyErrorDiagnostic("KEY-ROLL-CONGRESS-INVALID", "Congress must be positive", str(self.congress))
        norm_chamber = self.chamber.lower()
        if norm_chamber not in VALID_CHAMBERS:
            raise KeyErrorDiagnostic("KEY-ROLL-CHAMBER-INVALID", "Chamber must be 'house' or 'senate'", self.chamber)
        if self.session not in (1, 2):
            raise KeyErrorDiagnostic("KEY-ROLL-SESSION-INVALID", "Session must be 1 or 2", str(self.session))
        if self.roll_number < 1:
            raise KeyErrorDiagnostic("KEY-ROLL-NUMBER-INVALID", "Roll number must be positive", str(self.roll_number))
        object.__setattr__(self, "chamber", norm_chamber)

    @property
    def canonical_id(self) -> str:
        """Canonical format: `<congress>-<chamber>-<session>-<roll>` (e.g. `119-house-2-99`)."""
        return f"{self.congress}-{self.chamber}-{self.session}-{self.roll_number}"

    @property
    def uri(self) -> str:
        """Formal URI: `urn:congress:rollcall:<congress>-<chamber>-<session>-<roll>`."""
        return f"{URI_PREFIX_ROLL_CALL}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> RollCallKey:
        _, cleaned = _split_prefix(raw, (URI_PREFIX_ROLL_CALL,))
        cleaned = cleaned.translate(_DASHES).lower()
        parts = cleaned.split("-")
        if len(parts) != 4 or not parts[0].isdigit() or not parts[2].isdigit() or not parts[3].isdigit():
            raise KeyErrorDiagnostic(
                "KEY-ROLL-FORMAT",
                "Roll-call key must match '<congress>-<chamber>-<session>-<roll>'",
                raw,
            )
        return cls(
            congress=int(parts[0]),
            chamber=parts[1],  # type: ignore[arg-type]
            session=int(parts[2]),
            roll_number=int(parts[3]),
        )


@dataclass(frozen=True, slots=True)
class BioguideKey:
    """Canonical Member of Congress Bioguide identifier (e.g. `P000197`)."""

    bioguide_id: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.bioguide_id, (URI_PREFIX_MEMBER,))
        norm = value.upper()
        if not re.fullmatch(BIOGUIDE_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-BIOGUIDE-FORMAT",
                "Bioguide ID must be 1 uppercase letter followed by 6 digits",
                self.bioguide_id,
            )
        object.__setattr__(self, "bioguide_id", norm)

    @property
    def canonical_id(self) -> str:
        return self.bioguide_id

    @property
    def uri(self) -> str:
        """Formal URI: `urn:congress:member:bioguide:<id>`."""
        return f"{URI_PREFIX_MEMBER}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> BioguideKey:
        return cls(bioguide_id=raw)


@dataclass(frozen=True, slots=True)
class GovInfoPackageKey:
    """Canonical GPO GovInfo publication package identifier (e.g. `BILLS-119hr1ih`)."""

    collection: str
    package_id: str

    def __post_init__(self) -> None:
        norm_coll = self.collection.strip().upper()
        norm_pkg = self.package_id.strip()
        full = f"{norm_coll}-{norm_pkg}"
        try:
            if norm_coll in known_collections():
                parse_package_id(full)
            elif norm_coll == "FR" and re.fullmatch(GOVINFO_ISSUE_PACKAGE_PATTERN, full):
                date.fromisoformat(norm_pkg)
            elif not re.fullmatch(GOVINFO_PACKAGE_PATTERN, full):
                raise GovInfoBodySourceError("Expected a GovInfo package ID or an FR-YYYY-MM-DD issue package")
        except ValueError as exc:
            raise KeyErrorDiagnostic("KEY-GOVINFO-FORMAT", str(exc), full) from exc
        object.__setattr__(self, "collection", norm_coll)
        object.__setattr__(self, "package_id", norm_pkg)

    @property
    def canonical_id(self) -> str:
        return f"{self.collection}-{self.package_id}"

    @property
    def uri(self) -> str:
        """Formal URI: `urn:gpo:package:<collection>:<package_id>`."""
        return f"{URI_PREFIX_GPO_PACKAGE}{self.collection}:{self.package_id}"

    @classmethod
    def parse(cls, raw: str) -> GovInfoPackageKey:
        cleaned = raw.strip()
        if cleaned.lower().startswith(URI_PREFIX_GPO_PACKAGE):
            parts = cleaned[len(URI_PREFIX_GPO_PACKAGE):].split(":", 1)
        elif collection := collection_of(cleaned.upper()):
            parts = [collection, cleaned[len(collection) + 1:]]
        else:
            parts = cleaned.split("-", 1)
        if len(parts) != 2:
            raise KeyErrorDiagnostic(
                "KEY-GOVINFO-PARTS",
                "GovInfo package key must contain a collection prefix and body separated by '-' or ':'",
                raw,
            )
        return cls(collection=parts[0], package_id=parts[1])


@dataclass(frozen=True, slots=True)
class RinKey:
    """A Regulation Identifier Number such as 0970-AD30."""

    rin: str
    _uri: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.rin, (_RIN_OWNER_PREFIX, URI_PREFIX_RIN, "urn:spicygov:rin:"))
        norm = normalize_rin(value)
        minted = mint_rin_iri(norm)
        if norm is None or minted is None or minted.iri != f"{_RIN_OWNER_PREFIX}{norm}":
            raise KeyErrorDiagnostic("KEY-RIN-FORMAT", "Expected a Regulation Identifier Number", self.rin)
        object.__setattr__(self, "rin", norm)
        object.__setattr__(self, "_uri", minted.iri)

    @property
    def agency_prefix(self) -> str:
        return self.rin[:4]

    @property
    def canonical_id(self) -> str:
        return self.rin

    @property
    def uri(self) -> str:
        return self._uri

    @property
    def product_uri(self) -> str:
        return f"{URI_PREFIX_RIN}{self.rin}"

    @classmethod
    def parse(cls, raw: str) -> RinKey:
        return cls(raw)


@dataclass(frozen=True, slots=True)
class RegulatoryDocketKey:
    """Read a docket from a field that explicitly states one."""

    docket_id: str
    _uri: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.docket_id, (_DOCKET_OWNER_PREFIX, URI_PREFIX_SPICYGOV_DOCKET))
        norm = normalize_docket_reference(value)
        minted = mint_regulations_gov_docket_iri(norm)
        if norm is None or minted is None:
            raise KeyErrorDiagnostic("KEY-DOCKET-FORMAT", "Expected a Regulations.gov docket identifier", self.docket_id)
        object.__setattr__(self, "docket_id", norm)
        object.__setattr__(self, "_uri", minted.iri)

    @property
    def agency_prefix(self) -> str:
        return self.docket_id.split("_FRDOC_", 1)[0].split("-", 1)[0]

    @property
    def canonical_id(self) -> str:
        return self.docket_id

    @property
    def uri(self) -> str:
        return self._uri

    @property
    def product_uri(self) -> str:
        return f"{URI_PREFIX_SPICYGOV_DOCKET}{self.docket_id}"

    @classmethod
    def parse(cls, raw: str) -> RegulatoryDocketKey:
        return cls(raw)


DocketKey = RegulatoryDocketKey


@dataclass(frozen=True, slots=True)
class FederalRegisterDocKey:
    """A publisher document number and optional day, with an IRI when unambiguous."""

    document_number: str
    publication_date: str | date | None = None
    column_licensed: bool = field(default=True, compare=False)
    minted_uri: str | None = field(init=False, repr=False)
    is_refused_collision: bool = field(init=False)

    def __post_init__(self) -> None:
        prefix, value = _split_prefix(self.document_number, _FRDOC_PREFIXES)
        expected_prefix = prefix if prefix in _FRDOC_OWNER_PREFIXES else ""
        try:
            day = _publication_day(self.publication_date) if self.publication_date is not None else None
            if prefix == _FRDOC_LEGACY_PREFIX or (prefix == URI_PREFIX_FEDERAL_REGISTER_DOC and ":" in value):
                value, _, embedded_day = value.partition(":")
                uri_day = _publication_day(embedded_day)
                if embedded_day != uri_day or (day is not None and day != uri_day):
                    raise ValueError("Expected a matching YYYY-MM-DD publication date")
                day = uri_day
                expected_prefix = _FRDOC_LEGACY_PREFIX

            norm = value.strip().translate(_DASHES).upper()
            if ":" in norm:
                raise ValueError("Unexpected Federal Register document URI segment")
            if fr_document_form(norm) not in {"modern", "correction", "republication", "legacy"} and not (
                self.column_licensed and is_federal_register_document_number(norm, column_licensed=True)
            ):
                raise ValueError("Expected a Federal Register document number")

            minted = mint_federal_register_document_iri(norm, column_licensed=self.column_licensed, publication_date=day)
            refused = is_a_refused_federal_register_collision(norm)
            if expected_prefix:
                suffix = f":{day}" if expected_prefix == _FRDOC_LEGACY_PREFIX else ""
                if minted is None or minted.iri != f"{expected_prefix}{norm}{suffix}":
                    raise ValueError("Document number and date must match the Federal Register URI namespace")
            elif minted is None and not refused:
                raise ValueError("Expected a Federal Register document number")
        except ValueError as exc:
            raise KeyErrorDiagnostic("KEY-FRDOC-FORMAT", str(exc), self.document_number) from exc

        object.__setattr__(self, "document_number", norm)
        object.__setattr__(self, "publication_date", day)
        object.__setattr__(self, "minted_uri", minted.iri if minted is not None else None)
        object.__setattr__(self, "is_refused_collision", refused)

    @property
    def canonical_id(self) -> str:
        return self.document_number

    @property
    def uri(self) -> str:
        if self.minted_uri is None:
            raise KeyErrorDiagnostic(
                "KEY-FRDOC-COLLISION",
                "Federal Register document number identifies multiple published documents",
                self.document_number,
            )
        return self.minted_uri

    @property
    def product_uri(self) -> str:
        suffix = f":{self.publication_date}" if self.uri.startswith(_FRDOC_LEGACY_PREFIX) else ""
        return f"{URI_PREFIX_FEDERAL_REGISTER_DOC}{self.document_number}{suffix}"

    @classmethod
    def parse(cls, raw: str, *, publication_date: str | date | None = None) -> FederalRegisterDocKey:
        return cls(raw, publication_date=publication_date)

    @classmethod
    def parse_prose(cls, raw: str, *, publication_date: str | date | None = None) -> FederalRegisterDocKey:
        return cls(raw, publication_date=publication_date, column_licensed=False)


@dataclass(frozen=True, slots=True)
class FecCandidateKey:
    """Federal Election Commission candidate identifier (e.g. `H6CA05025`)."""

    candidate_id: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.candidate_id, (URI_PREFIX_FEC_CANDIDATE,))
        norm = value.upper()
        if not re.fullmatch(FEC_CANDIDATE_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-FEC-CANDIDATE-FORMAT",
                "FEC Candidate ID must be [HSP] + 1 digit + 2 state/alphanumeric + 5 digits",
                self.candidate_id,
            )
        object.__setattr__(self, "candidate_id", norm)

    @property
    def office(self) -> Literal["house", "senate", "president"]:
        prefix = self.candidate_id[0]
        if prefix == "H":
            return "house"
        if prefix == "S":
            return "senate"
        return "president"

    @property
    def canonical_id(self) -> str:
        return self.candidate_id

    @property
    def uri(self) -> str:
        """Formal URI: `urn:fec:candidate:<id>`."""
        return f"{URI_PREFIX_FEC_CANDIDATE}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> FecCandidateKey:
        return cls(candidate_id=raw)


@dataclass(frozen=True, slots=True)
class FecCommitteeKey:
    """Federal Election Commission committee identifier (e.g. `C00123456`).

    An FEC committee (campaign, PAC, party committee) is a different entity
    type from a congressional committee; never join the two by name.
    """

    committee_id: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.committee_id, (URI_PREFIX_FEC_COMMITTEE,))
        norm = value.upper()
        if not re.fullmatch(FEC_COMMITTEE_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-FEC-COMMITTEE-FORMAT",
                "FEC Committee ID must be 'C' followed by 8 digits",
                self.committee_id,
            )
        object.__setattr__(self, "committee_id", norm)

    @property
    def canonical_id(self) -> str:
        return self.committee_id

    @property
    def uri(self) -> str:
        """Formal URI: `urn:fec:committee:<id>`."""
        return f"{URI_PREFIX_FEC_COMMITTEE}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> FecCommitteeKey:
        return cls(committee_id=raw)


@dataclass(frozen=True, slots=True)
class UeiKey:
    """SAM.gov 12-character Unique Entity Identifier (e.g. `YLQMY5SGNE55`).

    Per SAM.gov's published specification (see `refspec.registry.uei_cage_identifiers`),
    a valid UEI is 12 uppercase alphanumeric characters excluding letters I and O.
    """

    uei: str

    def __post_init__(self) -> None:
        from refspec.registry.uei_cage_identifiers import UeiCageIdentifierError, validate_uei_syntax

        _, value = _split_prefix(self.uei, (URI_PREFIX_UEI, _UEI_ALIAS_PREFIX))
        try:
            norm = validate_uei_syntax(value.upper())
        except UeiCageIdentifierError as exc:
            raise KeyErrorDiagnostic(
                "KEY-UEI-FORMAT",
                "SAM.gov UEI must be 12 uppercase alphanumeric characters excluding I and O",
                self.uei,
            ) from exc
        object.__setattr__(self, "uei", norm)

    @property
    def canonical_id(self) -> str:
        return self.uei

    @property
    def uri(self) -> str:
        """Formal URI: `urn:ref:sam-entity:uei:<uei>` (the sealed entity-registry namespace)."""
        return f"{URI_PREFIX_UEI}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> UeiKey:
        return cls(uei=raw)


@dataclass(frozen=True, slots=True)
class EinKey:
    """IRS 9-digit Employer Identification Number (normalizes `41-0417775` -> `410417775`).

    A crosswalk attribute shared by related filers, never a merge key on its own.
    """

    ein: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.ein, (URI_PREFIX_EIN,))
        stripped = value.translate(_DASHES)
        if re.fullmatch(r"[0-9]{2}-[0-9]{7}", stripped):
            stripped = stripped.replace("-", "")
        if not re.fullmatch(EIN_PATTERN, stripped):
            raise KeyErrorDiagnostic("KEY-EIN-FORMAT", "IRS EIN must be 9 digits (XX-XXXXXXX or XXXXXXXXX)", self.ein)
        object.__setattr__(self, "ein", stripped)

    @property
    def formatted(self) -> str:
        """Hyphenated display form `XX-XXXXXXX`."""
        return f"{self.ein[:2]}-{self.ein[2:]}"

    @property
    def canonical_id(self) -> str:
        return self.ein

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX_EIN}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> EinKey:
        return cls(ein=raw)


@dataclass(frozen=True, slots=True)
class SecCikKey:
    """SEC 10-digit zero-padded Central Index Key (e.g. `66740` -> `0000066740`)."""

    cik: str

    def __post_init__(self) -> None:
        _, stripped = _split_prefix(self.cik, (URI_PREFIX_SEC_CIK,))
        if not re.fullmatch(r"[0-9]{1,10}", stripped) or int(stripped) == 0:
            raise KeyErrorDiagnostic("KEY-CIK-FORMAT", "SEC CIK must be 1 to 10 digits and non-zero", self.cik)
        object.__setattr__(self, "cik", stripped.zfill(10))

    @property
    def canonical_id(self) -> str:
        return self.cik

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX_SEC_CIK}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> SecCikKey:
        return cls(cik=raw)


@dataclass(frozen=True, slots=True)
class NpiKey:
    """CMS 10-digit National Provider Identifier (e.g. `1245319599`)."""

    npi: str

    def __post_init__(self) -> None:
        from refspec.registry.nppes_npi_identifiers import NppesIdentifierError, validate_npi

        _, stripped = _split_prefix(self.npi, (URI_PREFIX_NPI, _NPI_ALIAS_PREFIX))
        try:
            validated = validate_npi(stripped)
        except NppesIdentifierError as exc:
            raise KeyErrorDiagnostic("KEY-NPI-FORMAT", str(exc), self.npi) from exc
        object.__setattr__(self, "npi", validated)

    @property
    def canonical_id(self) -> str:
        return self.npi

    @property
    def uri(self) -> str:
        """Formal URI: `urn:ref:nppes-provider:<npi>` (the sealed entity-registry namespace)."""
        return f"{URI_PREFIX_NPI}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> NpiKey:
        return cls(npi=raw)


@dataclass(frozen=True, slots=True)
class FjcJudgeKey:
    """Federal Judicial Center Biographical Directory numeric judge `nid` (e.g. `1389096`).

    The FJC's legacy `jid` (reused by CourtListener's `fjc_id` field) is a
    different, retired scheme; map it in data, never inside this key.
    """

    fjc_nid: str

    def __post_init__(self) -> None:
        _, stripped = _split_prefix(self.fjc_nid, (URI_PREFIX_FJC_JUDGE,))
        if not re.fullmatch(FJC_NID_PATTERN, stripped):
            raise KeyErrorDiagnostic("KEY-FJC-FORMAT", "FJC judge NID must be 4 to 10 digits", self.fjc_nid)
        object.__setattr__(self, "fjc_nid", stripped)

    @property
    def canonical_id(self) -> str:
        return self.fjc_nid

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX_FJC_JUDGE}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> FjcJudgeKey:
        return cls(fjc_nid=raw)


@dataclass(frozen=True, slots=True)
class WitnessAppearanceKey:
    """congressional-tech `witness_key`: one appearance, never a person (e.g. `df92b930964b5e43`).

    CT's person keys share the 16-hex shape, so this key cannot tell them apart:
    the column it is read from decides. Values are taken as CT publishes them --
    lowercase, unprefixed -- and anything else is refused rather than folded.
    CT publishes no instance URN for an appearance, so this key mints none.
    Superseded keys resolve through CT's `witness_key_map`, in data, never here.
    """

    witness_key: str

    def __post_init__(self) -> None:
        value = self.witness_key.strip()
        if not re.fullmatch(WITNESS_KEY_PATTERN, value):
            raise KeyErrorDiagnostic(
                "KEY-WITNESS-FORMAT", "CT witness_key must be 16 lowercase hex digits", self.witness_key
            )
        object.__setattr__(self, "witness_key", value)

    @property
    def canonical_id(self) -> str:
        return self.witness_key

    @classmethod
    def parse(cls, raw: str) -> WitnessAppearanceKey:
        return cls(witness_key=raw)


@dataclass(frozen=True, slots=True)
class LdaLobbyistIdKey:
    """Senate Lobbying Disclosure Act numeric lobbyist identifier (e.g. `15922`).

    Multiplicity is `multiple`: LDA issues separate `lobbyist_id`s per filing or
    registrant entry (15,815 distinct lowercased non-empty names span up to 27
    IDs), so one ID is never 1:1 with a person and never suffices for a merge.
    Values are taken verbatim as published (positive ASCII integer, no leading
    zeros, no whitespace); invalid input is refused rather than folded. LDA
    publishes no instance URN for a lobbyist, so this key mints none.
    """

    lobbyist_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.lobbyist_id, str):
            raise KeyErrorDiagnostic(
                "KEY-LDA-LOBBYIST-FORMAT",
                f"LDA lobbyist_id must be a str, got {type(self.lobbyist_id).__name__}",
                repr(self.lobbyist_id),
            )
        if not re.fullmatch(LDA_LOBBYIST_ID_PATTERN, self.lobbyist_id):
            raise KeyErrorDiagnostic(
                "KEY-LDA-LOBBYIST-FORMAT",
                "LDA lobbyist_id must be a positive ASCII integer with no leading zeros or whitespace",
                self.lobbyist_id,
            )

    @property
    def canonical_id(self) -> str:
        return self.lobbyist_id

    @classmethod
    def parse(cls, raw: str) -> LdaLobbyistIdKey:
        return cls(lobbyist_id=raw)


@dataclass(frozen=True, slots=True)
class CourtListenerPersonIdKey:
    """CourtListener numeric person identifier (e.g. `1492`, `8543`).

    Multiplicity is `once_per_entity` for canonical `court_people` rows; alias
    rows (`is_alias_of_id IS NOT NULL`) share the positive-integer shape and
    must be excluded or resolved one hop in data before entity issuance.
    `court_people.fjc_id` carries legacy FJC `jid`s mixed with post-2016 FJC
    `nid`s and must never be joined directly to `fjc-nid`.
    `court_people_positions.appointer_id` references
    `court_people_positions.position_id` (not `court_people.person_id`) and
    must never be parsed or joined as a `courtlistener-person-id`. Values are
    taken verbatim as published (positive ASCII integer, no leading zeros, no
    whitespace); CourtListener publishes no instance URN, so this key mints none.
    """

    person_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.person_id, str):
            raise KeyErrorDiagnostic(
                "KEY-COURTLISTENER-PERSON-FORMAT",
                f"CourtListener person_id must be a str, got {type(self.person_id).__name__}",
                repr(self.person_id),
            )
        if not re.fullmatch(COURTLISTENER_PERSON_ID_PATTERN, self.person_id):
            raise KeyErrorDiagnostic(
                "KEY-COURTLISTENER-PERSON-FORMAT",
                "CourtListener person_id must be a positive ASCII integer with no leading zeros or whitespace",
                self.person_id,
            )

    @property
    def canonical_id(self) -> str:
        return self.person_id

    @classmethod
    def parse(cls, raw: str) -> CourtListenerPersonIdKey:
        return cls(person_id=raw)


def _require_strict_pattern(
    value: object,
    *,
    pattern: re.Pattern[str],
    code: str,
    label: str,
    message: str,
) -> str:
    """Validate that `value` is a `str` matching `pattern` verbatim (no case/whitespace folding)."""
    if not isinstance(value, str):
        raise KeyErrorDiagnostic(code, f"{label} must be a str, got {type(value).__name__}", repr(value))
    if not pattern.fullmatch(value):
        raise KeyErrorDiagnostic(code, message, value)
    return value


def _validate_county_fips(
    value: object,
    *,
    pattern: re.Pattern[str],
    code: str,
    vintage: Literal["2020", "2022"],
) -> str:
    """Validate a 5-digit Census county FIPS GEOID against vintage-specific CT/synthetic rules."""
    label = f"County FIPS ({vintage} vintage)"
    fips = _require_strict_pattern(
        value,
        pattern=pattern,
        code=code,
        label=label,
        message=f"{label} must be a 5-digit zero-padded ASCII FIPS code",
    )
    state_fips, county_code = fips[:2], fips[2:]
    if state_fips not in CENSUS_STATE_FIPS_TO_ABBR:
        raise KeyErrorDiagnostic(code, f"{label} has unrecognized Census state FIPS prefix {state_fips!r}", fips)
    if county_code in {"000", "999"} or fips == "23099":
        raise KeyErrorDiagnostic(
            code,
            f"{label} refuses statewide, unknown, or synthetic EAVS placeholder codes",
            fips,
        )
    if state_fips == "09":
        if vintage == "2020" and fips not in CT_LEGACY_COUNTY_FIPS:
            raise KeyErrorDiagnostic(
                code,
                "County FIPS (2020 vintage) allows only CT legacy counties 09001-09015 (refuses 2022+ Planning Regions)",
                fips,
            )
        if vintage == "2022" and fips not in CT_PLANNING_REGION_FIPS:
            raise KeyErrorDiagnostic(
                code,
                "County FIPS (2022 vintage) allows only CT Planning Regions 09110-09190 (refuses legacy CT counties)",
                fips,
            )
    if vintage == "2022" and fips in _RETIRED_PRE_2020_COUNTY_FIPS:
        raise KeyErrorDiagnostic(
            code,
            "County FIPS (2022 vintage) refuses pre-2020 retired county code (use successor 2022+ FIPS code)",
            fips,
        )
    return fips


def _validate_cd_geoid(
    value: object,
    *,
    congress: int,
    pattern: re.Pattern[str],
    code: str,
) -> str:
    """Validate a 4-char Census congressional district GEOID (SSDD / SS00 / SS98 / SSZZ)."""
    label = f"{congress}th Congress district GEOID"
    geoid = _require_strict_pattern(
        value,
        pattern=pattern,
        code=code,
        label=label,
        message=f"{label} must match 4-char Census GEOID '<2-digit state FIPS><2-digit district or ZZ>'",
    )
    state_fips, district = geoid[:2], geoid[2:]
    if state_fips not in _CONGRESSIONAL_STATE_FIPS:
        raise KeyErrorDiagnostic(code, f"{label} has unrecognized congressional state/territory FIPS {state_fips!r}", geoid)
    if district == "ZZ":
        return geoid
    if state_fips in NONVOTING_CONGRESSIONAL_STATE_FIPS:
        if district != "98":
            raise KeyErrorDiagnostic(
                code,
                f"{label} for non-voting DC/territory must use district '98' (or 'ZZ'), refusing HUD alias '00' or other codes",
                geoid,
            )
        return geoid
    if district in {"98", "99"}:
        raise KeyErrorDiagnostic(code, f"{label} district code {district!r} is invalid for a state", geoid)
    if state_fips in AT_LARGE_CONGRESSIONAL_STATE_FIPS_2020_CYCLE:
        if district != "00":
            raise KeyErrorDiagnostic(code, f"{label} for single-district at-large state must use district '00'", geoid)
        return geoid
    if district == "00":
        raise KeyErrorDiagnostic(code, f"{label} district '00' is restricted to single-district at-large states", geoid)
    max_district = _CD_2020_CYCLE_MAX_DISTRICT[state_fips]
    if not (1 <= int(district) <= max_district):
        raise KeyErrorDiagnostic(
            code,
            f"{label} district {district!r} exceeds state {state_fips} 2020-cycle seat cap (01..{max_district:02d})",
            geoid,
        )
    return geoid


@dataclass(frozen=True, slots=True)
class CourtListenerDocketIdKey:
    """CourtListener numeric docket identifier (e.g. `1001069`, `73613631`).

    Identifies a single CourtListener docket object (`cl_docket_id` /
    `search_docket.id`), not necessarily a unique legal case (RECAP and
    court-website scrapers can hold separate docket objects for one case, and
    `(court_id, docket_number)` alone is insufficient without caption/date
    corroboration via `court_docket_groups`). Distinct from Regulations.gov
    `docket_id` and court-assigned `docket_number`. Values are taken verbatim as
    published (positive ASCII integer, no leading zeros or whitespace);
    CourtListener publishes no instance URN, so this key mints none.
    """

    docket_id: str

    def __post_init__(self) -> None:
        _require_strict_pattern(
            self.docket_id,
            pattern=_COURTLISTENER_DOCKET_ID_RE,
            code="KEY-COURTLISTENER-DOCKET-FORMAT",
            label="CourtListener docket_id",
            message="CourtListener docket_id must be a positive ASCII integer with no leading zeros or whitespace",
        )

    @property
    def canonical_id(self) -> str:
        return self.docket_id

    @classmethod
    def parse(cls, raw: str) -> CourtListenerDocketIdKey:
        return cls(docket_id=raw)


@dataclass(frozen=True, slots=True)
class StateAbbrKey:
    """Two-letter uppercase USPS/ANSI state, DC, or territory abbreviation (e.g. `AL`, `CT`, `DC`, `PR`).

    Refuses lowercase, whitespace, and non-jurisdiction sentinels such as `'US'`.
    `is_eavs_unit` distinguishes the 56 EAVS reporting jurisdictions from Freely
    Associated States (`FM`, `MH`, `PW`), `UM` (ANSI/ISO, not USPS Pub 28), and
    USPS armed-forces codes (`AA`, `AE`, `AP`).
    """

    state_abbr: str

    def __post_init__(self) -> None:
        abbr = _require_strict_pattern(
            self.state_abbr,
            pattern=_STATE_ABBR_RE,
            code="KEY-STATE-ABBR-FORMAT",
            label="State abbreviation",
            message="State abbreviation must be a 2-letter uppercase ASCII code",
        )
        if abbr not in VALID_STATE_ABBRS:
            raise KeyErrorDiagnostic(
                "KEY-STATE-ABBR-FORMAT",
                "State abbreviation must be a recognized USPS/ANSI state, DC, territory, or military postal code",
                abbr,
            )

    @property
    def state_fips(self) -> str | None:
        """Two-digit Census/ANSI FIPS code when assigned, or `None` for USPS military codes."""
        return CENSUS_STATE_ABBR_TO_FIPS.get(self.state_abbr)

    @property
    def is_eavs_unit(self) -> bool:
        """True for the 56 EAVS reporting jurisdictions (50 states + DC + AS/GU/MP/PR/VI)."""
        return self.state_abbr in EAVS_STATE_ABBRS

    @property
    def canonical_id(self) -> str:
        return self.state_abbr

    @classmethod
    def parse(cls, raw: str) -> StateAbbrKey:
        return cls(state_abbr=raw)


@dataclass(frozen=True, slots=True)
class StateFipsKey:
    """Two-digit zero-padded Census/ANSI state or territory FIPS code (e.g. `01`, `09`, `48`, `72`)."""

    state_fips: str

    def __post_init__(self) -> None:
        fips = _require_strict_pattern(
            self.state_fips,
            pattern=_STATE_FIPS_RE,
            code="KEY-STATE-FIPS-FORMAT",
            label="State FIPS",
            message="State FIPS must be a 2-digit zero-padded ASCII code",
        )
        if fips not in CENSUS_STATE_FIPS_TO_ABBR:
            raise KeyErrorDiagnostic(
                "KEY-STATE-FIPS-FORMAT",
                "State FIPS must be an active Census/ANSI state, DC, territory, or outlying-area code",
                fips,
            )

    @property
    def state_abbr(self) -> str:
        """Corresponding 2-letter uppercase USPS/ANSI abbreviation."""
        return CENSUS_STATE_FIPS_TO_ABBR[self.state_fips]

    @property
    def is_eavs_unit(self) -> bool:
        """True for the 56 EAVS reporting jurisdictions."""
        return self.state_abbr in EAVS_STATE_ABBRS

    @property
    def canonical_id(self) -> str:
        return self.state_fips

    @classmethod
    def parse(cls, raw: str) -> StateFipsKey:
        return cls(state_fips=raw)


class _CountyFipsBase:
    """Shared read properties for vintage-explicit 5-digit Census county FIPS keys."""

    __slots__ = ()
    county_fips: str

    @property
    def state_fips(self) -> str:
        """Two-digit Census state/territory FIPS prefix."""
        return self.county_fips[:2]

    @property
    def state_abbr(self) -> str:
        """Corresponding 2-letter uppercase USPS/ANSI state or territory abbreviation."""
        return CENSUS_STATE_FIPS_TO_ABBR[self.state_fips]

    @property
    def county_code(self) -> str:
        """Three-digit county/equivalent FIPS suffix."""
        return self.county_fips[2:]

    @property
    def canonical_id(self) -> str:
        return self.county_fips


@dataclass(frozen=True, slots=True)
class CountyFips2020Key(_CountyFipsBase):
    """Five-digit Census 2020 vintage county FIPS (retains CT legacy counties `09001`-`09015`).

    Refuses 2022+ Connecticut Planning Regions (`09110`-`09190`); never assert
    `owl:sameAs` across Connecticut vintages.
    """

    county_fips: str

    def __post_init__(self) -> None:
        _validate_county_fips(
            self.county_fips,
            pattern=_COUNTY_FIPS_2020_RE,
            code="KEY-COUNTY-FIPS-2020-FORMAT",
            vintage="2020",
        )

    @property
    def vintage(self) -> Literal["2020"]:
        return "2020"

    @property
    def is_ct_legacy_county(self) -> bool:
        return self.county_fips in CT_LEGACY_COUNTY_FIPS

    @classmethod
    def parse(cls, raw: str) -> CountyFips2020Key:
        return cls(county_fips=raw)


@dataclass(frozen=True, slots=True)
class CountyFips2022Key(_CountyFipsBase):
    """Five-digit Census 2022+ vintage county/equivalent FIPS (uses CT Planning Regions `09110`-`09190`).

    Refuses retired Connecticut legacy counties (`09001`-`09015`) and retired
    pre-2020 county codes (`02201`, `02232`, `02261`, `02270`, `02280`, `12025`,
    `30113`, `46113`, `51515`, `51560`).
    """

    county_fips: str

    def __post_init__(self) -> None:
        _validate_county_fips(
            self.county_fips,
            pattern=_COUNTY_FIPS_2022_RE,
            code="KEY-COUNTY-FIPS-2022-FORMAT",
            vintage="2022",
        )

    @property
    def vintage(self) -> Literal["2022"]:
        return "2022"

    @property
    def is_ct_planning_region(self) -> bool:
        return self.county_fips in CT_PLANNING_REGION_FIPS

    @classmethod
    def parse(cls, raw: str) -> CountyFips2022Key:
        return cls(county_fips=raw)


@dataclass(frozen=True, slots=True)
class CtTownFipsKey:
    """Ten-digit Census TIGER Connecticut Minor Civil Division (COUSUB) FIPS GEOID.

    Accepts both pre-2022 legacy county prefixes (`09001`-`09015` + 5-digit town
    code, e.g. `0900104720`) and 2022+ Planning Region prefixes (`09110`-`09190`
    + 5-digit town code, e.g. `0919004720`) while refusing undefined water
    remainders (`00000`), placeholder suffixes (`99999`), and invalid prefixes.
    """

    ct_town_fips: str

    def __post_init__(self) -> None:
        fips = _require_strict_pattern(
            self.ct_town_fips,
            pattern=_CT_TOWN_FIPS_RE,
            code="KEY-CT-TOWN-FIPS-FORMAT",
            label="CT town FIPS",
            message="CT town FIPS must be a 10-digit ASCII COUSUB GEOID starting with '09'",
        )
        if fips[:5] not in _CT_ALL_COUNTY_PREFIXES:
            raise KeyErrorDiagnostic(
                "KEY-CT-TOWN-FIPS-FORMAT",
                "CT town FIPS prefix must be a valid CT legacy county (09001-09015) or Planning Region (09110-09190)",
                fips,
            )
        if fips[5:] in {"00000", "99999"}:
            raise KeyErrorDiagnostic(
                "KEY-CT-TOWN-FIPS-FORMAT",
                "CT town FIPS refuses undefined water-remainder or placeholder suffix ('00000', '99999')",
                fips,
            )

    @property
    def state_fips(self) -> Literal["09"]:
        return "09"

    @property
    def state_abbr(self) -> Literal["CT"]:
        return "CT"

    @property
    def county_fips(self) -> str:
        """Five-digit legacy county or Planning Region prefix."""
        return self.ct_town_fips[:5]

    @property
    def town_code(self) -> str:
        """Stable 5-digit FIPS 55 town code shared across 2020 and 2022+ vintages."""
        return self.ct_town_fips[5:]

    @property
    def vintage_era(self) -> Literal["legacy_2020", "planning_region_2022"]:
        return "legacy_2020" if self.county_fips in CT_LEGACY_COUNTY_FIPS else "planning_region_2022"

    @property
    def canonical_id(self) -> str:
        return self.ct_town_fips

    @classmethod
    def parse(cls, raw: str) -> CtTownFipsKey:
        return cls(ct_town_fips=raw)


class _CongressionalDistrictBase:
    """Shared read properties for vintage-scoped 4-char Census CD GEOID keys."""

    __slots__ = ()
    cd_geoid: str

    @property
    def state_fips(self) -> str:
        return self.cd_geoid[:2]

    @property
    def state_abbr(self) -> str:
        """Corresponding 2-letter uppercase USPS/ANSI state or territory abbreviation."""
        return CENSUS_STATE_FIPS_TO_ABBR[self.state_fips]

    @property
    def district_code(self) -> str:
        return self.cd_geoid[2:]

    @property
    def is_at_large(self) -> bool:
        return self.cd_geoid[2:] == "00"

    @property
    def is_nonvoting_delegate(self) -> bool:
        return self.cd_geoid[2:] == "98"

    @property
    def is_water_only(self) -> bool:
        return self.cd_geoid[2:] == "ZZ"

    @property
    def canonical_id(self) -> str:
        return self.cd_geoid


@dataclass(frozen=True, slots=True)
class Cd118Key(_CongressionalDistrictBase):
    """Four-character 118th U.S. Congressional District GEOID (Census canonical, e.g. `0101`, `0200`, `1198`, `17ZZ`)."""

    cd_geoid: str

    def __post_init__(self) -> None:
        _validate_cd_geoid(self.cd_geoid, congress=118, pattern=_CD_118_RE, code="KEY-CD-118-FORMAT")

    @property
    def congress(self) -> Literal[118]:
        return 118

    @classmethod
    def parse(cls, raw: str) -> Cd118Key:
        return cls(cd_geoid=raw)


@dataclass(frozen=True, slots=True)
class Cd119Key(_CongressionalDistrictBase):
    """Four-character 119th U.S. Congressional District GEOID (Census canonical, e.g. `0102`, `0200`, `1198`, `17ZZ`)."""

    cd_geoid: str

    def __post_init__(self) -> None:
        _validate_cd_geoid(self.cd_geoid, congress=119, pattern=_CD_119_RE, code="KEY-CD-119-FORMAT")

    @property
    def congress(self) -> Literal[119]:
        return 119

    @classmethod
    def parse(cls, raw: str) -> Cd119Key:
        return cls(cd_geoid=raw)


@dataclass(frozen=True, slots=True)
class Cd120Key(_CongressionalDistrictBase):
    """Four-character 120th U.S. Congressional District GEOID (Census RDO 2027 `cd120`, e.g. `0102`, `0200`, `1198`, `17ZZ`)."""

    cd_geoid: str

    def __post_init__(self) -> None:
        _validate_cd_geoid(self.cd_geoid, congress=120, pattern=_CD_120_RE, code="KEY-CD-120-FORMAT")

    @property
    def congress(self) -> Literal[120]:
        return 120

    @classmethod
    def parse(cls, raw: str) -> Cd120Key:
        return cls(cd_geoid=raw)


# 2026 state legislative districts in the Census RDO 2027 national block
# equivalency files. The last numeric code in each chamber is a bound, not
# a seat count. Zero denotes no plain numeric series in that chamber.
_SLD_NUMERIC_LIMITS: dict[str, tuple[int, int]] = {
    "01": (35, 105), "02": (0, 40), "04": (30, 30), "05": (35, 100), "06": (40, 80),
    "08": (35, 65), "09": (36, 151), "10": (21, 41), "11": (8, 0), "12": (40, 120),
    "13": (56, 180), "15": (25, 51), "16": (35, 35), "17": (59, 118), "18": (50, 100),
    "19": (50, 100), "20": (40, 125), "21": (38, 100), "22": (39, 105), "23": (35, 151),
    "24": (47, 47), "25": (0, 160), "26": (38, 110), "27": (67, 0), "28": (52, 122),
    "29": (34, 163), "30": (50, 100), "31": (49, 0), "32": (21, 42), "33": (24, 906),
    "34": (40, 40), "35": (42, 70), "36": (63, 150), "37": (50, 120), "38": (47, 47),
    "39": (33, 99), "40": (48, 101), "41": (30, 60), "42": (50, 203), "44": (38, 75),
    "45": (46, 124), "46": (35, 35), "47": (33, 99), "48": (31, 150), "49": (29, 75),
    "50": (0, 0), "51": (40, 100), "53": (49, 49), "54": (17, 100), "55": (33, 99),
    "56": (31, 62), "72": (8, 40),
}
# A split lower district replaces the unsuffixed number. The published
# GEOIDs use A/B, plus C for a subset of Maryland districts.
_SLDL_SPLITS = {
    "24": {1, 2, 7, 9, 11, 12, 27, 29, 30, 33, 34, 35, 37, 38, 42, 43, 44, 47},
    "27": range(1, 68),
    "38": {4},
    "46": {26, 28},
}
_MD_THREE_WAY = {1, 27, 29, 33, 38, 42}
_NH_LOWER_LIMITS = (7, 6, 14, 6, 16, 36, 24, 30, 17, 6)


def _assigned_district(state: str, district: str, upper: bool) -> bool:
    """Check state numbering after the ODCS pattern checks the chamber's alphabet."""
    if district.isdigit():
        number = int(district)
        if not upper:
            if state == "33":
                # New Hampshire numbers each series separately, including two
                # additional lower districts in the 500 series.
                series, local = divmod(number, 100)
                return 1 <= local <= _NH_LOWER_LIMITS[series] or number in (542, 543)
            if number in _SLDL_SPLITS.get(state, ()):
                return False
        limits = _SLD_NUMERIC_LIMITS.get(state, (0, 0))
        return 1 <= number <= limits[0 if upper else 1]
    if upper or state == "50":
        # The ODCS patterns close the Alaska, Massachusetts and Vermont codes.
        return True
    number = int(district[:2])
    return number in _SLDL_SPLITS[state] and (district[-1] != "C" or number in _MD_THREE_WAY)


@dataclass(frozen=True, slots=True)
class _StateLegislativeDistrict:
    geoid: str
    vintage: ClassVar[int] = 2026
    chamber: ClassVar[str]
    _pattern: ClassVar[re.Pattern[str]]

    def __post_init__(self) -> None:
        code = f"KEY-{self.chamber}-FORMAT"
        _require_strict_pattern(
            self.geoid, pattern=self._pattern, code=code, label=self.chamber,
            message=f"Expected a 2026 {self.chamber} GEOID with a two-digit state and a three-character district",
        )
        if not _assigned_district(self.state_fips, self.district_code, self.chamber == "SLDU"):
            raise KeyErrorDiagnostic(code, "Unassigned 2026 state or district in this chamber", self.geoid)

    @property
    def state_fips(self) -> str:
        return self.geoid[:2]

    @property
    def state_abbr(self) -> str:
        return CENSUS_STATE_FIPS_TO_ABBR[self.state_fips]

    @property
    def district_code(self) -> str:
        return self.geoid[2:]

    @property
    def canonical_id(self) -> str:
        return self.geoid

    @classmethod
    def parse(cls, raw: str) -> Self:
        return cls(raw)


class SlduKey(_StateLegislativeDistrict):
    """2026 upper or unicameral district in NationalSLDU26.txt."""

    __slots__ = ()
    chamber = "SLDU"
    _pattern = re.compile(SLDU_PATTERN)


class SldlKey(_StateLegislativeDistrict):
    """2026 lower district in NationalSLDL26.txt."""

    __slots__ = ()
    chamber = "SLDL"
    _pattern = re.compile(SLDL_PATTERN)


@dataclass(frozen=True, slots=True)
class CensusCogIdKey:
    """Independent finance unit in the Census Fin_GID_2012 or Fin_PID_2022 layout.

    The GID's state and county positions are Census codes. The PID uses FIPS
    in those positions. Neither the prefix nor the layout establishes identity
    across surveys. Look up issuance in the applicable directory.
    """

    identifier: str

    def __post_init__(self) -> None:
        code = "KEY-CENSUS-COG-ID-FORMAT"
        _require_strict_pattern(
            self.identifier, pattern=_CENSUS_COG_ID_RE, code=code, label="Census finance unit",
            message="Expected a 14-digit independent GID or a 12-digit PID with government type 0 through 5",
        )
        legacy = self.layout == "GID"
        state = self.state_code
        valid_state = "01" <= state <= "51" if legacy else state in CENSUS_STATE_FIPS_TO_ABBR and state <= "56"
        if not valid_state:
            raise KeyErrorDiagnostic(code, f"Unknown {self.layout} state code", self.identifier)
        county = self.identifier[3:6]
        state_unit = self.government_type == "0"
        if state_unit and state == ("09" if legacy else "11"):
            raise KeyErrorDiagnostic(code, "DC has no state government unit", self.identifier)
        if (county == "000") != state_unit or county == "999":
            raise KeyErrorDiagnostic(code, "County position conflicts with unit type", self.identifier)
        if (int(self.unit_code) == 0) != (legacy and state_unit):
            raise KeyErrorDiagnostic(code, "Unit number conflicts with layout or type", self.identifier)
        if self.county_fips is not None:
            try:
                CountyFips2022Key.parse(self.county_fips)
            except KeyErrorDiagnostic as exc:
                raise KeyErrorDiagnostic(code, "Invalid 2022 PID county FIPS", self.identifier) from exc

    @property
    def layout(self) -> Literal["GID", "PID"]:
        return "GID" if len(self.identifier) == 14 else "PID"

    @property
    def state_code(self) -> str:
        return self.identifier[:2]

    @property
    def state_fips(self) -> str | None:
        return self.state_code if self.layout == "PID" else None

    @property
    def county_fips(self) -> str | None:
        if self.layout == "PID" and self.government_type != "0":
            return self.state_code + self.identifier[3:6]
        return None

    @property
    def government_type(self) -> str:
        return self.identifier[2]

    @property
    def unit_code(self) -> str:
        return self.identifier[6:9] if self.layout == "GID" else self.identifier[6:]

    @property
    def canonical_id(self) -> str:
        return self.identifier

    @classmethod
    def parse(cls, raw: str) -> Self:
        return cls(raw)


@dataclass(frozen=True, slots=True)
class Zcta5Key:
    """Five-digit zero-padded Census ZIP Code Tabulation Area identifier (e.g. `00601`, `20746`).

    Statistical Census geography only, distinct from operational USPS `zip5` mail-routing codes.
    """

    zcta5: str

    def __post_init__(self) -> None:
        code = _require_strict_pattern(
            self.zcta5,
            pattern=_ZCTA5_RE,
            code="KEY-ZCTA5-FORMAT",
            label="ZCTA5",
            message="ZCTA5 must be a 5-digit zero-padded ASCII code",
        )
        if code in {"00000", "99999"}:
            raise KeyErrorDiagnostic("KEY-ZCTA5-FORMAT", "ZCTA5 refuses 00000 and 99999 placeholders", code)

    @property
    def zcta3(self) -> str:
        """Three-digit prefix of the ZCTA5 code."""
        return self.zcta5[:3]

    @property
    def canonical_id(self) -> str:
        return self.zcta5

    @classmethod
    def parse(cls, raw: str) -> Zcta5Key:
        return cls(zcta5=raw)


@dataclass(frozen=True, slots=True)
class OcdDivisionIdKey:
    """Open Civic Data (OCD) Division Identifier (e.g. `ocd-division/country:us/state:al/cd:2`).

    Refuses `ocd-jurisdiction/...` governing-body IDs, non-OCDEP `<type>` tokens,
    uppercase characters, whitespace, and trailing slashes without silent folding.
    """

    division_id: str

    def __post_init__(self) -> None:
        _require_strict_pattern(
            self.division_id,
            pattern=_OCD_DIVISION_ID_RE,
            code="KEY-OCD-DIVISION-FORMAT",
            label="OCD division ID",
            message="OCD division ID must match 'ocd-division/country:<cc>(/<type>:<id>)*' in lowercase ASCII",
        )

    @property
    def segments(self) -> tuple[tuple[str, str], ...]:
        """Hierarchy of `(division_type, division_value)` pairs starting with `('country', <cc>)`."""
        return tuple(
            (part_type, part_id)
            for part_type, _, part_id in (part.partition(":") for part in self.division_id.split("/")[1:])
        )

    @property
    def country(self) -> str:
        """ISO 3166-1 alpha-2 lowercase country code (e.g. `'us'`)."""
        return self.segments[0][1]

    @property
    def canonical_id(self) -> str:
        return self.division_id

    @classmethod
    def parse(cls, raw: str) -> OcdDivisionIdKey:
        return cls(division_id=raw)


@dataclass(frozen=True, slots=True)
class ScdbJusticeIdKey:
    """Supreme Court Database (SCDB) numeric justice identifier (e.g. `1`, `78`, `118`).

    Closed roster of U.S. Supreme Court justices (`once_per_entity`): IDs
    `1..118` cover 116 distinct individuals because SCDB assigns separate IDs
    to non-consecutive tenures — Charles Evans Hughes (`63` `CEHughes1`
    1910–1916 and `75` `CEHughes2` 1930–1941) and John Rutledge (`2`
    `JRutledge1` 1789–1791, absent from votes, and `9` `JRutledge2` 1795).
    Under `once_per_entity`, consumers must end-date the earlier non-consecutive
    tenure (`63` with historical `valid_through`, e.g. `1916-06-10`; and `2` if
    ever loaded) so at most one ID is current at `as_of` and
    `guard:merge-gives-two-once-per-entity-values` passes. SCDB publisher
    sentinels (`-99` for missing justice in `SCDB_Legacy_07` and `0` for no
    agreement in `first_agreement`/`second_agreement`) are refused by the
    positive-integer grammar. Values are taken verbatim as published (no
    leading zeros, no whitespace); SCDB publishes no instance URN, so this key
    mints none.
    """

    justice_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.justice_id, str):
            raise KeyErrorDiagnostic(
                "KEY-SCDB-JUSTICE-FORMAT",
                f"SCDB justice ID must be a str, got {type(self.justice_id).__name__}",
                repr(self.justice_id),
            )
        if not re.fullmatch(SCDB_JUSTICE_ID_PATTERN, self.justice_id):
            raise KeyErrorDiagnostic(
                "KEY-SCDB-JUSTICE-FORMAT",
                "SCDB justice ID must be a positive ASCII integer with no leading zeros or whitespace",
                self.justice_id,
            )

    @property
    def canonical_id(self) -> str:
        return self.justice_id

    @classmethod
    def parse(cls, raw: str) -> ScdbJusticeIdKey:
        return cls(justice_id=raw)


@dataclass(frozen=True, slots=True)
class SenateNominationIdKey:
    """U.S. Senate presidential nomination event key (e.g. `117-pn-1783`, `119-pn-730-68`).

    Multiplicity is `multiple` — an event-key, never a person identity anchor.
    One nominee can hold multiple nominations across Congresses, and military or
    civilian bulk lists hold multiple unnamed nominees under one key. Zero or
    absent `part_number` is omitted rather than suffixed; duplicate snapshot
    rows in `nominations.parquet` require latest `update_date` deduplication in
    data. Values are taken verbatim as published (lowercase `pn`, positive ASCII
    integer segments, no whitespace or leading zeros); Congress publishes no
    instance URN, so this key mints none.
    """

    nomination_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.nomination_id, str):
            raise KeyErrorDiagnostic(
                "KEY-SENATE-NOMINATION-FORMAT",
                f"Senate nomination ID must be a str, got {type(self.nomination_id).__name__}",
                repr(self.nomination_id),
            )
        if not re.fullmatch(SENATE_NOMINATION_ID_PATTERN, self.nomination_id):
            raise KeyErrorDiagnostic(
                "KEY-SENATE-NOMINATION-FORMAT",
                "Senate nomination ID must match '<congress>-pn-<number>[-<part>]' with lowercase 'pn' and positive ASCII integers",
                self.nomination_id,
            )

    @property
    def congress(self) -> int:
        """Congress number (e.g. `117` in `117-pn-1783`)."""
        return int(self.nomination_id.split("-")[0])

    @property
    def number(self) -> int:
        """Presidential nomination sequence number within the Congress."""
        return int(self.nomination_id.split("-")[2])

    @property
    def part_number(self) -> int | None:
        """Partition number when partitioned (`>= 1`), or `None` when unparted."""
        parts = self.nomination_id.split("-")
        return int(parts[3]) if len(parts) == 4 else None

    @property
    def canonical_id(self) -> str:
        return self.nomination_id

    @classmethod
    def parse(cls, raw: str) -> SenateNominationIdKey:
        return cls(nomination_id=raw)


@dataclass(frozen=True, slots=True)
class RegulatoryDocumentKey:
    """Regulations.gov document identifier from a publisher document field.

    Validates the modern `<docket>-<sequence>` shape only (e.g.
    `ACF-2026-0595-0001`); legacy `*_FRDOC_*` spellings and opaque object IDs
    (e.g. `0900006480a18cfe`) are refused by design — keep the publisher's
    string. Shape alone cannot tell a document from a comment or a docket, and
    a comment can carry a null docket while its ID looks docket-prefixed
    (ODNI-2009-0004-0002), so this key derives no docket: dockets join only
    through publisher fields.
    """

    document_id: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.document_id, (URI_PREFIX_SPICYGOV_DOCUMENT,))
        norm = normalize_regsgov_identifier(value)
        if norm is None or not re.fullmatch(REGULATORY_DOCUMENT_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-REGULATORY-DOCUMENT-FORMAT",
                "Regulatory document ID must match docket-document sequence",
                self.document_id,
            )
        object.__setattr__(self, "document_id", norm)

    @property
    def canonical_id(self) -> str:
        return self.document_id

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX_SPICYGOV_DOCUMENT}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> RegulatoryDocumentKey:
        return cls(document_id=raw)


@dataclass(frozen=True, slots=True)
class RegulatoryCommentKey:
    """Regulations.gov public comment identifier from a publisher comment field.

    Validates the modern `<docket>-<sequence>` shape only (e.g.
    `ACF-2026-0595-0002`). As with `RegulatoryDocumentKey`, no docket is
    derived from the ID: the ODNI-2009-0004-0002 fixture is a real comment
    whose publisher `docketId` is null even though its ID looks
    docket-prefixed.
    """

    comment_id: str

    def __post_init__(self) -> None:
        _, value = _split_prefix(self.comment_id, (URI_PREFIX_SPICYGOV_COMMENT,))
        norm = normalize_regsgov_identifier(value)
        if norm is None or not re.fullmatch(REGULATORY_COMMENT_PATTERN, norm):
            raise KeyErrorDiagnostic(
                "KEY-REGULATORY-COMMENT-FORMAT",
                "Regulatory comment ID must match docket-comment sequence",
                self.comment_id,
            )
        object.__setattr__(self, "comment_id", norm)

    @property
    def canonical_id(self) -> str:
        return self.comment_id

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX_SPICYGOV_COMMENT}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str) -> RegulatoryCommentKey:
        return cls(comment_id=raw)


@dataclass(frozen=True, slots=True)
class RegulatoryLegislativeBridgeKey:
    """Cross-product link bridging a regulatory docket/rule to a legislative bill.

    The relationship type is part of the key's identity: a docket can relate to
    the same bill as statutory authority and, separately, as a subject
    reference, and the two assertions must never collapse into one URN.
    Who asserted the link and on what evidence are attributes, carried for the
    bridge table's provenance columns, never part of identity.
    """

    docket_key: RegulatoryDocketKey
    bill_key: CongressBillKey
    relationship_type: str = "statutory_authority"
    asserted_by: str | None = field(default=None, compare=False)
    evidence_locator: str | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.docket_key, RegulatoryDocketKey):
            object.__setattr__(self, "docket_key", RegulatoryDocketKey.parse(str(self.docket_key)))
        if not isinstance(self.bill_key, CongressBillKey):
            object.__setattr__(self, "bill_key", CongressBillKey.parse(str(self.bill_key)))
        norm_rel = self.relationship_type.strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", norm_rel or ""):
            raise KeyErrorDiagnostic(
                "KEY-BRIDGE-RELATIONSHIP-INVALID",
                "Relationship type must be a non-empty lowercase token",
                self.relationship_type,
            )
        object.__setattr__(self, "relationship_type", norm_rel)

    @property
    def canonical_id(self) -> str:
        """Canonical format: `<docket_id>:<bill_id>:<relationship_type>`."""
        return f"{self.docket_key.canonical_id}:{self.bill_key.canonical_id}:{self.relationship_type}"

    @property
    def uri(self) -> str:
        """Formal URI: `urn:ddk:bridge:reg-leg:<docket_id>:<bill_id>:<relationship_type>`."""
        return f"{URI_PREFIX_REGULATORY_LEGISLATIVE_BRIDGE}{self.canonical_id}"

    @classmethod
    def parse(cls, raw: str, relationship_type: str | None = None) -> RegulatoryLegislativeBridgeKey:
        """Parse a 2- or 3-segment bridge key.

        The relationship type is identity (REF-082), so a key that embeds one
        and a caller that states a different one are two different assertions:
        that conflict is refused, never silently resolved in either direction.
        """
        _, cleaned = _split_prefix(raw, (URI_PREFIX_REGULATORY_LEGISLATIVE_BRIDGE,))
        parts = cleaned.split(":")
        if len(parts) == 3:
            docket_part, bill_part, embedded = parts
            stated = relationship_type.strip().lower() if relationship_type is not None else None
            if stated is not None and stated != embedded.strip().lower():
                raise KeyErrorDiagnostic(
                    "KEY-BRIDGE-RELATIONSHIP-CONFLICT",
                    f"Key embeds relationship type {embedded!r} but the caller stated {relationship_type!r}",
                    raw,
                )
            relationship_type = embedded
        elif len(parts) == 2:
            docket_part, bill_part = parts
            if relationship_type is None:
                relationship_type = "statutory_authority"
        else:
            raise KeyErrorDiagnostic(
                "KEY-BRIDGE-FORMAT",
                "Regulatory-legislative bridge key must match '<docket_id>:<bill_id>[:<relationship_type>]'",
                raw,
            )
        return cls(
            docket_key=RegulatoryDocketKey.parse(docket_part),
            bill_key=CongressBillKey.parse(bill_part),
            relationship_type=relationship_type,
        )


# Definition objects with no packaged JSON: the legacy inverted bill form and
# the composite bridge. The bridge definition carries the asserted-by and
# evidence columns every bridge row must ship with.
INVERTED_BILL_DEFINITION: dict[str, Any] = {
    "logicalType": "string",
    "required": True,
    "logicalTypeOptions": {"pattern": INVERTED_BILL_PATTERN},
    "description": "Legacy inverted bill identifier formatted as <bill_type><bill_number>-<congress>.",
    "customProperties": [
        {"vendor": "ddk", "property": "concept", "value": "urn:ddk:legacy:concept:bill-id"},
        {"vendor": "ddk", "property": "conceptKind", "value": "identifier"},
        {"vendor": "ddk", "property": "iriTemplate", "value": "https://congress.gov/bill/{value}"},
    ],
}

REGULATORY_LEGISLATIVE_BRIDGE_DEFINITION: dict[str, Any] = {
    "logicalType": "object",
    "required": True,
    "properties": [
        {
            "name": "docket_id",
            "logicalType": "string",
            "required": True,
            "logicalTypeOptions": {"pattern": REGULATORY_DOCKET_PATTERN},
            "description": "Regulations.gov docket identifier.",
            "customProperties": [
                {"vendor": "ddk", "property": "concept", "value": CONCEPT_REGULATORY_DOCKET_ID},
            ],
        },
        {
            "name": "bill_id",
            "logicalType": "string",
            "required": True,
            "logicalTypeOptions": {"pattern": CANONICAL_BILL_PATTERN},
            "description": "Canonical federal bill identifier.",
            "customProperties": [
                {"vendor": "ddk", "property": "concept", "value": CONCEPT_BILL_ID},
            ],
        },
        {
            "name": "relationship_type",
            "logicalType": "string",
            "required": True,
            "logicalTypeOptions": {"pattern": r"^[a-z][a-z0-9_]*$"},
            "description": "Relationship type bridging regulatory docket to legislative measure; part of the bridge identity.",
        },
        {
            "name": "asserted_by",
            "logicalType": "string",
            "required": True,
            "description": "Actor or method@version that asserted this bridge.",
        },
        {
            "name": "evidence_locator",
            "logicalType": "string",
            "required": True,
            "description": "Locator of the evidence (document, span, or source row) the assertion rests on.",
        },
    ],
    "description": "Cross-product link bridging a regulatory docket to an authorizing or related legislative bill.",
    "customProperties": [
        {"vendor": "ddk", "property": "concept", "value": CONCEPT_REGULATORY_LEGISLATIVE_BRIDGE},
        {"vendor": "ddk", "property": "conceptKind", "value": "identifier"},
    ],
}
