"""Atlas 3 mapping releases backed by bulk FAST and EuroVoc alignments.

Each loader verifies its pinned captures, reconciles observed counts against
frozen expectations, and refuses drift; unsupported shapes (owl:sameAs,
non-exact SKOS S46 conflicts, unheld endpoints) are counted and refused
explicitly rather than filtered silently.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

from rdflib.namespace import SKOS

from refspec.atlas.v3_registry_alignments import (
    EUROVOC_ATLAS_RELEASE_IRI,
    EUROVOC_DOMAINS_ATLAS_RELEASE_IRI,
    FAST_LCSH_ADOPTION_REVIEWER_IRI,
    FAST_LCSH_PUBLISHER_ASSERTION_REVIEWER_IRI,
    GEMET_EUROVOC_S46_REFUSALS,
    _fast_lcsh_s46_conflicts,
)
from refspec.atlas.v3_registry_alignments_lc import LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS
from refspec.atlas.v3_registry_alignments_lcsh import LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI
from refspec.atlas.v3_registry_alignments_lcsh import _cached_fast_topical_release as load_fast_topical_release
from refspec.atlas.v3_registry_alignments_subject import (
    UMTHES_ENDPOINT_ATLAS_RELEASE_IRI,
    gemet_member_iris,
    lc_target_index,
)
from refspec.atlas.v3_registry_large import ATLAS_THESAURUS_USE
from refspec.atlas.v3_registry_selection import normalize_only_keys, wants_group
from refspec.atlas.v3_registry_vocabularies import (
    load_eurovoc_4_24_releases,
    load_mesh_2026_release,
)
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
from refspec.registry import gemet_alignments as gemet
from refspec.registry import lcsh_mesh_mapping as mesh_lcsh
from refspec.registry import oclc_fast_external_links as fast_bulk
from refspec.registry import umthes_content as umthes
from refspec.registry.eurovoc_alignment_portfolio import (
    EUROVOC_ALIGNMENT_CATALOGUE_URL,
    EUROVOC_ALIGNMENT_GENERAL_REUSE_BASIS_URL,
    EUROVOC_ALIGNMENT_LICENSE_STATEMENT,
    EUROVOC_ALIGNMENT_PINS,
    EUROVOC_ALIGNMENT_THIRD_PARTY_RIGHTS_EXCLUSION,
    EXPECTED_COMPLETE_CATALOGUE_ASSERTION_COUNT,
    EXPECTED_PORTFOLIO_ASSERTION_COUNT,
    EuroVocAlignmentCapture,
    EuroVocAlignmentPin,
    EuroVocAlignmentPortfolio,
    EuroVocPortfolioMapping,
    load_eurovoc_alignment_portfolio,
)
from refspec.registry.eurovoc_lcsh_alignment import (
    EUROVOC_LCSH_ALIGNMENT_BYTE_LENGTH,
    EUROVOC_LCSH_ALIGNMENT_FILENAME,
    EUROVOC_LCSH_ALIGNMENT_SHA256,
    EUROVOC_LCSH_ALIGNMENT_URL,
    parse_eurovoc_lcsh_alignment_file,
)
from refspec.registry.fast_topical import FAST_SCHEMA_SAME_AS, FAST_SKOS_RELATED_MATCH

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE_ROOT = REPOSITORY_ROOT / "output" / "registry-real-data-sources"

FAST_BULK_MAPPING_DECIDED_AT = "2026-08-15T00:00:00+00:00"
FAST_BULK_EXPECTED_CURRENT_COUNT = 64_464
FAST_BULK_EXPECTED_HELD_COUNT = 64_461
FAST_BULK_EXPECTED_OVERLAP_COUNT = 64_452
FAST_BULK_EXPECTED_DELTA_COUNT = 9
FAST_BULK_EXPECTED_CURRENT_ONLY_COUNT = 12
FAST_BULK_EXPECTED_SELECTED_EXTERNAL_SUBJECT_STATEMENT_COUNT = 1_192
FAST_BULK_EXPECTED_SELECTED_EXTERNAL_SUBJECT_UNIQUE_COUNT = 1_191
FAST_SEE_ALSO_ENDPOINT_RELEASE_KEY = "fast-bulk-see-also-endpoints-2026-07-27"
FAST_SEE_ALSO_ENDPOINT_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:fast-topical:bulk-see-also-endpoints:2026-07-27"
FAST_SEE_ALSO_INTERNAL_ASSERTION_COUNT = 78_981
FAST_SEE_ALSO_WIKIPEDIA_ASSERTION_COUNT = 76_190
FAST_SEE_ALSO_ENDPOINT_COUNT = 45_929
FAST_SEE_ALSO_MISSING_ENDPOINT_COUNT = 668
FAST_SEE_ALSO_CONTENT_BACKED_ASSERTION_COUNT = 47_049
FAST_SEE_ALSO_EMITTED_ASSERTION_COUNT = 46_859
FAST_SEE_ALSO_MISSING_ENDPOINT_ASSERTION_COUNT = 31_932
FAST_SEE_ALSO_S27_CONFLICT_PAIR_COUNT = 0
FAST_SEE_ALSO_S27_CONFLICT_PAIR_DIGEST = "sha256:37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570"

FAST_BULK_DELTA_CLAIMS = frozenset(
    {
        (
            "http://id.worldcat.org/fast/1023619",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh2002006218",
        ),
        (
            "http://id.worldcat.org/fast/1053064",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh2002011487",
        ),
        (
            "http://id.worldcat.org/fast/1053067",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh99005039",
        ),
        (
            "http://id.worldcat.org/fast/1086592",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh2002011487",
        ),
        (
            "http://id.worldcat.org/fast/1086596",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh99004998",
        ),
        (
            "http://id.worldcat.org/fast/1086597",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh99005758",
        ),
        (
            "http://id.worldcat.org/fast/1086600",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh2002011487",
        ),
        (
            "http://id.worldcat.org/fast/822259",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh99005039",
        ),
        (
            "http://id.worldcat.org/fast/908105",
            str(SKOS.relatedMatch),
            "http://id.loc.gov/authorities/subjects/sh2002006218",
        ),
    }
)

# REF-035: a publisherAssertion must be attested by an endpoint scheme's
# atlas:sourceDescriptor (EuroVoc owns the subject endpoint throughout the portfolio).
EUROVOC_PUBLISHER_ATTESTOR_IRI = "urn:ref:atlas-source-descriptor:eurovoc"
EUROVOC_GEMET_MAPPING_REVIEWER_IRI = EUROVOC_PUBLISHER_ATTESTOR_IRI
EUROVOC_MESH_MAPPING_REVIEWER_IRI = EUROVOC_PUBLISHER_ATTESTOR_IRI
MESH_HTTP_IRI_PREFIX = "http://id.nlm.nih.gov/mesh/"
MESH_HTTPS_IRI_PREFIX = "https://id.nlm.nih.gov/mesh/"
GEMET_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:gemet:4.2.3"
MESH_ATLAS_RELEASE_IRI = "urn:ref:atlas-release:3:mesh-descriptors:2026"

FAST_BULK_MAPPING_POLICY = MappingProxyType(
    {
        "admission": (
            "Adopt schema:sameAs as exactMatch and preserve relatedMatch for active FAST subjects "
            "with held targets. Refuse owl:sameAs and S46 conflicts."
        ),
        "direction": "one OCLC assertion in its published FAST-to-target direction; no inverse",
        "reconciliation": "Exclude claims already covered by the current FAST-to-LCSH adoption.",
        "version": "atlas-3-fast-bulk-external-links-delta-v3",
    }
)
EUROVOC_PORTFOLIO_MAPPING_POLICY = MappingProxyType(
    {
        "admission": (
            "carry direct publisher SKOS mapping predicates verbatim for exact held "
            "endpoints, except frozen non-exact GEMET claims that conflict with the "
            "combined exactMatch components under SKOS S46"
        ),
        "direction": "one Publications Office assertion in its published EuroVoc-to-target direction; no inverse",
        "externalEndpoints": "capture and count; do not emit until the exact target resource is loaded",
        "version": "atlas-3-eurovoc-alignment-portfolio-v2",
    }
)
FAST_SEE_ALSO_RELATION_POLICY = MappingProxyType(
    {
        "admission": "Require owl:deprecated, matching dct:isReplacedBy and rdfs:seeAlso, and a current FAST target.",
        "direction": "obsolete heading to authorized form via atlas:thesaurusUse",
        "refusal": "Navigation alone does not establish a replacement or equivalence.",
        "version": "atlas-3-fast-bulk-replacements-v1",
    }
)

_FAST_KEY = "fast-bulk-external-links-delta-2026-07-27"
_EUROVOC_HELD_COUNTS = {
    "gemet": 2_035,
    "mesh": 5,
    "agrovoc": 103,
    "gnd": 156,
    "rameau": 251,
    "umt": 15,
    "wikidata": 793,
}
_EUROVOC_KEYS = {
    pin.key: f"eurovoc-{pin.key}-alignment-{pin.version[:8]}"
    for pin in EUROVOC_ALIGNMENT_PINS
    if pin.key in _EUROVOC_HELD_COUNTS
}
BULK_REGISTRY_MAPPING_RELEASE_KEYS = frozenset({_FAST_KEY, *_EUROVOC_KEYS.values()})
BULK_REGISTRY_ALIGNMENT_ENDPOINT_RELEASE_KEYS = frozenset({FAST_SEE_ALSO_ENDPOINT_RELEASE_KEY})


def _source_capture_payload(
    pin: RegistryInputPin,
    *,
    retrieved_at: str,
    source_version_note: str,
) -> dict[str, object]:
    """Render the ``sourceCapture`` metadata block for one verified input pin."""

    return {
        "byteLength": pin.byte_length,
        "retrievedAt": retrieved_at,
        "sha256": pin.sha256,
        "sourceUrl": pin.source_iri,
        "sourceVersionNote": source_version_note,
    }


def _input_set_digest(inputs: tuple[RegistryInputPin, ...], roles: frozenset[str]) -> str:
    """Digest the identity fields of every input pin whose role is in ``roles``."""

    return canonical_digest(
        [
            {
                "byteLength": pin.byte_length,
                "role": pin.role,
                "sha256": pin.sha256,
                "sourceIri": pin.source_iri,
            }
            for pin in inputs
            if pin.role in roles
        ]
    )


def _claim_predicate_counts(claims: Collection[tuple[str, str, str]]) -> dict[str, int]:
    """Count claims per predicate IRI, sorted by predicate."""

    counts: dict[str, int] = {}
    for _subject, predicate, _object in claims:
        counts[predicate] = counts.get(predicate, 0) + 1
    return dict(sorted(counts.items()))


def _fast_bulk_input(source_root: Path) -> RegistryInputPin:
    """Pin the OCLC FAST bulk external-links capture by its frozen digest and length."""

    return RegistryInputPin(
        path=Path(source_root) / fast_bulk.FAST_EXTERNAL_LINKS_FILENAME,
        logical_path=f"refspec/output/registry-real-data-sources/{fast_bulk.FAST_EXTERNAL_LINKS_FILENAME}",
        sha256=fast_bulk.FAST_EXTERNAL_LINKS_SHA256,
        byte_length=fast_bulk.FAST_EXTERNAL_LINKS_BYTE_LENGTH,
        source_iri=fast_bulk.FAST_EXTERNAL_LINKS_SOURCE_URL,
        role="publisherBulkExternalLinks",
    )


def _lcsh_endpoint_input(source_root: Path) -> RegistryInputPin:
    """Pin the EuroVoc--LCSH capture whose concept IRIs select the held LCSH endpoints."""

    return RegistryInputPin(
        path=Path(source_root) / EUROVOC_LCSH_ALIGNMENT_FILENAME,
        logical_path=f"refspec/output/registry-real-data-sources/{EUROVOC_LCSH_ALIGNMENT_FILENAME}",
        sha256=EUROVOC_LCSH_ALIGNMENT_SHA256,
        byte_length=EUROVOC_LCSH_ALIGNMENT_BYTE_LENGTH,
        source_iri=EUROVOC_LCSH_ALIGNMENT_URL,
        role="publisherEndpointSelection",
    )


def _current_fast_lcsh_claims(
    fast_release: RegistryRelease,
    target_iris: frozenset[str],
) -> tuple[set[tuple[str, str, str]], list[tuple[str, str]], set[str]]:
    """Collect current FAST-to-LCSH claims within ``target_iris``, refusing a predicate this module does not adopt."""

    claims: set[tuple[str, str, str]] = set()
    exact = []
    subjects = set()
    for resource in fast_release.resources:
        subjects.add(resource.iri)
        raw_links = resource.native_payload["lcshLinks"]
        if not isinstance(raw_links, list):
            raise TypeError(f"FAST resource {resource.iri} has malformed LCSH links")
        for raw_link in raw_links:
            if not isinstance(raw_link, Mapping):
                raise TypeError(f"FAST resource {resource.iri} has a malformed LCSH link")
            object_iri = raw_link.get("targetIri")
            publisher_predicate = raw_link.get("publisherPredicateIri")
            if not isinstance(object_iri, str) or not isinstance(publisher_predicate, str):
                raise TypeError(f"FAST resource {resource.iri} has a malformed LCSH link")
            if publisher_predicate == FAST_SCHEMA_SAME_AS:
                exact.append((resource.iri, object_iri))
            if object_iri not in target_iris:
                continue
            if publisher_predicate == FAST_SCHEMA_SAME_AS:
                predicate_iri = str(SKOS.exactMatch)
            elif publisher_predicate == FAST_SKOS_RELATED_MATCH:
                predicate_iri = str(SKOS.relatedMatch)
            else:
                raise ValueError(f"FAST resource {resource.iri} has unsupported LCSH predicate {publisher_predicate}")
            claims.add((resource.iri, predicate_iri, object_iri))
    return claims, exact, subjects


def _fast_bulk_evidence(
    link: fast_bulk.OclcFastExternalLink,
    *,
    mapping_predicate: str,
    source_pin: RegistryInputPin,
    resolution: tuple[str, str | None] | None = None,
) -> RegistryMappingEvidence:
    """Evidence for one bulk FAST link, recording the operator adoption on ``schema:sameAs`` rows."""

    target, method = resolution or (link.object_iri, None)
    if (target != link.object_iri) != bool(method):
        raise ValueError("FAST endpoint changes require an explicit resolution rule")
    if (link.predicate_iri, mapping_predicate) not in {
        (fast_bulk.SCHEMA_SAME_AS, str(SKOS.exactMatch)),
        (fast_bulk.SKOS_RELATED_MATCH, str(SKOS.relatedMatch)),
    }:
        raise ValueError("Unsupported FAST publisher predicate or adoption")
    native_payload: dict[str, object] = {
        "mappingTripleDigest": mapping_triple_digest(
            subject_iri=link.subject_iri,
            predicate_iri=mapping_predicate,
            object_iri=target,
        ),
        "objectIri": target,
        "predicateIri": mapping_predicate,
        "publisherClaim": {
            "nativeStatement": link.native_statement,
            "objectIri": link.object_iri,
            "predicateIri": link.predicate_iri,
            "sourceEncoding": "ntriples",
            "sourceRecordDigest": link.source_record_digest,
            "subjectIri": link.subject_iri,
        },
        "subjectIri": link.subject_iri,
    }
    if method:
        native_payload["endpointResolution"] = _resolution(
            link.object_iri,
            target,
            method,
            predicate_changed=link.predicate_iri != mapping_predicate,
        )
    if link.predicate_iri == fast_bulk.SCHEMA_SAME_AS:
        native_payload["operatorAdoption"] = {
            "adoptedBy": FAST_LCSH_ADOPTION_REVIEWER_IRI,
            "fromPredicateIri": fast_bulk.SCHEMA_SAME_AS,
            "toPredicateIri": str(SKOS.exactMatch),
        }
        review_warrant = "operatorAdoption"
        reviewer_iri = FAST_LCSH_ADOPTION_REVIEWER_IRI
    else:
        review_warrant = "publisherAssertion"
        reviewer_iri = FAST_LCSH_PUBLISHER_ASSERTION_REVIEWER_IRI
    return RegistryMappingEvidence(
        source_locator=f"{source_pin.source_iri}#{fast_bulk.FAST_EXTERNAL_LINKS_MEMBER}-line-{link.line_number}",
        source_digest=source_pin.sha256,
        native_payload=native_payload,
        review_warrant=review_warrant,
        reviewer_iri=reviewer_iri,
        attested_at=FAST_BULK_MAPPING_DECIDED_AT,
    )


def _held_umthes_iris(source_root: Path) -> frozenset[str]:
    capture = umthes.load_umthes_content_capture(source_root / umthes.UMTHES_CAPTURE_FILENAME)
    return frozenset(record.concept_iri for record in capture.records)


def _gemet_exact_pairs(rows: Sequence[gemet.GemetAlignment], held_umthes: Collection[str]) -> list[tuple[str, str]]:
    pairs = []
    for row in rows:
        if row.predicate_iri != str(SKOS.exactMatch):
            continue
        target = row.object_iri
        if row.target_system == "umthes":
            target = umthes.current_iri_for_legacy(target)
            if target not in held_umthes:
                continue
        pairs.append((row.subject_iri, target))
    return pairs


def _fast_s46_refusals(
    claims: Collection[tuple[str, str, str]],
    exact: Sequence[tuple[str, str]],
) -> frozenset[tuple[str, str]]:
    """Consider both orientations and every exact path, never a closeMatch path."""
    adopted = [(s, o) for s, p, o in claims if p == str(SKOS.exactMatch)]
    related = [(s, o) for s, p, o in claims if p == str(SKOS.relatedMatch)]
    return frozenset(_fast_lcsh_s46_conflicts([*exact, *adopted], related))


def load_fast_bulk_external_links_delta_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryMappingRelease:
    """Resolve S46 against the same EuroVoc claims used by the group loader."""
    return _fast_delta(Path(source_root), load_eurovoc_portfolio_mapping_releases(source_root))


def _fast_delta(source_root: Path, eurovoc: Sequence[RegistryMappingRelease]) -> RegistryMappingRelease:
    """Reconcile the LCSH delta separately from the five other held target vocabularies."""

    source_root = Path(source_root)
    fast_release = load_fast_topical_release(source_root)
    fast_release.verify_inputs()
    endpoint_pin = _lcsh_endpoint_input(source_root)
    endpoint_pin.verify()
    alignment = parse_eurovoc_lcsh_alignment_file(endpoint_pin.path)
    target_iris = alignment.lcsh_concept_iris
    current_claims, exact, held_subjects = _current_fast_lcsh_claims(fast_release, target_iris)
    if len(current_claims) != FAST_BULK_EXPECTED_CURRENT_COUNT:
        raise ValueError(
            f"current FAST held-endpoint mapping count differs: expected {FAST_BULK_EXPECTED_CURRENT_COUNT}, "
            f"observed {len(current_claims)}"
        )

    bulk_pin = _fast_bulk_input(source_root)
    targets, lc_exact = lc_target_index(source_root)
    # Filter in publisher spelling during the existing verified scan. Resolve
    # again against the target vocabulary before constructing any assertion.
    selected = set(target_iris)
    for key, iris in targets.items():
        selected.update(iris)
        for prefix, replacement, _ in _ENDPOINT_ALIASES.get(key, ()):
            selected.update(prefix + iri.removeprefix(replacement) for iri in iris if iri.startswith(replacement))
    capture = fast_bulk.parse_oclc_fast_external_links_file(
        bulk_pin.path,
        retained_target_iris=selected,
        retained_predicate_iris={fast_bulk.SCHEMA_SAME_AS, fast_bulk.SKOS_RELATED_MATCH},
    )
    links_by_claim = {}
    bulk_claims = set()
    external_claims = set()
    inactive = 0
    for link in capture.retained_links:
        key = "rameau" if link.target_vocabulary == "bnf-rameau" else link.target_vocabulary
        if link.subject_iri not in held_subjects:
            inactive += key != "lcsh"
            continue
        if key == "lcsh":
            resolution = (link.object_iri, None)
            target_release = LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI
        else:
            resolution = _resolve_endpoint(key, link.object_iri, targets[key])
            if resolution is None:
                raise ValueError(f"FAST target selection differs from resolution: {link.object_iri}")
            target_release = LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS[key]
        predicate = str(SKOS.exactMatch) if link.predicate_iri == fast_bulk.SCHEMA_SAME_AS else str(SKOS.relatedMatch)
        claim = (link.subject_iri, predicate, resolution[0])
        if claim in links_by_claim:
            raise ValueError(f"FAST endpoint resolution collapsed multiple publisher claims: {claim}")
        links_by_claim[claim] = (link, resolution, target_release)
        (bulk_claims if key == "lcsh" else external_claims).add(claim)
    if (len(external_claims), inactive) != (96_297, 90):
        raise ValueError(
            f"FAST external endpoint selection drifted: {len(external_claims)} active, {inactive} inactive"
        )
    overlap = bulk_claims & current_claims
    bulk_only = bulk_claims - current_claims
    current_only = current_claims - bulk_claims
    observed_shape = (
        len(bulk_claims),
        len(overlap),
        len(bulk_only),
        len(current_only),
    )
    expected_shape = (
        FAST_BULK_EXPECTED_HELD_COUNT,
        FAST_BULK_EXPECTED_OVERLAP_COUNT,
        FAST_BULK_EXPECTED_DELTA_COUNT,
        FAST_BULK_EXPECTED_CURRENT_ONLY_COUNT,
    )
    if observed_shape != expected_shape or bulk_only != set(FAST_BULK_DELTA_CLAIMS):
        raise ValueError(
            "FAST bulk/current reconciliation drifted: "
            f"expected={expected_shape!r}, observed={observed_shape!r}, "
            f"deltaMatchesFrozenSet={bulk_only == set(FAST_BULK_DELTA_CLAIMS)}"
        )
    reconciliation_predicate_counts = {
        "bulkHeldEndpointPredicateCounts": _claim_predicate_counts(bulk_claims),
        "bulkOnlyDeltaPredicateCounts": _claim_predicate_counts(bulk_only),
        "currentOnlyPredicateCounts": _claim_predicate_counts(current_only),
        "currentPredicateCounts": _claim_predicate_counts(current_claims),
        "overlapPredicateCounts": _claim_predicate_counts(overlap),
    }
    expected_reconciliation_predicate_counts = {
        "bulkHeldEndpointPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_778,
        },
        "bulkOnlyDeltaPredicateCounts": {str(SKOS.relatedMatch): 9},
        "currentOnlyPredicateCounts": {str(SKOS.relatedMatch): 12},
        "currentPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_781,
        },
        "overlapPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_769,
        },
    }
    if reconciliation_predicate_counts != expected_reconciliation_predicate_counts:
        raise ValueError(
            "FAST bulk/current reconciliation predicate mix drifted: "
            f"expected={expected_reconciliation_predicate_counts!r}, "
            f"observed={reconciliation_predicate_counts!r}"
        )

    # REF-040: a local FAST-only intersection misses multi-hop paths via
    # EuroVoc, MeSH, GEMET and LC. Candidate exact links are conservative:
    # require the same refusal set measured against the admitted Atlas graph.
    exact.extend(lc_exact)
    exact.extend(
        (m.subject, m.object) for release in eurovoc for m in release.mappings if m.predicate == str(SKOS.exactMatch)
    )
    for rows in (
        alignment.mappings,
        mesh_lcsh.load_lcsh_mesh_mapping(source_root / mesh_lcsh.LCSH_MESH_MAPPING_FILENAME).mappings,
    ):
        exact.extend((row.subject_iri, row.object_iri) for row in rows if row.predicate_iri == str(SKOS.exactMatch))
    # Join GEMET and EuroVoc through the same current, held UMTHES identifiers.
    gemet_capture = gemet.load_gemet_alignments(source_root / gemet.GEMET_ALIGNMENT_FILENAME)
    exact.extend(_gemet_exact_pairs(gemet_capture.mappings, _held_umthes_iris(source_root)))
    candidates = external_claims | bulk_only
    refusals = _fast_s46_refusals(candidates, exact)
    refusal_digest = canonical_digest(sorted(refusals))
    if (
        len(refusals) != 1_004
        or refusal_digest != "sha256:997d6346dd83414d3a44ed94141d485be4ff8ff9136205c1d32e94fa487736a5"
    ):
        raise ValueError(f"FAST S46 refusal set drifted: {len(refusals)} {refusal_digest}")
    mappings = []
    for subject, predicate, target in sorted(candidates):
        if predicate == str(SKOS.relatedMatch) and (subject, target) in refusals:
            continue
        link, resolution, target_release = links_by_claim[subject, predicate, target]
        mappings.append(
            RegistryMapping(
                subject=subject,
                predicate=predicate,
                object=target,
                subject_atlas_release_iri=fast_release.atlas_release_iri,
                object_atlas_release_iri=target_release,
                asserted_at=FAST_BULK_MAPPING_DECIDED_AT,
                evidence=(
                    _fast_bulk_evidence(
                        link,
                        mapping_predicate=predicate,
                        source_pin=bulk_pin,
                        resolution=resolution,
                    ),
                ),
            )
        )
    predicate_counts = Counter(m.predicate for m in mappings)
    return RegistryMappingRelease(
        key=_FAST_KEY,
        resource_id="fast-bulk-external-links-delta",
        source_module="refspec.registry.oclc_fast_external_links",
        ring="subject",
        scope="captureSubset",
        issued="2026-07-27",
        source_release_iri=(
            "urn:ref:registry-mapping-release:fast-bulk-external-links-delta:" + bulk_pin.sha256.removeprefix("sha256:")
        ),
        source_release_digest=bulk_pin.sha256,
        # The bulk archive proves every emitted assertion. Current FAST and
        # the selected LCSH release are endpoint dependencies, which the
        # construction seed derives from the mapping endpoints.
        inputs=(bulk_pin,),
        mappings=tuple(mappings),
        editorial_policy=FAST_BULK_MAPPING_POLICY,
        metadata={
            "assertionComposition": {
                "adoptedSameAs": {
                    "assertionCount": predicate_counts[str(SKOS.exactMatch)],
                    "evidenceWarrant": "operatorAdoption",
                    "predicateIri": str(SKOS.exactMatch),
                },
                "publisherVerbatimRelatedMatch": {
                    "assertionCount": predicate_counts[str(SKOS.relatedMatch)],
                    "evidenceWarrant": "publisherAssertion",
                    "predicateIri": str(SKOS.relatedMatch),
                    "promotion": "none",
                },
            },
            "bulkCapture": {
                "assertionCount": capture.assertion_count,
                "distinctSubjectCount": capture.distinct_subject_count,
                "predicateCounts": capture.predicate_counts,
                "refusedPredicateCounts": capture.refused_predicate_counts,
                "targetPredicateCounts": capture.target_predicate_counts,
            },
            "externalEndpointAccounting": {
                "heldTargetCount": len(external_claims) + inactive,
                "inactiveSubjectCount": inactive,
                "emittedAssertionCount": len(mappings) - len(bulk_only),
                "skosS46RefusalCount": len(refusals),
                "skosS46RefusalDigest": refusal_digest,
                "targetReleaseCounts": dict(
                    sorted(
                        Counter(
                            m.object_atlas_release_iri
                            for m in mappings
                            if m.object_atlas_release_iri != LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI
                        ).items()
                    )
                ),
            },
            "endpointAccountingScope": "FAST-to-LCSH reconciliation",
            "endpointAccounting": {
                "bothEndpointsHeldUniqueAssertionCount": FAST_BULK_EXPECTED_HELD_COUNT,
                "externalObjectStatementCount": 714_716,
                "externalSubjectStatementCount": 14_017,
                "heldObjectStatementCount": 65_653,
                "heldObjectUniqueAssertionCount": 65_652,
                "heldSubjectStatementCount": 766_352,
                "selectedExternalSubjectStatementCount": (FAST_BULK_EXPECTED_SELECTED_EXTERNAL_SUBJECT_STATEMENT_COUNT),
                "selectedExternalSubjectUniqueAssertionCount": (
                    FAST_BULK_EXPECTED_SELECTED_EXTERNAL_SUBJECT_UNIQUE_COUNT
                ),
            },
            "licenseOrRights": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_URL,
            "licenseStatement": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_ARCHIVE_STATEMENT,
            "licenseTitle": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_TITLE,
            "licenseUrl": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_URL,
            "licensingIsAdmissionGate": False,
            "reconciliation": {
                "bulkHeldEndpointCount": len(bulk_claims),
                "bulkOnlyDeltaCount": len(bulk_only),
                "choice": "emitBulkOnlyDelta",
                "currentMarcDerivedCount": len(current_claims),
                "currentOnlyCount": len(current_only),
                "evidence": (
                    "The October 2024 bulk snapshot does not strictly contain the current MARC-derived scope: "
                    "nine held-endpoint claims occur only in bulk and 12 occur only after later changes."
                ),
                "overlapCount": len(overlap),
                "overlapEmitted": False,
                **reconciliation_predicate_counts,
                "supersedesCurrentScope": False,
            },
            "retrievalPrecision": "dateOnly",
            "retrievedAt": fast_bulk.FAST_EXTERNAL_LINKS_RETRIEVED_AT,
            "sourceCapture": _source_capture_payload(
                bulk_pin,
                retrieved_at=fast_bulk.FAST_EXTERNAL_LINKS_RETRIEVED_AT,
                source_version_note=(
                    "OCLC publishes this rolling URL without a versioned path; "
                    "the digest and byte length pin this capture."
                ),
            ),
            "sourceHasVersionedUrl": fast_bulk.FAST_EXTERNAL_LINKS_HAS_VERSIONED_URL,
            "sourceIdentifierCount": 0,
            "sourceUrlDriftRule": (
                "OCLC publishes a rolling URL; the digest and byte length identify this captured file"
            ),
        },
    )


def _replacement_relations(
    records: Mapping[str, fast_bulk.OclcFastEndpointRecord],
    links: Sequence[fast_bulk.OclcFastExternalLink],
    active: Collection[str],
) -> tuple[RegistryRelation, ...]:
    """A seeAlso link is only corroboration. The replacement assertion supplies the meaning."""
    navigation = {
        (link.subject_iri, link.object_iri): link for link in links if link.predicate_iri == fast_bulk.RDFS_SEE_ALSO
    }
    return tuple(
        RegistryRelation(
            subject=record.iri,
            predicate=ATLAS_THESAURUS_USE,
            object=claim.object_iri,
            source_payload={
                "nativeStatement": claim.native_statement,
                "sourceRecordDigest": claim.source_record_digest,
                "lineNumber": claim.line_number,
                "publisherPredicateIri": claim.predicate_iri,
                "targetIri": claim.object_iri,
                "seeAlsoLineNumber": corroboration.line_number,
                "seeAlsoDigest": corroboration.source_record_digest,
            },
        )
        for record in records.values()
        if record.deprecated and record.iri not in active
        for claim in record.replacements
        if claim.predicate_iri == fast_bulk.DCT_IS_REPLACED_BY
        and claim.subject_iri == record.iri
        and claim.object_iri in active
        if (corroboration := navigation.get((record.iri, claim.object_iri))) is not None
    )


def _fast_bulk_see_also_assets(
    source_root: Path,
) -> RegistryRelease:
    """Keep endpoint content and link obsolete FAST headings to their current replacements."""

    source_root = Path(source_root)
    bulk_pin = _fast_bulk_input(source_root)
    fast_release = load_fast_topical_release(source_root)
    fast_release.verify_inputs()
    active_iris = frozenset(resource.iri for resource in fast_release.resources)
    capture = fast_bulk.parse_oclc_fast_external_links_file(
        bulk_pin.path,
        retained_predicate_iris={fast_bulk.RDFS_SEE_ALSO},
    )
    internal_links = tuple(link for link in capture.retained_links if link.target_vocabulary == "fast")
    wikipedia_links = tuple(link for link in capture.retained_links if link.target_vocabulary == "wikipedia")
    if (
        len(internal_links) != FAST_SEE_ALSO_INTERNAL_ASSERTION_COUNT
        or len(wikipedia_links) != FAST_SEE_ALSO_WIKIPEDIA_ASSERTION_COUNT
    ):
        raise ValueError("FAST seeAlso target partition drifted")
    requested_iris = frozenset(
        endpoint
        for link in internal_links
        for endpoint in (link.subject_iri, link.object_iri)
        if endpoint not in active_iris
    )
    endpoint_records, missing_iris = fast_bulk.capture_oclc_fast_endpoint_records(
        bulk_pin.path,
        endpoint_iris=requested_iris,
    )
    if (
        len(endpoint_records) != FAST_SEE_ALSO_ENDPOINT_COUNT
        or len(missing_iris) != FAST_SEE_ALSO_MISSING_ENDPOINT_COUNT
        or any(record.publisher_language_tag is not None for record in endpoint_records.values())
    ):
        raise ValueError("FAST seeAlso endpoint content shape drifted")
    relations = _replacement_relations(endpoint_records, internal_links, active_iris)
    if len(relations) != FAST_SEE_ALSO_EMITTED_ASSERTION_COUNT:
        raise ValueError("FAST current replacement count drifted")
    # Native relation evidence is the subject's source record in the writer.
    by_subject: dict[str, list[Mapping[str, object]]] = {}
    for relation in relations:
        by_subject.setdefault(relation.subject, []).append(relation.source_payload)
    endpoint_resources = tuple(
        RegistryResource(
            iri=record.iri,
            labels=(
                RegistryLabel(
                    value=record.label,
                    role="preferred",
                    source_path=(f"{fast_bulk.FAST_EXTERNAL_LINKS_MEMBER}-line-{record.label_line_number}"),
                    language=record.language,
                ),
            ),
            native_payload={
                "deprecated": record.deprecated,
                "authorizedReplacements": by_subject.get(record.iri, []),
                "label": {
                    "languageDeterminedBy": record.language_determined_by,
                    "lineNumber": record.label_line_number,
                    "nativeStatement": record.label_native_statement,
                    "publisherPredicateIri": str(SKOS.prefLabel),
                    "sourceRecordDigest": record.label_statement_digest,
                    "value": record.label,
                },
                "languageDeterminedBy": record.language_determined_by,
                "publisherLanguageTagPresent": False,
            },
            source_locator=(
                f"{bulk_pin.source_iri}#{fast_bulk.FAST_EXTERNAL_LINKS_MEMBER}-line-{record.label_line_number}"
            ),
            source_digest=(
                canonical_digest([record.label_statement_digest, by_subject[record.iri]])
                if record.iri in by_subject
                else record.label_statement_digest
            ),
            status=("deprecatedAlignmentEndpoint" if record.deprecated else "alignmentEndpoint"),
        )
        for record in endpoint_records.values()
    )
    held_iris = active_iris | frozenset(endpoint_records)
    content_backed_links = tuple(
        link for link in internal_links if link.subject_iri in held_iris and link.object_iri in held_iris
    )
    if len(content_backed_links) != FAST_SEE_ALSO_CONTENT_BACKED_ASSERTION_COUNT:
        raise ValueError("FAST seeAlso content-backed assertion count drifted")
    omitted_internal = len(internal_links) - len(content_backed_links)
    if omitted_internal != FAST_SEE_ALSO_MISSING_ENDPOINT_ASSERTION_COUNT:
        raise ValueError("FAST seeAlso missing-endpoint assertion count drifted")
    endpoint_inputs = (bulk_pin, *fast_release.inputs)
    return RegistryRelease(
        key=FAST_SEE_ALSO_ENDPOINT_RELEASE_KEY,
        resource_id="fast-bulk-see-also-endpoints",
        source_module="refspec.registry.oclc_fast_external_links",
        profile="conceptScheme",
        ring="subject",
        scope="captureSubset",
        issued="2026-07-27",
        source_release_iri=(
            "urn:ref:source-release:fast-topical:bulk-see-also-endpoints:" + bulk_pin.sha256.removeprefix("sha256:")
        ),
        source_release_digest=_input_set_digest(
            endpoint_inputs,
            frozenset(pin.role for pin in endpoint_inputs),
        ),
        atlas_release_iri=FAST_SEE_ALSO_ENDPOINT_ATLAS_RELEASE_IRI,
        scheme_iri="urn:ref:atlas-resource-scheme:fast-bulk-see-also-endpoints",
        inputs=endpoint_inputs,
        resources=endpoint_resources,
        relations=relations,
        metadata={
            "assertionComposition": {
                "publisherSeeAlso": {
                    "contentBackedAssertionCount": len(content_backed_links),
                    "emittedAssertionCount": 0,
                    "predicateIri": fast_bulk.RDFS_SEE_ALSO,
                    "semanticDisposition": "navigation corroborates the replacement claim",
                },
                "publisherReplacement": {
                    "emittedAssertionCount": len(relations),
                    "predicateIri": fast_bulk.DCT_IS_REPLACED_BY,
                    "normalizedPredicateIri": ATLAS_THESAURUS_USE,
                    "subjectCount": len(by_subject),
                    "inactiveTargetCount": len(content_backed_links) - len(relations),
                },
            },
            "bulkCapture": {
                "assertionCount": capture.assertion_count,
                "predicateCounts": capture.predicate_counts,
                "refusedPredicateCounts": capture.refused_predicate_counts,
            },
            "completePublisherRelease": False,
            "deprecatedEndpointCount": sum(record.deprecated for record in endpoint_records.values()),
            "endpointOwnershipPreference": "publisherOwnedVocabulary",
            "endpointAccounting": {
                "capturedFastSeeAlsoCount": len(internal_links),
                "capturedWikipediaSeeAlsoCount": len(wikipedia_links),
                "contentBackedFastSeeAlsoCount": len(content_backed_links),
                "contentfulCapturedEndpointCount": len(endpoint_records),
                "emittedAssertionCount": len(relations),
                "missingFastEndpointAssertionCount": omitted_internal,
                "missingFastEndpointCount": len(missing_iris),
                "wikipediaAssertionDisposition": "omitted because no target publisher content is captured",
            },
            "languageDeterminationRule": "authorityConvention:fast-topical-labels-are-English",
            "licenseStatement": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_ARCHIVE_STATEMENT,
            "licenseTitle": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_TITLE,
            "licenseUrl": fast_bulk.FAST_EXTERNAL_LINKS_LICENSE_URL,
            "licensingIsAdmissionGate": False,
            "mappingEndpointSubset": True,
            "missingEndpointCount": len(missing_iris),
            "missingEndpointIris": sorted(missing_iris),
            "missingEndpointReason": "pinned OCLC bulk file supplies no prefLabel; no stub emitted",
            "nonTopicalSeeAlsoDisposition": "two license-document statements counted and not treated as FAST relations",
            "owlSameAsDisposition": "two assertions refused because owl:sameAs merges identity",
            "publisherLanguageTagPresent": False,
            "resourceCount": len(endpoint_resources),
            "relationPolicy": dict(FAST_SEE_ALSO_RELATION_POLICY),
            "representation": "FAST endpoint content and direct authorized replacements",
            "sourceCapture": _source_capture_payload(
                bulk_pin,
                retrieved_at=fast_bulk.FAST_EXTERNAL_LINKS_RETRIEVED_AT,
                source_version_note="rolling URL pinned by exact digest and byte length",
            ),
            "sourceIdentifierCount": 0,
            "skosS27ConflictList": {
                "canonicalItemShape": {"leftIri": "IRI", "rightIri": "IRI"},
                "count": FAST_SEE_ALSO_S27_CONFLICT_PAIR_COUNT,
                "digest": FAST_SEE_ALSO_S27_CONFLICT_PAIR_DIGEST,
            },
        },
    )


def load_fast_bulk_see_also_endpoint_release(
    source_root: Path = DEFAULT_SOURCE_ROOT,
) -> RegistryRelease:
    """Load the FAST see-also endpoint release over the default or given source root."""

    return _fast_bulk_see_also_assets(Path(source_root))


def _eurovoc_input(source_root: Path, pin: EuroVocAlignmentPin) -> RegistryInputPin:
    """Pin one EuroVoc alignment distribution from its portfolio pin."""

    return RegistryInputPin(
        path=Path(source_root) / pin.filename,
        logical_path=f"refspec/output/registry-real-data-sources/{pin.filename}",
        sha256=pin.expected_sha256,
        byte_length=pin.expected_byte_length,
        source_iri=pin.source_url,
        role="publisherAlignment",
    )


def _subject_release_map(source_root: Path) -> dict[str, str]:
    """Map every EuroVoc concept IRI to the Atlas release IRI carrying it."""

    return {
        resource.iri: release.atlas_release_iri
        for release in load_eurovoc_4_24_releases(source_root)
        for resource in release.resources
    }


# Prefixes are vocabulary-specific. Never infer equivalence from a shared
# suffix, arbitrary host replacement, or a live redirect.
_HTTPS_REDIRECT = "publisherIdentifierHttpToHttpsRedirect"
_STABLE_ID = "publisherNamespaceMigrationByStableLocalIdentifier"
_ENDPOINT_ALIASES = {
    "mesh": ((MESH_HTTP_IRI_PREFIX, MESH_HTTPS_IRI_PREFIX, _HTTPS_REDIRECT),),
    "gnd": (("http://d-nb.info/gnd/", "https://d-nb.info/gnd/", _HTTPS_REDIRECT),),
    "nalt": (("http://lod.nal.usda.gov/nalt/", "https://lod.nal.usda.gov/nalt/", _HTTPS_REDIRECT),),
    "wikidata": (("https://www.wikidata.org/entity/", "http://www.wikidata.org/entity/", _STABLE_ID),),
    "rameau": (
        ("http://catalogue.bnf.fr/ark:/12148/", "http://data.bnf.fr/ark:/12148/", _STABLE_ID),
        ("https://catalogue.bnf.fr/ark:/12148/", "http://data.bnf.fr/ark:/12148/", _STABLE_ID),
    ),
    "umt": (
        (
            umthes.UMTHES_LEGACY_PREFIX,
            umthes.UMTHES_CURRENT_PREFIX,
            _STABLE_ID,
        ),
        ("http://sns.uba.de/umthes/", umthes.UMTHES_CURRENT_PREFIX, _HTTPS_REDIRECT),
    ),
}


def _resolve_endpoint(
    key: str,
    iri: str,
    held: Collection[str],
) -> tuple[str, str | None] | None:
    """Return the held IRI and, only for an alias, its recorded resolution rule."""
    if key != "mesh" and iri in held:
        return iri, None
    for prefix, replacement, method in _ENDPOINT_ALIASES.get(key, ()):
        if iri.startswith(prefix):
            candidate = replacement + iri.removeprefix(prefix)
            if candidate in held:
                return candidate, method
    return None


def _resolution(original: str, target: str, method: str, *, predicate_changed: bool = False) -> dict[str, object]:
    return {"fromObjectIri": original, "method": method, "predicateChanged": predicate_changed, "toObjectIri": target}


def _portfolio_accounting(
    portfolio: EuroVocAlignmentPortfolio,
    subject_releases: Mapping[str, str],
    held_target_iris_by_key: Mapping[str, Collection[str]],
) -> list[dict[str, object]]:
    """Per-alignment held/external endpoint counters for the portfolio metadata."""

    accounting: list[dict[str, object]] = []
    for alignment in portfolio.alignments:
        held_targets = held_target_iris_by_key.get(alignment.pin.key, ())
        held_target_count = both_held_count = 0
        for mapping in alignment.mappings:
            if _resolve_endpoint(alignment.pin.key, mapping.object_iri, held_targets):
                held_target_count += 1
                both_held_count += mapping.subject_iri in subject_releases
        accounting.append(
            {
                "assertionCount": len(alignment.mappings),
                "bothEndpointsHeldAssertionCount": both_held_count,
                "externalEndpointAssertionCount": len(alignment.mappings) - both_held_count,
                "externalEuroVocSubjectCount": sum(
                    mapping.subject_iri not in subject_releases for mapping in alignment.mappings
                ),
                "externalTargetAssertionCount": len(alignment.mappings) - held_target_count,
                "heldTargetAssertionCount": held_target_count,
                "key": alignment.pin.key,
                "nonEuroVocSourceAnomalyCount": alignment.non_eurovoc_mapping_count,
                "predicateCounts": alignment.predicate_counts,
                "retrievedAt": alignment.pin.retrieved_at,
                "sourceCapture": {
                    "byteLength": alignment.pin.expected_byte_length,
                    "retrievedAt": alignment.pin.retrieved_at,
                    "sha256": alignment.pin.expected_sha256,
                    "sourceUrl": alignment.pin.source_url,
                    "sourceVersionNote": "Versioned Cellar distribution URL.",
                },
                "version": alignment.pin.version,
            }
        )
    return accounting


def _eurovoc_evidence(
    mapping: EuroVocPortfolioMapping,
    *,
    emitted_object_iri: str,
    pin: EuroVocAlignmentPin,
    reviewer_iri: str,
    endpoint_resolution: Mapping[str, object] | None = None,
) -> RegistryMappingEvidence:
    """Evidence for one EuroVoc mapping, recording the published object IRI beside the emitted one."""

    native_payload: dict[str, object] = {
        "mappingTripleDigest": mapping_triple_digest(
            subject_iri=mapping.subject_iri,
            predicate_iri=mapping.predicate_iri,
            object_iri=emitted_object_iri,
        ),
        "objectIri": emitted_object_iri,
        "predicateIri": mapping.predicate_iri,
        "publisherClaim": {
            "objectIri": mapping.object_iri,
            "predicateIri": mapping.predicate_iri,
            "publisherAlignmentDigest": pin.expected_sha256,
            "publisherAlignmentRelease": pin.source_release_iri,
            "publisherAlignmentVersion": pin.version,
            "subjectIri": mapping.subject_iri,
        },
        "subjectIri": mapping.subject_iri,
    }
    if endpoint_resolution is not None:
        native_payload["endpointResolution"] = endpoint_resolution
    return RegistryMappingEvidence(
        source_locator=pin.source_url,
        source_digest=pin.expected_sha256,
        native_payload=native_payload,
        review_warrant="publisherAssertion",
        reviewer_iri=reviewer_iri,
        attested_at=f"{pin.issued}T00:00:00+00:00",
    )


def _common_eurovoc_metadata(
    portfolio: EuroVocAlignmentPortfolio,
    subject_releases: Mapping[str, str],
    held_target_iris_by_key: Mapping[str, Collection[str]],
) -> dict[str, object]:
    """The catalogue, reuse-basis, and portfolio-accounting block shared by all EuroVoc releases."""

    return {
        "catalogueAssertionCountIncludingLcsh": EXPECTED_COMPLETE_CATALOGUE_ASSERTION_COUNT,
        "catalogueExactMatchRatio": {"denominator": 10_000, "numerator": 9_375},
        "catalogueUrl": EUROVOC_ALIGNMENT_CATALOGUE_URL,
        "generalReuseBasis": EUROVOC_ALIGNMENT_GENERAL_REUSE_BASIS_URL,
        "licenseOrRights": EUROVOC_ALIGNMENT_LICENSE_STATEMENT,
        "licenseStatement": EUROVOC_ALIGNMENT_LICENSE_STATEMENT,
        "licensingIsAdmissionGate": False,
        "portfolioAssertionCountExcludingLcsh": EXPECTED_PORTFOLIO_ASSERTION_COUNT,
        "portfolioCapture": _portfolio_accounting(
            portfolio,
            subject_releases,
            held_target_iris_by_key,
        ),
        "portfolioFileCountExcludingLcsh": len(portfolio.alignments),
        "thirdPartyRightsExclusion": EUROVOC_ALIGNMENT_THIRD_PARTY_RIGHTS_EXCLUSION,
    }


def _eurovoc_release(
    source_root: Path,
    alignment: EuroVocAlignmentCapture,
    subject_releases: Mapping[str, str],
    held_objects: Collection[str],
    target_release: str,
    common: Mapping[str, object],
) -> RegistryMappingRelease:
    """Keep each file's own publisher version, issued date, digest and assertions."""
    pin = alignment.pin
    key = pin.key
    source = _eurovoc_input(source_root, pin)
    selected = [
        (row, *resolution)
        for row in alignment.mappings
        if row.subject_iri in subject_releases
        if (resolution := _resolve_endpoint(key, row.object_iri, held_objects)) is not None
    ]
    claims = {(row.subject_iri, row.predicate_iri, target) for row, target, _ in selected}
    if len(claims) != len(selected):
        raise ValueError(f"EuroVoc--{key} endpoint resolution collapsed multiple publisher claims")
    if len(selected) != _EUROVOC_HELD_COUNTS[key]:
        raise ValueError(f"EuroVoc--{key} held publisher count drifted: {len(selected)}")
    refusals = GEMET_EUROVOC_S46_REFUSALS["eurovoc"] if key == "gemet" else frozenset()
    if not refusals <= claims:
        raise ValueError("EuroVoc--GEMET frozen SKOS S46 refusal list drifted")
    mappings = tuple(
        RegistryMapping(
            subject=row.subject_iri,
            predicate=row.predicate_iri,
            object=target,
            subject_atlas_release_iri=subject_releases[row.subject_iri],
            object_atlas_release_iri=target_release,
            asserted_at=f"{pin.issued}T00:00:00+00:00",
            evidence=(
                _eurovoc_evidence(
                    row,
                    emitted_object_iri=target,
                    pin=pin,
                    reviewer_iri=EUROVOC_PUBLISHER_ATTESTOR_IRI,
                    endpoint_resolution=_resolution(row.object_iri, target, method) if method else None,
                ),
            ),
        )
        for row, target, method in selected
        if (row.subject_iri, row.predicate_iri, target) not in refusals
    )
    if key == "gemet" and len(mappings) != 1_998:
        raise ValueError("EuroVoc--GEMET emitted count drifted after SKOS S46 refusals")
    accounting = next(item for item in common["portfolioCapture"] if item["key"] == key)
    metadata = {
        **common,
        "assertionCounts": alignment.predicate_counts,
        "bothEndpointsHeldCount": len(selected),
        "emittedAssertionCount": len(mappings),
        "externalEuroVocSubjectCount": accounting["externalEuroVocSubjectCount"],
        "externalTargetCount": accounting["externalTargetAssertionCount"],
        "publisherAssertionCount": len(selected),
        "retrievedAt": pin.retrieved_at,
        "sourceCapture": accounting["sourceCapture"],
        "sourceHasVersionedUrl": True,
        "sourceIdentifierCount": 0,
        "totalPublisherAssertionCount": len(alignment.mappings),
    }
    if key == "mesh":
        metadata.update(
            {
                "heldTargetAfterHttpToHttpsResolutionCount": accounting["heldTargetAssertionCount"],
                "objectIriResolution": (
                    "The alignment uses NLM's http identifier spelling; the held MeSH descriptor release uses "
                    "the same publisher identifiers with https. Evidence retains each published http IRI."
                ),
                "unemittedHeldTargetWithExternalEuroVocSubjectCount": accounting["heldTargetAssertionCount"]
                - len(selected),
            }
        )
    if refusals:
        metadata.update(
            {
                "skosS46RefusalCount": len(refusals),
                "skosS46RefusedPublisherClaims": [
                    {"subjectIri": subject, "predicateIri": predicate, "objectIri": obj}
                    for subject, predicate, obj in sorted(refusals)
                ],
                "skosS46RefusalReason": (
                    "non-exact publisher claim conflicts with the combined GEMET/EuroVoc exactMatch component"
                ),
            }
        )
    return RegistryMappingRelease(
        key=_EUROVOC_KEYS[key],
        resource_id=f"eurovoc-{key}-alignment",
        source_module="refspec.registry.eurovoc_alignment_portfolio",
        ring="subject",
        scope="captureSubset",
        issued=pin.issued,
        source_release_iri=pin.source_release_iri,
        source_release_digest=pin.expected_sha256,
        inputs=(source,),
        mappings=mappings,
        editorial_policy=EUROVOC_PORTFOLIO_MAPPING_POLICY,
        metadata=metadata,
    )


