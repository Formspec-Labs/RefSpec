"""Deterministic serializer for one RefSpec managed vocabulary release.

This module owns only the physical bundle layout consumed by
``ManagedReleaseView``. Source adapters remain responsible for building and
validating the Rulespec graph, REF records, normalized rows, and indexed
expressions before packaging them.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from refspec import release_model
from refspec.registry.infrastructure.artifact_serialization import (
    canonical_json_bytes,
    canonical_jsonl_bytes,
    path_sha256_descriptor,
    plain_json,
    sha256_digest,
    source_artifact_path,
)
from refspec.registry.infrastructure.identifier_validation import SHA256_DIGEST
from refspec.registry.infrastructure.invariants import (
    RegistryInvariantError,
    assert_acyclic,
)
from refspec.release_model import (
    CONCEPT_EVENT_PARTICIPANT_COLUMNS,
    CONCEPT_LABEL_COLUMNS,
    CONCEPT_RELATION_COLUMNS,
)
from refspec.storage import canonical_json

_ABSOLUTE_IRI = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$")
_SHA256 = SHA256_DIGEST
_PUBLICATION_TYPE = "urn:ref:type:PublicationReleaseManifest"
_COMBINED_RECEIPT_TYPE = "urn:ref:type:ReleaseGraphValidationReceipt"


class ManagedVocabularyBundleError(ValueError):
    """A managed vocabulary bundle cannot be serialized safely."""


def _linked_record_ids(
    value: Any,
    known_ids: frozenset[str],
) -> frozenset[str]:
    """Return exact local REF-record references nested in one JSON value."""

    result: set[str] = set()
    if isinstance(value, Mapping):
        identifier = value.get("id")
        digest = value.get("digest")
        if (
            isinstance(identifier, str)
            and identifier in known_ids
            and isinstance(digest, str)
        ):
            result.add(identifier)
        for child in value.values():
            result.update(_linked_record_ids(child, known_ids))
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for child in value:
            result.update(_linked_record_ids(child, known_ids))
    return frozenset(result)


def _replace_linked_record_digests(
    value: Any,
    sealed_by_id: Mapping[str, Mapping[str, Any]],
) -> Any:
    """Copy one JSON value and refresh references to sealed local records."""

    if isinstance(value, Mapping):
        result = {
            str(key): _replace_linked_record_digests(child, sealed_by_id)
            for key, child in value.items()
        }
        identifier = result.get("id")
        if (
            isinstance(identifier, str)
            and identifier in sealed_by_id
            and "digest" in result
        ):
            target = sealed_by_id[identifier]
            result["digest"] = target[release_model.digest_field(dict(target))]
        return result
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [
            _replace_linked_record_digests(child, sealed_by_id)
            for child in value
        ]
    return value


def reseal_linked_ref_records(
    records: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Refresh a closed acyclic set of linked REF records in dependency order.

    Schema evolution can change one immutable record's digest and therefore
    every record that carries a reference to it; this helper propagates that
    change through local ``{id, digest}`` references and each record's
    canonical digest, refusing duplicate identifiers and reference cycles.
    Callers remain responsible for the semantic edit and final binding
    validation.
    """

    plain_records = tuple(_plain_json(record) for record in records)
    records_by_id: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(plain_records):
        identifier = record.get("id")
        if not isinstance(identifier, str) or not identifier:
            raise ManagedVocabularyBundleError(
                f"records[{index}].id must be non-empty text"
            )
        if identifier in records_by_id:
            raise ManagedVocabularyBundleError(
                f"records repeats identifier {identifier!r}"
            )
        record_type = record.get("type")
        if not isinstance(record_type, str) or not record_type:
            raise ManagedVocabularyBundleError(
                f"records[{index}].type must be non-empty text"
            )
        records_by_id[identifier] = record

    known_ids = frozenset(records_by_id)
    local_references = {
        identifier: _linked_record_ids(record, known_ids)
        for identifier, record in records_by_id.items()
    }
    try:
        assert_acyclic(local_references)
    except RegistryInvariantError as error:
        raise ManagedVocabularyBundleError(
            f"linked REF records contain a digest cycle: {error}"
        ) from error
    dependencies = {
        identifier: values - {identifier}
        for identifier, values in local_references.items()
    }

    sealed_by_id: dict[str, dict[str, Any]] = {}
    remaining = set(records_by_id)
    while remaining:
        ready = sorted(
            identifier
            for identifier in remaining
            if dependencies[identifier] <= sealed_by_id.keys()
        )
        if not ready:
            raise ManagedVocabularyBundleError(
                "linked REF records contain a digest cycle: "
                + ", ".join(sorted(remaining))
            )
        for identifier in ready:
            record = _replace_linked_record_digests(
                records_by_id[identifier],
                sealed_by_id,
            )
            digest_field = release_model.digest_field(record)
            record[digest_field] = release_model.canonical_payload_digest(record)
            sealed_by_id[identifier] = record
            remaining.remove(identifier)

    return tuple(sealed_by_id[record["id"]] for record in plain_records)


