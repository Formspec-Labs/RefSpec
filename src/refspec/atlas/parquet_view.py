"""Close and verify the typed Parquet view of an Atlas 3.1 distribution.

The canonical Atlas remains the asserted RDF distribution.  The typed Parquet
tables are its served projection: they preserve every logical record and its
canonical RDF node digest without duplicating the 30-million-row N-Quads
serialization.

The tables are written by the Atlas builder, out of the same in-memory graph
walk that writes the RDF packs, and this module gives them their authenticated
identity: it verifies the distribution manifest, writes the view manifest
against it, re-verifies the closed result, and promotes it.  The second
producer that re-derived the tables from compact JSONL packs is gone with that
wire; :func:`seal_atlas_parquet_view` is the only path.

The view is written beside the distribution, never inside it -- a distribution
validates its own membership as a closed set.  What binds the two is the seal:
its signed payload carries this view manifest's digest alongside the
distribution manifest's, so one signature reaches every byte of both.

REF-072's agency registry has its own small view on the same writer contract
(:func:`seal_agency_registry_view`), in its own directory
(``output/agency-registry-view/``) rather than a distribution's, sealed from its
release: bridges, change-event results, and recorded non-emissions, pinned by
its manifest digest for a consumer to vendor.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from refspec.atlas.agency_projection import (
    AGENCY_REGISTRY_NON_EMISSION_REASONS,
    FH_RELEASE_KEY,
    FR_REFRESH_RELEASE_KEY,
    FR_RELEASE_KEY,
    NAME_KEY_VERSION,
    REFRESH_ROSTER_COUNTS,
    AgencyProjection,
    AgencyRegistryView,
    agency_organization_rows,
    agency_registry_coverage,
    agency_registry_view_digest,
    build_agency_projection,
    build_agency_registry_view,
    current_successor_rows,
)
from refspec.atlas.compact_pack import CompactRecordRole
from refspec.atlas.parquet_artifact import (
    PARQUET_MEMBER_FIELDS,
    arrow_schema_sha256,
    artifact_file_paths,
    canonical_payload_sha256,
    file_sha256,
    normalize_sha256_prefix,
)
from refspec.atlas.parquet_tables import (
    AGENCY_PROJECTION_ROLE,
    AGENCY_PROJECTION_TABLE_SCHEMAS,
    AGENCY_PROJECTION_UNRESOLVED_ROLE,
    AGENCY_REGISTRY_1_6_TABLE_SCHEMAS,
    AGENCY_REGISTRY_1_8_TABLE_SCHEMAS,
    AGENCY_REGISTRY_ALIAS_ROLE,
    AGENCY_REGISTRY_BRIDGE_ROLE,
    AGENCY_REGISTRY_COMPONENT_ROLE,
    AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE,
    AGENCY_REGISTRY_EVENT_ROLE,
    AGENCY_REGISTRY_FISCAL_CODE_ROLE,
    AGENCY_REGISTRY_FISCAL_RESIDUE_ROLE,
    AGENCY_REGISTRY_LCNAF_ROLE,
    AGENCY_REGISTRY_NON_EMISSION_ROLE,
    AGENCY_REGISTRY_ORGANIZATION_ROLE,
    AGENCY_REGISTRY_TABLE_SCHEMAS,
    COMPRESSION,
    COMPRESSION_LEVEL,
    CORE_SERVING_RECORD_ROLES,
    DERIVED_RELATION_DECISION,
    DERIVED_RELATION_ID_PREFIX,
    DERIVED_RELATION_ROLE,
    DERIVED_RELATION_TABLE_SCHEMA,
    LEGACY_1_0_AGENCY_REGISTRY_TABLE_SCHEMAS,
    LEGACY_1_1_AGENCY_REGISTRY_TABLE_SCHEMAS,
    LEGACY_1_2_AGENCY_REGISTRY_TABLE_SCHEMAS,
    LEGACY_3_2_TABLE_SCHEMAS,
    PARQUET_VERSION,
    PROVENANCE_RECORD_ROLES,
    ROW_GROUP_SIZE,
    TABLE_MEDIA_TYPE,
    TABLE_SCHEMAS,
    agency_projection_table_relative_path,
    agency_registry_table_relative_path,
    derived_relation_content_digest,
    derived_relation_coverage,
    derived_relation_logical_row,
    derived_relation_table_relative_path,
    logical_records_preserved,
    table_relative_path,
    unpreserved_record_fields,
    write_agency_registry_tables,
)
from refspec.atlas.v3_source_data import RegistryMappingRelease, RegistryRelease
from refspec.input_pin import _open_regular_snapshot, read_verified_file_pin
from refspec.registry.infrastructure.artifact_serialization import (
    canonical_json_bytes,
    sha256_digest,
)
from refspec.registry.infrastructure.semantic_foundation import SEMANTIC_RINGS

# 3.0: the compact JSONL wire is gone. 2.0 added the five warrant columns.
# 3.1 added the optional REF-038 agency-projection tables and their manifest
# block. 3.2 adds the optional derived-relations table (REF-042's derived
# graph carried into the served view) and its manifest block; a 3.2 view of
# a distribution that declares derived content MUST carry the table, which
# is what closes the gap the first content-bearing derived graph shipped
# with -- 42,519 derived relations sealed in the packs, zero reachable from
# the view. 3.3 (ss-2zlv) adds nullable ``effective_period_start`` and
# ``effective_period_end`` columns on ``statements.parquet`` so dated
# ``rkaf:EffectivePeriod`` assertions survive into the served view without
# inventing absent dates; 3.2, 3.1, and 3.0 views stay verifiable via
# ``LEGACY_3_2_TABLE_SCHEMAS``. 3.4 (ss-6jmd) makes the heavy provenance pair
# (``source-records.parquet`` + ``evidence-bindings.parquet``, ~934 MB)
# opt-in via ``provenanceTables`` so core serving views omit them by default
# while 3.0–3.3 views remain verifiable in-place.
VIEW_SCHEMA_VERSION = "3.4"
LEGACY_VIEW_SCHEMA_VERSION_3_3 = "3.3"
LEGACY_VIEW_SCHEMA_VERSION_3_2 = "3.2"
LEGACY_VIEW_SCHEMA_VERSION = "3.1"
LEGACY_VIEW_SCHEMA_VERSION_3_0 = "3.0"
VIEW_RECORD_TYPE = "AtlasParquetViewManifest"
VIEW_IMPLEMENTATION = "refspec.atlas.parquet_view"
VIEW_IMPLEMENTATION_VERSION = "3.4"
VIEW_ID_PREFIX = "urn:ref:atlas-parquet-view:"
MANIFEST_FILE = "view-manifest.json"
PROVENANCE_ROLE_NAMES: tuple[str, ...] = tuple(sorted(role.value for role in PROVENANCE_RECORD_ROLES))

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_ROOT_MANIFEST_FIELDS = frozenset(
    {
        "binding",
        "canonicalPayloadDigest",
        "counts",
        "createdAt",
        "distributionId",
        "format",
        "graphs",
        "members",
        "packs",
        "schemaVersion",
        "type",
    }
)
_AGENCY_PROJECTION_COVERAGE_FIELDS = frozenset(
    {
        "source_value_kind",
        "source_value_count",
        "resolved_value_count",
        "unresolved_value_count",
        "basis_counts",
        "unresolved_reason_counts",
        "rows_with_parent_org",
        "evidence_record_count",
    }
)
_DERIVED_RELATION_COVERAGE_FIELDS = frozenset(
    {
        "rowCount",
        "ruleCounts",
        "predicateCounts",
        "generatedAt",
    }
)
_VIEW_MANIFEST_FIELDS = frozenset(
    {
        "agencyProjection",
        "canonicalPayloadDigest",
        "construction",
        "counts",
        "derivedRelations",
        "input",
        "members",
        "provenanceTables",
        "recordType",
        "schemaVersion",
        "status",
        "viewId",
    }
)
#: 3.3 and 3.2 always carried all eight tables without a provenanceTables block;
#: 3.1 carried agencyProjection; 3.0 carried neither optional table category.
#: All stay verifiable so already-sealed views remain readable in-place.
_LEGACY_3_3_VIEW_MANIFEST_FIELDS = _VIEW_MANIFEST_FIELDS - {"provenanceTables"}
_LEGACY_3_1_VIEW_MANIFEST_FIELDS = _LEGACY_3_3_VIEW_MANIFEST_FIELDS - {"derivedRelations"}
_LEGACY_3_0_VIEW_MANIFEST_FIELDS = _LEGACY_3_1_VIEW_MANIFEST_FIELDS - {"agencyProjection"}


class AtlasParquetViewError(ValueError):
    """The Atlas input or derived Parquet view is unsafe or inconsistent."""


def _digest_text(value: object, label: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise AtlasParquetViewError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _strict_json(path: Path, *, expected_digest: str | None = None) -> dict[str, Any]:
    try:
        with _open_regular_snapshot(path, path.name) as stream:
            raw = stream.read()
    except (OSError, ValueError) as error:
        raise AtlasParquetViewError(f"JSON input is missing or unsafe: {path}") from error
    if expected_digest is not None and sha256_digest(raw) != expected_digest:
        raise AtlasParquetViewError(f"JSON input digest differs: {path.name}")

    def pairs(values: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in values:
            if key in result:
                raise AtlasParquetViewError(f"{path.name} repeats JSON key {key!r}")
            result[key] = value
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AtlasParquetViewError(f"{path.name} is not UTF-8 JSON") from error
    if not isinstance(value, dict):
        raise AtlasParquetViewError(f"{path.name} must contain one JSON object")
    if raw != canonical_json_bytes(value):
        raise AtlasParquetViewError(f"{path.name} is not newline-terminated canonical JSON")
    return value


def _safe_path(root: Path, relative: object) -> Path:
    if not isinstance(relative, str):
        raise AtlasParquetViewError("artifact path must be text")
    parsed = PurePosixPath(relative)
    if parsed.is_absolute() or not parsed.parts or any(part in {"", ".", ".."} for part in parsed.parts):
        raise AtlasParquetViewError(f"artifact path is unsafe: {relative!r}")
    path = root.joinpath(*parsed.parts)
    if path.is_symlink():
        raise AtlasParquetViewError(f"artifact path cannot be a symlink: {relative}")
    return path


@dataclass(frozen=True, slots=True)
class VerifiedAtlasParquetSourceMetadata:
    """Verified Atlas source metadata needed to derive a Parquet view."""

    root: Path
    manifest: Mapping[str, Any]
    manifest_digest: str
    construction_summary: Mapping[str, Any]

    @property
    def view_input_pin(self) -> dict[str, Any]:
        """Return the complete authenticated input identity for a derived view."""

        asserted = next(graph for graph in self.manifest["graphs"] if graph["role"] == "asserted")
        construction = next(member for member in self.manifest["members"] if member["role"] == "constructionSummary")
        return {
            "assertedInventoryDigest": asserted["inventoryDigest"],
            "canonicalPayloadDigest": self.manifest["canonicalPayloadDigest"],
            "constructionSummaryDigest": construction["digest"],
            "contractDigest": self.manifest["binding"]["contractDigest"],
            "distributionId": self.manifest["distributionId"],
            "manifestSha256": self.manifest_digest,
            "ontologyDigest": self.manifest["binding"]["ontologyDigest"],
        }


def verify_atlas_parquet_source_metadata(
    root: Path,
    expected_manifest_digest: str,
    *,
    verify_pack_bytes: bool = True,
) -> VerifiedAtlasParquetSourceMetadata:
    """Verify the Atlas manifest, supporting members, and pack inventory.

    This check is not an Atlas release-conformance verdict; call the
    independent Atlas validator for that verdict. When ``verify_pack_bytes`` is
    ``False``, pack and non-summary member presence, symlink safety, exact byte
    lengths, pack identity, and closed membership are verified without re-hashing
    multi-GB stored payloads (used when another phase in the same pipeline owns
    byte/content verification).
    """

    if root.is_symlink() or not root.is_dir():
        raise AtlasParquetViewError("Atlas distribution root must be a regular directory")
    expected_manifest_digest = normalize_sha256_prefix(expected_manifest_digest)
    _digest_text(expected_manifest_digest, "expected manifest digest")
    manifest_path = root / "atlas-manifest.json"
    manifest = _strict_json(manifest_path, expected_digest=expected_manifest_digest)
    if set(manifest) != _ROOT_MANIFEST_FIELDS:
        raise AtlasParquetViewError("Atlas root manifest fields are unsupported")
    if (
        manifest["type"] != "AtlasManifest"
        or manifest["schemaVersion"] != "3.1"
        or manifest["format"] != "refspec-atlas-packed-nquads-3.1"
    ):
        raise AtlasParquetViewError("Atlas root manifest type, version, or format is unsupported")
    payload = dict(manifest)
    declared_payload_digest = _digest_text(payload.pop("canonicalPayloadDigest"), "canonicalPayloadDigest")
    if canonical_payload_sha256(payload) != declared_payload_digest:
        raise AtlasParquetViewError("Atlas root canonicalPayloadDigest differs")

    members = manifest["members"]
    packs = manifest["packs"]
    graphs = manifest["graphs"]
    if not isinstance(members, list) or not isinstance(packs, list) or not isinstance(graphs, list):
        raise AtlasParquetViewError("Atlas members, packs, and graphs must be arrays")
    construction_members = [member for member in members if member.get("role") == "constructionSummary"]
    if len(construction_members) != 1:
        raise AtlasParquetViewError("Atlas requires exactly one construction summary member")
    construction_member = construction_members[0]
    construction_path = _safe_path(root, construction_member.get("path"))
    construction_summary = _strict_json(
        construction_path,
        expected_digest=_digest_text(construction_member.get("digest"), "construction summary digest"),
    )
    if construction_path.stat().st_size != construction_member.get("byteLength"):
        raise AtlasParquetViewError("construction summary byte length differs")
    summary_payload = dict(construction_summary)
    summary_digest = _digest_text(summary_payload.pop("canonicalPayloadDigest", None), "summary payload digest")
    if canonical_payload_sha256(summary_payload) != summary_digest:
        raise AtlasParquetViewError("construction summary canonicalPayloadDigest differs")
    asserted = [graph for graph in graphs if graph.get("role") == "asserted"]
    if len(asserted) != 1:
        raise AtlasParquetViewError("Atlas requires exactly one asserted graph descriptor")
    if construction_summary.get("assertedInventoryDigest") != asserted[0].get("inventoryDigest"):
        raise AtlasParquetViewError("construction summary asserted inventory digest differs")
    if construction_summary.get("distributionId") != manifest["distributionId"]:
        raise AtlasParquetViewError("construction summary distribution identifier differs")
    if construction_summary.get("contractDigest") != manifest["binding"].get("contractDigest"):
        raise AtlasParquetViewError("construction summary binding digest differs")

    pack_ids = {pack.get("packId") for pack in packs}
    if len(pack_ids) != len(packs):
        raise AtlasParquetViewError("Atlas RDF pack identifiers are not unique")
    for role_graph in graphs:
        role = role_graph.get("role")
        inventory = sorted(
            (
                {
                    "contentDigest": pack["content"]["digest"],
                    "packId": pack["packId"],
                    "quadCount": pack["graphCounts"][role],
                }
                for pack in packs
                if pack["graphCounts"][role]
            ),
            key=lambda row: row["packId"],
        )
        if canonical_payload_sha256(inventory) != role_graph.get("inventoryDigest"):
            raise AtlasParquetViewError(f"Atlas {role} graph inventory digest differs")
        if role_graph.get("packCount") != len(inventory) or role_graph.get("quadCount") != sum(
            row["quadCount"] for row in inventory
        ):
            raise AtlasParquetViewError(f"Atlas {role} graph counts differ")

    expected_files = {"atlas-manifest.json"}
    for member in members:
        path = _safe_path(root, member.get("path"))
        expected_files.add(path.relative_to(root).as_posix())
        if path == construction_path:
            # _strict_json and the preceding length check already authenticated
            # this member and its canonical JSON form.
            continue
        if path.is_symlink() or not path.is_file():
            raise AtlasParquetViewError(f"Atlas member is missing or unsafe: {member.get('path')}")
        if path.stat().st_size != member.get("byteLength") or (
            verify_pack_bytes and file_sha256(path) != member.get("digest")
        ):
            raise AtlasParquetViewError(f"Atlas member bytes differ: {member.get('path')}")
    for pack in packs:
        path = _safe_path(root, pack.get("path"))
        expected_files.add(path.relative_to(root).as_posix())
        transport = pack.get("transport")
        content = pack.get("content")
        if not isinstance(transport, Mapping) or not isinstance(content, Mapping):
            raise AtlasParquetViewError("Atlas RDF pack descriptor is malformed")
        if path.is_symlink() or not path.is_file():
            raise AtlasParquetViewError(f"Atlas RDF pack is missing or unsafe: {pack.get('path')}")
        if path.stat().st_size != transport.get("byteLength") or (
            verify_pack_bytes and file_sha256(path) != transport.get("digest")
        ):
            raise AtlasParquetViewError(f"Atlas RDF pack transport differs: {pack.get('path')}")
        expected_id = "urn:ref:atlas:pack:" + str(content.get("digest", "")).removeprefix("sha256:")
        if pack.get("packId") != expected_id:
            raise AtlasParquetViewError(f"Atlas RDF pack identity differs: {pack.get('path')}")
    if artifact_file_paths(root) != expected_files:
        raise AtlasParquetViewError("Atlas distribution file membership is not closed")
    return VerifiedAtlasParquetSourceMetadata(
        root=root.resolve(),
        manifest=manifest,
        manifest_digest=expected_manifest_digest,
        construction_summary=construction_summary,
    )


#: What the builder writes when it emits the tables from its own graph. It is
#: part of the view identity, so a consumer can tell which producer wrote the
#: tables it is reading.
BUILDER_SOURCE_REPRESENTATION = "atlasBuilderAssertedGraph"


def _validated_agency_projection_metadata(
    agency_projection: Mapping[str, Any],
    counts: Mapping[str, int],
) -> dict[str, Any]:
    """Validate and detach the REF-038 view metadata from its caller."""

    if not isinstance(agency_projection, Mapping):
        raise AtlasParquetViewError(
            "agency projection metadata must be an object"
        )
    metadata = dict(agency_projection)
    if metadata.get("status") == "emitted":
        if set(metadata) != {
            "status",
            "decision",
            "digest",
            "coverage",
        }:
            raise AtlasParquetViewError(
                "agency projection metadata fields differ"
            )
        coverage = metadata["coverage"]
        if not isinstance(coverage, Mapping):
            raise AtlasParquetViewError(
                "agency projection coverage must be an object"
            )
        coverage = dict(coverage)
        if set(coverage) != _AGENCY_PROJECTION_COVERAGE_FIELDS:
            raise AtlasParquetViewError(
                "agency projection coverage fields differ"
            )
        integer_fields = (
            "source_value_count",
            "resolved_value_count",
            "unresolved_value_count",
            "rows_with_parent_org",
            "evidence_record_count",
        )
        if any(
            not isinstance(coverage[field], int)
            or isinstance(coverage[field], bool)
            or coverage[field] < 0
            for field in integer_fields
        ):
            raise AtlasParquetViewError(
                "agency projection coverage counts must be non-negative integers"
            )
        basis_counts = coverage["basis_counts"]
        reason_counts = coverage["unresolved_reason_counts"]
        if not isinstance(basis_counts, Mapping) or not isinstance(
            reason_counts,
            Mapping,
        ):
            raise AtlasParquetViewError(
                "agency projection coverage breakdowns must be objects"
            )
        if any(
            not isinstance(key, str)
            or not key
            or not isinstance(value, int)
            or isinstance(value, bool)
            or value < 1
            for breakdown in (basis_counts, reason_counts)
            for key, value in breakdown.items()
        ):
            raise AtlasParquetViewError(
                "agency projection coverage breakdowns are invalid"
            )
        if (
            metadata.get("decision") != "REF-038"
            or _DIGEST.fullmatch(str(metadata.get("digest"))) is None
            or coverage.get("source_value_kind")
            != "regulationsGovAgencyId"
            or counts.get(AGENCY_PROJECTION_ROLE)
            != coverage.get("resolved_value_count")
            or counts.get(AGENCY_PROJECTION_UNRESOLVED_ROLE)
            != coverage.get("unresolved_value_count")
            or coverage.get("source_value_count")
            != coverage.get("resolved_value_count")
            + coverage.get("unresolved_value_count")
            or sum(basis_counts.values())
            != coverage.get("resolved_value_count")
            or sum(reason_counts.values())
            != coverage.get("unresolved_value_count")
        ):
            raise AtlasParquetViewError(
                "agency projection coverage differs from table rows"
            )
        metadata["coverage"] = coverage
    elif metadata.get("status") == "notEmitted":
        if set(metadata) != {"status", "missingReleaseKeys"}:
            raise AtlasParquetViewError(
                "absent agency projection metadata fields differ"
            )
        missing = metadata["missingReleaseKeys"]
        if (
            not isinstance(missing, list)
            or not missing
            or any(not isinstance(key, str) or not key for key in missing)
            or len(missing) != len(set(missing))
        ):
            raise AtlasParquetViewError(
                "absent agency projection names no valid missing release set"
            )
        if any(role in counts for role in AGENCY_PROJECTION_TABLE_SCHEMAS):
            raise AtlasParquetViewError(
                "absent agency projection metadata accompanies emitted tables"
            )
    else:
        raise AtlasParquetViewError(
            "agency projection metadata has an unsupported status"
        )
    return metadata


def _verify_agency_projection_content(
    directory: Path,
    manifest: Mapping[str, Any],
) -> None:
    """Recompute REF-038 coverage and its logical-content digest from rows."""

    metadata = manifest["agencyProjection"]
    if metadata["status"] != "emitted":
        return
    resolved = pq.read_table(
        _safe_path(
            directory,
            agency_projection_table_relative_path(AGENCY_PROJECTION_ROLE),
        )
    ).to_pylist()
    unresolved = pq.read_table(
        _safe_path(
            directory,
            agency_projection_table_relative_path(
                AGENCY_PROJECTION_UNRESOLVED_ROLE
            ),
        )
    ).to_pylist()

    resolved_values: set[str] = set()
    basis_counts: Counter[str] = Counter()
    parent_count = 0
    evidence_count = 0
    for row in resolved:
        source_value = row["source_value"]
        if not source_value or source_value in resolved_values:
            raise AtlasParquetViewError(
                "agency projection repeats or empties a resolved source value"
            )
        resolved_values.add(source_value)
        if (
            row["source_value_kind"] != "regulationsGovAgencyId"
            or not row["org"]
            or not row["basis"]
            or not row["evidence_records"]
        ):
            raise AtlasParquetViewError(
                "agency projection resolved row is incomplete"
            )
        basis_counts[row["basis"]] += 1
        parent_count += row["parent_org"] is not None
        for evidence in row["evidence_records"]:
            evidence_count += 1
            source_record = evidence["source_record"]
            target_record = evidence["target_record"]
            if (
                evidence["evidence_tier"] != row["evidence_tier"]
                or evidence["evidence_tier"] != "E4"
                or evidence["warrant"] != row["warrant"]
                or evidence["warrant"] != "humanReview"
                or evidence["decision"] != "approved"
                or evidence["decision_basis"] != row["basis"]
                or evidence["relation"] != row["relation"]
                or evidence["name_similarity_used"] is not False
                or not evidence["reasoning"]
                or source_record["value"] != source_value
                or not source_record["publisher_name"]
                or target_record["resource"] != row["org"]
                or not target_record["publisher_name"]
            ):
                raise AtlasParquetViewError(
                    "agency projection mapping evidence differs from its row"
                )

    unresolved_values: set[str] = set()
    reason_counts: Counter[str] = Counter()
    for row in unresolved:
        source_value = row["source_value"]
        if not source_value or source_value in unresolved_values:
            raise AtlasParquetViewError(
                "agency projection repeats or empties an unresolved source value"
            )
        unresolved_values.add(source_value)
        if (
            row["source_value_kind"] != "regulationsGovAgencyId"
            or not row["source_org"]
            or not row["reason"]
            or not row["reasoning"]
        ):
            raise AtlasParquetViewError(
                "agency projection unresolved row is incomplete"
            )
        reason_counts[row["reason"]] += 1
    if resolved_values & unresolved_values:
        raise AtlasParquetViewError(
            "agency projection resolves and abstains on one source value"
        )

    coverage = metadata["coverage"]
    observed_coverage = {
        "source_value_kind": "regulationsGovAgencyId",
        "source_value_count": len(resolved_values | unresolved_values),
        "resolved_value_count": len(resolved),
        "unresolved_value_count": len(unresolved),
        "basis_counts": dict(sorted(basis_counts.items())),
        "unresolved_reason_counts": dict(sorted(reason_counts.items())),
        "rows_with_parent_org": parent_count,
        "evidence_record_count": evidence_count,
    }
    if observed_coverage != coverage:
        raise AtlasParquetViewError(
            "agency projection coverage differs from logical rows"
        )
    projection_digest = canonical_payload_sha256(
        {
            "rows": resolved,
            "unresolved": unresolved,
            "coverage": coverage,
        }
    )
    if projection_digest != metadata["digest"]:
        raise AtlasParquetViewError(
            "agency projection logical-content digest differs"
        )


def _validated_derived_relation_metadata(
    derived_relations: object,
    counts: Mapping[str, int],
    distribution_counts: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Validate the derived-relations block against the tables it describes.

    ``counts`` are the view's table row counts by role. When
    ``distribution_counts`` is given (seal time, from the verified Atlas
    manifest) the block is additionally tied to the distribution's own
    declared ``derivedRelations`` count: a view of a distribution that
    declares derived content must carry it, and a view of a distribution
    with none must not invent it. At verify time no distribution is at
    hand; the tie was checked when the manifest was sealed and survives the
    manifest's payload digest.
    """

    if not isinstance(derived_relations, Mapping):
        raise AtlasParquetViewError(
            "derived relations metadata must be an object"
        )
    metadata = dict(derived_relations)
    if metadata.get("status") == "emitted":
        if set(metadata) != {
            "status",
            "decision",
            "digest",
            "coverage",
        }:
            raise AtlasParquetViewError(
                "derived relations metadata fields differ"
            )
        coverage = metadata["coverage"]
        if not isinstance(coverage, Mapping):
            raise AtlasParquetViewError(
                "derived relations coverage must be an object"
            )
        coverage = dict(coverage)
        if set(coverage) != _DERIVED_RELATION_COVERAGE_FIELDS:
            raise AtlasParquetViewError(
                "derived relations coverage fields differ"
            )
        row_count = coverage["rowCount"]
        if (
            not isinstance(row_count, int)
            or isinstance(row_count, bool)
            or row_count < 1
            or not isinstance(coverage["generatedAt"], str)
            or not coverage["generatedAt"]
        ):
            raise AtlasParquetViewError(
                "derived relations coverage rowCount or generatedAt is invalid"
            )
        for field in ("ruleCounts", "predicateCounts"):
            breakdown = coverage[field]
            if not isinstance(breakdown, Mapping) or any(
                not isinstance(key, str)
                or not key
                or not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for key, value in breakdown.items()
            ):
                raise AtlasParquetViewError(
                    "derived relations coverage breakdowns are invalid"
                )
            if sum(breakdown.values()) != row_count:
                raise AtlasParquetViewError(
                    "derived relations coverage breakdown does not sum to its rows"
                )
        if (
            metadata.get("decision") != DERIVED_RELATION_DECISION
            or _DIGEST.fullmatch(str(metadata.get("digest"))) is None
            or counts.get(DERIVED_RELATION_ROLE) != row_count
        ):
            raise AtlasParquetViewError(
                "derived relations coverage differs from table rows"
            )
        if distribution_counts is not None and distribution_counts.get(
            "derivedRelations"
        ) != row_count:
            raise AtlasParquetViewError(
                "derived relations differ from the distribution's declared count"
            )
        metadata["coverage"] = coverage
    elif metadata.get("status") == "notEmitted":
        if set(metadata) != {"status"}:
            raise AtlasParquetViewError(
                "absent derived relations metadata fields differ"
            )
        if DERIVED_RELATION_ROLE in counts:
            raise AtlasParquetViewError(
                "absent derived relations metadata accompanies an emitted table"
            )
        if distribution_counts is not None and distribution_counts.get(
            "derivedRelations",
            0,
        ) != 0:
            raise AtlasParquetViewError(
                "distribution declares derived relations the view does not carry"
            )
    else:
        raise AtlasParquetViewError(
            "derived relations metadata has an unsupported status"
        )
    return metadata


