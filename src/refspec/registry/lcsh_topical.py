"""Streaming readers for bounded or URI-selected LCSH authority subsets.

The Library of Congress publishes every LCSH authority class as one MADS/SKOS
JSON-LD graph per line in one bulk ndjson.gz distribution
(id.loc.gov/download/authorities/subjects.madsrdf.jsonld.gz, linked from
https://id.loc.gov/authorities/subjects.html); the catalog marks LCSH mapping
only. Readers retain a bounded topical subset, selected publisher IRIs or
the consolidated Atlas selection. The topical reader requires an LCCN and skips non-topical
lines; the URI-selected reader requires only the source fields common to every
aligned authority and never mints a replacement identifier when an LCCN is
absent, and every retained record keeps the publisher concept IRI and exact
source line. Entry points take bytes, an iterable of lines, or an explicit
local path, and importing this module never opens a network connection.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
import urllib.parse
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refspec.registry.infrastructure.source_controlled_resource import (
    ResourceUse,
    SourceControlledResourceBundle,
    build_source_controlled_resource_bundle,
)
from refspec.storage import canonical_json

LCSH_SUBJECTS_SCHEME_IRI = "http://id.loc.gov/authorities/subjects"
LCSH_AUTHORITIES_PAGE_URL = "https://id.loc.gov/authorities/subjects.html"
LCSH_TOPICAL_MADS_NDJSON_URL = "https://id.loc.gov/download/authorities/subjects.madsrdf.jsonld.gz"
LCSH_EXPECTED_CONTEXT_URL = "http://id.loc.gov/authorities/subjects/context.json"

# The JSON-LD terms this reader recognizes, kept exactly as LOC publishes
# them (compacted, using the record's own context). This is not a general
# JSON-LD expander: a differently bound context would be refused, not
# silently reinterpreted.
_AUTHORITY_TYPE_TERM = "madsrdf:Authority"
_DEPRECATED_AUTHORITY_TYPE_TERM = "madsrdf:DeprecatedAuthority"
_TOPIC_TYPE_TERM = "madsrdf:Topic"
_LCCN_FIELD = "identifiers:lccn"
_AUTHORITATIVE_LABEL_FIELD = "madsrdf:authoritativeLabel"
_BROADER_FIELD = "madsrdf:hasBroaderAuthority"
_NARROWER_FIELD = "madsrdf:hasNarrowerAuthority"
_RECIPROCAL_FIELD = "madsrdf:hasReciprocalAuthority"
_COLLECTION_FIELD = "madsrdf:isMemberOfMADSCollection"
_NOTE_FIELD = "madsrdf:note"
_VARIANT_FIELD = "madsrdf:hasVariant"
_VARIANT_LABEL_FIELD = "madsrdf:variantLabel"
_USE_INSTEAD_FIELD = "madsrdf:useInstead"
_DELETION_NOTE_FIELD = "madsrdf:deletionNote"

LCSH_LCCN_IDENTIFIER_KIND = "publisherLccn"
LCSH_CONCEPT_URI_IDENTIFIER_KIND = "publisherConceptUri"
LCSH_TOPICAL_ELIGIBLE_USES: tuple[ResourceUse, ...] = (
    "searchExpansion",
    "mappingReference",
)

# LCSH is mapping-only in RefSpec. Even when a caller points this reader at
# the publisher's full bulk file, one call cannot turn it into a complete
# classifier pool by omitting ``max_records``.
MAX_TOPICAL_SUBSET_RECORDS = 1_000

# A real sample captured 2026-08-03 via a bounded byte-range read of the URL
# above (never the whole 140+ MB distribution). These six lines are
# byte-exact excerpts of that response: three madsrdf:Topic authority
# records plus three non-Topic authority records used to exercise the
# topical filter. Pinning catches an accidental fixture edit that would
# silently stop testing real source bytes.
LCSH_TOPICAL_MINI_FIXTURE_SHA256 = "sha256:42b4ef9de8b905de05015c5154b5182307c7ed3b21b6058231c11e09ced0391f"
LCSH_TOPICAL_MINI_FIXTURE_BYTE_LENGTH = 21599


class LcshTopicalError(ValueError):
    """An LCSH ndjson line or subset capture cannot be preserved without guessing."""


def _sha256(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _require_absolute_iri(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise LcshTopicalError(f"{label} must be a non-empty string")
    parsed = urllib.parse.urlsplit(value)
    if not parsed.scheme or not parsed.netloc:
        raise LcshTopicalError(f"{label} must be an absolute IRI, got {value!r}")
    return value


def _term_set(value: object, *, label: str) -> frozenset[str]:
    if value is None:
        return frozenset()
    if isinstance(value, str):
        return frozenset({value})
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return frozenset(value)
    raise LcshTopicalError(f"{label} @type must be a string or array of strings")


def _as_ref_list(value: object, *, label: str) -> tuple[Mapping[str, Any], ...]:
    if value is None:
        return ()
    if isinstance(value, Mapping):
        return (value,)
    if isinstance(value, list):
        if not all(isinstance(item, Mapping) for item in value):
            raise LcshTopicalError(f"{label} must contain only JSON-LD references")
        return tuple(value)
    raise LcshTopicalError(f"{label} must be a JSON-LD reference or an array of references")


@dataclass(frozen=True, slots=True)
class LcshTopicalLabel:
    """One MADS label with its required language tag."""

    value: str
    language: str


def _require_label(value: object, *, label: str) -> LcshTopicalLabel:
    if not isinstance(value, Mapping):
        raise LcshTopicalError(f"{label} must be an object")
    text = value.get("@value")
    language = value.get("@language")
    if not isinstance(text, str) or not text:
        raise LcshTopicalError(f"{label} must have a non-empty @value")
    if not isinstance(language, str) or not language:
        raise LcshTopicalError(f"{label} is missing a language tag")
    return LcshTopicalLabel(value=text, language=language)


@dataclass(frozen=True, slots=True)
class LcshTopicalRecord:
    """One retained LCSH authority, with its exact source line.

    ``use_instead_iris`` and ``deletion_note`` are only ever non-empty for a
    deprecated authority (``madsrdf:DeprecatedAuthority`` in
    ``authority_types``): LC's own successor pointer and removal rationale,
    preserved verbatim rather than resolved or dropped.
    """

    concept_iri: str
    lccn: str | None
    preferred_label: LcshTopicalLabel
    variant_labels: tuple[LcshTopicalLabel, ...]
    broader_iris: tuple[str, ...]
    authority_types: tuple[str, ...]
    source_url: str
    line_number: int
    raw_line: bytes
    use_instead_iris: tuple[str, ...] = ()
    deletion_note: LcshTopicalLabel | None = None
    collection_iris: tuple[str, ...] = ()
    narrower_iris: tuple[str, ...] = ()
    reciprocal_iris: tuple[str, ...] = ()
    blank_reciprocal_count: int = 0
    notes: tuple[str, ...] = ()

    @property
    def source_sha256(self) -> str:
        """The digest of this record's exact ndjson line, computed at read time."""

        return _sha256(self.raw_line)

    @property
    def source_byte_length(self) -> int:
        return len(self.raw_line)

    @property
    def is_deprecated(self) -> bool:
        """True for a record LC itself marks ``madsrdf:DeprecatedAuthority``."""

        return _DEPRECATED_AUTHORITY_TYPE_TERM in self.authority_types

    @property
    def cataloging_notes(self) -> tuple[str, ...]:
        """LC publishes subdivision instructions under the same field as scope notes."""
        if LCSH_SUBJECTS_SCHEME_IRI + "/collection_Subdivisions" in self.collection_iris:
            return self.notes
        return tuple(note for note in self.notes if note.lstrip().casefold().startswith(("use as a", "use under")))


