"""The v3 registry vocabulary adapter: source-scoped UUID7 identity and label/relation normalization.

Covers GEMET label roles and Theme handling, S27 conflicts, EuroVoc claim vs
parser equivalence, and the large pinned vocabularies (GCMD, Federal Register
2025, DOE OSTI, ELSST R6, MeSH 2026, NASA) whose resource/relation/label counts
come from the module's own ``EXPECTED_*`` tables. Set ``REFSPEC_REAL_DATA_ROOT``
to use the pinned files in a separate checkout.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from refspec.atlas import v3_registry_vocabularies as vocabularies
from refspec.atlas.registry_claim_input import AtlasRegistryClaimInput
from refspec.registry.infrastructure.source_identity import validate_uuid7

OUTPUT = Path(os.environ.get("REFSPEC_REAL_DATA_ROOT", Path(__file__).parents[1])) / "output"
SOURCE_ROOT = OUTPUT / "registry-real-data-sources"
EUROVOC_CLAIM_ROOT = OUTPUT / "registry-claim-releases" / "eurovoc-4.24"


def _assert_native_payload_is_english(value: object) -> None:
    """Assert every language-tagging key anywhere in a native payload says ``en``."""

    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold() in {"@language", "lang", "language", "languagetag"}:
                assert child == "en"
            _assert_native_payload_is_english(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_native_payload_is_english(child)


def test_source_scoped_identity_is_stable_readable_uuid7() -> None:
    """Pins that one source key mints one UUID7 IRI and one source-scoped evidence mapping."""

    first, first_evidence = vocabularies._source_scoped_identity(
        namespace="test-source",
        source_scheme="https://example.test/scheme",
        source_key="publisher-row-42",
        recorded_at="2026-08-03T12:00:00Z",
    )
    second, second_evidence = vocabularies._source_scoped_identity(
        namespace="test-source",
        source_scheme="https://example.test/scheme",
        source_key="publisher-row-42",
        recorded_at="2026-08-03T12:00:00Z",
    )

    assert first == second
    assert first_evidence == second_evidence
    assert first.startswith("urn:ref:source-concept:v2:test-source:")
    validate_uuid7(first.rsplit(":", 1)[1])
    assert first_evidence == {
        "identityKind": "refspecSourceScoped",
        "localRecordId": "urn:uuid:" + first.rsplit(":", 1)[1],
        "namespaceToken": "test-source",
        "sourceKey": "publisher-row-42",
        "sourceScheme": "https://example.test/scheme",
    }


def test_label_role_normalization_prefers_stronger_skos_role_and_receipts_source() -> None:
    """Pins that a duplicate value keeps its preferred label and records the suppressed hidden one."""

    retained, conflicts = vocabularies._normalize_skos_label_roles(
        (
            vocabularies.RegistryLabel(
                value="urban waste water",
                role="hidden",
                source_path="concept/12284::skos:hiddenLabel",
            ),
            vocabularies.RegistryLabel(
                value="urban waste water",
                role="preferred",
                source_path="concept/12284::skos:prefLabel",
            ),
        )
    )

    assert [(label.value, label.role) for label in retained] == [
        ("urban waste water", "preferred")
    ]
    assert conflicts == (
        {
            "language": "en",
            "retainedRole": "preferred",
            "retainedSourcePath": "concept/12284::skos:prefLabel",
            "suppressedRole": "hidden",
            "suppressedSourcePath": "concept/12284::skos:hiddenLabel",
            "value": "urban waste water",
        },
    )


def test_label_role_normalization_deduplicates_same_value_and_role() -> None:
    """Pins that identical value/role pairs collapse to the first occurrence with no conflict."""

    retained, conflicts = vocabularies._normalize_skos_label_roles(
        (
            vocabularies.RegistryLabel(
                value="same",
                role="alternate",
                source_path="source:a",
            ),
            vocabularies.RegistryLabel(
                value="same",
                role="alternate",
                source_path="source:b",
            ),
        )
    )

    assert retained == (
        vocabularies.RegistryLabel(
            value="same",
            role="alternate",
            source_path="source:a",
        ),
    )
    assert conflicts == ()


def test_gemet_normalization_keeps_variant_synonym_and_deduplicates_twins(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Pins GEMET 4.2.3 keeps a variant synonym as alternate and counts duplicate/variant labels."""

    concept_iri = "https://example.test/gemet/concept/1"

    def label(
        value: str,
        language: str,
        role: str,
        predicate: str,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            subject_iri=concept_iri,
            property_iri=predicate,
            role=role,
            value=SimpleNamespace(
                lexical_form=value,
                language_tag=language,
            ),
        )

    parsed = SimpleNamespace(
        concepts=(
            SimpleNamespace(
                concept_iri=concept_iri,
                scheme_iris=("https://example.test/gemet",),
                top_concept_of_iris=(),
            ),
        ),
        labels=(
            label("organisation", "en", "preferred", "skos:prefLabel"),
            label("organization", "en", "alternate", "skos:altLabel"),
            label("organisation", "en-US", "preferred", "skos:prefLabel"),
            label("organization", "en-US", "preferred", "skos:prefLabel"),
            label("organizational", "en-US", "preferred", "skos:prefLabel"),
        ),
        metadata_literals=(),
        notes=(),
        notations=(),
        semantic_relations=(),
        organization_resources=(),
        organization_labels=(),
        organization_metadata_literals=(),
        organization_membership_relations=(),
        organization_hierarchy_relations=(),
    )
    monkeypatch.setitem(vocabularies.EXPECTED_RESOURCE_COUNTS, "gemet-4.2.3", 1)
    monkeypatch.setitem(vocabularies.EXPECTED_LABEL_COUNTS, "gemet-4.2.3", 3)
    monkeypatch.setitem(vocabularies.EXPECTED_RELATION_COUNTS, "gemet-4.2.3", 0)
    source = vocabularies.RegistryInputPin(
        path=tmp_path / "gemet.rdf",
        logical_path="output/registry-real-data-sources/gemet.rdf",
        sha256="sha256:" + "0" * 64,
        byte_length=1,
        source_iri="https://example.test/gemet.rdf",
    )

    release = vocabularies._normalize_gemet(parsed, source)

    assert [(row.value, row.role) for row in release.resources[0].labels] == [
        ("organisation", "preferred"),
        ("organization", "alternate"),
        ("organizational", "alternate"),
    ]
    assert release.metadata["englishFamilyVariantLabelCount"] == 3
    assert release.metadata["englishFamilyDuplicateLabelCount"] == 2
    assert release.metadata["englishFamilyVariantSynonymCount"] == 1