def _verify_derived_relation_content(
    directory: Path,
    manifest: Mapping[str, Any],
) -> None:
    """Recompute derived-relation coverage and content digest from rows."""

    metadata = manifest["derivedRelations"]
    if metadata["status"] != "emitted":
        return
    rows = pq.read_table(
        _safe_path(directory, derived_relation_table_relative_path())
    ).to_pylist()
    identifiers: set[str] = set()
    for row in rows:
        row_id = row["id"]
        if not row_id or row_id in identifiers:
            raise AtlasParquetViewError(
                "derived relation repeats or empties an identifier"
            )
        identifiers.add(row_id)
        if row_id != DERIVED_RELATION_ID_PREFIX + bytes(row["content_digest"]).hex():
            raise AtlasParquetViewError(
                "derived relation identifier differs from its contentDigest"
            )
        evidence = row["derived_from_assertions"]
        if not evidence or evidence != sorted(set(evidence)):
            raise AtlasParquetViewError(
                "derived relation evidence rows are empty, repeated, or unsorted"
            )
        if (
            row["semantic_ring"] not in SEMANTIC_RINGS
            or not row["subject"]
            or not row["predicate"]
            or not row["object"]
            or not row["derivation_rule"]
            or not row["engine"]
            or not row["engine_version"]
            or not row["generated_at"]
        ):
            raise AtlasParquetViewError(
                "derived relation row is incomplete"
            )
    logical = [derived_relation_logical_row(row) for row in rows]
    coverage = derived_relation_coverage(logical)
    if coverage != metadata["coverage"]:
        raise AtlasParquetViewError(
            "derived relations coverage differs from table rows"
        )
    if derived_relation_content_digest(logical, coverage) != metadata["digest"]:
        raise AtlasParquetViewError(
            "derived relations logical-content digest differs"
        )


