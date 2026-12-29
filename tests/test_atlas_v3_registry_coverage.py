"""Generated Atlas 3 registry coverage report: exact, compact and closed.

The checked report must equal what the generator rebuilds from the catalog,
atlas index and profile map; the profile map itself must cover every catalog
resource kind exactly once, and relation policies are the closed directed ring
matrix with sorted, unique, absolute-IRI predicates.
"""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "generate_atlas_v3_registry_coverage.py"
CATALOG = ROOT / "portfolio" / "resource-catalog-v0.json"
INDEX = ROOT / "portfolio" / "atlas-index-v0.json"
PROFILES = ROOT / "bindings" / "atlas" / "3.1" / "registry-resource-profiles.json"
REPORT = ROOT / "bindings" / "atlas" / "3.1" / "tests" / "registry-coverage.json"

SPEC = importlib.util.spec_from_file_location("generate_atlas_v3_registry_coverage", TOOL)
assert SPEC is not None and SPEC.loader is not None
coverage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coverage)


def _inputs() -> tuple[dict, dict, dict]:
    """Load the catalog, atlas index and profile map the generator reads."""

    from refspec.resource_catalog import load_json

    return load_json(CATALOG), load_json(INDEX), load_json(PROFILES)


def _resign(profile_map: dict) -> None:
    """Recompute the profile-map digest after a deliberate mutation, so validation refuses rather than the digest."""

    profile_map["profileDigest"] = coverage._profile_digest(profile_map)


def test_checked_registry_coverage_is_exact_and_compact() -> None:
    """The checked report rebuilds byte-identically, and every count and resource-kind total is pinned."""

    from refspec.binding import canonical_json_bytes
    from refspec.resource_catalog import load_json

    catalog, index, profiles = _inputs()
    generated = coverage.build_registry_coverage(
        catalog,
        index,
        profiles,
        repository_root=ROOT,
    )

    assert REPORT.read_text(encoding="utf-8") == coverage.render_json(generated)
    assert PROFILES.read_bytes() == canonical_json_bytes(profiles) + b"\n"
    assert load_json(REPORT) == generated
    # REF-072 adds `agency-registry`, a mapping-only catalog resource with one
    # entity-ring index row: catalog 117 -> 118, index rows 112 -> 113, indexed
    # 98 -> 99 (93 -> 94 without an exact release), mappingReference 38 -> 39.
    assert generated["summary"] == {
        "atlasIndexRowCount": 118,
        "catalogOnlyDescriptorCount": 19,
        "catalogResourceCount": 123,
        # 31 -> 32 and 91 -> 92: usc_act_index, which builds the act index
        # act_resolution reads from OLRC's whole-of-Table-III release. It
        # published no registry RESOURCE, so registry-descriptors.nq did not
        # move at all — only the module rolled the two counts and the proof's
        # module set. REF-069 (2026-09-05) ENDS that: the act index is now a
        # catalog resource, `usc-act-index`, so 116 -> 117, the descriptor
        # count 18 -> 19, mappingReference 37 -> 38, and the .nq graph moves
        # for the first time on this module's account (11 quads).
        # 32 -> 33 and 92 -> 93: usc_section_oracle, which answers whether a
        # U.S.C. section exists at a given edition from the pinned OLRC
        # release point and the 1994-2024 annual archives. Same shape as
        # usc_act_index: a reader over sealed tables, no registry RESOURCE, so
        # registry-descriptors.nq is again unmoved.
        # 33 -> 34 and 93 -> 94: cfr_authority_notes, the sealed cache of 287
        # eCFR part authority notes. Both pins were left behind when that
        # module landed at 6fd787d1 and the classification check ahead of them
        # masked it, which is why they move two here rather than one.
        # 34 -> 35 and 94 -> 95: usc_disposition_tables, which reads the
        # printed 1994 disposition table so the section oracle can say what
        # became of a former Title 49 Appendix section. Same shape again: a
        # reader over a sealed directory, no registry RESOURCE, and
        # registry-descriptors.nq unmoved for the third time.
        # 35 -> 37 and 95 -> 97: the intake-ledger identity wave (2026-08-31).
        # iri_minting (seven urn:rkaf minters over the shapes the registry
        # already validates) and agency_crosswalk (the sealed 2026-08-02
        # FR/regulations.gov crosswalk as derived in-house reference data).
        # Same shape a fourth time: no registry RESOURCE, so the indexed
        # counts hold still while both module counts move by two.
        # 37 -> 40: the 2026-08-31/09-01 correctness waves' three modules,
        # which landed unclassified and were masked because neither wave's
        # audit set included this file. eo_roster is the EO existence oracle
        # (REF-057), hand_validated_interpretations the curated-assertion layer
        # (REF-058), infrastructure.invariants holds assert_acyclic. All three
        # are implementation beside usc_section_oracle and cfr_authority_notes:
        # they answer questions about a corpus rather than contributing a row.
        # 40 -> 41: `term_explanation` joins as an implementation module
        # (REF-069's router). It reads the registry and publishes no atlas
        # resource, so it classifies where `act_resolution` does.
        # 41 -> 45 and 101 -> 105: the same four support modules as the index
        # pin (ecfr, uscode_cache, uslm, xml_text). None publishes a registry
        # RESOURCE, so the indexed counts hold while both module counts move
        # by four. The 97 -> 100 step (the 2026-08-31/09-01 wave's three
        # modules) is recorded beside the index pin.
        # 45 -> 44 and 105 -> 104: infrastructure.zyte_transport is deleted
        # for SpicyDocs' `spicy_docs.sources.zyte` (B14); it published nothing.
        # The pinned Congress.gov glossary is an offline reference, without an Atlas resource placement.
        # 45 -> 46 and 105 -> 106: `omb_inventory` is an offline dated OIRA OMB control-number lookup module.
        # 46 -> 47 and 106 -> 107: `govinfo_shapes` (REF-082) is a GovInfo package-ID grammar facade; no resource.
        # 47 -> 48 and 107 -> 108: `executive_orders` (REF-101) is a table of orders and their links; no resource.
        "implementationModuleCount": 48,
        "indexedResourceCount": 104,
        "indexedWithoutExactReleaseCount": 99,
        "registryModuleCount": 108,
        "releaseReadyIndexedResourceCount": 5,
        # REF-033 ring corrections move three catalog kinds: the LDA general
        # issue codes and the NASA technology taxonomy are code lists (the
        # readers' own text), and the GNIS file layout is publisher-written
        # structure, not an identifier authority. REF-034 retires the AGROVOC
        # and NALT rows and the closed EPA row (mappingReference 12 -> 10,
        # subjectVocabulary 7 -> 6) and adds the GAO Form 41217 code list
        # (codeList 25 -> 26); three registry modules land with index rows
        # (75 -> 78, source modules 50 -> 53).
        # REF-035 restores the mapping-reference count to 12 with the two
        # independently checked mapping-only sources.
        # REF-038 adds the regulations.gov entity-identity mapping release.
        # The OFR CFR List of Subjects part index is publisher-written CFR
        # structure, so it lands as a structural schema (10 -> 11).
        "resourceKindCounts": {
            "classification": 6,
            "codeList": 26,
            "historicalVocabulary": 1,
            "identifierAuthority": 20,
            "mappingReference": 44,
            "resourceFamily": 1,
            "sourceAssignedVocabulary": 8,
            "structuralSchema": 11,
            "subjectVocabulary": 6,
        },
        "sourceModuleCount": 60,
    }
    assert all(values == [] for values in generated["unsupported"].values())