def _authority_targets(authority: Mapping[str, Any], field: str) -> tuple[tuple[str, ...], int]:
    """Read named endpoints without converting LC's local blank nodes to IRIs."""
    targets = set()
    blanks = 0
    for ref in _as_ref_list(authority.get(field), label=field):
        target = ref.get("@id")
        if isinstance(target, str) and target.startswith("_:"):
            blanks += 1
        else:
            targets.add(_require_absolute_iri(target, field))
    return tuple(sorted(targets)), blanks


def _parse_lcsh_authority_ndjson_line(
    line: bytes,
    *,
    source_url: str,
    line_number: int,
    require_topic: bool,
    require_lccn: bool,
    admit_deprecated: bool = False,
    permit_blank_broader: bool = False,
    tolerate_repeated_variant_labels: bool = False,
) -> LcshTopicalRecord | None:
    """Parse one authority line, optionally retaining only topical headings.

    Only the exact input bytes are retained as source evidence: a trailing
    newline (the ndjson line separator, not JSON-LD content) is stripped
    before pinning, everything else is kept byte-for-byte.

    ``admit_deprecated`` widens the top-level authority match from
    ``madsrdf:Authority`` alone to also accept a ``madsrdf:DeprecatedAuthority``
    node. LC gives a deprecated authority no ``madsrdf:authoritativeLabel``;
    it carries only ``madsrdf:variantLabel`` (the record is itself typed
    ``madsrdf:Variant``), so that becomes this record's ``preferred_label``.
    Callers that never pass ``admit_deprecated=True`` see no behavior change.

    ``permit_blank_broader`` silently excludes a ``madsrdf:hasBroaderAuthority``
    target that names an unaddressable blank node instead of failing the
    whole record; callers that never pass it see no behavior change.

    ``tolerate_repeated_variant_labels`` silently deduplicates two
    ``madsrdf:hasVariant`` references that resolve to the identical value and
    language, instead of failing the whole record; callers that never pass it
    see no behavior change.
    """

    if not isinstance(line, bytes):
        raise LcshTopicalError("an ndjson line must be bytes")
    raw = line.rstrip(b"\r\n")
    if not raw.strip():
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise LcshTopicalError(f"line {line_number} is not valid UTF-8 at byte {error.start}") from error
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise LcshTopicalError(f"line {line_number} is not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise LcshTopicalError(f"line {line_number} must decode to a JSON object")
    if document.get("@context") != LCSH_EXPECTED_CONTEXT_URL:
        raise LcshTopicalError(f"line {line_number} does not use the expected @context {LCSH_EXPECTED_CONTEXT_URL!r}")
    graph = document.get("@graph")
    if not isinstance(graph, list) or not graph:
        raise LcshTopicalError(f"line {line_number} lacks a non-empty @graph array")

    by_id: dict[str, Mapping[str, Any]] = {}
    for node in graph:
        if not isinstance(node, Mapping):
            raise LcshTopicalError(f"line {line_number} contains a non-object @graph node")
        node_id = node.get("@id")
        if not isinstance(node_id, str) or not node_id:
            raise LcshTopicalError(f"line {line_number} contains a @graph node without an @id")
        if node_id in by_id:
            raise LcshTopicalError(f"line {line_number} repeats @graph node @id {node_id!r}")
        by_id[node_id] = node

    def _is_authority_node(node: Mapping[str, Any]) -> bool:
        node_types = _term_set(node.get("@type"), label=f"line {line_number} node")
        if _AUTHORITY_TYPE_TERM in node_types:
            return True
        return admit_deprecated and _DEPRECATED_AUTHORITY_TYPE_TERM in node_types

    authorities = [node for node in graph if _is_authority_node(node)]
    document_id = document.get("@id")
    expected_prefix = "/authorities/subjects/"
    if not isinstance(document_id, str) or not document_id.startswith(expected_prefix):
        raise LcshTopicalError(
            f"line {line_number} has an invalid top-level LCSH authority @id"
        )
    expected_authority_iri = (
        LCSH_SUBJECTS_SCHEME_IRI + "/" + document_id.removeprefix(expected_prefix)
    )
    authorities = [
        node for node in authorities if node.get("@id") == expected_authority_iri
    ]
    if len(authorities) != 1:
        raise LcshTopicalError(
            f"line {line_number} must contain exactly one top-level {_AUTHORITY_TYPE_TERM} node, "
            f"found {len(authorities)}"
        )
    authority = authorities[0]
    types = _term_set(authority.get("@type"), label=f"line {line_number} authority")
    is_deprecated = _DEPRECATED_AUTHORITY_TYPE_TERM in types
    if is_deprecated and _AUTHORITY_TYPE_TERM in types:
        raise LcshTopicalError(f"line {line_number} authority is both active and deprecated")
    if require_topic and _TOPIC_TYPE_TERM not in types:
        return None

    concept_iri = _require_absolute_iri(authority.get("@id"), f"line {line_number} authority @id")
    lccn = authority.get(_LCCN_FIELD)
    if lccn is not None and (not isinstance(lccn, str) or not lccn.strip()):
        raise LcshTopicalError(f"{concept_iri} has an invalid {_LCCN_FIELD}")
    if require_lccn and lccn is None:
        raise LcshTopicalError(f"{concept_iri} lacks a non-empty {_LCCN_FIELD}")

    if is_deprecated:
        preferred_label = _require_label(
            authority.get(_VARIANT_LABEL_FIELD),
            label=f"{concept_iri} {_VARIANT_LABEL_FIELD}",
        )
    else:
        preferred_label = _require_label(
            authority.get(_AUTHORITATIVE_LABEL_FIELD),
            label=f"{concept_iri} {_AUTHORITATIVE_LABEL_FIELD}",
        )

    broader_refs = _as_ref_list(authority.get(_BROADER_FIELD), label=f"{concept_iri} {_BROADER_FIELD}")
    if permit_blank_broader:
        # LC occasionally supplies no absolute IRI for a broader authority,
        # only an unaddressable blank node. That target is unusable as an
        # Atlas relation object, so it is silently excluded here rather than
        # failing the whole record; nothing downstream asserts a blank node.
        broader_iris = tuple(
            sorted({str(ref["@id"]) for ref in broader_refs if isinstance(ref.get("@id"), str) and ref["@id"].startswith(("http://", "https://"))})
        )
    else:
        broader_iris = tuple(
            sorted(
                {_require_absolute_iri(ref.get("@id"), f"{concept_iri} {_BROADER_FIELD} target") for ref in broader_refs}
            )
        )

    variant_labels: list[LcshTopicalLabel] = []
    for ref in _as_ref_list(authority.get(_VARIANT_FIELD), label=f"{concept_iri} {_VARIANT_FIELD}"):
        variant_id = ref.get("@id")
        if not isinstance(variant_id, str) or variant_id not in by_id:
            raise LcshTopicalError(f"{concept_iri} {_VARIANT_FIELD} references an @id absent from @graph")
        variant_node = by_id[variant_id]
        variant_labels.append(
            _require_label(
                variant_node.get(_VARIANT_LABEL_FIELD),
                label=f"{concept_iri} variant {variant_id}",
            )
        )
    deduplicated_variants = tuple(sorted(set(variant_labels), key=lambda item: (item.language, item.value)))
    if len(deduplicated_variants) != len(variant_labels) and not tolerate_repeated_variant_labels:
        raise LcshTopicalError(f"{concept_iri} repeats an identical variant label")

    use_instead_iris: tuple[str, ...] = ()
    deletion_note: LcshTopicalLabel | None = None
    if is_deprecated:
        use_instead_refs = _as_ref_list(authority.get(_USE_INSTEAD_FIELD), label=f"{concept_iri} {_USE_INSTEAD_FIELD}")
        use_instead_iris = tuple(
            _require_absolute_iri(ref.get("@id"), f"{concept_iri} {_USE_INSTEAD_FIELD} target")
            for ref in use_instead_refs
        )
        note_value = authority.get(_DELETION_NOTE_FIELD)
        if note_value is not None:
            deletion_note = _require_label(note_value, label=f"{concept_iri} {_DELETION_NOTE_FIELD}")

    collections, blank_collections = _authority_targets(authority, _COLLECTION_FIELD)
    if blank_collections:
        raise LcshTopicalError(f"{concept_iri} has an unnamed MADS collection")
    narrower, _ = _authority_targets(authority, _NARROWER_FIELD)
    reciprocal, blank_reciprocal = _authority_targets(authority, _RECIPROCAL_FIELD)
    notes = authority.get(_NOTE_FIELD, [])
    if isinstance(notes, str):
        notes = [notes]
    if not isinstance(notes, list) or any(not isinstance(note, str) or not note.strip() for note in notes):
        raise LcshTopicalError(f"{concept_iri} has an invalid {_NOTE_FIELD}")

    return LcshTopicalRecord(
        concept_iri=concept_iri,
        lccn=lccn,
        preferred_label=preferred_label,
        variant_labels=deduplicated_variants,
        broader_iris=broader_iris,
        authority_types=tuple(sorted(types)),
        source_url=source_url,
        line_number=line_number,
        raw_line=raw,
        use_instead_iris=use_instead_iris,
        deletion_note=deletion_note,
        # The bulk file repeats the same few dozen collection IRIs over a million times.
        collection_iris=tuple(map(sys.intern, collections)),
        narrower_iris=narrower,
        reciprocal_iris=reciprocal,
        blank_reciprocal_count=blank_reciprocal,
        notes=tuple(notes),
    )


def parse_lcsh_topical_ndjson_line(
    line: bytes,
    *,
    source_url: str,
    line_number: int,
) -> LcshTopicalRecord | None:
    """Parse one ndjson line; return None for a non-topical or blank line."""

    return _parse_lcsh_authority_ndjson_line(
        line,
        source_url=source_url,
        line_number=line_number,
        require_topic=True,
        require_lccn=True,
    )


def parse_lcsh_authority_ndjson_line(
    line: bytes,
    *,
    source_url: str,
    line_number: int,
) -> LcshTopicalRecord | None:
    """Parse any LCSH authority class while retaining the exact source line."""

    return _parse_lcsh_authority_ndjson_line(
        line,
        source_url=source_url,
        line_number=line_number,
        require_topic=False,
        require_lccn=False,
    )


def parse_lcsh_authority_or_deprecated_ndjson_line(
    line: bytes,
    *,
    source_url: str,
    line_number: int,
) -> LcshTopicalRecord | None:
    """Parse any LCSH authority class, admitting a deprecated authority too.

    A deprecated authority is returned with ``is_deprecated`` true, its
    ``preferred_label`` set from LC's ``madsrdf:variantLabel`` (deprecated
    records carry no ``madsrdf:authoritativeLabel``), and ``use_instead_iris``
    / ``deletion_note`` populated from LC's own fields when present.
    """

    return _parse_lcsh_authority_ndjson_line(
        line,
        source_url=source_url,
        line_number=line_number,
        require_topic=False,
        require_lccn=False,
        admit_deprecated=True,
        permit_blank_broader=True,
        tolerate_repeated_variant_labels=True,
    )


@dataclass(frozen=True, slots=True)
class LcshTopicalSubsetCapture:
    """A bounded topical pull plus the exact line accounting behind it."""

    source_url: str
    lines_scanned: int
    records: tuple[LcshTopicalRecord, ...]

    @property
    def excluded_count(self) -> int:
        """Lines that were read and parsed but were not a topical heading."""

        return self.lines_scanned - len(self.records)


@dataclass(frozen=True, slots=True)
class LcshAuthoritySelectionCapture:
    """An exact URI-selected authority subset from one complete bulk scan."""

    source_url: str
    lines_scanned: int
    requested_iris: tuple[str, ...]
    records: tuple[LcshTopicalRecord, ...]


def capture_lcsh_authorities_by_iri(
    lines: Iterable[bytes],
    *,
    source_url: str,
    concept_iris: Iterable[str],
) -> LcshAuthoritySelectionCapture:
    """Select every requested authority in one bounded-memory bulk scan.

    The top-level document identifier is checked before the more detailed
    authority parser runs.  This avoids expanding half a million unrelated
    JSON-LD graphs while still parsing and validating every selected record.
    """

    requested = frozenset(concept_iris)
    if not requested:
        raise LcshTopicalError("concept_iris must contain at least one LCSH IRI")
    path_to_iri: dict[str, str] = {}
    for concept_iri in requested:
        _require_absolute_iri(concept_iri, "requested LCSH concept IRI")
        prefix = LCSH_SUBJECTS_SCHEME_IRI + "/"
        if not concept_iri.startswith(prefix):
            raise LcshTopicalError(
                f"requested concept is outside the LCSH subjects scheme: {concept_iri}"
            )
        path = "/authorities/subjects/" + concept_iri.removeprefix(prefix)
        if path in path_to_iri:
            raise LcshTopicalError(f"requested LCSH document path repeats: {path}")
        path_to_iri[path] = concept_iri

    selected: dict[str, LcshTopicalRecord] = {}
    lines_scanned = 0
    for line_number, line in enumerate(lines, start=1):
        lines_scanned = line_number
        if not isinstance(line, bytes):
            raise LcshTopicalError("an ndjson line must be bytes")
        raw = line.rstrip(b"\r\n")
        if not raw.strip():
            continue
        try:
            document = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LcshTopicalError(
                f"line {line_number} is not valid UTF-8 JSON: {error}"
            ) from error
        if not isinstance(document, dict):
            raise LcshTopicalError(f"line {line_number} must decode to a JSON object")
        concept_iri = path_to_iri.get(document.get("@id"))
        if concept_iri is None:
            continue
        if concept_iri in selected:
            raise LcshTopicalError(
                f"line {line_number} repeats selected concept {concept_iri!r}"
            )
        record = parse_lcsh_authority_ndjson_line(
            raw,
            source_url=source_url,
            line_number=line_number,
        )
        if record is None or record.concept_iri != concept_iri:
            raise LcshTopicalError(
                f"line {line_number} does not contain requested authority {concept_iri}"
            )
        selected[concept_iri] = record

    missing = sorted(requested - selected.keys())
    if missing:
        raise LcshTopicalError(
            f"LCSH bulk source lacks {len(missing)} requested authorities: {missing[:10]}"
        )
    return LcshAuthoritySelectionCapture(
        source_url=source_url,
        lines_scanned=lines_scanned,
        requested_iris=tuple(sorted(requested)),
        records=tuple(selected[iri] for iri in sorted(selected)),
    )


def capture_lcsh_authorities_by_iri_from_gzip_path(
    path: Path,
    *,
    source_url: str,
    concept_iris: Iterable[str],
) -> LcshAuthoritySelectionCapture:
    """Select requested authorities from a local gzip NDJSON source."""

    source_path = Path(path)
    if source_path.is_symlink() or not source_path.is_file():
        raise LcshTopicalError(f"LCSH ndjson source is not a regular file: {source_path}")
    with gzip.open(source_path, "rb") as handle:
        return capture_lcsh_authorities_by_iri(
            handle,
            source_url=source_url,
            concept_iris=concept_iris,
        )


@dataclass(frozen=True, slots=True)
class LcshConsolidatedCapture:
    """One complete bounded-memory scan of the whole LCSH bulk file.

    Retains every current (non-deprecated) authority of every authority
    class, plus the selected deprecated authorities. The publisher's full
    deprecated count includes records excluded from this capture.
    """

    source_url: str
    lines_scanned: int
    current_records: tuple[LcshTopicalRecord, ...]
    deprecated_records: tuple[LcshTopicalRecord, ...]
    referenced_iris: frozenset[str]
    total_deprecated_seen: int

    @property
    def retained_iris(self) -> frozenset[str]:
        """Every concept IRI this capture actually retained a record for."""

        return frozenset(record.concept_iri for record in self.current_records) | frozenset(
            record.concept_iri for record in self.deprecated_records
        )

    @property
    def missing_referenced_iris(self) -> frozenset[str]:
        """Referenced IRIs absent from the bulk file entirely (not deprecated: absent)."""

        return self.referenced_iris - self.retained_iris


def capture_lcsh_current_and_referenced_deprecated(
    lines: Iterable[bytes],
    *,
    source_url: str,
    referenced_iris: Iterable[str],
    include_native_evidence: bool = False,
) -> LcshConsolidatedCapture:
    """Stream the complete LCSH bulk file once, retaining the consolidated set.

    ``referenced_iris`` is the union of every LCSH-side IRI a held mapping
    candidate names; most of it names current headings that this reader
    already retains unconditionally. Atlas additionally requests deprecated
    records with notes and both ends of LC's explicit useInstead references.
    """

    referenced = frozenset(referenced_iris)
    native: set[str] = set()
    current: list[LcshTopicalRecord] = []
    deprecated: list[LcshTopicalRecord] = []
    total_deprecated_seen = 0
    lines_scanned = 0
    seen: set[str] = set()
    for line_number, line in enumerate(lines, start=1):
        lines_scanned = line_number
        record = parse_lcsh_authority_or_deprecated_ndjson_line(line, source_url=source_url, line_number=line_number)
        if record is None:
            continue
        if record.concept_iri in seen:
            raise LcshTopicalError(f"line {line_number} repeats concept {record.concept_iri!r} already seen")
        seen.add(record.concept_iri)
        if record.is_deprecated:
            total_deprecated_seen += 1
            if include_native_evidence:
                # A successor may itself be deprecated and precede its source in the file.
                if record.notes or record.use_instead_iris:
                    native.add(record.concept_iri)
                native.update(record.use_instead_iris)
            if include_native_evidence or record.concept_iri in referenced:
                deprecated.append(record)
        else:
            current.append(record)
    return LcshConsolidatedCapture(
        source_url=source_url,
        lines_scanned=lines_scanned,
        current_records=tuple(current),
        deprecated_records=tuple(
            row for row in deprecated if row.concept_iri in referenced or row.concept_iri in native
        ),
        referenced_iris=referenced,
        total_deprecated_seen=total_deprecated_seen,
    )


def capture_lcsh_current_and_referenced_deprecated_from_gzip_path(
    path: Path,
    *,
    source_url: str,
    referenced_iris: Iterable[str],
    include_native_evidence: bool = False,
) -> LcshConsolidatedCapture:
    """Stream a local gzip NDJSON source into the consolidated capture."""

    source_path = Path(path)
    if source_path.is_symlink() or not source_path.is_file():
        raise LcshTopicalError(f"LCSH ndjson source is not a regular file: {source_path}")
    with gzip.open(source_path, "rb") as handle:
        return capture_lcsh_current_and_referenced_deprecated(
            handle,
            source_url=source_url,
            referenced_iris=referenced_iris,
            include_native_evidence=include_native_evidence,
        )


def capture_lcsh_topical_subset(
    lines: Iterable[bytes],
    *,
    source_url: str,
    max_records: int | None = None,
) -> LcshTopicalSubsetCapture:
    """Stream an ndjson source once, retaining only topical headings.

    Iteration stops as soon as ``max_records`` topical headings are retained.
    Omitting the argument applies ``MAX_TOPICAL_SUBSET_RECORDS``; callers
    cannot disable the mapping-only ceiling by passing ``None``.
    """

    if max_records is None:
        max_records = MAX_TOPICAL_SUBSET_RECORDS
    if max_records <= 0:
        raise LcshTopicalError("max_records must be positive when supplied")
    if max_records > MAX_TOPICAL_SUBSET_RECORDS:
        raise LcshTopicalError(f"max_records exceeds the mapping-only ceiling of {MAX_TOPICAL_SUBSET_RECORDS}")
    records: list[LcshTopicalRecord] = []
    seen: set[str] = set()
    lines_scanned = 0
    for line_number, line in enumerate(lines, start=1):
        if len(records) >= max_records:
            break
        lines_scanned = line_number
        record = parse_lcsh_topical_ndjson_line(line, source_url=source_url, line_number=line_number)
        if record is None:
            continue
        if record.concept_iri in seen:
            raise LcshTopicalError(
                f"line {line_number} repeats concept {record.concept_iri!r} already seen on this stream"
            )
        seen.add(record.concept_iri)
        records.append(record)
    return LcshTopicalSubsetCapture(source_url=source_url, lines_scanned=lines_scanned, records=tuple(records))


def capture_lcsh_topical_subset_from_gzip_path(
    path: Path,
    *,
    source_url: str,
    max_records: int | None = None,
) -> LcshTopicalSubsetCapture:
    """Stream a local gzip ndjson file without loading it into memory at once.

    ``gzip.open`` decompresses and yields one line at a time; combined with
    ``max_records`` this never materializes the full authority file.
    """

    source_path = Path(path)
    if source_path.is_symlink() or not source_path.is_file():
        raise LcshTopicalError(f"LCSH ndjson source is not a regular file: {source_path}")
    with gzip.open(source_path, "rb") as handle:
        return capture_lcsh_topical_subset(handle, source_url=source_url, max_records=max_records)


def open_pinned_lcsh_topical_mini_fixture(path: Path) -> bytes:
    """Open and verify the exact bytes of the pinned real LCSH topical fixture."""

    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise LcshTopicalError(f"LCSH topical fixture is not a regular file: {source}")
    payload = source.read_bytes()
    if len(payload) != LCSH_TOPICAL_MINI_FIXTURE_BYTE_LENGTH:
        raise LcshTopicalError("LCSH topical mini fixture byte length does not match the pinned real capture")
    if _sha256(payload) != LCSH_TOPICAL_MINI_FIXTURE_SHA256:
        raise LcshTopicalError("LCSH topical mini fixture digest does not match the pinned real capture")
    return payload


def _observation_id(*, resource_id: str, record: LcshTopicalRecord) -> str:
    identity = {
        "resourceId": resource_id,
        "conceptIri": record.concept_iri,
        "lccn": record.lccn,
        "sourceUrl": record.source_url,
    }
    digest = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()
    return f"urn:ref:source-observation:{resource_id}:{digest}"


def build_lcsh_topical_snapshot(
    records: Sequence[LcshTopicalRecord],
    *,
    resource_id: str,
    title: str,
    captured_at: str,
    source_observed_count: int,
    gaps: Sequence[Mapping[str, str]] = (),
) -> SourceControlledResourceBundle:
    """Package a bounded LCSH topical subset as mapping-only source evidence.

    No observation claims concept identity. The publisher's LCCN and concept
    IRI are preserved as identifiers; a separate source-concept release and
    exact product policy govern their use.
    """

    if not records:
        raise LcshTopicalError("an LCSH topical snapshot must retain at least one record")
    source_url = records[0].source_url
    if any(record.source_url != source_url for record in records):
        raise LcshTopicalError("every record in one snapshot must share the same source_url")
    excluded_count = source_observed_count - len(records)
    if excluded_count < 0:
        raise LcshTopicalError("source_observed_count must account for every retained record")

    source_artifacts: dict[str, bytes] = {}
    observations: list[dict[str, Any]] = []
    seen_iris: set[str] = set()
    for record in sorted(records, key=lambda item: item.concept_iri):
        if record.concept_iri in seen_iris:
            raise LcshTopicalError(f"snapshot repeats concept {record.concept_iri!r}")
        seen_iris.add(record.concept_iri)
        source_artifacts[record.concept_iri] = record.raw_line
        digest = record.source_sha256
        source_path = f"line[{record.line_number}]"
        labels = [
            {
                "value": record.preferred_label.value,
                "language": record.preferred_label.language,
                "role": "preferred",
            },
            *(
                {"value": variant.value, "language": variant.language, "role": "alternate"}
                for variant in record.variant_labels
            ),
        ]
        identifiers = [
            {
                "value": record.lccn,
                "kind": LCSH_LCCN_IDENTIFIER_KIND,
                "authorityUri": LCSH_SUBJECTS_SCHEME_IRI,
                "sourceUri": record.source_url,
                "sourcePath": f"{source_path}.{_LCCN_FIELD}",
                "observedAt": captured_at,
                "sourceDigest": digest,
            },
            {
                "value": record.concept_iri,
                "kind": LCSH_CONCEPT_URI_IDENTIFIER_KIND,
                "authorityUri": LCSH_SUBJECTS_SCHEME_IRI,
                "sourceUri": record.source_url,
                "sourcePath": f"{source_path}.@id",
                "observedAt": captured_at,
                "sourceDigest": digest,
            },
        ]
        observations.append(
            {
                "id": _observation_id(resource_id=resource_id, record=record),
                "sourceArtifact": record.concept_iri,
                "sourcePath": source_path,
                "sourceOrdinal": record.line_number,
                "labels": labels,
                "identifiers": identifiers,
                "uses": list(LCSH_TOPICAL_ELIGIBLE_USES),
                "conceptIdentityClaimed": False,
            }
        )

    return build_source_controlled_resource_bundle(
        resource_id=resource_id,
        title=title,
        resource_kind="sourceTermSnapshot",
        identity_status="publisherIdentifiersPreserved",
        uses=LCSH_TOPICAL_ELIGIBLE_USES,
        captured_at=captured_at,
        observations=observations,
        source_artifacts=source_artifacts,
        source_observed_count=source_observed_count,
        excluded_count=excluded_count,
        gaps=gaps,
    )


__all__ = [
    "LCSH_AUTHORITIES_PAGE_URL",
    "LCSH_CONCEPT_URI_IDENTIFIER_KIND",
    "LCSH_EXPECTED_CONTEXT_URL",
    "LCSH_LCCN_IDENTIFIER_KIND",
    "LCSH_SUBJECTS_SCHEME_IRI",
    "LCSH_TOPICAL_ELIGIBLE_USES",
    "LCSH_TOPICAL_MADS_NDJSON_URL",
    "LCSH_TOPICAL_MINI_FIXTURE_BYTE_LENGTH",
    "LCSH_TOPICAL_MINI_FIXTURE_SHA256",
    "MAX_TOPICAL_SUBSET_RECORDS",
    "LcshAuthoritySelectionCapture",
    "LcshConsolidatedCapture",
    "LcshTopicalError",
    "LcshTopicalLabel",
    "LcshTopicalRecord",
    "LcshTopicalSubsetCapture",
    "build_lcsh_topical_snapshot",
    "capture_lcsh_authorities_by_iri",
    "capture_lcsh_authorities_by_iri_from_gzip_path",
    "capture_lcsh_current_and_referenced_deprecated",
    "capture_lcsh_current_and_referenced_deprecated_from_gzip_path",
    "capture_lcsh_topical_subset",
    "capture_lcsh_topical_subset_from_gzip_path",
    "open_pinned_lcsh_topical_mini_fixture",
    "parse_lcsh_authority_ndjson_line",
    "parse_lcsh_authority_or_deprecated_ndjson_line",
    "parse_lcsh_topical_ndjson_line",
]
