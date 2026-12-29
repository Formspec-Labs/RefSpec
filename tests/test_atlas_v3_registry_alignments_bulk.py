"""Atlas 3 tests for bulk FAST and EuroVoc publisher-alignment releases.

Pins the frozen FAST bulk-only delta, capture and endpoint accounting, warrant
handling, EuroVoc-GEMET/MeSH pair counts and refusal lists, and the three
population-refusal guards run over real cached sources.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from rdflib.namespace import SKOS

from conftest import missing_pinned_input
from refspec.atlas import v3_registry_alignments_bulk as adapters
from refspec.registry import eurovoc_alignment_portfolio as eurovoc
from refspec.registry import oclc_fast_external_links as fast

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = Path(os.environ.get("REFSPEC_REGISTRY_SOURCE_ROOT", adapters.DEFAULT_SOURCE_ROOT))
REQUIRED_SOURCES = (
    SOURCE_ROOT / fast.FAST_EXTERNAL_LINKS_FILENAME,
    *(SOURCE_ROOT / pin.filename for pin in eurovoc.EUROVOC_ALIGNMENT_PINS),
)
HAS_REAL_SOURCES = all(path.is_file() for path in REQUIRED_SOURCES)


def _generator_module():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        return importlib.import_module("generate_atlas_v3_full")
    finally:
        sys.path.remove(str(ROOT / "tools"))


def _validate_claim(generator, row, evidence):
    generator.ATLAS_VALIDATE._validate_mapping_claim_payload(
        evidence.native_payload,
        source_record=evidence.source_locator,
        mapping_subject=row.subject,
        mapping_predicate=row.predicate,
        mapping_object=row.object,
        attestor=evidence.reviewer_iri,
    )


@pytest.fixture(scope="module")
def releases():
    if not HAS_REAL_SOURCES:
        missing_pinned_input("pinned bulk mapping sources are not cached")
    loaded = adapters.load_all_registry_bulk_mapping_releases(SOURCE_ROOT)
    return {release.key: release for release in loaded}


@pytest.fixture(scope="module")
def see_also_endpoint():
    if not HAS_REAL_SOURCES:
        missing_pinned_input("pinned bulk mapping sources are not cached")
    return adapters.load_fast_bulk_see_also_endpoint_release(SOURCE_ROOT)


@pytest.mark.slow
def test_group_topology_is_one_fast_delta_and_seven_eurovoc_pairs(releases) -> None:
    """Pin the bulk release keys, their exact mapping counts, and subject/captureSubset scope."""

    assert set(releases) == adapters.BULK_REGISTRY_MAPPING_RELEASE_KEYS
    assert {key: len(release.mappings) for key, release in releases.items()} == {
        "eurovoc-gemet-alignment-20201218": 1_998,
        "eurovoc-mesh-alignment-20171215": 5,
        "fast-bulk-external-links-delta-2026-07-27": 95_302,
        "eurovoc-agrovoc-alignment-20181220": 103,
        "eurovoc-gnd-alignment-20181220": 156,
        "eurovoc-rameau-alignment-20181220": 251,
        "eurovoc-umt-alignment-20181220": 15,
        "eurovoc-wikidata-alignment-20260708": 793,
    }
    assert all(release.ring == "subject" for release in releases.values())
    assert all(release.scope == "captureSubset" for release in releases.values())


@pytest.mark.slow
def test_fast_lcsh_preserves_the_frozen_nonoverlapping_delta(releases) -> None:
    """Pin that only the 9 bulk-only relatedMatch claims are emitted, with full reconciliation accounting."""

    release = releases["fast-bulk-external-links-delta-2026-07-27"]
    lcsh = [
        row for row in release.mappings if row.object_atlas_release_iri == adapters.LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI
    ]
    triples = {(row.subject, row.predicate, row.object) for row in lcsh}

    assert triples == set(adapters.FAST_BULK_DELTA_CLAIMS)
    assert Counter(row.predicate for row in lcsh) == {
        str(SKOS.relatedMatch): 9,
    }
    assert release.metadata["reconciliation"] == {
        "bulkHeldEndpointCount": 64_461,
        "bulkHeldEndpointPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_778,
        },
        "bulkOnlyDeltaCount": 9,
        "bulkOnlyDeltaPredicateCounts": {str(SKOS.relatedMatch): 9},
        "choice": "emitBulkOnlyDelta",
        "currentMarcDerivedCount": 64_464,
        "currentOnlyCount": 12,
        "currentOnlyPredicateCounts": {str(SKOS.relatedMatch): 12},
        "currentPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_781,
        },
        "evidence": (
            "The October 2024 bulk snapshot does not strictly contain the current MARC-derived scope: "
            "nine held-endpoint claims occur only in bulk and 12 occur only after later changes."
        ),
        "overlapCount": 64_452,
        "overlapEmitted": False,
        "overlapPredicateCounts": {
            str(SKOS.exactMatch): 1_683,
            str(SKOS.relatedMatch): 62_769,
        },
        "supersedesCurrentScope": False,
    }


@pytest.mark.slow
def test_fast_bulk_release_records_complete_capture_refusals_and_endpoint_accounting(releases) -> None:
    """Pin bulk-capture predicate counts, the two refused predicates, and endpoint accounting."""

    metadata = releases["fast-bulk-external-links-delta-2026-07-27"].metadata

    assert metadata["bulkCapture"]["assertionCount"] == 935_540
    assert metadata["bulkCapture"]["predicateCounts"] == {
        fast.RDFS_SEE_ALSO: 155_171,
        fast.SCHEMA_SAME_AS: 311_890,
        fast.SKOS_RELATED_MATCH: 468_479,
    }
    assert metadata["bulkCapture"]["refusedPredicateCounts"] == {
        fast.RDFS_SEE_ALSO: 2,
        fast.OWL_SAME_AS: 2,
    }
    assert metadata["endpointAccounting"] == {
        "bothEndpointsHeldUniqueAssertionCount": 64_461,
        "externalObjectStatementCount": 714_716,
        "externalSubjectStatementCount": 14_017,
        "heldObjectStatementCount": 65_653,
        "heldObjectUniqueAssertionCount": 65_652,
        "heldSubjectStatementCount": 766_352,
        "selectedExternalSubjectStatementCount": 1_192,
        "selectedExternalSubjectUniqueAssertionCount": 1_191,
    }


@pytest.mark.slow
def test_fast_warrants_preserve_related_and_record_same_as_adoption(releases) -> None:
    """Pin publisherAssertion for relatedMatch and an explicit operatorAdoption for schema:sameAs to exactMatch."""

    release = releases["fast-bulk-external-links-delta-2026-07-27"]
    generator = _generator_module()
    generator._validate_registry_mapping_release_descriptors([release])
    assert Counter(row.predicate for row in release.mappings) == {
        str(SKOS.exactMatch): 50_876,
        str(SKOS.relatedMatch): 44_426,
    }
    for row in release.mappings:
        (evidence,) = row.evidence
        _validate_claim(generator, row, evidence)
        payload = evidence.native_payload
        claim = payload["publisherClaim"]
        assert payload["objectIri"] == row.object
        if claim["objectIri"] != row.object:
            assert payload["endpointResolution"]["fromObjectIri"] == claim["objectIri"]
            assert payload["endpointResolution"]["toObjectIri"] == row.object
            assert payload["endpointResolution"]["method"]
        else:
            assert "endpointResolution" not in payload
        if row.predicate == str(SKOS.exactMatch):
            assert evidence.review_warrant == "operatorAdoption"
            assert claim["predicateIri"] == fast.SCHEMA_SAME_AS
            assert payload["operatorAdoption"]["toPredicateIri"] == row.predicate
            continue
        assert evidence.review_warrant == "publisherAssertion"
        assert evidence.native_payload["publisherClaim"]["predicateIri"] == fast.SKOS_RELATED_MATCH
        assert evidence.native_payload["predicateIri"] == str(SKOS.relatedMatch)
        assert "operatorAdoption" not in evidence.native_payload

    fixture = ROOT / "tests" / "fixtures" / "oclc_fast_external_links" / "fast-external-links-mini.nt"
    link = fast.parse_oclc_fast_external_link_statement(
        fixture.read_bytes().splitlines(keepends=True)[0],
        line_number=1,
    )
    assert link is not None
    evidence = adapters._fast_bulk_evidence(
        link,
        mapping_predicate=str(SKOS.exactMatch),
        source_pin=adapters._fast_bulk_input(SOURCE_ROOT),
    )
    assert evidence.review_warrant == "operatorAdoption"
    assert evidence.native_payload["operatorAdoption"] == {
        "adoptedBy": adapters.FAST_LCSH_ADOPTION_REVIEWER_IRI,
        "fromPredicateIri": fast.SCHEMA_SAME_AS,
        "toPredicateIri": str(SKOS.exactMatch),
    }


@pytest.mark.slow
def test_fast_see_also_only_corroborates_deprecated_to_current_replacements(
    see_also_endpoint,
) -> None:
    """Navigation alone never licenses a replacement or an exact match."""

    assert len(see_also_endpoint.resources) == 45_929
    assert Counter(resource.status for resource in see_also_endpoint.resources) == {
        "deprecatedAlignmentEndpoint": 45_927,
        "alignmentEndpoint": 2,
    }
    assert see_also_endpoint.metadata["missingEndpointCount"] == 668
    assert all(
        resource.labels
        and resource.native_payload["publisherLanguageTagPresent"] is False
        and "publisherLanguageTag" not in resource.native_payload
        and "publisherLanguageTag" not in resource.native_payload["label"]
        for resource in see_also_endpoint.resources
    )
    assert len(see_also_endpoint.relations) == adapters.FAST_SEE_ALSO_EMITTED_ASSERTION_COUNT == 46_859
    old = {resource.iri: resource for resource in see_also_endpoint.resources}
    pairs = {(r.subject, r.object) for r in see_also_endpoint.relations}
    assert len(pairs) == 46_859
    assert len({s for s, _ in pairs}) == 45_382
    assert (fast.FAST_URI_PREFIX + "918422", fast.FAST_URI_PREFIX + "918421") in pairs
    assert (fast.FAST_URI_PREFIX + "918422", fast.FAST_URI_PREFIX + "1411635") not in pairs
    for relation in see_also_endpoint.relations:
        assert relation.predicate == "https://refspec.org/ns/atlas/v3#thesaurusUse"
        assert old[relation.subject].native_payload["deprecated"]
        assert relation.object not in old
        assert relation.source_payload in old[relation.subject].native_payload["authorizedReplacements"]
        assert relation.source_payload["seeAlsoLineNumber"] != relation.source_payload["lineNumber"]
        assert relation.source_payload["seeAlsoDigest"] != relation.source_payload["sourceRecordDigest"]
        assert relation.source_payload["nativeStatement"] == (
            f"<{relation.subject}> <{fast.DCT_IS_REPLACED_BY}> <{relation.object}> ."
        )
    assert see_also_endpoint.metadata["assertionComposition"]["publisherSeeAlso"] == {
        "contentBackedAssertionCount": 47_049,
        "emittedAssertionCount": 0,
        "predicateIri": fast.RDFS_SEE_ALSO,
        "semanticDisposition": "navigation corroborates the replacement claim",
    }
    assert see_also_endpoint.metadata["endpointAccounting"] == {
        "capturedFastSeeAlsoCount": 78_981,
        "capturedWikipediaSeeAlsoCount": 76_190,
        "contentBackedFastSeeAlsoCount": 47_049,
        "contentfulCapturedEndpointCount": 45_929,
        "emittedAssertionCount": 46_859,
        "missingFastEndpointAssertionCount": 31_932,
        "missingFastEndpointCount": 668,
        "wikipediaAssertionDisposition": "omitted because no target publisher content is captured",
    }
    assert see_also_endpoint.metadata["skosS27ConflictList"] == {
        "canonicalItemShape": {"leftIri": "IRI", "rightIri": "IRI"},
        "count": 0,
        "digest": adapters.FAST_SEE_ALSO_S27_CONFLICT_PAIR_DIGEST,
    }


@pytest.mark.slow
def test_fast_release_records_the_rolling_source_pin_and_license(releases) -> None:
    """Pin the rolling-source byte/digest pin, license metadata, and date-only retrieval precision."""

    metadata = releases["fast-bulk-external-links-delta-2026-07-27"].metadata
    assert metadata["licenseStatement"] == fast.FAST_EXTERNAL_LINKS_LICENSE_ARCHIVE_STATEMENT
    assert metadata["licenseUrl"] == fast.FAST_EXTERNAL_LINKS_LICENSE_URL
    assert metadata["licenseTitle"] == fast.FAST_EXTERNAL_LINKS_LICENSE_TITLE
    assert metadata["licensingIsAdmissionGate"] is False
    assert metadata["retrievalPrecision"] == "dateOnly"
    assert metadata["sourceHasVersionedUrl"] is False
    assert metadata["sourceCapture"] == {
        "byteLength": fast.FAST_EXTERNAL_LINKS_BYTE_LENGTH,
        "retrievedAt": fast.FAST_EXTERNAL_LINKS_RETRIEVED_AT,
        "sha256": fast.FAST_EXTERNAL_LINKS_SHA256,
        "sourceUrl": fast.FAST_EXTERNAL_LINKS_SOURCE_URL,
        "sourceVersionNote": (
            "OCLC publishes this rolling URL without a versioned path; the digest and byte length pin this capture."
        ),
    }


@pytest.mark.slow
def test_eurovoc_gemet_and_mesh_land_every_currently_held_pair(releases) -> None:
    """Pin GEMET and MeSH exact/close counts, their release-IRI pairs, and the 37 refused GEMET claims."""

    gemet = releases["eurovoc-gemet-alignment-20201218"]
    mesh = releases["eurovoc-mesh-alignment-20171215"]

    assert Counter(row.predicate for row in gemet.mappings) == {
        str(SKOS.closeMatch): 79,
        str(SKOS.exactMatch): 1_919,
    }
    assert Counter(row.predicate for row in mesh.mappings) == {
        str(SKOS.exactMatch): 5,
    }
    assert {(row.subject_atlas_release_iri, row.object_atlas_release_iri) for row in gemet.mappings} == {
        (adapters.EUROVOC_ATLAS_RELEASE_IRI, adapters.GEMET_ATLAS_RELEASE_IRI)
    }
    assert {(row.subject_atlas_release_iri, row.object_atlas_release_iri) for row in mesh.mappings} == {
        (adapters.EUROVOC_ATLAS_RELEASE_IRI, adapters.MESH_ATLAS_RELEASE_IRI)
    }
    assert gemet.metadata["bothEndpointsHeldCount"] == 2_035
    assert gemet.metadata["emittedAssertionCount"] == 1_998
    assert gemet.metadata["skosS46RefusalCount"] == 37
    assert {
        (row["subjectIri"], row["predicateIri"], row["objectIri"])
        for row in gemet.metadata["skosS46RefusedPublisherClaims"]
    } == adapters.GEMET_EUROVOC_S46_REFUSALS["eurovoc"]


@pytest.mark.slow
def test_eurovoc_warrants_are_verbatim_publisher_assertions(releases) -> None:
    """Pin every EuroVoc warrant as the verbatim publisher claim, with MeSH HTTP-to-HTTPS resolution recorded."""

    gemet = releases["eurovoc-gemet-alignment-20201218"]
    mesh = releases["eurovoc-mesh-alignment-20171215"]

    for row in gemet.mappings:
        (evidence,) = row.evidence
        claim = evidence.native_payload["publisherClaim"]
        assert evidence.review_warrant == "publisherAssertion"
        assert evidence.reviewer_iri == adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI
        assert (claim["subjectIri"], claim["predicateIri"], claim["objectIri"]) == (
            row.subject,
            row.predicate,
            row.object,
        )
        assert "operatorAdoption" not in evidence.native_payload
        assert "endpointResolution" not in evidence.native_payload

    held_mesh = {row.object for row in mesh.mappings}
    for row in mesh.mappings:
        (evidence,) = row.evidence
        claim = evidence.native_payload["publisherClaim"]
        resolution = evidence.native_payload["endpointResolution"]
        assert evidence.review_warrant == "publisherAssertion"
        assert evidence.reviewer_iri == adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI
        assert claim["subjectIri"] == row.subject
        assert claim["predicateIri"] == row.predicate
        assert claim["objectIri"].startswith(adapters.MESH_HTTP_IRI_PREFIX)
        assert row.object.startswith(adapters.MESH_HTTPS_IRI_PREFIX)
        assert _previous_mesh_selector(claim["objectIri"], held_mesh) == row.object
        assert resolution == {
            "fromObjectIri": claim["objectIri"],
            "method": "publisherIdentifierHttpToHttpsRedirect",
            "predicateChanged": False,
            "toObjectIri": row.object,
        }


@pytest.mark.slow
def test_eurovoc_releases_record_all_17_pins_counts_and_rights(releases) -> None:
    """Pin the 17-pin portfolio capture, aggregate counts, and the no-license/third-party-exclusion rights record."""

    for key in ("eurovoc-gemet-alignment-20201218", "eurovoc-mesh-alignment-20171215"):
        metadata = releases[key].metadata
        assert metadata["licenseStatement"] == "publisher states no license"
        assert metadata["licensingIsAdmissionGate"] is False
        assert metadata["generalReuseBasis"] == eurovoc.EUROVOC_ALIGNMENT_GENERAL_REUSE_BASIS_URL
        assert metadata["thirdPartyRightsExclusion"] == (eurovoc.EUROVOC_ALIGNMENT_THIRD_PARTY_RIGHTS_EXCLUSION)
        assert metadata["portfolioAssertionCountExcludingLcsh"] == 22_710
        assert metadata["catalogueAssertionCountIncludingLcsh"] == 24_713
        assert metadata["catalogueExactMatchRatio"] == {
            "denominator": 10_000,
            "numerator": 9_375,
        }
        assert len(metadata["portfolioCapture"]) == 17
        assert sum(item["assertionCount"] for item in metadata["portfolioCapture"]) == 22_710
        assert sum(item["bothEndpointsHeldAssertionCount"] for item in metadata["portfolioCapture"]) == 3_358
        assert sum(item["heldTargetAssertionCount"] for item in metadata["portfolioCapture"]) == 3_365
        assert sum(item["externalTargetAssertionCount"] for item in metadata["portfolioCapture"]) == 19_345
        by_alignment = {item["key"]: item for item in metadata["portfolioCapture"]}
        assert (
            by_alignment["gemet"]["bothEndpointsHeldAssertionCount"],
            by_alignment["gemet"]["externalEndpointAssertionCount"],
            by_alignment["gemet"]["heldTargetAssertionCount"],
            by_alignment["gemet"]["externalTargetAssertionCount"],
        ) == (2_035, 1, 2_036, 0)
        assert (
            by_alignment["mesh"]["bothEndpointsHeldAssertionCount"],
            by_alignment["mesh"]["externalEndpointAssertionCount"],
            by_alignment["mesh"]["heldTargetAssertionCount"],
            by_alignment["mesh"]["externalTargetAssertionCount"],
        ) == (5, 6, 6, 5)
        assert all(
            set(item["sourceCapture"]) == {"byteLength", "retrievedAt", "sha256", "sourceUrl", "sourceVersionNote"}
            for item in metadata["portfolioCapture"]
        )


@pytest.mark.slow
def test_releases_never_mint_inverse_or_transitive_claims(releases) -> None:
    """Fail if the emitted triple set contains any reversed triple or duplicate claim."""

    all_triples = {
        (row.subject, row.predicate, row.object) for release in releases.values() for row in release.mappings
    }
    assert len(all_triples) == sum(len(release.mappings) for release in releases.values())
    assert all((obj, predicate, subject) not in all_triples for subject, predicate, obj in all_triples)


@pytest.mark.slow
def test_mapping_inputs_pass_all_three_population_refusal_guards(releases, see_also_endpoint) -> None:
    """Pin that mapping-endpoint and see-also releases pass the registrant, document, and inventory guards."""

    generator = _generator_module()
    for release in releases.values():
        endpoints = {iri for row in release.mappings for iri in (row.subject, row.object)}
        shaped = SimpleNamespace(
            spec=SimpleNamespace(
                key=release.key,
                logical_path=release.inputs[0].logical_path,
                input_pins=release.inputs,
            ),
            scheme_iri=f"urn:ref:atlas-mapping-endpoints:{release.key}",
            resources=tuple(SimpleNamespace(iri=iri) for iri in endpoints),
        )
        generator._refuse_registrant_population_release(shaped)
        generator._refuse_document_population_release(shaped)
        generator._refuse_observed_inventory_release(shaped)
    shaped_endpoint = SimpleNamespace(
        spec=SimpleNamespace(
            key=see_also_endpoint.key,
            logical_path=see_also_endpoint.inputs[0].logical_path,
            input_pins=see_also_endpoint.inputs,
        ),
        scheme_iri=see_also_endpoint.scheme_iri,
        resources=see_also_endpoint.resources,
    )
    generator._refuse_registrant_population_release(shaped_endpoint)
    generator._refuse_document_population_release(shaped_endpoint)
    generator._refuse_observed_inventory_release(shaped_endpoint)


@pytest.mark.slow
def test_identifier_authority_tripwire_stays_empty(releases, see_also_endpoint) -> None:
    """Pin that no bulk release mints identifier-authority payloads or resource identifiers."""

    for release in releases.values():
        assert release.metadata["sourceIdentifierCount"] == 0
        for row in release.mappings:
            for evidence in row.evidence:
                assert "identifiers" not in evidence.native_payload
                assert "identifierScheme" not in evidence.native_payload
    assert see_also_endpoint.metadata["sourceIdentifierCount"] == 0
    assert all(not resource.identifiers for resource in see_also_endpoint.resources)


def test_group_loader_refuses_unknown_keys_without_opening_sources() -> None:
    """Pin that an unknown only_keys value raises before any source is opened."""

    with pytest.raises(ValueError, match="does not know release keys"):
        adapters.load_all_registry_bulk_mapping_releases(
            ROOT,
            only_keys={"not-a-bulk-mapping-release"},
        )


def test_eurovoc_publisher_attestor_matches_eurovoc_source_descriptor() -> None:
    """Pin REF-035 standing: EuroVoc alignment publisher assertions attest with EuroVoc's scheme descriptor."""

    from rdflib import Dataset, Namespace, URIRef

    assert adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI == "urn:ref:atlas-source-descriptor:eurovoc"
    assert adapters.EUROVOC_GEMET_MAPPING_REVIEWER_IRI == adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI
    assert adapters.EUROVOC_MESH_MAPPING_REVIEWER_IRI == adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI

    atlas = Namespace("https://refspec.org/ns/atlas/v3#")
    dataset = Dataset()
    dataset.parse(
        ROOT / "bindings" / "atlas" / "3.1" / "tests" / "registry-descriptors.nq",
        format="nquads",
    )
    graph = dataset.graph(URIRef("urn:ref:atlas-v3:registry-descriptors"))
    source_descriptor = graph.value(URIRef("urn:ref:atlas-resource-scheme:eurovoc"), atlas.sourceDescriptor)
    assert str(source_descriptor) == adapters.EUROVOC_PUBLISHER_ATTESTOR_IRI