def load_eurovoc_portfolio_mapping_releases(
    source_root: Path = DEFAULT_SOURCE_ROOT,
    *,
    only_keys: Collection[str] | None = None,
) -> tuple[RegistryMappingRelease, ...]:
    """Account for all 17 files, emitting only the seven with held endpoint pairs."""
    allowed = frozenset(_EUROVOC_KEYS.values())
    requested = normalize_only_keys(
        only_keys,
        allowed_keys=allowed,
        loader_name="load_eurovoc_portfolio_mapping_releases",
    )
    if not wants_group(requested, allowed):
        return ()
    source_root = Path(source_root)
    portfolio = load_eurovoc_alignment_portfolio(source_root)
    subjects = _subject_release_map(source_root)
    mesh = load_mesh_2026_release(source_root)
    if mesh.atlas_release_iri != MESH_ATLAS_RELEASE_IRI:
        raise ValueError("EuroVoc--MeSH target release IRI differs from its exact pin")
    lc_targets, _ = lc_target_index(source_root)
    targets = {
        **{key: lc_targets[key] for key in ("agrovoc", "gnd", "rameau", "wikidata")},
        "gemet": gemet_member_iris(source_root),
        "mesh": frozenset(resource.iri for resource in mesh.resources),
        "umt": _held_umthes_iris(source_root),
    }
    releases = {
        **LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS,
        "gemet": GEMET_ATLAS_RELEASE_IRI,
        "mesh": MESH_ATLAS_RELEASE_IRI,
        "umt": UMTHES_ENDPOINT_ATLAS_RELEASE_IRI,
    }
    common = _common_eurovoc_metadata(portfolio, subjects, targets)
    return tuple(
        _eurovoc_release(source_root, alignment, subjects, targets[key], releases[key], common)
        for alignment in portfolio.alignments
        if (key := alignment.pin.key) in targets and (requested is None or _EUROVOC_KEYS[key] in requested)
    )