def test_profile_map_rejects_an_unmapped_catalog_kind() -> None:
    """A catalog resource kind absent from the profile map is refused, naming the kind."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(catalog)
    changed["resources"][0]["resourceKind"] = "newRegistryShape"

    with pytest.raises(coverage.RegistryCoverageError, match="unmapped=.*newRegistryShape"):
        coverage.validate_profile_map(profiles, changed)


def test_coverage_rejects_an_unknown_indexed_resource() -> None:
    """An index row naming a resource outside the catalog is refused."""

    catalog, index, profiles = _inputs()
    changed = copy.deepcopy(index)
    changed["rows"][0]["resourceId"] = "not-in-the-resource-catalog"

    with pytest.raises(coverage.RegistryCoverageError, match="not present in the resource catalog"):
        coverage.build_registry_coverage(
            catalog,
            changed,
            profiles,
            repository_root=ROOT,
        )


def test_coverage_rejects_an_unknown_indexed_source_module() -> None:
    """An index row naming a module that is not a current registry module is refused."""

    catalog, index, profiles = _inputs()
    changed = copy.deepcopy(index)
    changed["rows"][0]["sourceModule"] = "refspec.registry.not_a_real_module"

    with pytest.raises(coverage.RegistryCoverageError, match="does not name a current registry module"):
        coverage.build_registry_coverage(
            catalog,
            changed,
            profiles,
            repository_root=ROOT,
        )


def test_profile_map_rejects_duplicate_resource_kind_coverage() -> None:
    """A resource kind covered by two profiles is refused."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["profiles"][1]["resourceKinds"].append("subjectVocabulary")
    changed["profileDigest"] = coverage._profile_digest(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="must not contain duplicates"):
        coverage.validate_profile_map(changed, catalog)