def test_fast_replacements_require_a_deprecated_source_both_claims_and_an_active_target() -> None:
    from dataclasses import replace

    old, current = (fast.FAST_URI_PREFIX + key for key in ("1", "2"))
    link = fast.OclcFastExternalLink(old, fast.DCT_IS_REPLACED_BY, current, "fast", 1, "statement", "digest")
    see = replace(link, predicate_iri=fast.RDFS_SEE_ALSO)
    record = fast.OclcFastEndpointRecord(old, "old", None, "en", "rule", 2, "label", "digest", True, (link,))

    def emit(source=record, navigation=(see,), active=(current,)):
        return adapters._replacement_relations({old: source}, navigation, active)

    (relation,) = emit()
    assert (relation.subject, relation.predicate, relation.object) == (
        old,
        "https://refspec.org/ns/atlas/v3#thesaurusUse",
        current,
    )
    assert not emit(replace(record, deprecated=False))
    assert not emit(replace(record, replacements=()))
    assert not emit(replace(record, replacements=(see,)))
    assert not emit(navigation=())
    assert not emit(navigation=(replace(see, object_iri=old),))
    assert not emit(active=())
    assert not emit(active=(old, current))


def test_fast_s46_refuses_direct_reverse_and_indirect_conflicts_without_close_closure() -> None:
    exact, related = str(SKOS.exactMatch), str(SKOS.relatedMatch)
    claims = {
        ("a", exact, "b"),
        ("a", related, "b"),
        ("b", related, "a"),
        ("a", related, "d"),
        ("d", str(SKOS.closeMatch), "e"),
        ("a", related, "e"),
    }
    assert adapters._fast_s46_refusals(claims, [("c", "b"), ("d", "c")]) == {("a", "b"), ("b", "a"), ("a", "d")}