def load_all_registry_bulk_mapping_releases(
    source_root: Path = DEFAULT_SOURCE_ROOT,
    *,
    only_keys: Collection[str] | None = None,
) -> tuple[RegistryMappingRelease, ...]:
    """Load selected mapping releases owned by this independent adapter group."""

    requested = normalize_only_keys(
        only_keys,
        allowed_keys=BULK_REGISTRY_MAPPING_RELEASE_KEYS,
        loader_name="load_all_registry_bulk_mapping_releases",
    )
    if not wants_group(requested, BULK_REGISTRY_MAPPING_RELEASE_KEYS):
        return ()
    need_fast = requested is None or _FAST_KEY in requested
    eurovoc = load_eurovoc_portfolio_mapping_releases(source_root, only_keys=None if need_fast else requested)
    loaded = [_fast_delta(Path(source_root), eurovoc)] if need_fast else []
    loaded.extend(release for release in eurovoc if requested is None or release.key in requested)
    expected = BULK_REGISTRY_MAPPING_RELEASE_KEYS if requested is None else requested
    observed = [release.key for release in loaded]
    if len(observed) != len(set(observed)) or set(observed) != set(expected):
        raise ValueError(
            "load_all_registry_bulk_mapping_releases topology differs: "
            f"expected={sorted(expected)!r}, observed={sorted(observed)!r}"
        )
    return tuple(loaded)