def _provenance_tables_metadata(include_provenance: bool) -> dict[str, Any]:
    """Return the manifest provenanceTables block for emitted or omitted provenance."""

    if include_provenance:
        return {"roles": list(PROVENANCE_ROLE_NAMES), "status": "emitted"}
    return {"omittedRoles": list(PROVENANCE_ROLE_NAMES), "status": "notEmitted"}


def _validated_provenance_tables_metadata(
    provenance_tables: object,
    counts: Mapping[str, int],
) -> dict[str, Any]:
    """Validate the provenanceTables block against the table counts it describes."""

    if not isinstance(provenance_tables, Mapping):
        raise AtlasParquetViewError("provenance tables metadata must be an object")
    metadata = dict(provenance_tables)
    status = metadata.get("status")
    present = {role for role in PROVENANCE_ROLE_NAMES if role in counts}
    if status == "emitted":
        if set(metadata) != {"roles", "status"} or metadata["roles"] != list(PROVENANCE_ROLE_NAMES):
            raise AtlasParquetViewError("emitted provenance tables metadata fields differ")
        if present != set(PROVENANCE_ROLE_NAMES):
            raise AtlasParquetViewError("emitted provenance tables metadata lacks provenance table counts")
        return {"roles": list(PROVENANCE_ROLE_NAMES), "status": "emitted"}
    if status == "notEmitted":
        if set(metadata) != {"omittedRoles", "status"} or metadata["omittedRoles"] != list(PROVENANCE_ROLE_NAMES):
            raise AtlasParquetViewError("absent provenance tables metadata fields differ")
        if present:
            raise AtlasParquetViewError("absent provenance tables metadata accompanies emitted provenance tables")
        return {"omittedRoles": list(PROVENANCE_ROLE_NAMES), "status": "notEmitted"}
    raise AtlasParquetViewError("provenance tables metadata has an unsupported status")