@pytest.mark.parametrize(
    ("key", "published", "held", "method"),
    [
        (
            "rameau",
            "http://catalogue.bnf.fr/ark:/12148/cb1",
            "http://data.bnf.fr/ark:/12148/cb1",
            "publisherNamespaceMigrationByStableLocalIdentifier",
        ),
        (
            "rameau",
            "https://catalogue.bnf.fr/ark:/12148/cb1",
            "http://data.bnf.fr/ark:/12148/cb1",
            "publisherNamespaceMigrationByStableLocalIdentifier",
        ),
        ("gnd", "http://d-nb.info/gnd/1", "https://d-nb.info/gnd/1", "publisherIdentifierHttpToHttpsRedirect"),
        (
            "umt",
            "http://data.uba.de/umt/_00009672",
            "https://sns.uba.de/umthes/_00009672",
            "publisherNamespaceMigrationByStableLocalIdentifier",
        ),
        (
            "umt",
            "http://sns.uba.de/umthes/_00009672",
            "https://sns.uba.de/umthes/_00009672",
            "publisherIdentifierHttpToHttpsRedirect",
        ),
        (
            "wikidata",
            "https://www.wikidata.org/entity/Q1",
            "http://www.wikidata.org/entity/Q1",
            "publisherNamespaceMigrationByStableLocalIdentifier",
        ),
        (
            "nalt",
            "http://lod.nal.usda.gov/nalt/1",
            "https://lod.nal.usda.gov/nalt/1",
            "publisherIdentifierHttpToHttpsRedirect",
        ),
    ],
)
def test_endpoint_resolution_is_scoped_and_requires_exact_held_membership(key, published, held, method) -> None:
    assert adapters._resolve_endpoint(key, published, {held}) == (held, method)
    assert adapters._resolve_endpoint(key, held, {held}) == (held, None)
    assert adapters._resolve_endpoint(key, published, set()) is None
    assert adapters._resolve_endpoint(key, published + "?x", {held}) is None
    assert adapters._resolve_endpoint(key, published.replace("://", "://other."), {held}) is None
    assert adapters._resolve_endpoint("agrovoc", published, {held}) is None


