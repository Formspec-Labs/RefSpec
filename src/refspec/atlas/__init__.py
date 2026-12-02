"""Static vocabulary atlas publication and verification.

Re-exports the atlas namespace constants, the concept-release and managed-release
contracts, the DuckDB view over published Atlas tables, and the sealed read-only
Vocabulary Pack runtime. Heavy submodules (such as ``duckdb_view`` and
``vocabulary_vectors``) are resolved lazily via PEP 562 ``__getattr__`` so
importing ``AtlasVocabularyPack`` never pulls in ``numpy``, ``duckdb``,
``pyarrow``, or ``rdflib`` and performs zero I/O.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_ATTESTATION_EXPORTS = frozenset(
    {
        "DEFAULT_ORACLE_ENGINE",
        "DEFAULT_SUBJECT_ENGINE",
        "EVIDENCE_DIGEST_RE",
        "EXECUTION_ATTESTATION_SCHEMA",
        "EXECUTION_SUMMARY_PRODUCER",
        "KNOWN_CONSTRUCTION_UNIT_STATUSES",
        "RATCHET_SUMMARY_SCHEMA",
        "SOURCE_FIDELITY_RECEIPT_TYPE",
        "SOURCE_FIDELITY_SUMMARY_PRODUCER",
        "TRUSTED_SUMMARY_PRODUCERS",
        "ExecutionAttestation",
        "OracleIdentity",
        "OutputEvidence",
        "TargetResolver",
        "attest_execution",
        "attest_source_fidelity_receipt",
        "build_attested_summary",
        "is_valid_observed_value",
        "observed_output_value",
        "scalar_verdict",
        "strict_nonneg_int",
        "summarize_source_fidelity_receipt",
        "valid_record_id",
        "verify_summary_against_receipt",
    }
)
_CONCEPT_RELEASE_EXPORTS = frozenset(
    {
        "MANAGED_RELEASE_RING_ASSIGNMENT_VERSION",
        "ConceptReleaseError",
        "ConceptReleaseSource",
        "ManagedReleaseRingAssignment",
        "PinnedManagedConceptRelease",
        "PinnedManagedReleaseRingAssignment",
        "PinnedSourceConceptRelease",
        "SubjectConceptRelease",
        "VerifiedConceptReleaseFacts",
        "concept_release_member_ids",
        "concept_release_pin",
        "normalize_concept_release_pin",
        "require_admissible_subject_concept",
        "require_subject_concept_release",
        "subject_release_rights_metadata",
        "verified_concept_release_facts",
    }
)
_DUCKDB_VIEW_EXPORTS = frozenset(
    {
        "ATLAS_DUCKDB_TABLES",
        "ATLAS_SEARCH_DOCUMENTS_TABLE",
        "AtlasDuckDBView",
        "AtlasDuckDBViewError",
        "open_atlas_duckdb_view",
    }
)
_EFFECTIVE_PERIOD_EXPORTS = frozenset(
    {
        "EffectiveAsOfDisposition",
        "EffectivePeriodError",
        "effective_as_of_disposition",
        "format_utc_instant",
        "is_effective_as_of",
        "normalize_as_of_utc",
        "parse_as_of",
        "validate_effective_period_bounds",
    }
)
_MODEL_EXPORTS = frozenset(
    {
        "ATLAS",
        "RKAF",
        "VocabularyAtlasError",
    }
)
_RATCHET_EXPORTS = frozenset(
    {
        "RATCHET_SCHEMA",
        "RatchetInvariant",
        "build_ratchet_document",
        "check_ratchet_document",
        "check_regressions",
        "load_ratchet_file",
        "parse_ratchet_document",
        "serialize_ratchet_document",
        "tighten_ratchet",
        "tighten_ratchet_document",
        "write_ratchet_file",
    }
)
_VOCABULARY_PACK_EXPORTS = frozenset(
    {
        "PACK_POLICY_VERSION",
        "PACK_RECORD_TYPE",
        "PACK_SCHEMA_VERSION",
        "SUPPORTED_PACK_SCHEMA_VERSIONS",
        "AtlasVocabularyPack",
        "PriorGuidedSemanticIndex",
        "VocabularyPackManifest",
        "build_vocabulary_pack",
    }
)
_VOCABULARY_PROTOCOL_EXPORTS = frozenset(
    {
        "DEFAULT_CALIBRATION_EVT_SIGMA",
        "DEFAULT_CALIBRATION_MIN_ELIGIBLE",
        "DEFAULT_CURATED_SCHEME_WEIGHTS",
        "DEFAULT_EXTRACT_MAX_UNIGRAM_DOC_FREQ",
        "REGULATORY_BENCHMARK_SCHEME_PRESET",
        "AuthorityReranker",
        "CandidateReranker",
        "ExactPinnedRRF",
        "GraphExpander",
        "LookupPolicy",
        "QueryEncoder",
        "RankFusionPolicy",
        "RelationPolicy",
        "SemanticIndex",
        "VocabularyInputError",
        "VocabularyPackError",
        "VocabularyProvider",
        "group_by_identical_label",
        "normalize_text",
    }
)
_VOCABULARY_VECTOR_EXPORTS = frozenset(
    {
        "AtlasSemanticSidecar",
        "SemanticSidecarManifest",
        "build_semantic_sidecar",
        "build_semantic_sidecar_from_arrays",
        "calibrate_semantic_sidecar",
    }
)

_LAZY_MODULE_BY_NAME: dict[str, str] = {}
for _name in _ATTESTATION_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.attestation"
for _name in _CONCEPT_RELEASE_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.concept_release"
for _name in _DUCKDB_VIEW_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.duckdb_view"
for _name in _EFFECTIVE_PERIOD_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.effective_period"
for _name in _MODEL_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.model"
for _name in _RATCHET_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.ratchet"
for _name in _VOCABULARY_PACK_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.vocabulary_pack"
for _name in _VOCABULARY_PROTOCOL_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.vocabulary_protocols"
for _name in _VOCABULARY_VECTOR_EXPORTS:
    _LAZY_MODULE_BY_NAME[_name] = "refspec.atlas.vocabulary_vectors"
del _name

__all__ = sorted(
    [
        *_ATTESTATION_EXPORTS,
        *_CONCEPT_RELEASE_EXPORTS,
        *_DUCKDB_VIEW_EXPORTS,
        *_EFFECTIVE_PERIOD_EXPORTS,
        *_MODEL_EXPORTS,
        *_RATCHET_EXPORTS,
        *_VOCABULARY_PACK_EXPORTS,
        *_VOCABULARY_PROTOCOL_EXPORTS,
        *_VOCABULARY_VECTOR_EXPORTS,
    ]
)


def __getattr__(name: str) -> Any:
    module_name = _LAZY_MODULE_BY_NAME.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