def atlas_parquet_view_manifest(
    input_: VerifiedAtlasParquetSourceMetadata,
    members: Sequence[Mapping[str, Any]],
    counts: Mapping[str, int],
    *,
    source_representation: str,
    agency_projection: Mapping[str, Any],
    derived_relations: Mapping[str, Any],
    provenance_tables: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the view manifest for tables that are already written.

    ``logicalRecordsPreserved`` is computed from the schema against the logical
    record contract and requires provenance tables to be emitted -- the claim
    was hard-coded ``True`` while four warrant axes had no column, and must
    likewise be ``False`` for core serving views that omit ``SourceRecord`` and
    ``EvidenceBinding``.
    """

    gaps = unpreserved_record_fields()
    if provenance_tables is None:
        present_provenance = {role for role in PROVENANCE_ROLE_NAMES if role in counts}
        if present_provenance and present_provenance != set(PROVENANCE_ROLE_NAMES):
            raise AtlasParquetViewError("provenance tables must be emitted together")
        provenance_metadata = _provenance_tables_metadata(bool(present_provenance))
    else:
        provenance_metadata = _validated_provenance_tables_metadata(provenance_tables, counts)
    provenance_emitted = provenance_metadata["status"] == "emitted"
    construction = {
        "compression": COMPRESSION,
        "compressionLevel": COMPRESSION_LEVEL,
        "implementation": VIEW_IMPLEMENTATION,
        "implementationVersion": VIEW_IMPLEMENTATION_VERSION,
        "includeProvenance": provenance_emitted,
        "parquetVersion": PARQUET_VERSION,
        "pyarrowVersion": importlib.metadata.version("pyarrow"),
        "rowGroupSize": ROW_GROUP_SIZE,
        "sourceRepresentation": source_representation,
    }
    input_pin = input_.view_input_pin
    identity = canonical_payload_sha256({"construction": construction, "input": input_pin})
    projection_metadata = _validated_agency_projection_metadata(
        agency_projection,
        counts,
    )
    derived_metadata = _validated_derived_relation_metadata(
        derived_relations,
        counts,
        input_.manifest["counts"],
    )
    manifest: dict[str, Any] = {
        "agencyProjection": projection_metadata,
        "construction": construction,
        "counts": dict(counts),
        "derivedRelations": derived_metadata,
        "input": input_pin,
        "members": [dict(member) for member in members],
        "provenanceTables": provenance_metadata,
        "recordType": VIEW_RECORD_TYPE,
        "schemaVersion": VIEW_SCHEMA_VERSION,
        "status": {
            "canonicalAtlas": False,
            "containsExactRdfTable": False,
            "derivedView": True,
            "expansion": "not_used",
            "logicalRecordsPreserved": logical_records_preserved() and provenance_emitted,
        },
        "viewId": VIEW_ID_PREFIX + identity.removeprefix("sha256:"),
    }
    if gaps:
        # Never silently narrow: an unprojected compact field is named in the
        # artifact rather than left for a reader to discover by its absence.
        manifest["status"]["unpreservedRecordFields"] = {role: list(fields) for role, fields in sorted(gaps.items())}
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    return manifest


def seal_atlas_parquet_view(
    distribution: Path,
    staged_tables: Path,
    output: Path,
    *,
    expected_manifest_digest: str,
    agency_projection: Mapping[str, Any],
    derived_relations: Mapping[str, Any],
    verified_source: VerifiedAtlasParquetSourceMetadata | None = None,
    verify_written_bytes: bool = False,
    include_provenance: bool | None = None,
) -> dict[str, Any]:
    """Close a view over tables the Atlas builder already wrote.

    The builder streams the tables out of the graph it is already walking, so
    by the time the distribution manifest exists the tables are on disk and
    only their authenticated identity is missing.  This verifies that manifest
    (or reuses a ``verified_source`` already authenticated by the caller),
    hashes the staged tables once, writes the view manifest against it, runs
    cross-table referential/content checks, and promotes it. Pass
    ``verify_written_bytes=True`` to additionally re-hash every freshly staged
    Parquet table from disk before promotion. Pass ``include_provenance`` to
    assert whether the optional provenance pair (``source-records.parquet`` +
    ``evidence-bindings.parquet``) is present or omitted; when ``None``, the
    staged tables determine it (enforcing all-or-none).
    """

    if output.is_symlink() or output.exists():
        raise AtlasParquetViewError(f"refusing to replace existing output: {output}")
    if staged_tables.is_symlink() or not staged_tables.is_dir():
        raise AtlasParquetViewError(f"staged Parquet tables are missing or unsafe: {staged_tables}")
    output.parent.mkdir(parents=True, exist_ok=True)
    if verified_source is not None:
        normalized_expected = _digest_text(
            normalize_sha256_prefix(expected_manifest_digest),
            "expected manifest digest",
        )
        if distribution.is_symlink() or not distribution.is_dir():
            raise AtlasParquetViewError("Atlas distribution root must be a regular directory")
        if (
            verified_source.root != distribution.resolve()
            or verified_source.manifest_digest != normalized_expected
        ):
            raise AtlasParquetViewError("verified Atlas source metadata does not match distribution pin")
        input_ = verified_source
    else:
        input_ = verify_atlas_parquet_source_metadata(distribution, expected_manifest_digest)
    members, counts, provenance_emitted = _staged_table_members(
        staged_tables,
        include_provenance=include_provenance,
    )
    manifest = atlas_parquet_view_manifest(
        input_,
        members,
        counts,
        source_representation=BUILDER_SOURCE_REPRESENTATION,
        agency_projection=agency_projection,
        derived_relations=derived_relations,
        provenance_tables=_provenance_tables_metadata(provenance_emitted),
    )
    manifest_bytes = canonical_json_bytes(manifest)
    (staged_tables / MANIFEST_FILE).write_bytes(manifest_bytes)
    if verify_written_bytes:
        verify_atlas_parquet_view(staged_tables, expected_manifest_digest=sha256_digest(manifest_bytes))
    else:
        # _staged_table_members already hashed every table, verified Arrow schemas,
        # row counts, byte lengths, and closed membership; run only the cross-table
        # referential and logical-content checks without re-hashing multi-GB bytes.
        if provenance_emitted:
            _verify_evidence_binds_served_statements(staged_tables)
        _verify_agency_projection_content(staged_tables, manifest)
        _verify_derived_relation_content(staged_tables, manifest)
    os.rename(staged_tables, output)
    return manifest


def _staged_table_members(
    staged: Path,
    *,
    include_provenance: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int], bool]:
    """Re-read the staged tables so the manifest describes the bytes on disk."""

    members: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    provenance_present = {
        role: _safe_path(staged, table_relative_path(role)).is_file()
        for role in PROVENANCE_RECORD_ROLES
    }
    if len(set(provenance_present.values())) != 1:
        raise AtlasParquetViewError("provenance tables must be emitted together")
    provenance_emitted = all(provenance_present.values())
    if include_provenance is True and not provenance_emitted:
        raise AtlasParquetViewError("staged Parquet provenance tables are missing when include_provenance=True")
    if include_provenance is False and provenance_emitted:
        raise AtlasParquetViewError("staged Parquet provenance tables are present when include_provenance=False")
    active_roles: tuple[CompactRecordRole, ...] = (
        tuple(CompactRecordRole) if provenance_emitted else CORE_SERVING_RECORD_ROLES
    )
    contracts: list[tuple[str, str, pa.Schema]] = [
        (
            role.value,
            table_relative_path(role),
            TABLE_SCHEMAS[role],
        )
        for role in active_roles
    ]
    projection_present = {
        role: _safe_path(
            staged,
            agency_projection_table_relative_path(role),
        ).is_file()
        for role in AGENCY_PROJECTION_TABLE_SCHEMAS
    }
    if len(set(projection_present.values())) != 1:
        raise AtlasParquetViewError(
            "agency projection tables must be emitted together"
        )
    if all(projection_present.values()):
        contracts.extend(
            (
                role,
                agency_projection_table_relative_path(role),
                schema,
            )
            for role, schema in AGENCY_PROJECTION_TABLE_SCHEMAS.items()
        )
    if _safe_path(staged, derived_relation_table_relative_path()).is_file():
        contracts.append(
            (
                DERIVED_RELATION_ROLE,
                derived_relation_table_relative_path(),
                DERIVED_RELATION_TABLE_SCHEMA,
            )
        )

    for role, relative, schema in contracts:
        target = _safe_path(staged, relative)
        if target.is_symlink() or not target.is_file():
            raise AtlasParquetViewError(f"staged Parquet table is missing or unsafe: {relative}")
        parquet = pq.ParquetFile(target)
        if parquet.schema_arrow != schema:
            raise AtlasParquetViewError(f"staged Parquet schema differs: {relative}")
        counts[role] = parquet.metadata.num_rows
        members.append(
            {
                "byteLength": target.stat().st_size,
                "mediaType": TABLE_MEDIA_TYPE,
                "path": relative,
                "role": role,
                "rowCount": counts[role],
                "schemaDigest": arrow_schema_sha256(parquet.schema_arrow),
                "sha256": file_sha256(target),
            }
        )
    if artifact_file_paths(staged) != {member["path"] for member in members}:
        raise AtlasParquetViewError("staged Parquet table directory is not closed")
    return members, counts, provenance_emitted


def _verify_evidence_binds_served_statements(directory: Path) -> None:
    """Refuse an evidence-binding row whose statement is no row of the statements table.

    A served binding must support a served claim. The view omits organization
    change events and their bindings (REF-072), so a binding left behind for an
    event -- or for any claim the view does not carry -- is refused here rather
    than read by a consumer as evidence for nothing.
    """

    statements = pq.read_table(
        _safe_path(directory, table_relative_path(CompactRecordRole.STATEMENT)),
        columns=["id"],
    )["id"]
    evidence = pq.read_table(
        _safe_path(directory, table_relative_path(CompactRecordRole.EVIDENCE_BINDING)),
        columns=["id", "statement"],
    )
    unbound = pc.invert(pc.is_in(evidence["statement"], value_set=statements))
    if pc.any(unbound).as_py():
        first = evidence.filter(unbound).slice(0, 1).to_pylist()[0]
        raise AtlasParquetViewError(
            f"Atlas Parquet evidence binding {first['id']} binds no served statement: {first['statement']}"
        )


def verify_atlas_parquet_view(
    directory: Path,
    *,
    expected_manifest_digest: str,
    verify_member_bytes: bool = True,
    roles: Collection[str] | None = None,
    include_provenance: bool = True,
) -> dict[str, Any]:
    """Verify a closed Atlas Parquet view against its external manifest pin.

    When ``verify_member_bytes`` is ``False``, the manifest pin, canonical
    payload digest, member paths, symlink safety, exact file sizes, Parquet
    footer schemas/row counts, metadata blocks, and closed membership are
    verified without re-hashing or full-scanning every Parquet table (used when
    an earlier phase in the same pipeline already verified the same pinned view).

    Pass ``include_provenance=False`` or an explicit ``roles`` subset to verify
    the manifest pin, exact file sizes, and closed membership while scoping
    byte-hashing and Parquet reads to the requested roles (skipping the ~934 MB
    provenance tables when opening an existing full view for core serving).
    """

    if directory.is_symlink() or not directory.is_dir():
        raise AtlasParquetViewError("Atlas Parquet view must be a regular directory")
    expected_manifest_digest = normalize_sha256_prefix(expected_manifest_digest)
    _digest_text(expected_manifest_digest, "expected view manifest digest")
    manifest = _strict_json(directory / MANIFEST_FILE, expected_digest=expected_manifest_digest)
    schema_version = manifest.get("schemaVersion")
    if schema_version == VIEW_SCHEMA_VERSION:
        expected_manifest_fields = _VIEW_MANIFEST_FIELDS
        core_schemas = TABLE_SCHEMAS
    elif schema_version == LEGACY_VIEW_SCHEMA_VERSION_3_3:
        expected_manifest_fields = _LEGACY_3_3_VIEW_MANIFEST_FIELDS
        core_schemas = TABLE_SCHEMAS
    elif schema_version == LEGACY_VIEW_SCHEMA_VERSION_3_2:
        expected_manifest_fields = _LEGACY_3_3_VIEW_MANIFEST_FIELDS
        core_schemas = LEGACY_3_2_TABLE_SCHEMAS
    elif schema_version == LEGACY_VIEW_SCHEMA_VERSION:
        expected_manifest_fields = _LEGACY_3_1_VIEW_MANIFEST_FIELDS
        core_schemas = LEGACY_3_2_TABLE_SCHEMAS
    elif schema_version == LEGACY_VIEW_SCHEMA_VERSION_3_0:
        expected_manifest_fields = _LEGACY_3_0_VIEW_MANIFEST_FIELDS
        core_schemas = LEGACY_3_2_TABLE_SCHEMAS
    else:
        raise AtlasParquetViewError("Atlas Parquet view type or version is unsupported")
    if set(manifest) != expected_manifest_fields:
        raise AtlasParquetViewError("Atlas Parquet view manifest fields are unsupported")
    if manifest["recordType"] != VIEW_RECORD_TYPE:
        raise AtlasParquetViewError("Atlas Parquet view type or version is unsupported")
    payload = dict(manifest)
    actual_payload_digest = _digest_text(payload.pop("canonicalPayloadDigest"), "view payload digest")
    if canonical_payload_sha256(payload) != actual_payload_digest:
        raise AtlasParquetViewError("Atlas Parquet view canonicalPayloadDigest differs")
    has_provenance_block = schema_version == VIEW_SCHEMA_VERSION
    if has_provenance_block:
        raw_provenance = manifest["provenanceTables"]
        if not isinstance(raw_provenance, Mapping) or raw_provenance.get("status") not in ("emitted", "notEmitted"):
            raise AtlasParquetViewError("provenance tables metadata has an unsupported status")
        provenance_emitted = raw_provenance["status"] == "emitted"
    else:
        provenance_emitted = True
    status = manifest["status"]
    expected_status: dict[str, Any] = {
        "canonicalAtlas": False,
        "containsExactRdfTable": False,
        "derivedView": True,
        "expansion": "not_used",
        "logicalRecordsPreserved": logical_records_preserved() and provenance_emitted,
    }
    if gaps := unpreserved_record_fields():
        expected_status["unpreservedRecordFields"] = {role: list(fields) for role, fields in sorted(gaps.items())}
    if status != expected_status:
        raise AtlasParquetViewError("Atlas Parquet view status is unsupported")
    expected_files = {MANIFEST_FILE}
    counts: dict[str, int] = {}
    has_agency_projection_block = schema_version in (
        VIEW_SCHEMA_VERSION,
        LEGACY_VIEW_SCHEMA_VERSION_3_3,
        LEGACY_VIEW_SCHEMA_VERSION_3_2,
        LEGACY_VIEW_SCHEMA_VERSION,
    )
    has_derived_relations_block = schema_version in (
        VIEW_SCHEMA_VERSION,
        LEGACY_VIEW_SCHEMA_VERSION_3_3,
        LEGACY_VIEW_SCHEMA_VERSION_3_2,
    )
    active_core_roles: tuple[CompactRecordRole, ...] = (
        tuple(CompactRecordRole) if provenance_emitted else CORE_SERVING_RECORD_ROLES
    )
    schema_by_role = {
        role.value: core_schemas[role] for role in active_core_roles
    }
    if (
        has_agency_projection_block
        and manifest["agencyProjection"]["status"] == "emitted"
    ):
        schema_by_role.update(AGENCY_PROJECTION_TABLE_SCHEMAS)
    if (
        has_derived_relations_block
        and manifest["derivedRelations"]["status"] == "emitted"
    ):
        schema_by_role[DERIVED_RELATION_ROLE] = DERIVED_RELATION_TABLE_SCHEMA
    known_roles = (
        {role.value for role in CompactRecordRole}
        | set(AGENCY_PROJECTION_TABLE_SCHEMAS)
        | {DERIVED_RELATION_ROLE}
    )
    selected_roles: frozenset[str] | None = None
    if roles is not None:
        selected_roles = frozenset(roles)
        unknown_roles = selected_roles - known_roles
        if unknown_roles:
            raise AtlasParquetViewError(
                f"Atlas Parquet view verification requested unsupported roles: {sorted(unknown_roles)}"
            )
    if not include_provenance:
        base_roles = set(schema_by_role) if selected_roles is None else set(selected_roles)
        selected_roles = frozenset(base_roles - set(PROVENANCE_ROLE_NAMES))
    expected_roles = set(schema_by_role)
    observed_roles: set[str] = set()
    for member in manifest["members"]:
        if set(member) != PARQUET_MEMBER_FIELDS:
            raise AtlasParquetViewError("Atlas Parquet member fields are unsupported")
        role = member["role"]
        schema = schema_by_role.get(role)
        if schema is None:
            raise AtlasParquetViewError(
                f"Atlas Parquet view has an unsupported table role: {role!r}"
            )
        if role in observed_roles:
            raise AtlasParquetViewError("Atlas Parquet view repeats a table role")
        observed_roles.add(role)
        path = _safe_path(directory, member["path"])
        expected_files.add(path.relative_to(directory).as_posix())
        if path.is_symlink() or not path.is_file():
            raise AtlasParquetViewError(f"Parquet member is missing or unsafe: {member['path']}")
        if path.stat().st_size != member["byteLength"]:
            raise AtlasParquetViewError(f"Parquet member bytes differ: {member['path']}")
        if selected_roles is not None and role not in selected_roles:
            counts[role] = member["rowCount"]
            continue
        if verify_member_bytes and file_sha256(path) != member["sha256"]:
            raise AtlasParquetViewError(f"Parquet member bytes differ: {member['path']}")
        parquet = pq.ParquetFile(path)
        if parquet.schema_arrow != schema:
            raise AtlasParquetViewError(f"Parquet schema differs: {member['path']}")
        if arrow_schema_sha256(parquet.schema_arrow) != member["schemaDigest"]:
            raise AtlasParquetViewError(f"Parquet schema digest differs: {member['path']}")
        row_count = parquet.metadata.num_rows
        if row_count != member["rowCount"]:
            raise AtlasParquetViewError(f"Parquet row count differs: {member['path']}")
        counts[role] = row_count
    if observed_roles != expected_roles or counts != manifest["counts"]:
        raise AtlasParquetViewError("Atlas Parquet roles or aggregate counts differ")
    if has_provenance_block:
        _validated_provenance_tables_metadata(manifest["provenanceTables"], counts)
    if (
        verify_member_bytes
        and provenance_emitted
        and (
            selected_roles is None
            or {CompactRecordRole.EVIDENCE_BINDING.value, CompactRecordRole.STATEMENT.value} <= selected_roles
        )
    ):
        _verify_evidence_binds_served_statements(directory)
    if has_agency_projection_block:
        _validated_agency_projection_metadata(
            manifest["agencyProjection"],
            counts,
        )
        if verify_member_bytes and (
            selected_roles is None or set(AGENCY_PROJECTION_TABLE_SCHEMAS) <= selected_roles
        ):
            _verify_agency_projection_content(directory, manifest)
    if has_derived_relations_block:
        _validated_derived_relation_metadata(
            manifest["derivedRelations"],
            counts,
            None,
        )
        if verify_member_bytes and (
            selected_roles is None or DERIVED_RELATION_ROLE in selected_roles
        ):
            _verify_derived_relation_content(directory, manifest)
    if artifact_file_paths(directory) != expected_files:
        raise AtlasParquetViewError("Atlas Parquet view file membership is not closed")
    return manifest


AGENCY_REGISTRY_VIEW_RECORD_TYPE = "AgencyRegistryViewManifest"
# 1.1 adds original_parents to the events table: each original's roster
# parent, as the bridges table states subject_parent. 1.2 adds the current
# successors, derived from the events by current_successor_rows() and outside
# the logical-content digest, so spicy-regs reads the walk instead of porting
# it. 1.1 (the view spicy-regs vendors until it re-vendors) and 1.0 (dev21's)
# stay verifiable against the release, the way the Atlas view keeps its 3.1
# and 3.0. 1.3 (REF-075) is the one pin for SpicyRegs and congressional-tech:
# the adopted aliases join the asserted tables and the logical digest; every
# pinned Federal Register agency and REF-038's two tables are derived, checked
# row for row against what the pinned rosters rebuild; and the manifest's
# release identity names the REF-038 projection digest, the FR roster release
# and the name-key version consumers match aliases with. 1.2, the view
# spicy-regs vendors now, stays verifiable against the release without the
# alias batch.
# 1.6 (REF-083) reads the rosters recaptured 2026-12-05 beside the August pins (its organizations
# come from the refreshed FR roster), Federal Register batch 3 and the re-issued succession batch,
# and adds the LCNAF links and namespaced fiscal codes (agency_registry_codes). 1.5 and 1.4 stay
# verifiable against the releases that built them.
# 1.7 (REF-084) is 1.6's tables and inputs plus Federal Register batch 4 (the G2 successions); 1.6 stays
# verifiable beside it.
# 1.8 derives FH-only components from reviewed mappings without changing FR identities.
# 1.9 adds owner-reviewed top-level FH bridges to the same tables.
AGENCY_REGISTRY_VIEW_SCHEMA_VERSION = "1.9"
#: The views that read the refreshed rosters and carry the code tables (REF-083 onward).
_BATCH_5_VERSIONS = frozenset({"1.9"})
_COMPONENT_VERSIONS = frozenset({"1.8", *_BATCH_5_VERSIONS})
_BATCH_4_VERSIONS = frozenset({"1.7", *_COMPONENT_VERSIONS})
_REFRESHED_AGENCY_VIEW_VERSIONS = frozenset({"1.6", *_BATCH_4_VERSIONS})
# Decoupled from AtlasParquetViewManifest's VIEW_IMPLEMENTATION_VERSION so Atlas
# statements.parquet schema bumps (e.g. 3.3 effective periods) do not churn the
# sealed AgencyRegistryViewManifest 1.4 pin when agency-registry tables did not change.
AGENCY_REGISTRY_VIEW_IMPLEMENTATION_VERSION = "3.2"
LEGACY_AGENCY_REGISTRY_VIEW_SCHEMA_VERSION = "1.0"
_AGENCY_REGISTRY_SCHEMAS_BY_VERSION: Mapping[str, Mapping[str, pa.Schema]] = {
    **dict.fromkeys(_COMPONENT_VERSIONS, AGENCY_REGISTRY_1_8_TABLE_SCHEMAS),
    "1.7": AGENCY_REGISTRY_1_6_TABLE_SCHEMAS,
    "1.6": AGENCY_REGISTRY_1_6_TABLE_SCHEMAS,
    "1.5": AGENCY_REGISTRY_TABLE_SCHEMAS,
    "1.4": AGENCY_REGISTRY_TABLE_SCHEMAS,
    "1.3": AGENCY_REGISTRY_TABLE_SCHEMAS,
    "1.2": LEGACY_1_2_AGENCY_REGISTRY_TABLE_SCHEMAS,
    "1.1": LEGACY_1_1_AGENCY_REGISTRY_TABLE_SCHEMAS,
    LEGACY_AGENCY_REGISTRY_VIEW_SCHEMA_VERSION: LEGACY_1_0_AGENCY_REGISTRY_TABLE_SCHEMAS,
}
AGENCY_REGISTRY_VIEW_ID_PREFIX = "urn:ref:agency-registry-view:"
_AGENCY_REGISTRY_VIEW_FIELDS = frozenset(
    {
        "canonicalPayloadDigest",
        "construction",
        "counts",
        "coverage",
        "digest",
        "members",
        "recordType",
        "release",
        "schemaVersion",
        "viewId",
    }
)


def _agency_registry_members(
    directory: Path,
    schemas: Mapping[str, pa.Schema] = AGENCY_REGISTRY_TABLE_SCHEMAS,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    members: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for role, schema in schemas.items():
        relative = agency_registry_table_relative_path(role)
        target = _safe_path(directory, relative)
        if target.is_symlink() or not target.is_file():
            raise AtlasParquetViewError(f"agency registry table is missing or unsafe: {relative}")
        parquet = pq.ParquetFile(target)
        if parquet.schema_arrow != schema:
            raise AtlasParquetViewError(f"agency registry table schema differs: {relative}")
        descriptor = _agency_table_descriptor(relative, role, parquet, target.stat().st_size, file_sha256(target))
        counts[role] = descriptor["rowCount"]
        members.append(descriptor)
    return members, counts


def _agency_table_descriptor(
    relative: str, role: str, parquet: pq.ParquetFile, byte_length: int, digest: str,
) -> dict[str, Any]:
    return {
        "byteLength": byte_length, "mediaType": TABLE_MEDIA_TYPE, "path": relative, "role": role,
        "rowCount": parquet.metadata.num_rows, "schemaDigest": arrow_schema_sha256(parquet.schema_arrow), "sha256": digest,
    }


def _derived_inputs(
    rosters: Sequence[RegistryRelease], schema_version: str = "1.5",
) -> tuple[RegistryRelease, AgencyProjection]:
    """The FR roster and the REF-038 projection the 1.3+ view's derived tables are rebuilt from.

    REF-038's projection always reads the August rosters; a 1.6 or later view's organizations read the refreshed FR roster.
    """

    from refspec.atlas import v3_registry_alignments_entity as entity  # the release module imports this one's siblings

    by_key = {release.key: release for release in rosters}
    fr_key = FR_REFRESH_RELEASE_KEY if schema_version in _REFRESHED_AGENCY_VIEW_VERSIONS else FR_RELEASE_KEY
    if FR_RELEASE_KEY not in by_key or fr_key not in by_key:
        raise AtlasParquetViewError(f"a {schema_version} agency registry view needs the pinned agency rosters")
    august = [release for release in rosters if release.key not in REFRESH_ROSTER_COUNTS]
    projection = build_agency_projection(august, entity.load_regulations_gov_agency_identity_mapping_release(august))
    return by_key[fr_key], projection


def _code_tables(
    rosters: Sequence[RegistryRelease], fr_roster: RegistryRelease,
    projection: AgencyProjection, view: AgencyRegistryView, schema_version: str,
) -> dict[str, list[dict[str, Any]]]:
    """Code and component tables rebuilt from pinned inputs and reviewed relationships."""

    from refspec.atlas import agency_registry_codes as codes

    (fh,) = [release for release in rosters if release.key == FH_RELEASE_KEY]
    fiscal, residue = codes.fiscal_code_tables(fh)
    tables = {
        AGENCY_REGISTRY_LCNAF_ROLE: [dict(row) for row in codes.lcnaf_link_rows(fr_roster)],
        AGENCY_REGISTRY_FISCAL_CODE_ROLE: [dict(row) for row in fiscal],
        AGENCY_REGISTRY_FISCAL_RESIDUE_ROLE: [dict(row) for row in residue],
    }
    if schema_version in _COMPONENT_VERSIONS:
        tables[AGENCY_REGISTRY_COMPONENT_ROLE] = codes.component_rows(rosters, projection, view)
    return tables


def _view_identity(
    release_identity: Mapping[str, Any], fr_roster: RegistryRelease, projection: AgencyProjection,
    derived: Mapping[str, Any] | None,
) -> dict[str, Any]:
    identity = {
        **release_identity,
        "agencyProjectionDigest": projection.digest,
        "frRosterReleaseDigest": fr_roster.source_release_digest,
        "nameKeyVersion": NAME_KEY_VERSION,
    }
    if fr_roster.key == FR_REFRESH_RELEASE_KEY:
        from refspec.atlas import agency_registry_codes as codes

        identity["codeTableInputs"] = codes.input_pins()
    if derived and AGENCY_REGISTRY_COMPONENT_ROLE in derived:
        identity["componentDigest"] = canonical_payload_sha256(derived[AGENCY_REGISTRY_COMPONENT_ROLE])
    return identity


def _check_agency_view_batch(
    schema_version: str, identity: Mapping[str, Any], release: RegistryMappingRelease | None = None,
) -> None:
    if schema_version not in {"1.4", "1.5", *_REFRESHED_AGENCY_VIEW_VERSIONS}:
        return
    from refspec.atlas import v3_registry_alignments_entity as entity

    digests = identity.get("candidatesDigests", {})
    if not isinstance(digests, Mapping):
        raise AtlasParquetViewError("agency registry view batch digests must be an object")

    def present(candidate: str, decisions: str) -> list[bool]:
        found = [candidate in digests]
        if release is not None:
            paths = {pin.logical_path for pin in release.inputs}
            found += [
                candidate in paths,
                decisions in paths,
                any(row.get("ownerDecision", {}).get("decisionsFile") == decisions for row in release.metadata["decisions"]),
            ]
        return found

    batch_2 = present(entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH, entity.AGENCY_REGISTRY_BATCH_2_DECISIONS_PATH)
    batch_3 = present(entity.AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH, entity.AGENCY_REGISTRY_BATCH_3_DECISIONS_PATH)
    for number, versions, batch in (
        (4, _BATCH_4_VERSIONS, entity.AGENCY_REGISTRY_BATCH_4),
        (5, _BATCH_5_VERSIONS, entity.AGENCY_REGISTRY_BATCH_5),
    ):
        candidates = batch.candidates.logical_path
        parts = present(candidates, batch.decisions.logical_path)
        label = f"agency registry view schema {schema_version}"
        if schema_version not in versions and any(parts):
            raise AtlasParquetViewError(f"{label} forbids Federal Register Batch {number}")
        if schema_version in versions and (not all(parts) or digests[candidates] != batch.candidates_digest):
            raise AtlasParquetViewError(f"{label} requires Federal Register Batch {number}")
    if schema_version == "1.4" and any(batch_2 + batch_3):
        raise AtlasParquetViewError("agency registry view schema 1.4 forbids Federal Register Batch 2")
    if schema_version in {"1.5", *_REFRESHED_AGENCY_VIEW_VERSIONS} and (
        not all(batch_2)
        or digests[entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH] != entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_DIGEST
    ):
        raise AtlasParquetViewError(f"agency registry view schema {schema_version} requires Federal Register Batch 2")
    if schema_version == "1.5" and any(batch_3):
        raise AtlasParquetViewError("agency registry view schema 1.5 forbids Federal Register Batch 3")
    if schema_version in _REFRESHED_AGENCY_VIEW_VERSIONS and (
        not all(batch_3)
        or digests[entity.AGENCY_REGISTRY_BATCH_3_CANDIDATES_PATH] != entity.AGENCY_REGISTRY_BATCH_3_CANDIDATES_DIGEST
    ):
        raise AtlasParquetViewError(f"agency registry view schema {schema_version} requires Federal Register Batch 3")


def seal_agency_registry_view(
    output: Path,
    release: RegistryMappingRelease,
    rosters: Sequence[RegistryRelease],
    *,
    schema_version: str = AGENCY_REGISTRY_VIEW_SCHEMA_VERSION,
    deep_verify: bool = False,
) -> dict[str, Any]:
    """Write a closed, digest-pinned Agency Registry View of the selected release.

    Eight tables -- four asserted (bridges, events, non-emissions, aliases), the
    current successors and organizations derived, and REF-038's projection and
    abstentions -- and a manifest, written with the Atlas view's one writer
    contract, checked for schema/count/closed membership, then promoted. Pass
    ``deep_verify=True`` to additionally run :func:`verify_agency_registry_view`
    (rebuilding from ``release`` and ``rosters`` and diffing every row) before
    promotion. The manifest's own sha256 is the pin a consumer vendors the view by.
    """

    if schema_version not in {"1.4", "1.5", *_REFRESHED_AGENCY_VIEW_VERSIONS}:
        raise AtlasParquetViewError("agency registry writer supports schemas 1.4 through 1.9")
    _check_agency_view_batch(schema_version, release.metadata, release)
    if output.is_symlink() or output.exists():
        raise AtlasParquetViewError(f"refusing to replace existing output: {output}")
    view = build_agency_registry_view(release)
    fr_roster, projection = _derived_inputs(rosters, schema_version)
    organizations = agency_organization_rows(fr_roster, projection, view.events, view.bridges)
    extra = (_code_tables(rosters, fr_roster, projection, view, schema_version)
             if schema_version in _REFRESHED_AGENCY_VIEW_VERSIONS else None)
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=f".{output.name}.", dir=output.parent))
    try:
        write_agency_registry_tables(staged, view, organizations, projection, extra)
        members, counts = _agency_registry_members(staged, _AGENCY_REGISTRY_SCHEMAS_BY_VERSION[schema_version])
        construction = {
            "compression": COMPRESSION,
            "compressionLevel": COMPRESSION_LEVEL,
            "implementation": VIEW_IMPLEMENTATION,
            "implementationVersion": AGENCY_REGISTRY_VIEW_IMPLEMENTATION_VERSION,
            "parquetVersion": PARQUET_VERSION,
            "pyarrowVersion": importlib.metadata.version("pyarrow"),
            "rowGroupSize": ROW_GROUP_SIZE,
        }
        identity = _view_identity(view.release, fr_roster, projection, extra)
        manifest: dict[str, Any] = {
            "construction": construction,
            "counts": counts,
            "coverage": dict(view.coverage),
            "digest": view.digest,
            "members": members,
            "recordType": AGENCY_REGISTRY_VIEW_RECORD_TYPE,
            "release": identity,
            "schemaVersion": schema_version,
            "viewId": AGENCY_REGISTRY_VIEW_ID_PREFIX
            + canonical_payload_sha256({"construction": construction, "digest": view.digest, "release": identity}).removeprefix(
                "sha256:"
            ),
        }
        manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
        manifest_bytes = canonical_json_bytes(manifest)
        (staged / MANIFEST_FILE).write_bytes(manifest_bytes)
        if artifact_file_paths(staged) != {MANIFEST_FILE, *(member["path"] for member in members)}:
            raise AtlasParquetViewError("agency registry view file membership is not closed")
        if deep_verify:
            verify_agency_registry_view(
                staged, expected_manifest_digest=sha256_digest(manifest_bytes), release=release, rosters=rosters
            )
        os.rename(staged, output)
        return manifest
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise


def read_pinned_agency_registry_manifest(
    directory: Path,
    *,
    expected_manifest_digest: str,
    copy_to: Path | None = None,
) -> tuple[dict[str, Any], Mapping[str, pa.Schema]]:
    """Authenticate the manifest, member bytes, schemas and closed file set.

    When ``copy_to`` is supplied, the authenticated manifest and member bytes
    already read and hashed in memory are written to ``copy_to`` in the same
    pass, avoiding a second read-and-hash pass over the view.
    """

    manifest, schemas, _ = _read_pinned_agency_registry_view(directory, expected_manifest_digest, copy_to=copy_to)
    return manifest, schemas


def read_pinned_agency_registry_tables(
    directory: Path, *, expected_manifest_digest: str,
) -> tuple[dict[str, Any], dict[str, pq.ParquetFile]]:
    """Read the manifest and expose Parquet readers over the authenticated bytes."""

    manifest, _, tables = _read_pinned_agency_registry_view(directory, expected_manifest_digest)
    return manifest, tables


def _read_agency_registry_manifest(directory: Path, expected_manifest_digest: str) -> dict[str, Any]:
    """Authenticate only the manifest before choosing the release to verify against."""
    if directory.is_symlink() or not directory.is_dir():
        raise AtlasParquetViewError("agency registry view must be a regular directory")
    digest = _digest_text(normalize_sha256_prefix(expected_manifest_digest), "expected view manifest digest")
    return _strict_json(directory / MANIFEST_FILE, expected_digest=digest)


_DARWIN_SYSTEM_SYMLINKS = frozenset({"/var", "/tmp", "/etc"})


def _reject_copy_to_target(copy_to: Path, source_directory: Path) -> None:
    """Refuse existing, symlinked, symlink-traversed, or overlapping copy_to targets."""
    if copy_to.is_symlink() or copy_to.exists():
        raise AtlasParquetViewError(f"refusing to replace existing output: {copy_to}")
    for parent in copy_to.parents:
        if not parent.is_symlink():
            continue
        if sys.platform == "darwin" and str(parent) in _DARWIN_SYSTEM_SYMLINKS:
            continue
        raise AtlasParquetViewError(f"agency registry copy target traverses a symlinked parent: {parent}")
    resolved_source = source_directory.resolve()
    resolved_target = copy_to.parent.resolve() / copy_to.name
    if (
        resolved_target == resolved_source
        or resolved_target.is_relative_to(resolved_source)
        or resolved_source.is_relative_to(resolved_target)
    ):
        raise AtlasParquetViewError(f"agency registry copy target overlaps source view: {copy_to}")


def _read_pinned_agency_registry_view(
    directory: Path,
    expected_manifest_digest: str,
    *,
    copy_to: Path | None = None,
) -> tuple[dict[str, Any], Mapping[str, pa.Schema], dict[str, pq.ParquetFile]]:
    if copy_to is not None:
        _reject_copy_to_target(copy_to, directory)
    manifest = _read_agency_registry_manifest(directory, expected_manifest_digest)
    if (directory / "tables").is_symlink():
        raise AtlasParquetViewError("agency registry tables directory must not be a symlink")
    version = manifest.get("schemaVersion")
    schemas = _AGENCY_REGISTRY_SCHEMAS_BY_VERSION.get(version) if isinstance(version, str) else None
    if (
        schemas is None
        or set(manifest) != _AGENCY_REGISTRY_VIEW_FIELDS
        or manifest["recordType"] != AGENCY_REGISTRY_VIEW_RECORD_TYPE
    ):
        raise AtlasParquetViewError("agency registry view manifest type, version or fields are unsupported")
    payload = dict(manifest)
    stated_payload_digest = _digest_text(payload.pop("canonicalPayloadDigest"), "view payload digest")
    if canonical_payload_sha256(payload) != stated_payload_digest:
        raise AtlasParquetViewError("agency registry view canonicalPayloadDigest differs")
    if not isinstance(manifest["release"], Mapping):
        raise AtlasParquetViewError("agency registry view release must be an object")
    _check_agency_view_batch(version, manifest["release"])
    members = manifest["members"]
    if not isinstance(members, list) or len(members) < len(schemas):
        raise AtlasParquetViewError("agency registry view members or counts differ from the bytes on disk")
    tables: dict[str, pq.ParquetFile] = {}
    counts: dict[str, int] = {}
    verified_bytes: list[tuple[str, bytes]] = []
    for (role, schema), member in zip(schemas.items(), members, strict=False):
        relative = agency_registry_table_relative_path(role)
        if not isinstance(member, dict) or member.get("path") != relative or member.get("role") != role:
            raise AtlasParquetViewError("agency registry view members or counts differ from the bytes on disk")
        path = _safe_path(directory, relative)
        try:
            digest = _digest_text(member.get("sha256"), "agency table digest")
            data = read_verified_file_pin(
                path, expected_sha256=digest,
                expected_byte_length=member.get("byteLength"), logical_path=relative,
            )
            table = pq.ParquetFile(pa.BufferReader(data))
        except (OSError, ValueError) as error:
            raise AtlasParquetViewError(f"agency registry table bytes differ or are unsafe: {relative}") from error
        if table.schema_arrow != schema:
            raise AtlasParquetViewError(f"agency registry table schema differs: {relative}")
        descriptor = _agency_table_descriptor(relative, role, table, len(data), digest)
        if member != descriptor:
            raise AtlasParquetViewError("agency registry view members or counts differ from the bytes on disk")
        counts[role] = descriptor["rowCount"]
        tables[role] = table
        if copy_to is not None:
            verified_bytes.append((relative, data))
    if len(members) != len(schemas) or manifest["counts"] != counts:
        raise AtlasParquetViewError("agency registry view members or counts differ from the bytes on disk")
    if artifact_file_paths(directory) != {MANIFEST_FILE, *(member["path"] for member in members)}:
        raise AtlasParquetViewError("agency registry view file membership is not closed")
    if copy_to is not None:
        _reject_copy_to_target(copy_to, directory)
        copy_to.parent.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=f".{copy_to.name}.", dir=copy_to.parent))
        try:
            (staged / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))
            for relative, data in verified_bytes:
                target = _safe_path(staged, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            os.rename(staged, copy_to)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
    return manifest, schemas, tables


def verify_agency_registry_view(
    directory: Path,
    *,
    expected_manifest_digest: str,
    release: RegistryMappingRelease,
    rosters: Sequence[RegistryRelease] | None = None,
) -> dict[str, Any]:
    """Verify a closed agency registry view against its external manifest pin and its release, down to its rows.

    A 1.3 view also needs ``rosters``: its organizations and REF-038 tables
    must equal, row for row, what the pinned rosters rebuild.

    Members, schemas, row counts and bytes are checked against the manifest,
    and the rows themselves are read back: their coverage and logical-content
    digest must be the manifest's, and the manifest's must be what
    ``release`` projects to -- evidence tier, warrant and reviewer included --
    so a table re-sealed after an edit, or a view whose evidence claims more
    than its release states, fails here rather than at the consumer. A legacy
    1.0 view is held to the same release with the column 1.1 added set aside.
    """

    manifest, schemas, tables = _read_pinned_agency_registry_view(directory, expected_manifest_digest)
    _check_agency_view_batch(manifest["schemaVersion"], release.metadata, release)
    rows = {role: table.read().to_pylist() for role, table in tables.items()}
    bridges = rows[AGENCY_REGISTRY_BRIDGE_ROLE]
    events = rows[AGENCY_REGISTRY_EVENT_ROLE]
    non_emissions = rows[AGENCY_REGISTRY_NON_EMISSION_ROLE]
    aliases = rows.get(AGENCY_REGISTRY_ALIAS_ROLE)
    coverage = agency_registry_coverage(bridges, events, non_emissions, aliases)
    if coverage != manifest["coverage"]:
        raise AtlasParquetViewError("agency registry view coverage differs from its rows")
    unknown_reasons = sorted({row["reason"] for row in non_emissions} - AGENCY_REGISTRY_NON_EMISSION_REASONS)
    if unknown_reasons:
        raise AtlasParquetViewError(f"agency registry view non-emission reason is outside the closed vocabulary: {unknown_reasons}")
    if agency_registry_view_digest(bridges, events, non_emissions, coverage, aliases) != manifest["digest"]:
        raise AtlasParquetViewError("agency registry view logical-content digest differs")
    if AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE in rows and rows[AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE] != list(
        current_successor_rows(events)
    ):
        raise AtlasParquetViewError("agency registry view current successors are not its events' walk")
    try:
        expected = build_agency_registry_view(release)
    except ValueError as error:
        raise AtlasParquetViewError(f"agency registry view's release does not project: {error}") from error
    expected_digest = expected.digest
    expected_release = dict(expected.release)
    if AGENCY_REGISTRY_ORGANIZATION_ROLE in schemas:
        if rosters is None:
            raise AtlasParquetViewError("a 1.3 agency registry view is verified against the pinned rosters too")
        fr_roster, projection = _derived_inputs(rosters, manifest["schemaVersion"])
        derived = {
            AGENCY_REGISTRY_ORGANIZATION_ROLE: list(
                agency_organization_rows(fr_roster, projection, expected.events, expected.bridges)
            ),
            AGENCY_PROJECTION_ROLE: [row.to_dict() for row in projection.rows],
            AGENCY_PROJECTION_UNRESOLVED_ROLE: [row.to_dict() for row in projection.unresolved],
        }
        if AGENCY_REGISTRY_FISCAL_CODE_ROLE in schemas:
            from refspec.atlas.agency_registry_codes import check_fiscal_rows

            try:  # the closed namespace list first, so a bare or re-namespaced code is named as such
                check_fiscal_rows(rows[AGENCY_REGISTRY_FISCAL_CODE_ROLE], rows[AGENCY_REGISTRY_FISCAL_RESIDUE_ROLE])
            except ValueError as error:
                raise AtlasParquetViewError(f"agency registry view fiscal codes: {error}") from error
            derived.update(_code_tables(rosters, fr_roster, projection, expected, manifest["schemaVersion"]))
        for role, expected_rows in derived.items():
            if rows[role] != expected_rows:
                raise AtlasParquetViewError(f"agency registry view {role} rows are not what the pinned rosters rebuild")
        expected_release = _view_identity(expected_release, fr_roster, projection, derived)
    elif schemas is not LEGACY_1_2_AGENCY_REGISTRY_TABLE_SCHEMAS:
        # 1.1 and 1.0 predate the batches and name the one batch they were sealed from: verify them against batch 1.
        digests = dict(expected_release.pop("candidatesDigests"))
        if len(digests) != 1:
            raise AtlasParquetViewError("a 1.1 or 1.0 agency registry view names one batch; verify it against batch 1 alone")
        (expected_release["candidatesDigest"],) = digests.values()
    if schemas is LEGACY_1_0_AGENCY_REGISTRY_TABLE_SCHEMAS:
        legacy_events = [
            {key: value for key, value in row.items() if key != "original_parents"} for row in expected.events
        ]
        expected_digest = agency_registry_view_digest(
            expected.bridges, legacy_events, expected.non_emissions, expected.coverage
        )
    if (manifest["digest"], manifest["coverage"], manifest["release"]) != (
        expected_digest,
        dict(expected.coverage),
        expected_release,
    ):
        raise AtlasParquetViewError("agency registry view differs from what its release states")
    return manifest


__all__ = [
    "AGENCY_REGISTRY_VIEW_RECORD_TYPE",
    "AGENCY_REGISTRY_VIEW_SCHEMA_VERSION",
    "BUILDER_SOURCE_REPRESENTATION",
    "LEGACY_AGENCY_REGISTRY_VIEW_SCHEMA_VERSION",
    "LEGACY_VIEW_SCHEMA_VERSION_3_3",
    "PROVENANCE_ROLE_NAMES",
    "AtlasParquetViewError",
    "VerifiedAtlasParquetSourceMetadata",
    "atlas_parquet_view_manifest",
    "read_pinned_agency_registry_manifest",
    "read_pinned_agency_registry_tables",
    "seal_agency_registry_view",
    "seal_atlas_parquet_view",
    "verify_agency_registry_view",
    "verify_atlas_parquet_source_metadata",
    "verify_atlas_parquet_view",
]