def _previous_mesh_selector(object_iri, held_objects):
    if not object_iri.startswith("http://id.nlm.nih.gov/mesh/"):
        return None
    candidate = "https://id.nlm.nih.gov/mesh/" + object_iri.removeprefix("http://id.nlm.nih.gov/mesh/")
    return candidate if candidate in held_objects else None


def test_mesh_resolution_matches_previous_selector_on_mutations() -> None:
    targets = {"https://id.nlm.nih.gov/mesh/D1"}
    for iri in ("http://id.nlm.nih.gov/mesh/D1", *targets, "http://id.nlm.nih.gov/mesh/D2", "http://other/mesh/D1"):
        result = adapters._resolve_endpoint("mesh", iri, targets)
        assert (result[0] if result else None) == _previous_mesh_selector(iri, targets)


@pytest.mark.slow
def test_five_new_eurovoc_files_keep_exact_releases_raw_claims_and_aliases(releases) -> None:
    generator = _generator_module()
    for key, exact, close in (
        ("wikidata", 793, 0),
        ("rameau", 213, 38),
        ("gnd", 143, 13),
        ("agrovoc", 101, 2),
        ("umt", 15, 0),
    ):
        pin = next(p for p in eurovoc.EUROVOC_ALIGNMENT_PINS if p.key == key)
        release = releases[f"eurovoc-{key}-alignment-{pin.version[:8]}"]
        assert release.source_release_iri == pin.source_release_iri
        assert release.source_release_digest == pin.expected_sha256
        assert Counter(m.predicate for m in release.mappings) == Counter(
            {
                str(SKOS.exactMatch): exact,
                str(SKOS.closeMatch): close,
            }
        )
        expected_target = (
            adapters.UMTHES_ENDPOINT_ATLAS_RELEASE_IRI
            if key == "umt"
            else adapters.LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS[key]
        )
        for mapping in release.mappings:
            assert mapping.object_atlas_release_iri == expected_target
            (evidence,) = mapping.evidence
            generator._mapping_evidence(release, mapping, evidence)
            _validate_claim(generator, mapping, evidence)
            payload = evidence.native_payload
            claim = payload["publisherClaim"]
            assert claim["subjectIri"] == mapping.subject
            assert claim["predicateIri"] == mapping.predicate
            if claim["objectIri"] != mapping.object:
                resolution = payload["endpointResolution"]
                assert resolution["fromObjectIri"] == claim["objectIri"]
                assert resolution["toObjectIri"] == mapping.object
                assert resolution["predicateChanged"] is False
                assert resolution["method"]
            else:
                assert "endpointResolution" not in payload
        if key == "rameau":
            assert release.metadata["externalEuroVocSubjectCount"] == 5
            assert all(not m.subject.endswith("/c_ad8cc4b1") for m in release.mappings)
    assert {a["key"] for a in release.metadata["portfolioCapture"] if not a["bothEndpointsHeldAssertionCount"]} == {
        "eclas",
        "unbis",
        "zbw",
        "det",
        "unesco",
        "country",
        "eige",
        "esco",
        "gesis",
        "inspire",
    }


