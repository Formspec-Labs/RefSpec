"""Consumer keys for regulation identifiers, dockets, and Federal Register documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from spicy_docs.interpretation.iri_minting import (
    _publication_day,
    is_a_refused_federal_register_collision,
    mint_federal_register_document_iri,
    mint_regulations_gov_docket_iri,
    mint_rin_iri,
)

from refspec.registry.identifier_shapes import (
    _DASHES,
    fr_document_form,
    is_federal_register_document_number,
    normalize_docket_reference,
    normalize_rin,
)
from refspec.spicyentities.definitions import definition_concept_urn, load_definition

__all__ = [
    "BILL_DEFINITION",
    "BIOGUIDE_DEFINITION",
    "CANONICAL_BILL_DEFINITION",
    "CONCEPT_FEDERAL_REGISTER_DOC",
    "CONCEPT_REGULATORY_DOCKET_ID",
    "CONCEPT_RIN",
    "FEDERAL_REGISTER_DOC_DEFINITION",
    "FEDERAL_REGISTER_DOC_PATTERN",
    "REGULATORY_DOCKET_DEFINITION",
    "REGULATORY_DOCKET_PATTERN",
    "RIN_DEFINITION",
    "RIN_PATTERN",
    "URI_PREFIX_FEDERAL_REGISTER_DOC",
    "URI_PREFIX_RIN",
    "URI_PREFIX_SPICYGOV_DOCKET",
    "WIKIDATA_BIOGUIDE_ID",
    "DocketKey",
    "FederalRegisterDocKey",
    "KeyErrorDiagnostic",
    "RegulatoryDocketKey",
    "RinKey",
]

BILL_DEFINITION = load_definition("bill-id")
CANONICAL_BILL_DEFINITION = BILL_DEFINITION
BIOGUIDE_DEFINITION = load_definition("bioguide-id")
RIN_DEFINITION = load_definition("rin")
FEDERAL_REGISTER_DOC_DEFINITION = load_definition("federal-register-document-number")
REGULATORY_DOCKET_DEFINITION = load_definition("regulations-gov-docket-id")

WIKIDATA_BIOGUIDE_ID = "https://www.wikidata.org/entity/P1157"

RIN_PATTERN = RIN_DEFINITION["logicalTypeOptions"]["pattern"]
FEDERAL_REGISTER_DOC_PATTERN = FEDERAL_REGISTER_DOC_DEFINITION["logicalTypeOptions"]["pattern"]
REGULATORY_DOCKET_PATTERN = REGULATORY_DOCKET_DEFINITION["logicalTypeOptions"]["pattern"]

CONCEPT_RIN = definition_concept_urn(RIN_DEFINITION)
CONCEPT_FEDERAL_REGISTER_DOC = definition_concept_urn(FEDERAL_REGISTER_DOC_DEFINITION)
CONCEPT_REGULATORY_DOCKET_ID = definition_concept_urn(REGULATORY_DOCKET_DEFINITION)

URI_PREFIX_RIN = "urn:regulatory:rin:"
URI_PREFIX_FEDERAL_REGISTER_DOC = "urn:federalregister:document:"
URI_PREFIX_SPICYGOV_DOCKET = "urn:spicygov:docket:"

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
