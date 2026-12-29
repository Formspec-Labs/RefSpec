"""Read pinned CourtListener courts and explicit citations on the JS-044 form."""

import os
import re
from heapq import merge
from pathlib import Path
from tempfile import TemporaryDirectory

from refspec.civic.cfr import REPO_ROOT
from refspec.registry.citation_grammar import (
    UscCitationOccurrence,
    find_public_law_citations,
    find_statute_citations,
    find_usc_citations,
)
from refspec.registry.courtlistener_codes import (
    COURTLISTENER_IDENTIFIER_AUTHORITY_URI,
    COURTLISTENER_JURISDICTIONS_URL,
    CourtListenerJurisdictionsSnapshotPin,
    acquire_courtlistener_jurisdictions_page,
    parse_courtlistener_jurisdictions_page,
)
from refspec.registry.infrastructure.artifact_serialization import sha256_digest
from refspec.registry.nature_of_suit_codes import (
    NatureOfSuitCodeDescriptions,
    parse_nature_of_suit_code_descriptions,
)
from refspec.registry.usc_section_oracle import UscSectionOracle

COURTLISTENER_FILENAME = "courtlistener-jurisdictions-zyte.html"
COURTLISTENER_PIN = CourtListenerJurisdictionsSnapshotPin(
    source_url=COURTLISTENER_JURISDICTIONS_URL,
    retrieved_at="2026-08-03T00:00:00Z",
    expected_sha256="sha256:883446028b029078c032bfe7c3545f9e109bb328c79ec486fbbbdbf35580b292",
    expected_byte_length=3_156_029,
)
DEFAULT_SOURCES = REPO_ROOT / "output/registry-real-data-sources"
JS_044_LAYOUT = REPO_ROOT / "tests/fixtures/nature_of_suit_codes/js_044_code_descriptions.layout.txt"
JS_044_SHA256 = "sha256:dcb5ac0d1da85ad597d1e7ae07e91b6b8193e6eb19ae6403a050607eebfde1f2"
OPEN_ENDED_REFUSAL = "usc_open_ended_reference_unresolved"
OPEN_ENDED_TAIL = re.compile(r"\s*(?:,\s*)?et\.?\s+seq\b\.?", re.IGNORECASE)

JURISDICTION_TYPES = frozenset(
    {
        "Committee",
        "Federal Appellate",
        "Federal Bankruptcy",
        "Federal Bankruptcy Panel",
        "Federal District",
        "Federal Special",
        "International",
        "Military Appellate",
        "State Appellate",
        "State Attorney General",
        "State Special",
        "State Supreme",
        "State Trial",
        "Territory Appellate",
        "Territory Supreme",
        "Territory Trial",
        "Tribal Appellate",
        "Tribal Special",
        "Tribal Supreme",
        "Tribal Trial",
    }
)


def courtlistener_source_path(sources_dir: Path | str | None = None) -> Path:
    """Resolve the explicit directory, the configured input, or the default capture."""
    if sources_dir is not None:
        return Path(sources_dir) / COURTLISTENER_FILENAME
    if path := os.environ.get("REFSPEC_COURTLISTENER_JURISDICTIONS_PATH", "").strip():
        return Path(path)
    directory = Path(os.environ.get("REFSPEC_REGISTRY_SOURCES", "").strip() or DEFAULT_SOURCES)
    return directory / COURTLISTENER_FILENAME


def read_courtlistener_courts(sources_dir: Path | None = None) -> list[dict]:
    """Read one row per CourtListener court, preserving the publisher's ID and classification."""
    source_path = courtlistener_source_path(sources_dir)
    # A fresh store verifies this build's input even when a previous build used the same pin.
    with TemporaryDirectory() as temporary:
        acquired = acquire_courtlistener_jurisdictions_page(COURTLISTENER_PIN, Path(temporary), source_path=source_path)
        parsed = parse_courtlistener_jurisdictions_page(acquired)
    return [
        {
            "court_id": court_id,
            "name": row.name,
            "jurisdiction_type": row.jurisdiction_type,
            "jurisdiction_type_is_malformed": (
                row.jurisdiction_type is not None and row.jurisdiction_type not in JURISDICTION_TYPES
            ),
            "citation_abbreviation": row.citation_abbreviation,
            "start_date": None if row.start_date == "Unknown" else row.start_date,
            "end_date": None if row.end_date == "Unknown" else row.end_date,
            "in_use": row.in_use,
            "modified_at": row.modified or None,
            "source_ordinal": row.source_ordinal,
            "source_sha256": parsed.source_sha256,
            "resource_url": f"{COURTLISTENER_IDENTIFIER_AUTHORITY_URI}?court={court_id}",
        }
        for court_id, row in parsed.by_court_id().items()
    ]