@pytest.mark.slow
def test_fast_external_refusals_and_emitted_targets(releases) -> None:
    release = releases["fast-bulk-external-links-delta-2026-07-27"]
    counts = release.metadata["externalEndpointAccounting"]
    assert counts["heldTargetCount"] == 96_387
    assert counts["inactiveSubjectCount"] == 90
    assert counts["skosS46RefusalCount"] == 1_004
    assert counts["skosS46RefusalDigest"] == "sha256:997d6346dd83414d3a44ed94141d485be4ff8ff9136205c1d32e94fa487736a5"
    assert counts["emittedAssertionCount"] == 95_293
    assert counts["targetReleaseCounts"] == {
        adapters.LC_EXTERNAL_TARGET_ATLAS_RELEASE_IRIS[k]: n
        for k, n in (("agrovoc", 1_060), ("gnd", 33_220), ("nalt", 1_828), ("rameau", 49_822), ("wikidata", 9_363))
    }
    assert all(row.subject != fast.FAST_URI_PREFIX + "1108216" for row in release.mappings)
    assert not any(
        row.subject == fast.FAST_URI_PREFIX + "1136704" and row.object == "http://www.wikidata.org/entity/Q721830"
        for row in release.mappings
    )


def test_fast_evidence_refuses_unlogged_rewrites_and_predicate_promotion() -> None:
    fixture = ROOT / "tests" / "fixtures" / "oclc_fast_external_links" / "fast-external-links-mini.nt"
    link = fast.parse_oclc_fast_external_link_statement(
        fixture.read_bytes().splitlines(keepends=True)[1], line_number=2
    )
    pin = adapters._fast_bulk_input(SOURCE_ROOT)
    with pytest.raises(ValueError, match="explicit resolution"):
        adapters._fast_bulk_evidence(
            link,
            source_pin=pin,
            mapping_predicate=str(SKOS.relatedMatch),
            resolution=("http://www.wikidata.org/entity/Q2", None),
        )
    with pytest.raises(ValueError, match="publisher predicate"):
        adapters._fast_bulk_evidence(link, source_pin=pin, mapping_predicate=str(SKOS.exactMatch))