# Local aliases preserve monkeypatch surfaces and call-site names.
_plain_json = plain_json
_canonical_json_bytes = canonical_json_bytes
_canonical_jsonl_bytes = canonical_jsonl_bytes
_sha256_bytes = sha256_digest
_artifact_descriptor = path_sha256_descriptor


def _source_artifact_path(identifier: str, payload: bytes) -> str:
    return source_artifact_path(identifier, payload, style="mvb")


def _validated_record_identity(
    record: Mapping[str, Any],
    *,
    label: str,
) -> tuple[dict[str, Any], str, str, str]:
    plain = _plain_json(record)
    if not isinstance(plain, dict):
        raise ManagedVocabularyBundleError(f"{label} must be a JSON object")
    record_type = plain.get("type")
    identifier = plain.get("id")
    if not isinstance(record_type, str) or not record_type:
        raise ManagedVocabularyBundleError(f"{label}.type is required")
    if not isinstance(identifier, str) or _ABSOLUTE_IRI.fullmatch(identifier) is None:
        raise ManagedVocabularyBundleError(f"{label}.id must be an absolute IRI")
    digest_field = release_model.digest_field(plain)
    digest = plain.get(digest_field)
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise ManagedVocabularyBundleError(f"{label}.{digest_field} must be an exact SHA-256 digest")
    expected = release_model.canonical_payload_digest(plain)
    if digest != expected:
        raise ManagedVocabularyBundleError(f"{label}.{digest_field} is stale: expected {expected}, got {digest}")
    return plain, record_type, identifier, digest


def _record_artifact_path(
    record_type: str,
    identifier: str,
    digest: str,
) -> str:
    local_name = re.split(r"[:/#]", record_type)[-1]
    slug = re.sub(r"[^a-z0-9]+", "-", local_name.casefold()).strip("-")
    if not slug:
        slug = "record"
    identity = canonical_json(
        {
            "type": record_type,
            "id": identifier,
            "digest": digest,
        }
    ).encode("utf-8")
    fingerprint = hashlib.sha256(identity).hexdigest()
    return f"records/{slug}-{fingerprint}.json"


def managed_ref_record_artifact_path(
    record: Mapping[str, Any],
) -> str:
    """Return the deterministic bundle path for one sealed REF record."""

    _plain, record_type, identifier, digest = _validated_record_identity(
        record,
        label="record",
    )
    return _record_artifact_path(
        record_type,
        identifier,
        digest,
    )


def _parquet_bytes(
    *,
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
) -> bytes:
    schema = pa.schema([(column, pa.string()) for column in columns])
    normalized = [
        {
            column: (
                None
                if row.get(column) is None
                else canonical_json(_plain_json(row[column]))
                if isinstance(row[column], (Mapping, list, tuple))
                else str(row[column])
            )
            for column in columns
        }
        for row in rows
    ]
    from refspec.parquet_layout import (
        DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT,
        DEFAULT_PARQUET_COMPRESSION,
        DEFAULT_PARQUET_COMPRESSION_LEVEL,
        DEFAULT_ROW_GROUP_SIZE,
        parquet_dictionary_columns,
    )

    table = pa.Table.from_pylist(normalized, schema=schema) if normalized else schema.empty_table()
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        compression=DEFAULT_PARQUET_COMPRESSION,
        compression_level=DEFAULT_PARQUET_COMPRESSION_LEVEL,
        write_page_index=True,
        write_statistics=True,
        dictionary_pagesize_limit=DEFAULT_DICTIONARY_PAGE_SIZE_LIMIT,
        use_dictionary=parquet_dictionary_columns(table),
        row_group_size=DEFAULT_ROW_GROUP_SIZE,
    )
    return sink.getvalue().to_pybytes()