def test_profile_map_requires_relation_policies() -> None:
    """A profile map without its relationPolicies block is refused."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    del changed["relationPolicies"]

    with pytest.raises(coverage.RegistryCoverageError, match=r"missing=.*relationPolicies"):
        coverage.validate_profile_map(changed, catalog)


def test_cross_ring_relation_policy_is_the_closed_directed_matrix() -> None:
    """The only cross-ring policies are entity to legalIdentity, entity to subject and legalIdentity to subject."""

    catalog, _, profiles = _inputs()

    coverage.validate_profile_map(profiles, catalog)

    assert {
        (row["sourceRing"], row["targetRing"], tuple(row["predicates"]))
        for row in profiles["crossRingRelationPolicies"]
    } == {
        (
            "entity",
            "legalIdentity",
            (coverage.ATLAS_NAMESPACE + "referencesLegalIdentity",),
        ),
        (
            "entity",
            "subject",
            (coverage.ATLAS_NAMESPACE + "hasIndexedSubject",),
        ),
        (
            "legalIdentity",
            "subject",
            (coverage.ATLAS_NAMESPACE + "hasIndexedSubject",),
        ),
    }


def test_cross_ring_relation_policy_rejects_reversal_and_skos_predicates() -> None:
    """A reversed ring pair or a SKOS predicate in the cross-ring matrix is refused."""

    catalog, _, profiles = _inputs()
    reversed_pair = copy.deepcopy(profiles)
    row = reversed_pair["crossRingRelationPolicies"][1]
    row["sourceRing"], row["targetRing"] = row["targetRing"], row["sourceRing"]
    row["sourceResourceClass"], row["targetResourceClass"] = (
        row["targetResourceClass"],
        row["sourceResourceClass"],
    )
    _resign(reversed_pair)

    with pytest.raises(coverage.RegistryCoverageError, match="closed Atlas 3.1 matrix"):
        coverage.validate_profile_map(reversed_pair, catalog)

    skos_predicate = copy.deepcopy(profiles)
    skos_predicate["crossRingRelationPolicies"][0]["predicates"] = [coverage.SKOS_NAMESPACE + "related"]
    _resign(skos_predicate)

    with pytest.raises(coverage.RegistryCoverageError, match="only Atlas predicates"):
        coverage.validate_profile_map(skos_predicate, catalog)


def test_relation_policies_require_four_sorted_ring_rows() -> None:
    """The four semantic rings must each appear once, in sorted order."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0], changed["relationPolicies"][1] = (
        changed["relationPolicies"][1],
        changed["relationPolicies"][0],
    )
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="four semantic rings once"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_rows_have_closed_keys() -> None:
    """An unexpected key on a relation-policy row is refused."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["unexpected"] = True
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match=r"extra=.*unexpected"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_assertion_predicates_have_closed_keys() -> None:
    """Each assertion kind must map to exactly its reviewed predicate set."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    del changed["relationPolicies"][0]["assertionPredicates"]["SourceAssignment"]
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match=r"missing=.*SourceAssignment"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_predicate_lists_must_not_be_empty() -> None:
    """An empty predicate list for an assertion kind is refused."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["assertionPredicates"]["MappingAssertion"] = []
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="must not be empty"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_predicate_lists_must_be_unique_and_sorted() -> None:
    """A repeated predicate refuses, and an unsorted predicate list refuses."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    predicates = changed["relationPolicies"][0]["assertionPredicates"]["NativeRelationAssertion"]
    predicates.append(predicates[0])
    predicates.sort()
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="must not contain duplicates"):
        coverage.validate_profile_map(changed, catalog)

    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["assertionPredicates"]["NativeRelationAssertion"].reverse()
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="must be sorted"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_predicates_must_be_absolute_iris() -> None:
    """A bare predicate name is refused as not an absolute IRI."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["assertionPredicates"]["MappingAssertion"] = ["sameEntityAs"]
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="must be an absolute IRI"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_resource_class_must_match_its_ring() -> None:
    """A resource class belonging to another ring is refused, naming the ring."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["resourceClass"] = coverage.ATLAS_NAMESPACE + "ValueResource"
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="for ring 'entity'"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_rejects_predicates_outside_the_allowed_namespaces() -> None:
    """A predicate in a foreign namespace is refused as unsupported."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["assertionPredicates"]["MappingAssertion"] = ["https://example.org/sameEntityAs"]
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="unsupported predicate"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_allows_skos_predicates_only_in_the_subject_cell() -> None:
    """A SKOS predicate outside the subject cell is refused."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    changed["relationPolicies"][0]["assertionPredicates"]["MappingAssertion"] = [coverage.SKOS_NAMESPACE + "exactMatch"]
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="unsupported predicate"):
        coverage.validate_profile_map(changed, catalog)


def test_relation_policy_rejects_a_predicate_assigned_to_two_cells() -> None:
    """One predicate claimed by two assertion kinds is refused as duplicated."""

    catalog, _, profiles = _inputs()
    changed = copy.deepcopy(profiles)
    duplicate = changed["relationPolicies"][0]["assertionPredicates"]["MappingAssertion"][0]
    predicates = changed["relationPolicies"][0]["assertionPredicates"]["NativeRelationAssertion"]
    predicates.append(duplicate)
    predicates.sort()
    _resign(changed)

    with pytest.raises(coverage.RegistryCoverageError, match="is duplicated in"):
        coverage.validate_profile_map(changed, catalog)
