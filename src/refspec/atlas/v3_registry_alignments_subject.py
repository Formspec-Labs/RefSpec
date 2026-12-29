"""Subject-ring mapping releases sourced from GEMET, Northwestern and the FR topic review."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from rdflib.namespace import SKOS

from refspec.atlas.v3_registry_alignments import GEMET_EUROVOC_S46_REFUSALS, _fast_lcsh_s46_conflicts
from refspec.atlas.v3_registry_alignments_lc import (
    LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS,
    LC_EXTERNAL_TARGET_COUNTS_BY_VOCABULARY,
)
from refspec.atlas.v3_registry_alignments_lcsh import (
    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
    _reaches,
    load_lcsh_consolidated_release,
)
from refspec.atlas.v3_registry_selection import normalize_only_keys, select_declared_group, wants_group
from refspec.atlas.v3_registry_vocabularies import load_gemet_release, load_mesh_2026_release
from refspec.atlas.v3_source_data import (
    RegistryInputPin,
    RegistryLabel,
    RegistryMapping,
    RegistryMappingEvidence,
    RegistryMappingRelease,
    RegistryRelation,
    RegistryRelease,
    RegistryResource,
    canonical_digest,
    mapping_triple_digest,
)
from refspec.input_pin import read_verified_file_pin
from refspec.registry import gemet_alignments as gemet
from refspec.registry import lc_external_links as external
from refspec.registry import lcsh_mesh_mapping as mesh_lcsh
from refspec.registry import umthes_content as umthes
from refspec.text_norm import iterative_tarjan_sccs

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE_ROOT = REPOSITORY_ROOT / "output" / "registry-real-data-sources"

GEMET_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:gemet:4.2.3"
EUROVOC_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:eurovoc:4.24"
MESH_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:mesh-descriptors:2026"
UMTHES_ENDPOINT_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:umthes:gemet-endpoints:2026-08-15"
UMTHES_ENDPOINT_RELEASE_KEY = "umthes-gemet-endpoints-2026-08-15"
GEMET_AGROVOC_MAPPING_RELEASE_KEY = "gemet-agrovoc-alignments-4.2.3"
GEMET_UMTHES_MAPPING_RELEASE_KEY = "gemet-umthes-alignments-4.2.3"

GEMET_PUBLISHER_ATTESTOR_IRI = "urn:ref:atlas-source-descriptor:gemet"
GEMET_ASSERTED_AT = "2021-12-06T13:37:25+00:00"
LCSH_MESH_ADOPTED_BY = "urn:ref:actor:atlas-3-northwestern-lcsh-mesh-adoption"
LCSH_MESH_ADOPTED_AT = "2026-08-15T00:00:00+00:00"

LCSH_BULK_FILENAME = "lcsh-subjects-madsrdf-2026-08-06.jsonld.gz"
LCSH_BULK_SHA256 = "sha256:b33adc284bfb98e39c1331927e9ffee3d73dd0b1b83342906b6ea52c408a5856"
LCSH_BULK_BYTE_LENGTH = 140_187_915
LCSH_BULK_RETRIEVED_AT = "2026-08-06"
LCSH_LICENSE_STATEMENT = "publisher states no license"

MESH_2026_FILENAME = "desc2026.xml"
MESH_2026_SOURCE_URL = "https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc2026.xml"
MESH_2026_SHA256 = "sha256:9b034cad8bbd4d8d1ef43816d6fd78d33fada52eddff2a0b4455b1fca35cc5ba"
MESH_2026_BYTE_LENGTH = 312_952_703
MESH_2026_RETRIEVED_AT = "2026-08-03"

EXPECTED_GEMET_EUROVOC_PUBLISHER_MAPPING_COUNT = 1_938
EXPECTED_GEMET_EUROVOC_MAPPING_COUNT = 1_936
EXPECTED_GEMET_EXTERNAL_MAPPING_COUNT = gemet.EXPECTED_MAPPING_COUNT - EXPECTED_GEMET_EUROVOC_PUBLISHER_MAPPING_COUNT
EXPECTED_GEMET_UMTHES_MAPPING_COUNT = 3_470
EXPECTED_GEMET_UMTHES_UNAVAILABLE_MAPPING_COUNT = 13
EXPECTED_UMTHES_ENDPOINT_COUNT = 3_365
EXPECTED_UMTHES_LABEL_COUNTS_BY_LANGUAGE = MappingProxyType({"de": 11_127, "en": 6_116})
EXPECTED_UMTHES_RELATION_COUNT = 4_900
EXPECTED_UMTHES_DEPRECATED_ENDPOINT_COUNT = 974
# REF-040 widened the LCSH (object) side from a bespoke active-only endpoint
# capture to the consolidated LCSH release: nine candidates whose LCSH
# target was a deprecated-but-referenced heading now resolve. The remaining
# ten stay unavailable for the same two reasons as before -- MeSH subject
# outside the 2026 release, or LCSH target absent from the bulk file
# entirely -- neither of which this release's widening touches.
EXPECTED_LCSH_MESH_MAPPING_COUNT = 13_260
EXPECTED_LCSH_MESH_SUBJECT_COUNT = 12_702
EXPECTED_LCSH_MESH_PREDICATE_COUNTS = MappingProxyType(
    {
        str(SKOS.exactMatch): 13_062,
        str(SKOS.broadMatch): 134,
        str(SKOS.narrowMatch): 35,
        str(SKOS.relatedMatch): 29,
    }
)
EXPECTED_LCSH_MESH_UNAVAILABLE_MAPPING_COUNT = 10

# UMTHES publishes these 25 associative pairs in both directions while its
# held endpoint subset also connects each pair through skos:broader/narrower.
# SKOS S27 forbids publishing both views as SKOS relations.  Preserve the
# authored associations as atlas:thesaurusRelated and fail if the pinned source
# no longer produces this exact frozen set.
UMTHES_S27_RELATED_PAIRS = frozenset(
    {
        ("https://sns.uba.de/umthes/_00001406", "https://sns.uba.de/umthes/_00019176"),
        ("https://sns.uba.de/umthes/_00001669", "https://sns.uba.de/umthes/_00005454"),
        ("https://sns.uba.de/umthes/_00005312", "https://sns.uba.de/umthes/_00005454"),
        ("https://sns.uba.de/umthes/_00008137", "https://sns.uba.de/umthes/_00008167"),
        ("https://sns.uba.de/umthes/_00008540", "https://sns.uba.de/umthes/_00016221"),
        ("https://sns.uba.de/umthes/_00010436", "https://sns.uba.de/umthes/_00028827"),
        ("https://sns.uba.de/umthes/_00011329", "https://sns.uba.de/umthes/_00011345"),
        ("https://sns.uba.de/umthes/_00012333", "https://sns.uba.de/umthes/_00027148"),
        ("https://sns.uba.de/umthes/_00014642", "https://sns.uba.de/umthes/_00049796"),
        ("https://sns.uba.de/umthes/_00019864", "https://sns.uba.de/umthes/_00025839"),
        ("https://sns.uba.de/umthes/_00019864", "https://sns.uba.de/umthes/_00046593"),
        ("https://sns.uba.de/umthes/_00021508", "https://sns.uba.de/umthes/_00031070"),
        ("https://sns.uba.de/umthes/_00023467", "https://sns.uba.de/umthes/_00028879"),
        ("https://sns.uba.de/umthes/_00024463", "https://sns.uba.de/umthes/_00026565"),
        ("https://sns.uba.de/umthes/_00024489", "https://sns.uba.de/umthes/_00051534"),
        ("https://sns.uba.de/umthes/_00025128", "https://sns.uba.de/umthes/_00025357"),
        ("https://sns.uba.de/umthes/_00025368", "https://sns.uba.de/umthes/_00025839"),
        ("https://sns.uba.de/umthes/_00025839", "https://sns.uba.de/umthes/_00040695"),
        ("https://sns.uba.de/umthes/_00025839", "https://sns.uba.de/umthes/_00046593"),
        ("https://sns.uba.de/umthes/_00028753", "https://sns.uba.de/umthes/_00028879"),
        ("https://sns.uba.de/umthes/_00030278", "https://sns.uba.de/umthes/_00049885"),
        ("https://sns.uba.de/umthes/_00031310", "https://sns.uba.de/umthes/_00040993"),
        ("https://sns.uba.de/umthes/_00040578", "https://sns.uba.de/umthes/_00051500"),
        ("https://sns.uba.de/umthes/_00040578", "https://sns.uba.de/umthes/_00051501"),
        ("https://sns.uba.de/umthes/_00040695", "https://sns.uba.de/umthes/_00046593"),
    }
)
UMTHES_S27_RELATED_PAIR_DIGEST = "sha256:47d7ff80a1ec4525cec72a723b6100182f8cc210031beef54d1d4bebfb4f732b"
ATLAS_THESAURUS_RELATED = "https://refspec.org/ns/atlas/v3#thesaurusRelated"

GEMET_MAPPING_POLICY = MappingProxyType(
    {
        "admission": (
            "preserve GEMET-to-EuroVoc SKOS mapping predicates verbatim except "
            "the frozen non-exact claims that conflict with the combined exactMatch "
            "components under SKOS S46; account for every external-target row"
        ),
        "direction": "publisher direction only; no minted inverse and no transitive closure",
        "externalEndpoints": ("Separate releases own held AGROVOC and UMTHES mappings. Other targets remain counted."),
        "version": "atlas-3-gemet-eurovoc-publisher-assertions-v3",
    }
)
LCSH_MESH_MAPPING_POLICY = MappingProxyType(
    {
        "admission": (
            "translate only MARC 750 corresponding-heading rows with one MeSH descriptor "
            "and one active LCSH authority; preserve explicit BM, NM, and RM strength"
        ),
        "direction": "MeSH authority record to LCSH target only; no inverse and no closure",
        "refusal": (
            "count 780 subdivision components, 788 search instructions, compound MeSH "
            "identifiers, unresolved targets, and non-LCSH indicators without emitting them"
        ),
        "serving": (
            "REF-035 computes standing from endpoint ownership; the adopting actor owns "
            "neither endpoint, so these asserted E3 rows remain opt-in"
        ),
        "version": "atlas-3-northwestern-mesh-lcsh-e3-adoption-v1",
    }
)
GEMET_UMTHES_MAPPING_POLICY = MappingProxyType(
    {
        "admission": (
            "preserve GEMET SKOS mapping predicates when the separately pinned SNS response "
            "provides real UMTHES publisher content for the target"
        ),
        "direction": "preserve GEMET-to-UMTHES direction; no inverse and no closure",
        "endpointResolution": (
            "replace the retired data.uba.de/umt IRI with the current sns.uba.de/umthes IRI "
            "using the unchanged publisher concept identifier"
        ),
        "licensing": "record CC BY-NC 4.0 verbatim; licensing is not an admission gate",
        "version": "atlas-3-gemet-umthes-publisher-assertions-v1",
    }
)

REGISTRY_SUBJECT_ALIGNMENT_ENDPOINT_RELEASE_KEYS = frozenset({UMTHES_ENDPOINT_RELEASE_KEY})
REGISTRY_SUBJECT_MAPPING_RELEASE_KEYS = frozenset(
    {
        "gemet-eurovoc-alignments-4.2.3",
        GEMET_AGROVOC_MAPPING_RELEASE_KEY,
        GEMET_UMTHES_MAPPING_RELEASE_KEY,
        "mesh-lcsh-mapping-2021-03-31",
    }
)


def _pin(
    source_root: Path,
    *,
    filename: str,
    sha256: str,
    byte_length: int,
    source_iri: str,
    role: str,
) -> RegistryInputPin:
    return RegistryInputPin(
        path=Path(source_root) / filename,
        logical_path=f"refspec/output/registry-real-data-sources/{filename}",
        sha256=sha256,
        byte_length=byte_length,
        source_iri=source_iri,
        role=role,
    )


def _gemet_pin(source_root: Path) -> RegistryInputPin:
    return _pin(
        source_root,
        filename=gemet.GEMET_ALIGNMENT_FILENAME,
        sha256=gemet.GEMET_ALIGNMENT_SHA256,
        byte_length=gemet.GEMET_ALIGNMENT_BYTE_LENGTH,
        source_iri=gemet.GEMET_ALIGNMENT_SOURCE_URL,
        role="publisherMappingSource",
    )


def _umthes_pin(source_root: Path) -> RegistryInputPin:
    return _pin(
        source_root,
        filename=umthes.UMTHES_CAPTURE_FILENAME,
        sha256=umthes.UMTHES_CAPTURE_SHA256,
        byte_length=umthes.UMTHES_CAPTURE_BYTE_LENGTH,
        source_iri=umthes.UMTHES_CAPTURE_SOURCE_ROOT,
        role="publisherEndpointSource",
    )


def _mapping_pin(source_root: Path) -> RegistryInputPin:
    return _pin(
        source_root,
        filename=mesh_lcsh.LCSH_MESH_MAPPING_FILENAME,
        sha256=mesh_lcsh.LCSH_MESH_MAPPING_SHA256,
        byte_length=mesh_lcsh.LCSH_MESH_MAPPING_BYTE_LENGTH,
        source_iri=mesh_lcsh.LCSH_MESH_MAPPING_SOURCE_URL,
        role="thirdPartyMappingSource",
    )


def _mesh_pin(source_root: Path) -> RegistryInputPin:
    return _pin(
        source_root,
        filename=MESH_2026_FILENAME,
        sha256=MESH_2026_SHA256,
        byte_length=MESH_2026_BYTE_LENGTH,
        source_iri=MESH_2026_SOURCE_URL,
        role="subjectEndpointSource",
    )


def _input_set_digest(inputs: Sequence[RegistryInputPin]) -> str:
    return canonical_digest(
        [
            {
                "byteLength": item.byte_length,
                "digest": item.sha256,
                "role": item.role,
                "sourceIri": item.source_iri,
            }
            for item in inputs
        ]
    )


@lru_cache(maxsize=1)
def _lc_target_index(path: Path) -> tuple[Mapping[str, frozenset[str]], tuple[tuple[str, str], ...]]:
    """Retain only the labeled targets and exact links needed by the three mapping families."""
    capture = external.load_lc_external_links_capture(path)
    targets: dict[str, set[str]] = defaultdict(set)
    exact = []
    for row in capture.assertions:
        if row.object_iri not in capture.endpoint_labels:
            continue
        if row.target_vocabulary in {"agrovoc", "rameau", "gnd", "nalt", "wikidata"}:
            targets[row.target_vocabulary].add(row.object_iri)
        if row.predicate_iri == external.MADS_EXACT_EXTERNAL_AUTHORITY:
            exact.append((row.subject_iri, row.object_iri))
    for key in ("agrovoc", "rameau", "gnd", "nalt", "wikidata"):
        if len(targets[key]) != LC_EXTERNAL_TARGET_COUNTS_BY_VOCABULARY[key]:
            raise ValueError(f"LC {key} labeled endpoint selection drifted")
    return MappingProxyType({k: frozenset(v) for k, v in targets.items()}), tuple(exact)


def lc_target_index(source_root: Path) -> tuple[Mapping[str, frozenset[str]], tuple[tuple[str, str], ...]]:
    """Check the archive pin even on a warm index."""
    path = Path(source_root) / external.LC_EXTERNAL_LINKS_FILENAME
    external._verify_archive(path)
    return _lc_target_index(path)


@lru_cache(maxsize=1)
def _gemet_members(source_root: Path) -> tuple[frozenset[str], tuple[RegistryInputPin, ...]]:
    release = load_gemet_release(source_root)
    if release.atlas_release_iri != GEMET_ATLAS_RELEASE_IRI:
        raise ValueError("GEMET endpoint release IRI differs from its exact pin")
    return frozenset(resource.iri for resource in release.resources), tuple(release.inputs)


def gemet_member_iris(source_root: Path) -> frozenset[str]:
    members, inputs = _gemet_members(Path(source_root))
    for pin in inputs:
        pin.verify()
    return members


def _gemet_mapping(row: gemet.GemetAlignment, source: RegistryInputPin, target_release: str) -> RegistryMapping:
    claim = {"subjectIri": row.subject_iri, "predicateIri": row.predicate_iri, "objectIri": row.object_iri}
    digest = mapping_triple_digest(
        subject_iri=row.subject_iri, predicate_iri=row.predicate_iri, object_iri=row.object_iri
    )
    return RegistryMapping(
        subject=row.subject_iri,
        predicate=row.predicate_iri,
        object=row.object_iri,
        subject_atlas_release_iri=GEMET_ATLAS_RELEASE_IRI,
        object_atlas_release_iri=target_release,
        asserted_at=GEMET_ASSERTED_AT,
        evidence=(
            RegistryMappingEvidence(
                source_locator=source.source_iri + "#mapping-" + digest.removeprefix("sha256:"),
                source_digest=source.sha256,
                native_payload={
                    **claim,
                    "mappingTripleDigest": digest,
                    "publisherClaim": {**claim, "sourceEncoding": "SKOS RDF/XML"},
                },
                review_warrant="publisherAssertion",
                reviewer_iri=GEMET_PUBLISHER_ATTESTOR_IRI,
                attested_at=GEMET_ASSERTED_AT,
            ),
        ),
    )


def load_gemet_agrovoc_mapping_release(source_root: Path = DEFAULT_SOURCE_ROOT) -> RegistryMappingRelease:
    """Join the pinned GEMET export to the AGROVOC labels actually held by LC."""
    source = _gemet_pin(source_root)
    source.verify()
    capture = gemet.load_gemet_alignments(source.path)
    subjects = gemet_member_iris(source_root)
    targets = lc_target_index(source_root)[0]["agrovoc"]
    rows = [row for row in capture.mappings if row.target_system == "agrovoc"]
    mappings = tuple(
        _gemet_mapping(row, source, LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS["agrovoc"])
        for row in rows
        if row.subject_iri in subjects and row.object_iri in targets
    )
    # No S46-disjoint predicate is present in this pinned intersection.
    if Counter(m.predicate for m in mappings) != {str(SKOS.exactMatch): 88, str(SKOS.closeMatch): 1}:
        raise ValueError("GEMET-to-AGROVOC held count or predicate mix drifted")
    return RegistryMappingRelease(
        key=GEMET_AGROVOC_MAPPING_RELEASE_KEY,
        resource_id="gemet-alignments",
        source_module="refspec.registry.gemet_alignments",
        ring="subject",
        scope="captureSubset",
        issued=gemet.GEMET_ALIGNMENT_ISSUED,
        source_release_iri="urn:ref:source-release:gemet-agrovoc-alignments:4.2.3",
        source_release_digest=source.sha256,
        inputs=(source,),
        mappings=mappings,
        editorial_policy={
            "admission": "Preserve direct GEMET assertions to labeled AGROVOC endpoints held by LC.",
            "direction": "GEMET to AGROVOC only",
            "version": "atlas-3-gemet-agrovoc-publisher-assertions-v1",
        },
        metadata={
            "totalPublisherAssertionCount": len(rows),
            "emittedAssertionCount": len(mappings),
            "externalEndpointCount": len(rows) - len(mappings),
            "licenseStatement": capture.license_statement,
            "licenseUrl": capture.license_url,
            "retrievedAt": capture.retrieved_at,
            "sourceUrl": capture.source_url,
            "sourceIdentifierCount": 0,
        },
    )


def load_gemet_eurovoc_mapping_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryMappingRelease:
    """Load the immediately joinable GEMET-to-EuroVoc publisher assertions."""

    source = _gemet_pin(source_root)
    source.verify()
    capture = gemet.load_gemet_alignments(source.path)
    eurovoc_rows = tuple(row for row in capture.mappings if row.target_system == "eurovoc")
    if len(eurovoc_rows) != EXPECTED_GEMET_EUROVOC_PUBLISHER_MAPPING_COUNT:
        raise ValueError(
            "GEMET-to-EuroVoc publisher count drifted: expected "
            f"{EXPECTED_GEMET_EUROVOC_PUBLISHER_MAPPING_COUNT}, got {len(eurovoc_rows)}"
        )
    s46_refusals = GEMET_EUROVOC_S46_REFUSALS["gemet"]
    observed_claims = {(row.subject_iri, row.predicate_iri, row.object_iri) for row in eurovoc_rows}
    if not s46_refusals <= observed_claims:
        raise ValueError("GEMET-to-EuroVoc frozen SKOS S46 refusal list drifted")
    admitted_rows = tuple(
        row for row in eurovoc_rows if (row.subject_iri, row.predicate_iri, row.object_iri) not in s46_refusals
    )
    if len(admitted_rows) != EXPECTED_GEMET_EUROVOC_MAPPING_COUNT:
        raise ValueError("GEMET-to-EuroVoc emitted count drifted after SKOS S46 refusals")

    mappings = tuple(_gemet_mapping(row, source, EUROVOC_ATLAS_RELEASE_IRI) for row in admitted_rows)
    external_counts = {
        pair: sum(counts.values()) for pair, counts in capture.pair_predicate_counts.items() if pair != "eurovoc"
    }
    if sum(external_counts.values()) != EXPECTED_GEMET_EXTERNAL_MAPPING_COUNT:
        raise ValueError("GEMET external endpoint accounting drifted")
    return RegistryMappingRelease(
        key="gemet-eurovoc-alignments-4.2.3",
        resource_id="gemet-alignments",
        source_module="refspec.registry.gemet_alignments",
        ring="subject",
        scope="captureSubset",
        issued=gemet.GEMET_ALIGNMENT_ISSUED,
        source_release_iri="urn:ref:source-release:gemet-alignments:4.2.3",
        source_release_digest=source.sha256,
        inputs=(source,),
        mappings=mappings,
        editorial_policy=GEMET_MAPPING_POLICY,
        metadata={
            "completePublisherMappingCount": gemet.EXPECTED_MAPPING_COUNT,
            "decompressedByteLength": capture.rdf_byte_length,
            "decompressedDigest": capture.rdf_sha256,
            "externalEndpointCounts": external_counts,
            "externalEndpointDisposition": {
                "agrovoc": "heldSubsetEmittedBySeparateMappingRelease",
                "umthes": "emittedBySeparateContentfulEndpointAndMappingReleases",
                "remaining": "capturedByReaderPendingSourceFaithfulEndpointReleases",
            },
            "heldEndpointPair": "gemet-eurovoc",
            "heldEndpointPublisherAssertionCount": len(eurovoc_rows),
            "licenseStatement": capture.license_statement,
            "licenseUrl": capture.license_url,
            "retrievedAt": capture.retrieved_at,
            "rollingSourceUrl": False,
            "sourceByteLength": capture.source_byte_length,
            "sourceDigest": capture.source_sha256,
            "skosS46RefusalCount": len(s46_refusals),
            "skosS46RefusedPublisherClaims": [
                {
                    "objectIri": object_iri,
                    "predicateIri": predicate_iri,
                    "subjectIri": subject_iri,
                }
                for subject_iri, predicate_iri, object_iri in sorted(s46_refusals)
            ],
            "skosS46RefusalReason": (
                "non-exact publisher claim conflicts with the combined GEMET/EuroVoc exactMatch component"
            ),
            "sourceUrl": capture.source_url,
            "umthesContentRightsNote": gemet.UMTHES_CONTENT_RIGHTS_NOTE,
            "versionedSourceUrl": True,
        },
    )


def _umthes_registry_labels(record: umthes.UmthesRecord) -> tuple[RegistryLabel, ...]:
    role_rank = {"preferred": 0, "alternate": 1, "hidden": 2}
    selected: dict[tuple[str, str], umthes.UmthesLabel] = {}
    for label in record.labels:
        key = (label.value, label.language)
        previous = selected.get(key)
        if previous is None or role_rank[label.role] < role_rank[previous.role]:
            selected[key] = label
    return tuple(
        RegistryLabel(
            value=label.value,
            role=label.role,  # type: ignore[arg-type]
            source_path=f"{record.source_url}#{label.predicate_iri}",
            language=label.language,
        )
        for label in sorted(
            selected.values(),
            key=lambda item: (role_rank[item.role], item.language, item.value),
        )
    )


def _umthes_registry_relation(
    record: umthes.UmthesRecord,
    relation: umthes.UmthesRelation,
) -> RegistryRelation:
    publisher_payload = {
        "objectIri": relation.object_iri,
        "predicateIri": relation.predicate_iri,
        "responseDigest": record.source_sha256,
        "subjectIri": record.concept_iri,
    }
    pair = tuple(sorted((record.concept_iri, relation.object_iri)))
    if relation.predicate_iri != str(SKOS.related) or pair not in UMTHES_S27_RELATED_PAIRS:
        return RegistryRelation(
            subject=record.concept_iri,
            predicate=relation.predicate_iri,
            object=relation.object_iri,
            source_payload=publisher_payload,
        )
    return RegistryRelation(
        subject=record.concept_iri,
        predicate=ATLAS_THESAURUS_RELATED,
        object=relation.object_iri,
        source_payload={
            "editorialTransformation": {
                "fromPredicate": str(SKOS.related),
                "reason": "SKOS-S27-hierarchy-path",
                "rule": "preserveAuthoredAssociationOutsideSkosProjection",
                "toPredicate": ATLAS_THESAURUS_RELATED,
            },
            "publisherRelation": publisher_payload,
        },
    )


def _umthes_assets(
    source_root: Path,
) -> tuple[RegistryRelease, RegistryMappingRelease]:
    source_root = Path(source_root)
    endpoint_pin = _umthes_pin(source_root)
    mapping_pin = _gemet_pin(source_root)
    endpoint_pin.verify()
    mapping_pin.verify()
    content = umthes.load_umthes_content_capture(endpoint_pin.path)
    mappings_capture = gemet.load_gemet_alignments(mapping_pin.path)
    if (
        len(content.records) != EXPECTED_UMTHES_ENDPOINT_COUNT
        or content.label_counts_by_language != dict(EXPECTED_UMTHES_LABEL_COUNTS_BY_LANGUAGE)
        or sum(record.deprecated for record in content.records) != EXPECTED_UMTHES_DEPRECATED_ENDPOINT_COUNT
    ):
        raise ValueError("UMTHES endpoint content shape drifted")
    held_current_iris = frozenset(record.concept_iri for record in content.records)
    endpoint_resources = tuple(
        RegistryResource(
            iri=record.concept_iri,
            labels=_umthes_registry_labels(record),
            native_payload={
                "definitions": [
                    {
                        "language": value.language,
                        "predicateIri": value.predicate_iri,
                        "value": value.value,
                    }
                    for value in record.definitions
                ],
                "deprecated": record.deprecated,
                "labels": [
                    {
                        "language": label.language,
                        "predicateIri": label.predicate_iri,
                        "role": label.role,
                        "value": label.value,
                    }
                    for label in record.labels
                ],
                "legacyIri": record.legacy_iri,
                "relations": [
                    {
                        "objectIri": relation.object_iri,
                        "predicateIri": relation.predicate_iri,
                    }
                    for relation in record.relations
                ],
                "responseByteLength": record.source_byte_length,
                "responseDigest": record.source_sha256,
                "retrievedAt": record.retrieved_at,
            },
            source_locator=record.source_url,
            source_digest=record.source_sha256,
            definition=next(
                (value.value for value in record.definitions if value.language == "en"),
                next((value.value for value in record.definitions if value.language == "de"), None),
            ),
            status=("deprecatedAlignmentEndpoint" if record.deprecated else "alignmentEndpoint"),
        )
        for record in content.records
    )
    publisher_label_count = sum(len(record.labels) for record in content.records)
    emitted_label_count = sum(len(resource.labels) for resource in endpoint_resources)
    relations = tuple(
        _umthes_registry_relation(record, relation)
        for record in content.records
        for relation in record.relations
        if relation.object_iri in held_current_iris
    )
    if len(relations) != EXPECTED_UMTHES_RELATION_COUNT:
        raise ValueError("UMTHES held-endpoint relation count drifted")
    transformed_s27_pairs = {
        tuple(sorted((relation.subject, relation.object)))
        for relation in relations
        if relation.predicate == ATLAS_THESAURUS_RELATED
    }
    transformed_s27_relation_count = sum(relation.predicate == ATLAS_THESAURUS_RELATED for relation in relations)
    if transformed_s27_pairs != UMTHES_S27_RELATED_PAIRS or transformed_s27_relation_count != 2 * len(
        UMTHES_S27_RELATED_PAIRS
    ):
        raise ValueError("UMTHES frozen SKOS S27 transformation list drifted")
    endpoint_inputs = (endpoint_pin, mapping_pin)
    endpoint_release = RegistryRelease(
        key=UMTHES_ENDPOINT_RELEASE_KEY,
        resource_id="umthes",
        source_module="refspec.registry.umthes_content",
        profile="conceptScheme",
        ring="subject",
        scope="captureSubset",
        issued="2026-08-15",
        source_release_iri=(
            "urn:ref:source-release:umthes:gemet-endpoints:" + endpoint_pin.sha256.removeprefix("sha256:")
        ),
        source_release_digest=_input_set_digest(endpoint_inputs),
        atlas_release_iri=UMTHES_ENDPOINT_ATLAS_RELEASE_IRI,
        scheme_iri="urn:ref:atlas-resource-scheme:umthes",
        inputs=endpoint_inputs,
        resources=endpoint_resources,
        relations=relations,
        metadata={
            "attributionStatement": umthes.UMTHES_ATTRIBUTION_STATEMENT,
            "captureByteLength": endpoint_pin.byte_length,
            "captureDigest": endpoint_pin.sha256,
            "capturedRelationCount": sum(len(record.relations) for record in content.records),
            "completePublisherRelease": False,
            "definitionCountsByLanguage": content.definition_counts_by_language,
            "duplicateAcrossRoleLabelClaimCount": publisher_label_count - emitted_label_count,
            "emittedLabelCount": emitted_label_count,
            "emittedRelationCount": len(relations),
            "endpointOwnershipPreference": "publisherOwnedVocabulary",
            "labelCountsByLanguage": content.label_counts_by_language,
            "licenseStatement": umthes.UMTHES_LICENSE_STATEMENT,
            "licenseSource": {
                "byteLength": content.license_source_byte_length,
                "retrievedAt": content.retrieved_at,
                "sha256": content.license_source_sha256,
                "url": umthes.UMTHES_LICENSE_SOURCE_URL,
            },
            "licenseUrl": umthes.UMTHES_LICENSE_URL,
            "licensingIsAdmissionGate": False,
            "mappingEndpointSubset": True,
            "publisherRecordCount": len(content.records),
            "publisherLabelCount": publisher_label_count,
            "retrievedAt": content.retrieved_at,
            "sourceIdentifierCount": 0,
            "sourceUrlRoot": umthes.UMTHES_CAPTURE_SOURCE_ROOT,
            "skosS27Transformation": {
                "frozenConflictList": {
                    "canonicalItemShape": {"leftIri": "IRI", "rightIri": "IRI"},
                    "count": len(UMTHES_S27_RELATED_PAIRS),
                    "digest": UMTHES_S27_RELATED_PAIR_DIGEST,
                },
                "publisherRelationCount": transformed_s27_relation_count,
                "reason": "SKOS-S27-hierarchy-path",
                "toPredicateIri": ATLAS_THESAURUS_RELATED,
            },
            "unavailableEndpointCount": len(content.unavailable_records),
            "unavailableEndpoints": list(content.unavailable_records),
            "unavailableEndpointReason": "publisher returned HTTP 404; no stub emitted",
            "unemittedRelationCount": sum(len(record.relations) for record in content.records) - len(relations),
            "unemittedRelationReason": "target publisher content is outside the GEMET-selected capture; no stub emitted",
        },
    )

    held_legacy_iris = frozenset(record.legacy_iri for record in content.records)
    umthes_rows = tuple(row for row in mappings_capture.mappings if row.target_system == "umthes")
    admitted_rows = tuple(row for row in umthes_rows if row.object_iri in held_legacy_iris)
    unavailable_rows = tuple(row for row in umthes_rows if row.object_iri not in held_legacy_iris)
    if (
        len(admitted_rows) != EXPECTED_GEMET_UMTHES_MAPPING_COUNT
        or len(unavailable_rows) != EXPECTED_GEMET_UMTHES_UNAVAILABLE_MAPPING_COUNT
    ):
        raise ValueError("GEMET-to-UMTHES endpoint join shape drifted")
    mappings = tuple(
        RegistryMapping(
            subject=row.subject_iri,
            predicate=row.predicate_iri,
            object=umthes.current_iri_for_legacy(row.object_iri),
            subject_atlas_release_iri=GEMET_ATLAS_RELEASE_IRI,
            object_atlas_release_iri=UMTHES_ENDPOINT_ATLAS_RELEASE_IRI,
            asserted_at=GEMET_ASSERTED_AT,
            evidence=(
                RegistryMappingEvidence(
                    source_locator=(
                        mapping_pin.source_iri
                        + "#mapping-"
                        + mapping_triple_digest(
                            subject_iri=row.subject_iri,
                            predicate_iri=row.predicate_iri,
                            object_iri=row.object_iri,
                        ).removeprefix("sha256:")
                    ),
                    source_digest=mapping_pin.sha256,
                    native_payload={
                        "endpointResolution": {
                            "fromObjectIri": row.object_iri,
                            "method": "publisherNamespaceMigrationByStableLocalIdentifier",
                            "predicateChanged": False,
                            "toObjectIri": umthes.current_iri_for_legacy(row.object_iri),
                        },
                        "mappingTripleDigest": mapping_triple_digest(
                            subject_iri=row.subject_iri,
                            predicate_iri=row.predicate_iri,
                            object_iri=umthes.current_iri_for_legacy(row.object_iri),
                        ),
                        "objectIri": umthes.current_iri_for_legacy(row.object_iri),
                        "predicateIri": row.predicate_iri,
                        "publisherClaim": {
                            "objectIri": row.object_iri,
                            "predicateIri": row.predicate_iri,
                            "sourceEncoding": "SKOS RDF/XML",
                            "subjectIri": row.subject_iri,
                        },
                        "subjectIri": row.subject_iri,
                    },
                    review_warrant="publisherAssertion",
                    reviewer_iri=GEMET_PUBLISHER_ATTESTOR_IRI,
                    attested_at=GEMET_ASSERTED_AT,
                ),
            ),
        )
        for row in admitted_rows
    )
    mapping_release = RegistryMappingRelease(
        key=GEMET_UMTHES_MAPPING_RELEASE_KEY,
        resource_id="gemet-umthes-alignments",
        source_module="refspec.registry.gemet_alignments",
        ring="subject",
        scope="captureSubset",
        issued=gemet.GEMET_ALIGNMENT_ISSUED,
        source_release_iri="urn:ref:source-release:gemet-umthes-alignments:4.2.3",
        source_release_digest=mapping_pin.sha256,
        # The GEMET RDF proves the mapping. The UMTHES capture belongs to the
        # separately pinned target endpoint release.
        inputs=(mapping_pin,),
        mappings=mappings,
        editorial_policy=GEMET_UMTHES_MAPPING_POLICY,
        metadata={
            "admittedMappingCount": len(mappings),
            "attributionStatement": umthes.UMTHES_ATTRIBUTION_STATEMENT,
            "candidateMappingCount": len(umthes_rows),
            "gemetLicenseStatement": mappings_capture.license_statement,
            "gemetLicenseUrl": mappings_capture.license_url,
            "licenseStatement": umthes.UMTHES_LICENSE_STATEMENT,
            "licenseUrl": umthes.UMTHES_LICENSE_URL,
            "licensingIsAdmissionGate": False,
            "predicateCounts": dict(sorted(Counter(row.predicate for row in mappings).items())),
            "sourceIdentifierCount": 0,
            "unavailableMappingCount": len(unavailable_rows),
            "unavailableTargetIris": sorted({row.object_iri for row in unavailable_rows}),
            "unavailableTargetReason": "publisher returned HTTP 404; no stub or mapping emitted",
        },
    )
    return endpoint_release, mapping_release


def load_umthes_endpoint_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryRelease:
    endpoint, _mapping = _umthes_assets(Path(source_root))
    return endpoint


def load_gemet_umthes_mapping_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryMappingRelease:
    _endpoint, mapping = _umthes_assets(Path(source_root))
    return mapping


def _lcsh_mesh_mapping_release(
    source_root: Path,
) -> RegistryMappingRelease:
    """Load the Northwestern/Galter MeSH-to-LCSH mapping.

    The LCSH (object) side resolves against the consolidated LCSH release
    (``v3_registry_alignments_lcsh.load_lcsh_consolidated_release``), not a
    bespoke active-only LCSH endpoint capture: a target that is a deprecated
    heading this mapping references is now admitted (with LC's own status
    carried in the consolidated release's payload) rather than counted
    unavailable.
    """

    mapping_pin = _mapping_pin(source_root)
    mesh_pin = _mesh_pin(source_root)
    for source in (mapping_pin, mesh_pin):
        source.verify()
    capture = mesh_lcsh.load_lcsh_mesh_mapping(mapping_pin.path)
    mesh_release = load_mesh_2026_release(source_root)
    if mesh_release.atlas_release_iri != MESH_ATLAS_RELEASE_IRI:
        raise ValueError("MeSH endpoint release identity drifted")
    mesh_iris = frozenset(resource.iri for resource in mesh_release.resources)
    current_mesh_rows = tuple(row for row in capture.mappings if row.subject_iri in mesh_iris)
    consolidated_release = load_lcsh_consolidated_release(source_root)
    held_lcsh_iris = frozenset(resource.iri for resource in consolidated_release.resources)
    admitted_rows = tuple(row for row in current_mesh_rows if row.object_iri in held_lcsh_iris)
    unavailable_rows = len(capture.mappings) - len(admitted_rows)
    if (
        len(admitted_rows) != EXPECTED_LCSH_MESH_MAPPING_COUNT
        or len({row.subject_iri for row in admitted_rows}) != EXPECTED_LCSH_MESH_SUBJECT_COUNT
        or Counter(row.predicate_iri for row in admitted_rows) != EXPECTED_LCSH_MESH_PREDICATE_COUNTS
        or unavailable_rows != EXPECTED_LCSH_MESH_UNAVAILABLE_MAPPING_COUNT
    ):
        raise ValueError("current LCSH--MeSH endpoint join shape drifted")

    mappings = tuple(
        RegistryMapping(
            subject=row.subject_iri,
            predicate=row.predicate_iri,
            object=row.object_iri,
            subject_atlas_release_iri=MESH_ATLAS_RELEASE_IRI,
            object_atlas_release_iri=LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
            asserted_at=LCSH_MESH_ADOPTED_AT,
            evidence=tuple(
                RegistryMappingEvidence(
                    source_locator=(
                        mapping_pin.source_iri
                        + f"#record-{field.record_index}-mapping-field-{field.mapping_field_index}"
                    ),
                    source_digest=mapping_pin.sha256,
                    native_payload={
                        "mappingTripleDigest": mapping_triple_digest(
                            subject_iri=row.subject_iri,
                            predicate_iri=row.predicate_iri,
                            object_iri=row.object_iri,
                        ),
                        "objectIri": row.object_iri,
                        "operatorAdoption": {
                            "adoptedBy": LCSH_MESH_ADOPTED_BY,
                            "fromPredicateIri": row.source_predicate_iri,
                            "toPredicateIri": row.predicate_iri,
                        },
                        "predicateIri": row.predicate_iri,
                        "publisherClaim": {
                            "nativeField": field.native_payload(),
                            "objectIri": row.object_iri,
                            "predicateIri": row.source_predicate_iri,
                            "sourceEncoding": "MARCXML",
                            "subjectIri": row.subject_iri,
                            "translationBasis": row.translation_basis,
                        },
                        "subjectIri": row.subject_iri,
                    },
                    review_warrant="operatorAdoption",
                    reviewer_iri=LCSH_MESH_ADOPTED_BY,
                    attested_at=LCSH_MESH_ADOPTED_AT,
                )
                for field in row.source_fields
            ),
        )
        for row in admitted_rows
    )
    return RegistryMappingRelease(
        key="mesh-lcsh-mapping-2021-03-31",
        resource_id="northwestern-mesh-lcsh-mapping",
        source_module="refspec.registry.lcsh_mesh_mapping",
        ring="subject",
        scope="captureSubset",
        issued=mesh_lcsh.LCSH_MESH_MAPPING_ISSUED,
        source_release_iri="urn:ref:source-release:northwestern-mesh-lcsh-mapping:v1.0.0",
        source_release_digest=mapping_pin.sha256,
        # Northwestern's MARCXML proves each adopted mapping. MeSH and LCSH
        # source bytes belong to the endpoint releases named by the mappings.
        inputs=(mapping_pin,),
        mappings=mappings,
        editorial_policy=LCSH_MESH_MAPPING_POLICY,
        metadata={
            "acceptedSourceFieldCount": capture.accepted_source_field_count,
            "admittedCurrentEndpointMappingCount": len(mappings),
            "candidateMappingCount": len(capture.mappings),
            "licenseStatement": mesh_lcsh.LCSH_MESH_LICENSE_STATEMENT,
            "licenseUrl": mesh_lcsh.LCSH_MESH_LICENSE_URL,
            "linkingFieldCount": capture.linking_field_count,
            "linkingRecordCount": capture.linking_record_count,
            "marcTranslation": {
                "field": mesh_lcsh.MARC_750_FIELD_IRI,
                "relationCodes": dict(mesh_lcsh.MARC_RELATION_CODE_TO_SKOS),
                "relationTexts": dict(mesh_lcsh.MARC_RELATION_TEXT_TO_SKOS),
                "unqualified750": str(SKOS.exactMatch),
            },
            "observedRecordCount": capture.record_count,
            "publisherDeclaredRecordCount": mesh_lcsh.PUBLISHER_DECLARED_RECORD_COUNT,
            "refusalCounts": capture.refusal_counts,
            "retrievedAt": capture.retrieved_at,
            "sourceByteLength": capture.source_byte_length,
            "sourceDigest": capture.source_sha256,
            "sourceIdentifierCount": 0,
            "sourceUrl": capture.source_url,
            "unavailableCurrentEndpointMappingCount": unavailable_rows,
            "versionedSourceUrl": True,
            "workingFileRightsNote": mesh_lcsh.LCSH_MESH_WORKING_FILE_RIGHTS_NOTE,
        },
    )


def load_lcsh_mesh_mapping_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryMappingRelease:
    """Load the current-endpoint E3 subset of the Northwestern mapping."""

    return _lcsh_mesh_mapping_release(Path(source_root))


FR_TOPIC_LCSH_MAPPING_RELEASE_KEY = "fr-topic-lcsh-adjudicated-2026-12"
FR_TOPIC_LCSH_REVIEW = REPOSITORY_ROOT / "research/evidence/fr-topic-lcsh-review-2026-12-26"
FR_TOPIC_LCSH_POLICY = "twoIndependentMachinesRelationAgreement"
FR_TOPIC_PREFIX = "urn:ref:source-concept:v2:federal-register-api:"
FR_TOPIC_RELEASE_IRI = (
    "urn:ref:atlas-release:federal-register-api-topics-2026-08-03:"
    "fae5748bcb2df8c8c8c66a82c75069c79566d34d5705015a51bd9483bbcaef9d"
)
_LCSH_PREFIX = "http://id.loc.gov/authorities/subjects/"
_FR_RELATIONS = {
    frozenset({"same"}): "exactMatch",
    frozenset({"same", "near_same"}): "closeMatch",
    frozenset({"near_same"}): "closeMatch",
    frozenset({"target_is_broader"}): "broadMatch",
    frozenset({"target_is_narrower"}): "narrowMatch",
    frozenset({"related"}): "relatedMatch",
}


def fr_topic_decision(validations: Sequence[Mapping[str, str]]) -> tuple[str | None, str | None]:
    """Fold all explicit votes. Only the independence test may select a pair."""
    if not validations:
        return None, "noBlindValidation"
    for vote in validations:
        expected = {"unrelated": "rejects", "insufficient_evidence": "abstains"}.get(
            vote["verdictRelation"], "supports"
        )
        if vote["outcome"] != expected:
            raise ValueError("Inconsistent adjudication outcome")
    verdicts = frozenset(v["verdictRelation"] for v in validations)
    relation = _FR_RELATIONS.get(verdicts)
    if not relation:
        return None, "verdictDisagreement" if len(verdicts) > 1 else "noRelation"
    axes = ("actor", "group", "provider", "model", "responseDigest")
    independent = any(
        a["provider"] == "anthropic"
        and b["provider"] == "openai"
        and a["questionDigest"]
        and a["questionDigest"] == b["questionDigest"]
        and all(a[field] and b[field] and a[field] != b[field] for field in axes)
        for a in validations
        for b in validations
    )
    if not independent:
        return None, "insufficientIndependence"
    return relation, "adjudicatedRelated" if relation == "relatedMatch" else None


def fr_heading_valid(record: Mapping, label: str) -> bool:
    """Apply verify_headings.py's standalone-heading checks to the sealed source facts."""
    collections = record["collections"]
    return (
        record["label"] == label
        and "madsrdf:Authority" in record["types"]
        and record["marc"] in {"150", "151"}
        and "collection_LCSHAuthorizedHeadings" in collections
        and not {"collection_Subdivisions", "collection_UntracedReference"}.intersection(collections)
    )


def fr_topic_admission(
    topic: str, heading: str, label: str, authority: Mapping, validations: Sequence[Mapping]
) -> dict:
    """Keep the relation vote separate from the decision to emit a mapping."""
    relation, refusal = fr_topic_decision(validations)
    if not fr_heading_valid(authority, label):
        refusal = "invalidAuthority"
    elif (topic, heading) == ("019fc4eb-9000-7142-a2a5-d9e08f05952a", "sh85067046"):
        # The 2026-12-28 exclusion of pair 175 stands. LC lines 313875 and
        # 313671 separate military life insurance from general war risk coverage.
        refusal = "priorScopeExclusion"
    return {
        "adjudicatedRelation": "skos:" + relation if relation else None,
        "usageEligibility": "rkaf:notEligible" if refusal else "rkaf:searchOnly",
        "reason": refusal,
    }


def check_fr_topic_graph(triples: Sequence[tuple[str, str, str]]) -> None:
    """Check this crosswalk before the producer's separate corpus-wide preflight."""
    exact = [(s, o) for s, p, o in triples if p == "exactMatch"]
    disjoint = [(s, o) for s, p, o in triples if p in {"broadMatch", "narrowMatch", "relatedMatch"}]
    if _fast_lcsh_s46_conflicts(exact, disjoint):
        raise ValueError("SKOS S46 exactMatch component conflict")
    parents: dict[str, set[str]] = defaultdict(set)
    for s, p, o in triples:
        if p == "broadMatch":
            parents[s].add(o)
        elif p == "narrowMatch":
            parents[o].add(s)
    ids = {node: i for i, node in enumerate({x for s, _, o in triples for x in (s, o)})}
    graph = {ids[s]: [ids[o] for o in targets] for s, targets in parents.items()}
    if any(s in targets for s, targets in parents.items()) or iterative_tarjan_sccs(graph):
        raise ValueError("SKOS S27 hierarchy cycle")
    for s, p, o in triples:
        if p == "relatedMatch" and (_reaches(parents, s, o) or _reaches(parents, o, s)):
            raise ValueError("SKOS S27 association on a hierarchy path")


def fr_topic_controls_pass(score: Mapping) -> bool:
    """Use the specified negative-control rate and positive recall without rounding."""
    return (
        score["negativeCount"] == 40
        and score["positiveCount"] == 47
        and 0 <= score["falsePositives"] <= 2
        and 45 <= score["truePositives"] <= 47
        and score["threshold"] == 0.95
        and score["precision"] == (40 - score["falsePositives"]) / 40
        and score["recall"] == score["truePositives"] / 47
    )


# Keep this opt-in until the full producer can emit the proof set required
# by twoMachineAdjudication. Adding the key to the default group prematurely
# would break every full build, even those that never requested this review.
_FR_SEALED_AT = "2026-12-29T14:27:25+00:00"
_FR_BUNDLE_SHA256 = "sha256:5ffb0c5b86fcce409615c7387c9ef19e0bd7ac1bb1944684c6e5126b0181bd55"


def _fr_input(root: Path, name: str, sha: str, size: int, role: str) -> tuple[RegistryInputPin, bytes]:
    pin = RegistryInputPin(
        path=root / name,
        logical_path=(FR_TOPIC_LCSH_REVIEW / name).relative_to(REPOSITORY_ROOT).as_posix(),
        sha256=sha,
        byte_length=size,
        source_iri="urn:ref:source-artifact:" + sha.removeprefix("sha256:"),
        role=role,
    )
    return pin, read_verified_file_pin(
        pin.path, expected_sha256=sha, expected_byte_length=size, logical_path=pin.logical_path
    )


def _fr_admitted(bundle: Mapping, table: bytes) -> list[dict]:
    """Recompute each decision and require the TSV to contain exactly the approved claims."""
    if (
        bundle["schemaVersion"] != "2.0"
        or bundle["protocol"] != "v2"
        or bundle["eligibilityPolicy"] != FR_TOPIC_LCSH_POLICY
        or bundle["inputs"][LCSH_BULK_FILENAME] != LCSH_BULK_SHA256
        or not fr_topic_controls_pass(bundle["controlScore"])
    ):
        raise ValueError("FR topic protocol, authority pin or planted controls failed")
    approved = []
    for row in bundle["candidates"]:
        code = row["heading"]
        decision = fr_topic_admission(
            row["topic"], code, row["heading_name"], bundle["authorities"][code], row["validations"]
        )
        if any(row[k] != v for k, v in decision.items()):
            raise ValueError(f"Unlicensed FR topic decision for {row['topic']} and {code}: {decision['reason']}")
        if not decision["reason"]:
            approved.append(row)
    expected = [
        {k: r[k] for k in ("topic", "topic_name", "heading", "heading_name")}
        | {"relation": r["adjudicatedRelation"].removeprefix("skos:")}
        for r in approved
    ]
    if list(csv.DictReader(io.StringIO(table.decode("utf-8")), delimiter="\t")) != expected:
        raise ValueError("Admitted TSV differs from the complete universal fold")
    check_fr_topic_graph([(r["topic"], r["relation"], r["heading"]) for r in expected])
    return approved


def _fr_mapping(row: Mapping, source: RegistryInputPin) -> RegistryMapping:
    subject = FR_TOPIC_PREFIX + row["topic"]
    target = _LCSH_PREFIX + row["heading"]
    predicate = str(SKOS[row["adjudicatedRelation"].removeprefix("skos:")])
    triple = mapping_triple_digest(subject_iri=subject, predicate_iri=predicate, object_iri=target)
    evidence = RegistryMappingEvidence(
        source_locator=source.source_iri + "#" + row["topic"] + "-" + row["heading"],
        source_digest=source.sha256,
        native_payload={
            "subjectIri": subject,
            "objectIri": target,
            "predicateIri": predicate,
            "mappingTripleDigest": triple,
            "usageEligibility": row["usageEligibility"],
            "adjudicatedRelation": row["adjudicatedRelation"],
            "validations": row["validations"],
        },
        review_warrant="twoMachineAdjudication",
        reviewer_iri="urn:ref:actor:openai:gpt-6.2-sol",
        attested_at=_FR_SEALED_AT,
    )
    return RegistryMapping(
        subject=subject,
        predicate=predicate,
        object=target,
        subject_atlas_release_iri=FR_TOPIC_RELEASE_IRI,
        object_atlas_release_iri=LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
        asserted_at=_FR_SEALED_AT,
        evidence=(evidence,),
    )


def load_fr_topic_lcsh_mapping_release(source_root: Path = FR_TOPIC_LCSH_REVIEW) -> RegistryMappingRelease:
    """Open the exact REF-092 review directory as an opt-in Atlas mapping release."""
    root = Path(source_root)
    source, raw = _fr_input(root, "crosswalk-bundle-v2.json", _FR_BUNDLE_SHA256, 3_489_358, "adjudicationBundle")
    bundle = json.loads(raw)
    table, tsv = _fr_input(root, "admitted-v2.tsv", bundle["inputs"]["admitted-v2.tsv"], 79_807, "admittedMappings")
    controls, receipt = _fr_input(
        root, "controls-v2.json", bundle["inputs"]["controls-v2.json"], 35_821, "controlReceipt"
    )
    control_record = json.loads(receipt)
    if control_record["passed"] is not True or control_record["score"] != bundle["controlScore"]:
        raise ValueError("Planted control receipt disagrees with the bundle")
    mappings = tuple(_fr_mapping(row, source) for row in _fr_admitted(bundle, tsv))
    return RegistryMappingRelease(
        key=FR_TOPIC_LCSH_MAPPING_RELEASE_KEY,
        resource_id="fr-topic-lcsh-adjudicated",
        source_module=__name__,
        ring="subject",
        scope="captureSubset",
        issued=_FR_SEALED_AT[:10],
        source_release_iri="urn:ref:source-release:" + FR_TOPIC_LCSH_MAPPING_RELEASE_KEY,
        source_release_digest=source.sha256,
        inputs=(source, table, controls),
        mappings=mappings,
        editorial_policy={
            "version": "fr-topic-lcsh-v2",
            "admission": FR_TOPIC_LCSH_POLICY,
            "direction": "Federal Register API topic to authorized LCSH heading",
        },
        metadata={
            "resourceKind": "mappingReference",
            "memberDisposition": "mappingAssertionsOnly",
            "admittedMappingCount": len(mappings),
            "candidateMappingCount": len(bundle["candidates"]),
            "predicateCounts": dict(sorted(Counter(m.predicate for m in mappings).items())),
            "sourceIdentifierCount": 0,
            "withheldByReason": bundle["withheldByReason"],
        },
    )


def load_subject_registry_alignment_endpoint_releases(
    source_root: Path = DEFAULT_SOURCE_ROOT,
    *,
    only_keys: Collection[str] | None = None,
) -> tuple[RegistryRelease, ...]:
    """Load selected subject mapping endpoint subsets.

    REF-040 retired the bespoke ``lcsh-mesh-mapping-endpoints-2026-08-15``
    release this module used to mint: its LCSH targets moved into the
    consolidated LCSH release, so only UMTHES remains here.
    """

    requested = normalize_only_keys(
        only_keys,
        allowed_keys=REGISTRY_SUBJECT_ALIGNMENT_ENDPOINT_RELEASE_KEYS,
        loader_name="load_subject_registry_alignment_endpoint_releases",
    )
    if not wants_group(requested, REGISTRY_SUBJECT_ALIGNMENT_ENDPOINT_RELEASE_KEYS):
        return ()
    loaded: list[RegistryRelease] = []
    if requested is None or UMTHES_ENDPOINT_RELEASE_KEY in requested:
        loaded.append(load_umthes_endpoint_release(source_root))
    return select_declared_group(
        tuple(loaded),
        declared_keys=REGISTRY_SUBJECT_ALIGNMENT_ENDPOINT_RELEASE_KEYS,
        requested_keys=requested,
        loader_name="load_subject_registry_alignment_endpoint_releases",
    )


def load_subject_registry_mapping_releases(
    source_root: Path = DEFAULT_SOURCE_ROOT,
    *,
    only_keys: Collection[str] | None = None,
) -> tuple[RegistryMappingRelease, ...]:
    """Load the registered releases, or an explicit selection including the offline review."""

    requested = normalize_only_keys(
        only_keys,
        allowed_keys=REGISTRY_SUBJECT_MAPPING_RELEASE_KEYS | {FR_TOPIC_LCSH_MAPPING_RELEASE_KEY},
        loader_name="load_subject_registry_mapping_releases",
    )
    expected = REGISTRY_SUBJECT_MAPPING_RELEASE_KEYS if requested is None else requested
    loaders = (
        ("gemet-eurovoc-alignments-4.2.3", lambda: load_gemet_eurovoc_mapping_release(source_root)),
        (GEMET_AGROVOC_MAPPING_RELEASE_KEY, lambda: load_gemet_agrovoc_mapping_release(source_root)),
        (GEMET_UMTHES_MAPPING_RELEASE_KEY, lambda: load_gemet_umthes_mapping_release(source_root)),
        ("mesh-lcsh-mapping-2021-03-31", lambda: load_lcsh_mesh_mapping_release(source_root)),
        # This pin lives in the repository, apart from the publisher captures in source_root.
        (FR_TOPIC_LCSH_MAPPING_RELEASE_KEY, load_fr_topic_lcsh_mapping_release),
    )
    loaded = tuple(loader() for key, loader in loaders if key in expected)
    observed = [release.key for release in loaded]
    if len(observed) != len(set(observed)) or set(observed) != set(expected):
        raise ValueError(
            "load_subject_registry_mapping_releases topology differs: "
            f"expected={sorted(expected)!r}, observed={sorted(observed)!r}"
        )
    return loaded


__all__ = [
    "DEFAULT_SOURCE_ROOT",
    "EUROVOC_ATLAS_RELEASE_IRI",
    "EXPECTED_GEMET_EUROVOC_MAPPING_COUNT",
    "EXPECTED_GEMET_UMTHES_MAPPING_COUNT",
    "EXPECTED_LCSH_MESH_MAPPING_COUNT",
    "EXPECTED_LCSH_MESH_PREDICATE_COUNTS",
    "EXPECTED_LCSH_MESH_SUBJECT_COUNT",
    "EXPECTED_LCSH_MESH_UNAVAILABLE_MAPPING_COUNT",
    "FR_TOPIC_LCSH_MAPPING_RELEASE_KEY",
    "GEMET_AGROVOC_MAPPING_RELEASE_KEY",
    "GEMET_ATLAS_RELEASE_IRI",
    "GEMET_MAPPING_POLICY",
    "GEMET_PUBLISHER_ATTESTOR_IRI",
    "GEMET_UMTHES_MAPPING_POLICY",
    "GEMET_UMTHES_MAPPING_RELEASE_KEY",
    "LCSH_MESH_ADOPTED_AT",
    "LCSH_MESH_ADOPTED_BY",
    "LCSH_MESH_MAPPING_POLICY",
    "MESH_ATLAS_RELEASE_IRI",
    "REGISTRY_SUBJECT_ALIGNMENT_ENDPOINT_RELEASE_KEYS",
    "REGISTRY_SUBJECT_MAPPING_RELEASE_KEYS",
    "UMTHES_ENDPOINT_ATLAS_RELEASE_IRI",
    "UMTHES_ENDPOINT_RELEASE_KEY",
    "load_fr_topic_lcsh_mapping_release",
    "load_gemet_agrovoc_mapping_release",
    "load_gemet_eurovoc_mapping_release",
    "load_gemet_umthes_mapping_release",
    "load_lcsh_mesh_mapping_release",
    "load_subject_registry_alignment_endpoint_releases",
    "load_subject_registry_mapping_releases",
    "load_umthes_endpoint_release",
]