def load_all_registry_bulk_alignment_endpoint_releases(
    source_root: Path = DEFAULT_SOURCE_ROOT,
    *,
    only_keys: Collection[str] | None = None,
) -> tuple[RegistryRelease, ...]:
    """Load contentful FAST endpoints needed by bulk see-also assertions."""

    requested = normalize_only_keys(
        only_keys,
        allowed_keys=BULK_REGISTRY_ALIGNMENT_ENDPOINT_RELEASE_KEYS,
        loader_name="load_all_registry_bulk_alignment_endpoint_releases",
    )
    if not wants_group(requested, BULK_REGISTRY_ALIGNMENT_ENDPOINT_RELEASE_KEYS):
        return ()
    return (load_fast_bulk_see_also_endpoint_release(source_root),)


__all__ = [
    "BULK_REGISTRY_ALIGNMENT_ENDPOINT_RELEASE_KEYS",
    "BULK_REGISTRY_MAPPING_RELEASE_KEYS",
    "DEFAULT_SOURCE_ROOT",
    "EUROVOC_ATLAS_RELEASE_IRI",
    "EUROVOC_DOMAINS_ATLAS_RELEASE_IRI",
    "EUROVOC_GEMET_MAPPING_REVIEWER_IRI",
    "EUROVOC_MESH_MAPPING_REVIEWER_IRI",
    "EUROVOC_PUBLISHER_ATTESTOR_IRI",
    "FAST_BULK_DELTA_CLAIMS",
    "FAST_BULK_EXPECTED_CURRENT_COUNT",
    "FAST_BULK_EXPECTED_CURRENT_ONLY_COUNT",
    "FAST_BULK_EXPECTED_DELTA_COUNT",
    "FAST_BULK_EXPECTED_HELD_COUNT",
    "FAST_BULK_EXPECTED_OVERLAP_COUNT",
    "FAST_BULK_MAPPING_POLICY",
    "FAST_SEE_ALSO_CONTENT_BACKED_ASSERTION_COUNT",
    "FAST_SEE_ALSO_EMITTED_ASSERTION_COUNT",
    "FAST_SEE_ALSO_ENDPOINT_ATLAS_RELEASE_IRI",
    "FAST_SEE_ALSO_ENDPOINT_RELEASE_KEY",
    "FAST_SEE_ALSO_RELATION_POLICY",
    "FAST_SEE_ALSO_S27_CONFLICT_PAIR_COUNT",
    "FAST_SEE_ALSO_S27_CONFLICT_PAIR_DIGEST",
    "GEMET_ATLAS_RELEASE_IRI",
    "MESH_ATLAS_RELEASE_IRI",
    "load_all_registry_bulk_alignment_endpoint_releases",
    "load_all_registry_bulk_mapping_releases",
    "load_eurovoc_portfolio_mapping_releases",
    "load_fast_bulk_external_links_delta_release",
    "load_fast_bulk_see_also_endpoint_release",
]