@dataclass(frozen=True, slots=True)
class ManagedVocabularyBundle:
    """One source-neutral managed vocabulary bundle ready for publication."""

    rulespec_graph_id: str
    rulespec_graph: Mapping[str, Any]
    ref_records: tuple[Mapping[str, Any], ...]
    normalized_labels: tuple[Mapping[str, Any], ...]
    normalized_relations: tuple[Mapping[str, Any], ...]
    normalized_participants: tuple[Mapping[str, Any], ...]
    indexed_expressions: tuple[Mapping[str, Any], ...]
    publication_release_manifest: Mapping[str, Any]
    combined_validation_receipt: Mapping[str, Any]
    rulespec_dependency_manifest_bytes: bytes
    expression_corpus_snapshot: Mapping[str, str]
    source_artifacts: Mapping[str, bytes]
    _corpus_identity_digest: str = field(init=False, repr=False)
    _cached_record_artifacts: tuple[tuple[str, bytes], ...] = field(
        init=False,
        repr=False,
    )
    _cached_source_artifacts: tuple[tuple[str, str, bytes], ...] = field(
        init=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        if _ABSOLUTE_IRI.fullmatch(self.rulespec_graph_id) is None:
            raise ManagedVocabularyBundleError("rulespec_graph_id must be an absolute IRI")
        if not isinstance(self.rulespec_graph, Mapping):
            raise ManagedVocabularyBundleError("rulespec_graph must be a default-graph JSON-LD document")
        graph_nodes = self.rulespec_graph.get("@graph")
        if (
            "@id" in self.rulespec_graph
            or not isinstance(graph_nodes, Sequence)
            or isinstance(graph_nodes, (str, bytes))
            or not graph_nodes
        ):
            raise ManagedVocabularyBundleError("rulespec_graph must be a default-graph JSON-LD document")
        if not self.ref_records:
            raise ManagedVocabularyBundleError("ref_records must contain at least one operational REF record")
        if (
            not isinstance(self.rulespec_dependency_manifest_bytes, bytes)
            or not self.rulespec_dependency_manifest_bytes
        ):
            raise ManagedVocabularyBundleError("rulespec_dependency_manifest_bytes must be non-empty bytes")
        snapshot = _plain_json(self.expression_corpus_snapshot)
        if (
            not isinstance(snapshot, dict)
            or set(snapshot) != {"id", "digest"}
            or not isinstance(snapshot.get("id"), str)
            or _ABSOLUTE_IRI.fullmatch(snapshot["id"]) is None
            or not isinstance(snapshot.get("digest"), str)
            or _SHA256.fullmatch(snapshot["digest"]) is None
        ):
            raise ManagedVocabularyBundleError("expression_corpus_snapshot must be one exact id and digest")
        if not isinstance(self.source_artifacts, Mapping) or not self.source_artifacts:
            raise ManagedVocabularyBundleError(
                "source_artifacts must map one or more absolute artifact IRIs to exact bytes"
            )
        source_paths: set[str] = set()
        source_artifacts: list[tuple[str, str, bytes]] = []
        for identifier, payload in sorted(self.source_artifacts.items()):
            if not isinstance(identifier, str) or _ABSOLUTE_IRI.fullmatch(identifier) is None:
                raise ManagedVocabularyBundleError(
                    "source_artifacts keys must be absolute artifact IRIs"
                )
            if not isinstance(payload, bytes) or not payload:
                raise ManagedVocabularyBundleError(
                    f"source_artifacts[{identifier!r}] must be non-empty exact bytes"
                )
            path = _source_artifact_path(identifier, payload)
            if path in source_paths:
                raise ManagedVocabularyBundleError(
                    "source_artifacts produced a duplicate artifact path"
                )
            source_paths.add(path)
            source_artifacts.append((identifier, path, payload))
        if not self.indexed_expressions:
            raise ManagedVocabularyBundleError(
                "indexed_expressions must not be empty"
            )
        object.__setattr__(
            self,
            "_corpus_identity_digest",
            snapshot["digest"],
        )
        object.__setattr__(
            self,
            "_cached_source_artifacts",
            tuple(source_artifacts),
        )
        publication, publication_type, _, _ = _validated_record_identity(
            self.publication_release_manifest,
            label="publication_release_manifest",
        )
        if publication_type != _PUBLICATION_TYPE:
            raise ManagedVocabularyBundleError("publication_release_manifest has the wrong REF record type")
        receipt, receipt_type, _, _ = _validated_record_identity(
            self.combined_validation_receipt,
            label="combined_validation_receipt",
        )
        if receipt_type != _COMBINED_RECEIPT_TYPE:
            raise ManagedVocabularyBundleError("combined_validation_receipt has the wrong REF record type")
        del publication, receipt
        object.__setattr__(
            self,
            "_cached_record_artifacts",
            self._build_record_artifacts(),
        )

    def _build_record_artifacts(self) -> tuple[tuple[str, bytes], ...]:
        records: list[tuple[str, bytes]] = []
        identifiers: set[str] = set()
        paths: dict[str, tuple[str, str, str]] = {}
        for index, record in enumerate(self.ref_records):
            plain, record_type, identifier, digest = _validated_record_identity(
                record,
                label=f"ref_records[{index}]",
            )
            if identifier in identifiers:
                raise ManagedVocabularyBundleError(f"ref_records repeats identifier {identifier!r}")
            identifiers.add(identifier)
            path = _record_artifact_path(
                record_type,
                identifier,
                digest,
            )
            identity = (record_type, identifier, digest)
            if path in paths:
                raise ManagedVocabularyBundleError(
                    f"ref_records produced a duplicate artifact path for {paths[path]!r} and {identity!r}"
                )
            paths[path] = identity
            records.append((path, _canonical_json_bytes(plain)))
        return tuple(sorted(records))

    def _content_artifacts(
        self,
        *,
        include_expression_corpus: bool = True,
    ) -> dict[str, bytes]:
        artifacts = {
            "rulespec/release.jsonld": _canonical_json_bytes(self.rulespec_graph),
            "records/publication-release-manifest.json": (_canonical_json_bytes(self.publication_release_manifest)),
            "validation/combined-receipt.json": _canonical_json_bytes(self.combined_validation_receipt),
            "rulespec/rulespec-dependency.json": (self.rulespec_dependency_manifest_bytes),
            "tables/concept_labels.parquet": _parquet_bytes(
                columns=CONCEPT_LABEL_COLUMNS,
                rows=self.normalized_labels,
            ),
            "tables/concept_relations.parquet": _parquet_bytes(
                columns=CONCEPT_RELATION_COLUMNS,
                rows=self.normalized_relations,
            ),
            "tables/concept_event_participants.parquet": _parquet_bytes(
                columns=CONCEPT_EVENT_PARTICIPANT_COLUMNS,
                rows=self.normalized_participants,
            ),
        }
        if include_expression_corpus:
            artifacts["corpus/indexed-expressions.jsonl"] = (
                _canonical_jsonl_bytes(self.indexed_expressions)
            )
        for _identifier, path, payload in self._cached_source_artifacts:
            if path in artifacts:
                raise ManagedVocabularyBundleError(f"duplicate managed artifact path {path}")
            artifacts[path] = payload
        for path, payload in self._cached_record_artifacts:
            if path in artifacts:
                raise ManagedVocabularyBundleError(f"duplicate managed artifact path {path}")
            artifacts[path] = payload
        return dict(sorted(artifacts.items()))

    def _manifest_for_content(
        self,
        content: Mapping[str, bytes],
        *,
        expression_corpus_artifact: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        record_paths = [path for path, _payload in self._cached_record_artifacts]
        source_artifacts = {
            identifier: {
                **_artifact_descriptor(path, payload),
                "byteLength": len(payload),
            }
            for identifier, path, payload in self._cached_source_artifacts
        }
        if expression_corpus_artifact is None:
            expression_corpus_artifact = _artifact_descriptor(
                "corpus/indexed-expressions.jsonl",
                content["corpus/indexed-expressions.jsonl"],
            )
        return {
            "bundleVersion": "1.0",
            "publicationReleaseManifest": _artifact_descriptor(
                "records/publication-release-manifest.json",
                content["records/publication-release-manifest.json"],
            ),
            "refRecords": [_artifact_descriptor(path, content[path]) for path in record_paths],
            "rulespecGraph": _artifact_descriptor(
                "rulespec/release.jsonld",
                content["rulespec/release.jsonld"],
            ),
            "rulespecGraphId": self.rulespec_graph_id,
            "rulespecDependencyManifest": _artifact_descriptor(
                "rulespec/rulespec-dependency.json",
                content["rulespec/rulespec-dependency.json"],
            ),
            "combinedValidationReceipt": _artifact_descriptor(
                "validation/combined-receipt.json",
                content["validation/combined-receipt.json"],
            ),
            "normalizedTables": [
                {
                    "name": name,
                    **_artifact_descriptor(path, content[path]),
                }
                for name, path in (
                    (
                        "concept_labels",
                        "tables/concept_labels.parquet",
                    ),
                    (
                        "concept_relations",
                        "tables/concept_relations.parquet",
                    ),
                    (
                        "concept_event_participants",
                        "tables/concept_event_participants.parquet",
                    ),
                )
            ],
            "indexedExpressionCorpus": {
                **dict(expression_corpus_artifact),
                "expressionCorpusSnapshot": dict(self.expression_corpus_snapshot),
                "recordCount": len(self.indexed_expressions),
                "schemaVersion": "ref-indexed-expression-corpus-1.0",
                "canonicalIdentityDigest": self._corpus_identity_digest,
            },
            "sourceArtifacts": source_artifacts,
        }

    def manifest(self) -> dict[str, Any]:
        """Return the closed manifest consumed by ``ManagedReleaseView``."""

        return self._manifest_for_content(self._content_artifacts())

    def artifact_bytes(self) -> dict[str, bytes]:
        """Return every content artifact plus its closed bundle manifest."""

        artifacts = self._content_artifacts()
        artifacts["managed-release-bundle.json"] = _canonical_json_bytes(self._manifest_for_content(artifacts))
        return dict(sorted(artifacts.items()))

    def write_to(self, output_dir: Path | str) -> Mapping[str, Path]:
        """Write deterministically without materializing the large corpus."""

        root = Path(output_dir)
        root.mkdir(parents=True, exist_ok=True)
        written: dict[str, Path] = {}
        artifacts = self._content_artifacts(
            include_expression_corpus=False
        )
        for relative, payload in artifacts.items():
            destination = root / relative
            if destination.exists() and destination.read_bytes() != payload:
                raise FileExistsError(f"refusing to overwrite different artifact {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            written[relative] = destination

        corpus_relative = "corpus/indexed-expressions.jsonl"
        corpus_destination = root / corpus_relative
        corpus_destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".indexed-expressions-",
            suffix=".tmp",
            dir=corpus_destination.parent,
        )
        temporary = Path(temporary_name)
        digest = hashlib.sha256()
        try:
            with os.fdopen(descriptor, "wb") as output:
                descriptor = -1
                for record in self.indexed_expressions:
                    line = _canonical_json_bytes(record)
                    digest.update(line)
                    output.write(line)
                output.flush()
                os.fsync(output.fileno())
            corpus_sha256 = "sha256:" + digest.hexdigest()
            if corpus_destination.exists():
                existing_digest = hashlib.sha256()
                with corpus_destination.open("rb") as source:
                    for chunk in iter(
                        lambda: source.read(1024 * 1024),
                        b"",
                    ):
                        existing_digest.update(chunk)
                if (
                    "sha256:" + existing_digest.hexdigest()
                    != corpus_sha256
                ):
                    raise FileExistsError(
                        "refusing to overwrite different artifact "
                        f"{corpus_destination}"
                    )
            else:
                try:
                    os.link(temporary, corpus_destination)
                except FileExistsError as error:
                    existing_digest = hashlib.sha256(
                        corpus_destination.read_bytes()
                    ).hexdigest()
                    if f"sha256:{existing_digest}" != corpus_sha256:
                        raise FileExistsError(
                            "refusing to overwrite different artifact "
                            f"{corpus_destination}"
                        ) from error
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            temporary.unlink(missing_ok=True)
        written[corpus_relative] = corpus_destination

        manifest = self._manifest_for_content(
            artifacts,
            expression_corpus_artifact={
                "path": corpus_relative,
                "sha256": corpus_sha256,
            },
        )
        manifest_relative = "managed-release-bundle.json"
        manifest_payload = _canonical_json_bytes(manifest)
        manifest_destination = root / manifest_relative
        if (
            manifest_destination.exists()
            and manifest_destination.read_bytes() != manifest_payload
        ):
            raise FileExistsError(
                "refusing to overwrite different artifact "
                f"{manifest_destination}"
            )
        manifest_destination.write_bytes(manifest_payload)
        written[manifest_relative] = manifest_destination
        return written
