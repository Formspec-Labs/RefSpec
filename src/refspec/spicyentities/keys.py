"""Canonical cross-product typed identifier parsers, formatters, and ODCS definitions.

Shared Python keys for SpicyEntities, SpicyCongress, and SpicyGov:
- Canonical entities: `PersonKey` (`person:<slug/uuid>`) and `OrganizationKey` (`org:<slug/uuid>`)
- Legislative measures & votes: `CongressBillKey` (`119-hr-1`), `RollCallKey` (`119-house-2-99`),
  `BioguideKey` (`P000197`), `GovInfoPackageKey` (`BILLS-119hr1ih`),
  `SenateNominationIdKey` (`117-pn-1783`)
- Regulatory actions: `RinKey` (`0970-AD30`), `DocketKey` / `RegulatoryDocketKey` (`ACF-2026-0595`),
  `RegulatoryDocumentKey`, `RegulatoryCommentKey`, `FederalRegisterDocKey` (`2026-16134`)
- Campaign finance, lobbying, procurement, corporate, healthcare & judicial registries:
  `FecCandidateKey`, `FecCommitteeKey`, `LdaLobbyistIdKey`, `UeiKey`, `EinKey`, `SecCikKey`,
  `NpiKey`, `FjcJudgeKey`, `CourtListenerPersonIdKey`, `ScdbJusticeIdKey`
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
from typing import Any, Literal

from spicy_docs.interpretation.iri_minting import (
    _publication_day,
    is_a_refused_federal_register_collision,
    mint_federal_register_document_iri,
    mint_regulations_gov_docket_iri,
    mint_rin_iri,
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
    "BILL_DEFINITION",
    "BIOGUIDE_DEFINITION",
    "BIOGUIDE_PATTERN",
    "CANONICAL_BILL_DEFINITION",
    "CANONICAL_BILL_PATTERN",
    "CFR_REFERENCE_PATTERN",
    "CONCEPT_BILL_ID",
    "CONCEPT_BIOGUIDE_ID",
    "CONCEPT_CFR_REFERENCE",
    "CONCEPT_COMMITTEE_CODE",
    "CONCEPT_COURTLISTENER_CLUSTER_ID",
    "CONCEPT_COURTLISTENER_COURT_ID",
    "CONCEPT_COURTLISTENER_PERSON_ID",
    "CONCEPT_EIN",
    "CONCEPT_EVENT_ID",
    "CONCEPT_FEC_CANDIDATE_ID",
    "CONCEPT_FEC_COMMITTEE_ID",
    "CONCEPT_FEDERAL_REGISTER_DOC",
    "CONCEPT_FJC_NID",
    "CONCEPT_GOVINFO_PACKAGE_ID",
    "CONCEPT_LDA_CLIENT_ID",
    "CONCEPT_LDA_LOBBYIST_ID",
    "CONCEPT_LDA_REGISTRANT_ID",
    "CONCEPT_NPI",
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
    "CONCEPT_UEI",
    "CONCEPT_WITNESS_KEY",
    "COURTLISTENER_CLUSTER_ID_PATTERN",
    "COURTLISTENER_COURT_ID_PATTERN",
    "COURTLISTENER_PERSON_ID_PATTERN",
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
    "HOUSE_COMMITTEE_CODE_PATTERN",
    "HOUSE_EVENT_ID_PATTERN",
    "INVERTED_BILL_DEFINITION",
    "INVERTED_BILL_PATTERN",
    "LDA_CLIENT_ID_PATTERN",
    "LDA_LOBBYIST_ID_PATTERN",
    "LDA_REGISTRANT_ID_PATTERN",
    "NPI_PATTERN",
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
    "VALID_BILL_TYPES",
    "VALID_CHAMBERS",
    "WIKIDATA_BIOGUIDE_ID",
    "WITNESS_KEY_PATTERN",
    "BillKey",
    "BioguideKey",
    "CongressBillKey",
    "CourtListenerPersonIdKey",
    "DocketKey",
    "EinKey",
    "FecCandidateKey",
    "FecCommitteeKey",
    "FederalRegisterDocKey",
    "FjcJudgeKey",
    "GovInfoPackageKey",
    "KeyErrorDiagnostic",
    "LdaLobbyistIdKey",
    "NpiKey",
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
    "UeiKey",
    "WitnessAppearanceKey",
]

_DEFINITIONS = load_all_definitions()


def _pattern(name: str) -> str:
    """Read a definition's canonical regex pattern from its packaged JSON."""
    return _DEFINITIONS[name]["logicalTypeOptions"]["pattern"]


# Standard ODCS shared property definition objects for canonical keys
PERSON_ID_DEFINITION = _DEFINITIONS["person-id"]
ORG_ID_DEFINITION = _DEFINITIONS["org-id"]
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
COURTLISTENER_PERSON_ID_PATTERN = _pattern("courtlistener-person-id")
SCDB_JUSTICE_ID_PATTERN = _pattern("scdb-justice-id")
SENATE_NOMINATION_ID_PATTERN = _pattern("senate-nomination-id")
PUBLISHER_DATE_TEXT_PATTERN = _pattern("publisher-date-text")
WITNESS_KEY_PATTERN = _pattern("ct-witness-appearance-key")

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

# Concept URNs, read from the packaged definitions, and external authority links
WIKIDATA_BIOGUIDE_ID = "https://www.wikidata.org/entity/P1157"


def _concept(name: str) -> str:
    urn = definition_concept_urn(_DEFINITIONS[name])
    if urn is None:
        raise ValueError(f"Definition {name!r} declares no ddk concept URN")
    return urn


CONCEPT_PERSON_ID = _concept("person-id")
CONCEPT_ORG_ID = _concept("org-id")
CONCEPT_UEI = _concept("uei")
CONCEPT_EIN = _concept("ein")
CONCEPT_SEC_CIK = _concept("sec-cik")
CONCEPT_NPI = _concept("npi")
CONCEPT_FJC_NID = _concept("fjc-nid")
CONCEPT_COURTLISTENER_CLUSTER_ID = _concept("courtlistener-cluster-id")
CONCEPT_COURTLISTENER_COURT_ID = _concept("courtlistener-court-id")
CONCEPT_COURTLISTENER_PERSON_ID = _concept("courtlistener-person-id")
CONCEPT_SCDB_JUSTICE_ID = _concept("scdb-justice-id")
CONCEPT_SENATE_NOMINATION_ID = _concept("senate-nomination-id")
CONCEPT_WITNESS_KEY = _concept("ct-witness-appearance-key")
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