def _gemet_theme_parsed(
    *display_and_acronym: tuple[str, str, str],
    theme_iri: str,
) -> SimpleNamespace:
    """Build a minimal GemetVocabulary with one Theme collection and its label/acronym literals."""

    return SimpleNamespace(
        concepts=(),
        labels=(),
        metadata_literals=(),
        notes=(),
        notations=(),
        semantic_relations=(),
        organization_resources=(
            SimpleNamespace(
                resource_iri=theme_iri,
                kind="theme",
                type_iris=("http://www.w3.org/2004/02/skos/core#Collection",),
                scheme_iris=("https://example.test/gemet",),
            ),
        ),
        organization_labels=(),
        organization_metadata_literals=tuple(
            SimpleNamespace(
                subject_iri=theme_iri,
                property_iri=predicate,
                value=SimpleNamespace(lexical_form=text, language_tag=language),
            )
            for predicate, language, text in display_and_acronym
        ),
        organization_membership_relations=(),
        organization_hierarchy_relations=(),
    )


def _gemet_theme_resource(
    parsed: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    expected_label_count: int,
) -> object:
    """Normalize a theme fixture under patched expected counts and return its one resource."""

    monkeypatch.setitem(vocabularies.EXPECTED_RESOURCE_COUNTS, "gemet-4.2.3", 1)
    monkeypatch.setitem(vocabularies.EXPECTED_LABEL_COUNTS, "gemet-4.2.3", expected_label_count)
    monkeypatch.setitem(vocabularies.EXPECTED_RELATION_COUNTS, "gemet-4.2.3", 0)
    source = vocabularies.RegistryInputPin(
        path=tmp_path / "gemet.rdf",
        logical_path="output/registry-real-data-sources/gemet.rdf",
        sha256="sha256:" + "0" * 64,
        byte_length=1,
        source_iri="https://example.test/gemet.rdf",
    )
    release = vocabularies._normalize_gemet(parsed, source)
    (resource,) = release.resources
    return resource