def read_js_044(path: Path = JS_044_LAYOUT) -> NatureOfSuitCodeDescriptions:
    """Check the pinned layout bytes before parsing the 93 published entries."""
    payload = path.read_bytes()
    digest = sha256_digest(payload)
    if digest != JS_044_SHA256:
        raise ValueError(f"JS-044 layout digest drift: expected {JS_044_SHA256}, got {digest}")
    return parse_nature_of_suit_code_descriptions(payload)


def extract_nature_of_suit_authorities(source: NatureOfSuitCodeDescriptions, oracle: UscSectionOracle) -> list[dict]:
    """Extract each field's first occurrence of a citation and verify U.S. Code section endpoints."""
    rows: dict[tuple[str, str, str, str], dict] = {}
    for entry in source.entries:
        for field, text in (("title", entry.title), ("description", entry.description)):
            # All three finders return occurrences in span order.
            hits = merge(
                find_usc_citations(text),
                find_public_law_citations(text),
                find_statute_citations(text),
                key=lambda occurrence: (occurrence.start, occurrence.end),
            )
            for hit in hits:
                citation = hit.citation
                title, section, last = citation.usc_title, citation.usc_section, citation.usc_section_end
                pinpoint = refusal = oracle_verdict = None
                char_end = hit.end
                open_ended = False
                if isinstance(hit, UscCitationOccurrence):
                    refusal = hit.refusal
                    if refusal not in (None, OPEN_ENDED_REFUSAL):
                        raise ValueError(
                            f"JS-044 {entry.code} {field}: U.S. Code citation {hit.text!r} has parser refusal {refusal!r}"
                        )
                    if title is None or section is None:
                        continue
                    for endpoint in (section, last):
                        if endpoint is None:
                            continue
                        verdict = oracle.section_verdict(title, endpoint, appendix=citation.usc_appendix).verdict
                        if verdict != "exists":
                            location = "appendix section" if citation.usc_appendix else "section"
                            raise ValueError(
                                f"JS-044 {entry.code} {field}: U.S. Code {location} {title}:{endpoint} "
                                f"has oracle verdict {verdict!r}"
                            )
                    oracle_verdict = "exists"
                    pinpoint = "".join(f"({part})" for part in hit.pinpoint) or None
                    # Code 330 prints "45 U.S.C. § 51, et. seq." The grammar ends at 51.
                    qualifier = OPEN_ENDED_TAIL.match(text, char_end)
                    if qualifier is not None:
                        char_end = qualifier.end()
                    open_ended = refusal == OPEN_ENDED_REFUSAL or qualifier is not None
                    authority_type = "usc_range" if last is not None else "usc_section"
                    canonical_ref = f"{title}:{section}{pinpoint or ''}"
                    if last is not None:
                        end_pinpoint = "".join(f"({part})" for part in hit.range_end_pinpoint)
                        canonical_ref += f"-{last}{end_pinpoint}"
                elif citation.public_law is not None:
                    authority_type, canonical_ref = "public_law", citation.public_law
                elif citation.statute_volume is not None and citation.statute_page is not None:
                    authority_type = "statute_at_large"
                    canonical_ref = f"{citation.statute_volume}-Stat-{citation.statute_page}"
                else:
                    continue

                key = entry.code, authority_type, canonical_ref, field
                rows.setdefault(
                    key,
                    {
                        "nos_code": entry.code,
                        "nos_title": entry.title,
                        "authority_type": authority_type,
                        "canonical_ref": canonical_ref,
                        "usc_title": title,
                        "usc_section": section,
                        "usc_section_end": last,
                        "pinpoint": pinpoint,
                        "public_law": citation.public_law,
                        "statute_volume": citation.statute_volume,
                        "statute_page": citation.statute_page,
                        "open_ended": open_ended,
                        "parser_refusal": refusal,
                        "oracle_verdict": oracle_verdict,
                        "source_field": field,
                        "source_text": text[hit.start : char_end],
                        "char_start": hit.start,
                        "char_end": char_end,
                        "source_sha256": source.source_sha256,
                    },
                )
    return list(rows.values())


def read_nature_of_suit_authorities() -> list[dict]:
    """Scan both columns of every pinned JS-044 entry with the shared citation grammar."""
    source = read_js_044()
    return extract_nature_of_suit_authorities(source, UscSectionOracle.from_repository(REPO_ROOT))
