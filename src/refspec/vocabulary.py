"""Reference implementation of the RefSpec vocabulary-enrichment boundary.

This module is the executable authority for REF-owned vocabulary operations.
Applications may consume its immutable releases and records, but they cannot
use lookup results to mutate or authorize those releases.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Mapping
from typing import Any, cast

from refspec.release_model import (
    CONCEPT_EVENT_PARTICIPANT_COLUMNS as CONCEPT_EVENT_PARTICIPANT_COLUMNS,
)
from refspec.release_model import CONCEPT_LABEL_COLUMNS as CONCEPT_LABEL_COLUMNS
from refspec.release_model import CONCEPT_RELATION_COLUMNS as CONCEPT_RELATION_COLUMNS
from refspec.release_model import canonical_text_digest as canonical_text_digest
from refspec.release_model import normalize_unicode_text as normalize_unicode_text
from refspec.storage import canonical_json

_BCP47 = re.compile(
    r"^(?:(?:[A-Za-z]{2,3}(?:-[A-Za-z]{3}){0,3}|[A-Za-z]{4}|"
    r"[A-Za-z]{5,8})(?:-[A-Za-z]{4})?(?:-(?:[A-Za-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*"
    r"(?:-[0-9A-WY-Za-wy-z](?:-[A-Za-z0-9]{2,8})+)*"
    r"(?:-[xX](?:-[A-Za-z0-9]{1,8})+)?|"
    r"[xX](?:-[A-Za-z0-9]{1,8})+|[eE][nN]-[gG][bB]-[oO][eE][dD]|"
    r"[iI]-(?:[aA][mM][iI]|[bB][nN][nN]|[dD][eE][fF][aA][uU][lL][tT]|"
    r"[eE][nN][oO][cC][hH][iI][aA][nN]|[hH][aA][kK]|"
    r"[kK][lL][iI][nN][gG][oO][nN]|[lL][uU][xX]|"
    r"[mM][iI][nN][gG][oO]|[nN][aA][vV][aA][jJ][oO]|"
    r"[pP][wW][nN]|[tT][aA][oO]|[tT][aA][yY]|[tT][sS][uU])|"
    r"[sS][gG][nN]-(?:[bB][eE]-[fF][rR]|[bB][eE]-[nN][lL]|"
    r"[cC][hH]-[dD][eE])|[aA][rR][tT]-[lL][oO][jJ][bB][aA][nN]|"
    r"[cC][eE][lL]-[gG][aA][uU][lL][iI][sS][hH]|"
    r"[nN][oO]-(?:[bB][oO][kK]|[nN][yY][nN])|"
    r"[zZ][hH]-(?:[gG][uU][oO][yY][uU]|[hH][aA][kK][kK][aA]|"
    r"[mM][iI][nN]|[mM][iI][nN]-[nN][aA][nN]|"
    r"[xX][iI][aA][nN][gG]))$"
)


class ReferenceRuntimeError(ValueError):
    """A record would violate the RefSpec reference-runtime boundary."""


def _require_text(value: object, label: str) -> str:
    """Return stripped text or refuse a missing value."""

    text = str(value or "").strip()
    if not text:
        raise ReferenceRuntimeError(f"{label} is required")
    return text


def _require_language_tag(value: object, label: str = "languageTag") -> str:
    """Return a valid BCP 47 tag, refusing ``@none`` or malformed values."""

    tag = _require_text(value, label)
    if tag == "@none" or not _BCP47.fullmatch(tag):
        raise ReferenceRuntimeError(f"{label} must be a BCP 47 language tag")
    return tag


def require_language_tag(value: object, label: str = "languageTag") -> str:
    """Validate and return one BCP 47 language tag for an REF record."""

    return _require_language_tag(value, label)


def is_english_language_tag(
    value: str | None,
    *,
    untagged_is_english: bool = False,
) -> bool:
    """Return whether a valid BCP 47 tag belongs to the English family."""

    if value is None:
        return untagged_is_english
    if _BCP47.fullmatch(value) is None:
        return False
    normalized = value.casefold()
    return normalized == "en" or normalized.startswith("en-")


def _assert_finite_json(value: object, path: str = "$") -> None:
    """Refuse null, out-of-range integers, or non-finite floats anywhere in a record value."""

    if value is None:
        raise ReferenceRuntimeError(f"{path} contains null; omit optional fields")
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        if abs(value) > 9_007_199_254_740_991:
            raise ReferenceRuntimeError(f"{path} exceeds the interoperable JSON integer range")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ReferenceRuntimeError(f"{path} contains a non-finite number")
        raise ReferenceRuntimeError(f"{path} contains a JSON float; use a canonical decimal string")
    if isinstance(value, str):
        return
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ReferenceRuntimeError(f"{path} contains a non-string object key")
            _assert_finite_json(child, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _assert_finite_json(child, f"{path}[{index}]")
        return
    raise ReferenceRuntimeError(f"{path} contains unsupported JSON value {type(value).__name__}")


def canonical_payload_digest(
    payload: Mapping[str, Any],
    *,
    digest_field: str | None = None,
) -> str:
    """Hash the REF canonical JSON payload, omitting one top-level digest.

    The shared :func:`canonical_json` helper supplies UTF-8-safe sorted compact
    JSON.  REF adds the finite-number rule and the ``sha256:`` spelling.
    """
    resolved_digest_field = digest_field or (
        "contentDigest"
        if payload.get("type")
        in {
            "urn:ref:type:EnrichmentProfile",
            "urn:ref:type:OutputProfile",
        }
        else "canonicalPayloadDigest"
    )
    canonical_payload = {key: value for key, value in payload.items() if key != resolved_digest_field}
    _assert_finite_json(canonical_payload)
    encoded = canonical_json(canonical_payload).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def seal_payload(
    payload: Mapping[str, Any],
    *,
    digest_field: str | None = None,
) -> dict[str, Any]:
    """Return a copy carrying its canonical REF digest."""
    sealed = dict(payload)
    resolved_digest_field = digest_field or (
        "contentDigest"
        if payload.get("type")
        in {
            "urn:ref:type:EnrichmentProfile",
            "urn:ref:type:OutputProfile",
        }
        else "canonicalPayloadDigest"
    )
    sealed[resolved_digest_field] = canonical_payload_digest(
        sealed,
        digest_field=resolved_digest_field,
    )
    return sealed


def indexed_expression_identity(
    *,
    reference_resource_release: Mapping[str, str],
    registry_import_snapshot: Mapping[str, str],
    distribution_artifact: Mapping[str, str],
    scheme_iri: str,
    member_iri: str,
    semantic_property_iri: str,
    source_property_or_path: str,
    original_literal: str,
    language_tag: str | None,
    datatype_iri: str | None,
) -> dict[str, Any]:
    """Return every source distinction that identifies one expression."""

    identity = {
        "referenceResourceRelease": dict(reference_resource_release),
        "registryImportSnapshot": dict(registry_import_snapshot),
        "distributionArtifact": dict(distribution_artifact),
        "scheme": scheme_iri,
        "member": member_iri,
        "semanticProperty": semantic_property_iri,
        "sourcePropertyOrPath": source_property_or_path,
        "originalLiteral": original_literal,
    }
    if language_tag is not None:
        identity["language"] = language_tag
    if datatype_iri is not None:
        identity["datatype"] = datatype_iri
    _assert_finite_json(identity)
    return identity


def indexed_expression_id(
    *,
    reference_resource_release: Mapping[str, str],
    registry_import_snapshot: Mapping[str, str],
    distribution_artifact: Mapping[str, str],
    scheme_iri: str,
    member_iri: str,
    semantic_property_iri: str,
    source_property_or_path: str,
    original_literal: str,
    language_tag: str | None,
    datatype_iri: str | None,
) -> str:
    """Mint the identity from every source distinction REF-CAND-009 keeps."""

    identity = indexed_expression_identity(
        reference_resource_release=reference_resource_release,
        registry_import_snapshot=registry_import_snapshot,
        distribution_artifact=distribution_artifact,
        scheme_iri=scheme_iri,
        member_iri=member_iri,
        semantic_property_iri=semantic_property_iri,
        source_property_or_path=source_property_or_path,
        original_literal=original_literal,
        language_tag=language_tag,
        datatype_iri=datatype_iri,
    )
    digest = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()
    return f"urn:ref:indexed-expression:{digest}"


def indexed_expression_identity_from_record(
    record: Mapping[str, Any],
) -> dict[str, Any]:
    """Extract the non-circular identity fields from one expression record."""

    source_property = record.get("sourceProperty")
    source_path = record.get("sourcePath")
    if (source_property is None) == (source_path is None):
        raise ReferenceRuntimeError(
            "indexed expression requires exactly one sourceProperty or sourcePath"
        )
    source = source_property if source_property is not None else source_path
    required_mappings = (
        "referenceResourceRelease",
        "registryImportSnapshot",
        "distributionArtifact",
    )
    for field in required_mappings:
        if not isinstance(record.get(field), Mapping):
            raise ReferenceRuntimeError(
                f"indexed expression {field} must be an exact reference"
            )
    required_text = (
        "scheme",
        "member",
        "semanticProperty",
        "originalLiteral",
    )
    for field in required_text:
        if not isinstance(record.get(field), str):
            raise ReferenceRuntimeError(
                f"indexed expression {field} must be text"
            )
    if not isinstance(source, str):
        raise ReferenceRuntimeError(
            "indexed expression source property or path must be text"
        )
    language = record.get("language")
    datatype = record.get("datatype")
    if language is not None and not isinstance(language, str):
        raise ReferenceRuntimeError("indexed expression language must be text")
    if datatype is not None and not isinstance(datatype, str):
        raise ReferenceRuntimeError("indexed expression datatype must be text")
    return indexed_expression_identity(
        reference_resource_release=cast(
            Mapping[str, str],
            record["referenceResourceRelease"],
        ),
        registry_import_snapshot=cast(
            Mapping[str, str],
            record["registryImportSnapshot"],
        ),
        distribution_artifact=cast(
            Mapping[str, str],
            record["distributionArtifact"],
        ),
        scheme_iri=cast(str, record["scheme"]),
        member_iri=cast(str, record["member"]),
        semantic_property_iri=cast(str, record["semanticProperty"]),
        source_property_or_path=source,
        original_literal=cast(str, record["originalLiteral"]),
        language_tag=cast(str | None, language),
        datatype_iri=cast(str | None, datatype),
    )


def indexed_expression_id_set_digest(
    expression_ids: Iterable[str],
) -> str:
    """Digest sorted expression IDs, each of which binds its full identity."""

    values = list(expression_ids)
    if any(
        not isinstance(value, str)
        or not value.startswith("urn:ref:indexed-expression:")
        for value in values
    ):
        raise ReferenceRuntimeError(
            "indexed expression corpus contains an invalid expression id"
        )
    if len(values) != len(set(values)):
        raise ReferenceRuntimeError(
            "indexed expression corpus repeats a canonical identity"
        )
    logical_set = canonical_json(sorted(values)).encode("utf-8")
    return "sha256:" + hashlib.sha256(logical_set).hexdigest()