def test_eurovoc_rejects_two_publisher_iris_resolving_to_one_claim(tmp_path) -> None:
    pin = next(p for p in eurovoc.EUROVOC_ALIGNMENT_PINS if p.key == "gnd")
    held = "https://d-nb.info/gnd/1"
    rows = tuple(
        eurovoc.EuroVocPortfolioMapping("urn:test:subject", str(SKOS.exactMatch), iri)
        for iri in (held, "http://d-nb.info/gnd/1")
    )
    with pytest.raises(ValueError, match="endpoint resolution collapsed"):
        adapters._eurovoc_release(
            tmp_path,
            SimpleNamespace(pin=pin, mappings=rows),
            {"urn:test:subject": "urn:test:release"},
            {held},
            "urn:test:gnd",
            {},
        )


def test_fast_exact_paths_join_only_held_current_umthes_identifiers() -> None:
    current = "https://sns.uba.de/umthes/_00009672"
    row = SimpleNamespace(
        subject_iri="gemet",
        predicate_iri=str(SKOS.exactMatch),
        object_iri="http://data.uba.de/umt/_00009672",
        target_system="umthes",
    )
    claims = {("fast", str(SKOS.relatedMatch), "gemet")}
    assert not adapters._gemet_exact_pairs([row], set())
    path = [("fast", "eurovoc"), ("eurovoc", current), *adapters._gemet_exact_pairs([row], {current})]
    assert adapters._fast_s46_refusals(claims, path) == {("fast", "gemet")}