def test_gemet_theme_labels_are_sorted_tuples_led_by_the_display_label(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Pins that Theme labels leave normalization as a _sorted_labels tuple led by the display label.

    The publisher's row order reaches acronymLabel before rdfs:label, so an
    insertion-ordered list would hand the acronym out ahead of the display label.
    """

    theme_iri = "https://example.test/gemet/theme/1"
    parsed = _gemet_theme_parsed(
        (vocabularies.GEMET_ACRONYM_LABEL, "en", "ADM"),
        (vocabularies.GEMET_ACRONYM_LABEL, "en-US", "ADM"),
        (vocabularies.GEMET_DISPLAY_LABEL, "en", "administration"),
        (vocabularies.GEMET_DISPLAY_LABEL, "en-US", "administration"),
        (vocabularies.GEMET_DISPLAY_LABEL, "bg", "администрация"),
        theme_iri=theme_iri,
    )

    resource = _gemet_theme_resource(parsed, monkeypatch, tmp_path, expected_label_count=2)

    assert isinstance(resource.labels, tuple)
    assert [(label.role, label.value) for label in resource.labels] == [
        ("preferred", "administration"),
        ("alternate", "ADM"),
    ]
    assert resource.labels == vocabularies._sorted_labels(resource.labels)
    assert [label.source_path for label in resource.labels] == [
        f"{theme_iri}::{vocabularies.GEMET_DISPLAY_LABEL}",
        f"{theme_iri}::{vocabularies.GEMET_ACRONYM_LABEL}",
    ]


def test_gemet_theme_divergent_en_us_display_label_becomes_alternate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Pins that a divergent en-US display label is demoted to alternate, keeping one preferred label.

    The pinned release tags both rdfs:label and acronymLabel with en and en-US;
    a per-language collapse would emit two preferred labels that RegistryLabel
    stamps language="en" alike, and RegistryResource would raise on them.
    """

    theme_iri = "https://example.test/gemet/theme/1"
    parsed = _gemet_theme_parsed(
        (vocabularies.GEMET_ACRONYM_LABEL, "en", "ADM"),
        (vocabularies.GEMET_ACRONYM_LABEL, "en-US", "ADM"),
        (vocabularies.GEMET_DISPLAY_LABEL, "en", "public administration"),
        (vocabularies.GEMET_DISPLAY_LABEL, "en-US", "public administration (US)"),
        theme_iri=theme_iri,
    )

    resource = _gemet_theme_resource(parsed, monkeypatch, tmp_path, expected_label_count=3)

    assert [(label.role, label.value) for label in resource.labels] == [
        ("preferred", "public administration"),
        ("alternate", "ADM"),
        ("alternate", "public administration (US)"),
    ]
    assert [label.language for label in resource.labels] == ["en", "en", "en"]
    assert sum(1 for label in resource.labels if label.role == "preferred") == 1


def test_gemet_theme_labels_without_the_fix_would_raise_on_divergent_variants() -> None:
    """Pins the guard the normalization steers around: two same-language preferred labels raise.

    This is the negative half of the divergent-variant fixture above.
    """

    with pytest.raises(ValueError, match="more than one preferred label"):
        vocabularies.RegistryResource(
            iri="https://example.test/gemet/theme/1",
            labels=(
                vocabularies.RegistryLabel(
                    value="public administration",
                    role="preferred",
                    source_path="theme/1::rdfs:label",
                ),
                vocabularies.RegistryLabel(
                    value="public administration (US)",
                    role="preferred",
                    source_path="theme/1::rdfs:label",
                ),
            ),
            native_payload={},
            source_locator="https://example.test/gemet/theme/1",
            source_digest="sha256:" + "0" * 64,
        )


def test_direct_relations_keep_only_unique_member_triples() -> None:
    """Pins that duplicate and out-of-member relations collapse to one unique member triple."""

    member = SimpleNamespace(
        subject_iri="https://example.test/a",
        predicate_iri="http://www.w3.org/2004/02/skos/core#broader",
        object_iri="https://example.test/b",
    )
    outside = SimpleNamespace(
        subject_iri="https://example.test/a",
        predicate_iri="http://www.w3.org/2004/02/skos/core#broader",
        object_iri="https://outside.test/c",
    )

    relations = vocabularies._direct_relations(
        (member, member, outside),
        {"https://example.test/a", "https://example.test/b"},
    )

    assert len(relations) == 1
    assert (
        relations[0].subject,
        relations[0].predicate,
        relations[0].object,
    ) == (
        member.subject_iri,
        member.predicate_iri,
        member.object_iri,
    )


@pytest.mark.slow
def test_eurovoc_claim_views_match_parser_compatibility_releases() -> None:
    """Pins that claim-bundle and parser EuroVoc releases agree field-for-field apart from input paths."""

    manifest = EUROVOC_CLAIM_ROOT / "release-manifest.json"
    claim_input = AtlasRegistryClaimInput(
        path=EUROVOC_CLAIM_ROOT,
        expected_manifest_digest=(
            "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()
        ),
    )
    parser_releases = vocabularies.load_eurovoc_4_24_releases(SOURCE_ROOT)
    claim_releases = vocabularies.load_eurovoc_4_24_releases_from_claims(
        claim_input
    )

    for claim_release, parser_release in zip(
        claim_releases,
        parser_releases,
        strict=True,
    ):
        assert replace(claim_release, inputs=parser_release.inputs) == parser_release
        assert [
            (pin.logical_path, pin.sha256, pin.byte_length, pin.source_iri, pin.role)
            for pin in claim_release.inputs
        ] == [
            (pin.logical_path, pin.sha256, pin.byte_length, pin.source_iri, pin.role)
            for pin in parser_release.inputs
        ]
        assert all(
            pin.path.is_relative_to(EUROVOC_CLAIM_ROOT)
            for pin in claim_release.inputs
        )


def test_s27_conflict_keeps_publisher_relation_as_transformation_evidence() -> None:
    """Pins that a SKOS-S27 broader/related conflict keeps the publisher relation under thesaurusRelated."""

    broader = vocabularies.RegistryRelation(
        subject="https://example.test/a",
        predicate="http://www.w3.org/2004/02/skos/core#broader",
        object="https://example.test/b",
        source_payload={"publisher": "broader"},
    )
    related = vocabularies.RegistryRelation(
        subject="https://example.test/a",
        predicate="http://www.w3.org/2004/02/skos/core#related",
        object="https://example.test/b",
        source_payload={"publisher": "related"},
    )

    normalized = vocabularies._preserve_s27_conflicts((broader, related))

    assert normalized[0] == broader
    assert normalized[1].predicate == "https://refspec.org/ns/atlas/v3#thesaurusRelated"
    assert normalized[1].source_payload["publisherRelation"] == related.source_payload
    assert normalized[1].source_payload["editorialTransformation"]["reason"] == ("SKOS-S27-hierarchy-path")


@pytest.mark.pinned_input(
    not (SOURCE_ROOT / "gcmd-science-keywords-24.4.csv").is_file(),
    reason="exact cached GCMD 24.4 publisher source is not available",
)
def test_gcmd_cache_normalizes_complete_source_without_inferred_hierarchy() -> None:
    """Pins the cached GCMD 24.4 release: expected count, English labels, no relations, no inferred hierarchy."""

    release = vocabularies.load_gcmd_24_4_release(SOURCE_ROOT)

    assert release.resource_id == "gcmd-science-keywords"
    assert release.scheme_iri == "urn:ref:atlas-resource-scheme:gcmd-science-keywords"
    assert len(release.resources) == vocabularies.EXPECTED_RESOURCE_COUNTS[release.key]
    assert release.relations == ()
    assert all(
        resource.iri.startswith("urn:ref:source-concept:v2:gcmd-science-keywords:") for resource in release.resources
    )
    assert all(label.language == "en" for resource in release.resources for label in resource.labels)
    assert all(resource.native_payload["hierarchyIsDescriptiveNotInferred"] for resource in release.resources)


@pytest.mark.pinned_input(
    not (SOURCE_ROOT / "federal-register-thesaurus-2025.pdf").is_file(),
    reason="exact cached Federal Register 2025 PDF is not available",
)
def test_federal_register_cache_reads_pdf_without_managed_release_dependency() -> None:
    """Pins the cached Federal Register 2025 PDF at 705 resources and 1,451 relations with no release dependency."""

    release = vocabularies.load_federal_register_2025_release(SOURCE_ROOT)

    assert release.resource_id == "federal-register-thesaurus-2025"
    assert release.scheme_iri == ("urn:ref:atlas-resource-scheme:federal-register-thesaurus-2025")
    assert len(release.resources) == 705
    assert len(release.relations) == 1_451
    assert all(
        resource.iri.startswith("urn:ref:source-concept:v2:federal-register-thesaurus:")
        for resource in release.resources
    )
    assert all(label.language == "en" for resource in release.resources for label in resource.labels)


def _skip_unless_source_present(filename: str) -> pytest.MarkDecorator:
    """Return a skipif mark for a test that needs one exact cached publisher source."""

    return pytest.mark.pinned_input(
        not (SOURCE_ROOT / filename).is_file(),
        reason=f"exact cached large-vocabulary publisher source is not available: {filename}",
    )


@pytest.mark.slow
@pytest.mark.parametrize(
    "loader",
    (
        pytest.param(
            vocabularies.load_doe_osti_release,
            marks=_skip_unless_source_present("osti-semantic-thesaurus-2020.rdf"),
        ),
        pytest.param(
            vocabularies.load_elsst_r6_release,
            marks=_skip_unless_source_present("ELSST_R6.ttl"),
        ),
        pytest.param(
            vocabularies.load_gemet_release,
            marks=_skip_unless_source_present("gemet.rdf"),
        ),
        pytest.param(
            vocabularies.load_mesh_2026_release,
            marks=_skip_unless_source_present("desc2026.xml"),
        ),
        pytest.param(
            vocabularies.load_nasa_thesaurus_release,
            marks=_skip_unless_source_present("thesaurus-SKOS.xml"),
        ),
    ),
)
def test_large_pinned_vocabulary_normalizes_complete_source(loader: object) -> None:
    """Pins each large loader to its expected counts, English labels, and no SKOS Match predicate."""

    release = loader(SOURCE_ROOT)  # type: ignore[operator]

    assert len(release.resources) == vocabularies.EXPECTED_RESOURCE_COUNTS[release.key]
    assert len(release.relations) == vocabularies.EXPECTED_RELATION_COUNTS[release.key]
    assert (
        sum(len(resource.labels) for resource in release.resources) == (vocabularies.EXPECTED_LABEL_COUNTS[release.key])
    )
    assert release.scheme_iri == f"urn:ref:atlas-resource-scheme:{release.resource_id}"
    assert all(label.language == "en" for resource in release.resources for label in resource.labels)
    assert all(
        "www.w3.org/2004/02/skos/core#" not in relation.predicate or not relation.predicate.endswith("Match")
        for relation in release.relations
    )
    for resource in release.resources:
        _assert_native_payload_is_english(resource.native_payload)
    if release.key == "mesh-descriptors-2026":
        _check_real_mesh(release)
    elif release.key == "nasa-thesaurus-skos":
        _check_real_nasa(release)


def _mesh_fixture(monkeypatch, *, target="D000003"):
    from refspec.registry.mesh_descriptors import parse_mesh_descriptor_bytes

    # The first link climbs two tree levels. The other two point outside that path.
    xml = f"""<DescriptorRecordSet LanguageCode="eng">
      <DescriptorRecord DescriptorClass="1"><DescriptorUI>D000001</DescriptorUI>
        <DescriptorName><String>One</String></DescriptorName>
        <TreeNumberList><TreeNumber>A.1.2</TreeNumber></TreeNumberList>
        <ConceptList><Concept PreferredConceptYN="N"><ScopeNote>Do not use</ScopeNote></Concept>
          <Concept PreferredConceptYN="Y"><ScopeNote>Preferred text</ScopeNote></Concept></ConceptList>
        <SeeRelatedList><SeeRelatedDescriptor><DescriptorReferredTo>
          <DescriptorUI>{target}</DescriptorUI></DescriptorReferredTo></SeeRelatedDescriptor>
          <SeeRelatedDescriptor><DescriptorReferredTo><DescriptorUI>D000004</DescriptorUI>
          </DescriptorReferredTo></SeeRelatedDescriptor></SeeRelatedList>
        <PharmacologicalActionList><PharmacologicalAction><DescriptorReferredTo>
          <DescriptorUI>D000004</DescriptorUI></DescriptorReferredTo></PharmacologicalAction>
        </PharmacologicalActionList>
      </DescriptorRecord>
      <DescriptorRecord DescriptorClass="1"><DescriptorUI>D000002</DescriptorUI>
        <DescriptorName><String>Two</String></DescriptorName>
        <TreeNumberList><TreeNumber>A.1</TreeNumber></TreeNumberList></DescriptorRecord>
      <DescriptorRecord DescriptorClass="1"><DescriptorUI>D000003</DescriptorUI>
        <DescriptorName><String>Three</String></DescriptorName>
        <TreeNumberList><TreeNumber>A</TreeNumber></TreeNumberList></DescriptorRecord>
      <DescriptorRecord DescriptorClass="1"><DescriptorUI>D000004</DescriptorUI>
        <DescriptorName><String>Four</String></DescriptorName></DescriptorRecord>
    </DescriptorRecordSet>""".encode()
    parsed = parse_mesh_descriptor_bytes(xml, source_url=vocabularies.MESH_2026_SOURCE_URL)
    key = "mesh-descriptors-2026"
    monkeypatch.setattr(vocabularies, "MESH_2026_DESCRIPTOR_COUNT", 4)
    monkeypatch.setitem(vocabularies.EXPECTED_RESOURCE_COUNTS, key, 4)
    monkeypatch.setitem(vocabularies.EXPECTED_LABEL_COUNTS, key, 4)
    monkeypatch.setitem(vocabularies.EXPECTED_RELATION_COUNTS, key, 2)
    pin = vocabularies.RegistryInputPin(Path("mesh.xml"), "mesh.xml", parsed.source_sha256, len(xml), parsed.source_url)
    return vocabularies._normalize_mesh(parsed, pin)


def test_mesh_one_way_associations_never_assert_a_reverse_or_a_tree_parent(monkeypatch) -> None:
    release = _mesh_fixture(monkeypatch)
    one, _, three, four = release.resources
    assert one.definition == "Preferred text"
    assert one.native_payload["attribution"] == vocabularies.MESH_ATTRIBUTION_NOTICE
    assert [(r.subject, r.predicate, r.object) for r in release.relations] == [
        (one.iri, vocabularies._ATLAS_THESAURUS_RELATED, three.iri),
        (one.iri, vocabularies._SKOS_RELATED, four.iri),
    ]
    remapped, overlap = release.relations
    assert remapped.source_payload["publisherRelation"]["publisherFields"] == ["SeeRelatedDescriptor"]
    assert overlap.source_payload["publisherFields"] == ["SeeRelatedDescriptor", "PharmacologicalAction"]
    assert one.native_payload["pharmacologicalActionUis"] == ["D000004"]


def test_mesh_validator_rejects_restoring_a_transitive_conflict(monkeypatch) -> None:
    from rdflib import URIRef
    from rdflib.namespace import SKOS

    from tools.generate_atlas_v3_full import ATLAS_VALIDATE

    release = _mesh_fixture(monkeypatch)
    one, two, three, _ = (URIRef(row.iri) for row in release.resources)
    triples = {(URIRef(row.subject), URIRef(row.predicate), URIRef(row.object)): () for row in release.relations}
    triples[one, SKOS.broader, two] = ()
    triples[two, SKOS.broader, three] = ()
    ATLAS_VALIDATE._check_skos_integrity(triples)
    del triples[one, URIRef(vocabularies._ATLAS_THESAURUS_RELATED), three]
    triples[one, SKOS.related, three] = ()
    with pytest.raises(ATLAS_VALIDATE.AtlasValidationError, match="SKOS S27 transitive hierarchy conflict"):
        ATLAS_VALIDATE._check_skos_integrity(triples)


@pytest.mark.parametrize("target", ["D000001", "D999999"])
def test_mesh_refuses_self_and_unresolved_associations(monkeypatch, target) -> None:
    with pytest.raises(ValueError, match="invalid MeSH association"):
        _mesh_fixture(monkeypatch, target=target)


def _check_real_mesh(release) -> None:
    from rdflib import URIRef
    from rdflib.namespace import SKOS

    from tools.generate_atlas_v3_full import ATLAS_VALIDATE

    hierarchy, _ = vocabularies.resolve_tree_number_edges_from_notations(
        {r.iri: r.notations for r in release.resources}
    )
    assert len(hierarchy) == 42_519
    assert sum(bool(r.definition) for r in release.resources) == 30_960
    asserted = {(URIRef(r.subject), URIRef(r.predicate), URIRef(r.object)): () for r in release.relations}
    assert len(asserted) == len(release.relations) == 14_291
    # S27 requires the actual tree-number graph, which is available only after derivation.
    ATLAS_VALIDATE._check_skos_integrity(
        {**asserted, **{(URIRef(s), SKOS.broader, URIRef(o)): () for s, o in hierarchy}}
    )
    assert {r.predicate for r in release.relations} == {
        vocabularies._ATLAS_THESAURUS_RELATED,
        vocabularies._SKOS_RELATED,
    }
    for kind, field, expected, remaps in (
        ("SeeRelatedDescriptor", "seeRelatedUis", 9_213, 595),
        ("PharmacologicalAction", "pharmacologicalActionUis", 5_084, 37),
    ):
        source = {
            (r.iri, vocabularies.MESH_DESCRIPTOR_AUTHORITY_URI + ui)
            for r in release.resources
            for ui in r.native_payload[field]
        }
        emitted = {
            (r.subject, r.object): r.predicate
            for r in release.relations
            if kind in r.source_payload.get("publisherRelation", r.source_payload)["publisherFields"]
        }
        assert len(source) == expected
        assert emitted.keys() == source
        moved = {pair for pair, predicate in emitted.items() if predicate == vocabularies._ATLAS_THESAURUS_RELATED}
        assert len(moved) == remaps
        if kind == "SeeRelatedDescriptor":
            assert sum((o, s) not in source for s, o in source) == 4_315
            assert len({frozenset(pair) for pair in moved}) == 491
            direct = {frozenset(pair) for pair in hierarchy}
            assert sum(frozenset(pair) in direct for pair in moved) == 472


def test_nasa_orphan_refusal_survives_normalization_alongside_a_valid_scope_note(monkeypatch) -> None:
    from refspec.registry.nasa_thesaurus import parse_nasa_thesaurus_xml

    path = Path(__file__).parent / "fixtures/nasa_thesaurus/nasa-thesaurus-mini.xml"
    xml = path.read_bytes().replace(b'about="Definition-64538"', b'about="Definition-99999"')
    parsed = parse_nasa_thesaurus_xml(xml, source_url=vocabularies.NASA_THESAURUS_SKOS.source_url)
    pin = vocabularies.RegistryInputPin(path, path.name, parsed.source_sha256, len(xml), parsed.source_url)
    key = "nasa-thesaurus-skos"
    monkeypatch.setitem(vocabularies.EXPECTED_RESOURCE_COUNTS, key, 5)
    monkeypatch.setitem(vocabularies.EXPECTED_LABEL_COUNTS, key, 8)
    monkeypatch.setitem(vocabularies.EXPECTED_RELATION_COUNTS, key, 2)
    release = vocabularies._normalize_nasa(parsed, pin)
    assert release.metadata["noteJoinCounts"] == {
        "DefinitionJoined": 0,
        "DefinitionRefused": 1,
        "ScopeNoteJoined": 1,
        "ScopeNoteRefused": 0,
    }
    assert all(row.definition is None for row in release.resources)
    mars = next(row for row in release.resources if row.iri.endswith("#64538"))
    assert mars.native_payload["termIdNoteJoins"] == {}
    (scope,) = (row for row in release.resources if row.notes)
    assert scope.iri.endswith("#37841")
    assert scope.native_payload["termIdNoteJoins"]["ScopeNote"]["annotationIri"].endswith("/ScopeNote-37841")


def _check_real_nasa(release) -> None:
    assert release.metadata["noteJoinCounts"] == {
        "DefinitionJoined": 4_351,
        "DefinitionRefused": 0,
        "ScopeNoteJoined": 957,
        "ScopeNoteRefused": 0,
    }
    assert sum(bool(r.definition) for r in release.resources) == 4_351
    assert sum(len(r.notes) for r in release.resources) == 957
    mars = next(r for r in release.resources if r.iri.endswith("#64538"))
    assert mars.definition.startswith("Mars orbiter mission")
    assert mars.native_payload["termIdNoteJoins"]["Definition"]["annotationIri"].endswith("/Definition-64538")
    scope = next(r for r in release.resources if r.iri.endswith("#37841"))
    assert scope.notes[0].startswith("USE OF A MORE SPECIFIC TERM")
    assert scope.definition is None
