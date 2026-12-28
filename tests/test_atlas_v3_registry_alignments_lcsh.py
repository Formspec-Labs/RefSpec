"""Tests for the REF-040 consolidated LCSH release.

Real-data assertions run behind one module-scoped fixture gated on the pinned
bulk file, LC external-links archive, EuroVoc-LCSH alignment, FAST archives and
the Northwestern MeSH-LCSH mapping (see ``gather_referenced_lcsh_iris``), kept
to one fixture because this release's own full-corpus scan takes tens of seconds.
"""

from __future__ import annotations

import gzip
import importlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

import pytest
from rdflib import URIRef
from rdflib.namespace import SKOS

from conftest import LCSH_RELEASE_GROUP, missing_pinned_input
from refspec.atlas.v3_registry_alignments_lcsh import (
    LCSH_BULK_FILENAME,
    LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
    LCSH_CONSOLIDATED_RELEASE_KEY,
    LCSH_CONSOLIDATED_RELEASE_KEYS,
    RETIRED_LCSH_ENDPOINT_RELEASE_KEYS,
    _relations,
    _resource,
    _resource_labels,
    gather_referenced_lcsh_iris,
    load_lcsh_consolidated_release,
)
from refspec.registry import fast_topical
from refspec.registry import lc_external_links as external
from refspec.registry import lcsh_mesh_mapping as mesh_lcsh
from refspec.registry.eurovoc_lcsh_alignment import EUROVOC_LCSH_ALIGNMENT_FILENAME
from refspec.registry.lcsh_topical import LcshTopicalLabel, LcshTopicalRecord

ROOT = Path(__file__).resolve().parents[1]

# One xdist worker loads the release for every test here (conftest.LCSH_RELEASE_GROUP).
pytestmark = LCSH_RELEASE_GROUP


def _generator_module():
    """Import ``generate_atlas_v3_full`` from tools/ with that directory temporarily on sys.path."""

    sys.path.insert(0, str(ROOT / "tools"))
    try:
        return importlib.import_module("generate_atlas_v3_full")
    finally:
        sys.path.remove(str(ROOT / "tools"))


SOURCE_ROOT = Path(os.environ.get("REFSPEC_REAL_DATA_ROOT", ROOT)) / "output" / "registry-real-data-sources"
REQUIRED_FILES = (
    SOURCE_ROOT / "lcsh-subjects-madsrdf-2026-08-06.jsonld.gz",
    SOURCE_ROOT / "eurovoc-lcsh-alignment-20240711.rdf",
    SOURCE_ROOT / external.LC_EXTERNAL_LINKS_FILENAME,
    SOURCE_ROOT / "mesh-lcsh-mapping-20210325.zip",
)
HAS_REAL_SOURCES = all(path.is_file() for path in REQUIRED_FILES)

# The real deprecated record this release's fidelity spec and the
# lcsh_topical mutation battery are both modeled on.
KNOWN_DEPRECATED_IRI = "http://id.loc.gov/authorities/subjects/sh00000273"
KNOWN_USE_INSTEAD = frozenset(
    {
        "http://id.loc.gov/authorities/subjects/sh2021004026",
        "http://id.loc.gov/authorities/subjects/sh2021004027",
    }
)


@pytest.fixture(scope="module")
def release():
    """Load the consolidated release once per module, skipping when the pinned sources are not cached."""

    if not HAS_REAL_SOURCES:
        missing_pinned_input("pinned LCSH consolidation sources are not cached")
    return load_lcsh_consolidated_release(SOURCE_ROOT)


def test_release_identity_and_shape(release) -> None:
    """Pins the release key, IRI, ring/profile/scope, and the preserved native assertions."""

    assert release.key == LCSH_CONSOLIDATED_RELEASE_KEY
    assert release.atlas_release_iri == LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI
    assert release.ring == "subject"
    assert release.profile == "conceptScheme"
    assert release.scope == "captureSubset"
    assert len(release.resources) == 518_125
    assert len(release.relations) == 326_183
    assert len({resource.iri for resource in release.resources}) == 518_125


def test_release_metadata_states_the_scope_honestly(release) -> None:
    """Pins the capture-subset metadata: current and retained-deprecated
    counts, the publisher total, and the scope statement.
    """

    metadata = release.metadata
    assert metadata["currentHeadingCount"] == 513_210
    assert metadata["deprecatedHeadingsRetainedCount"] == 4_915
    assert metadata["deprecatedTotalInPublisherFile"] == 7_845
    assert metadata["deprecatedHeadingsExcludedCount"] == 7_845 - 4_915
    assert metadata["linesScanned"] == 521_055
    assert metadata["completePublisherRelease"] is False
    assert metadata["consolidatesRetiredReleases"] == list(RETIRED_LCSH_ENDPOINT_RELEASE_KEYS)
    assert "mapping-only" in metadata["scopeStatement"]
    assert "deprecated" in metadata["scopeStatement"]
    # REF-040's prior selection is still a subset. Every additional deprecated
    # record is a note source or an endpoint of an explicit LC successor link.
    old = gather_referenced_lcsh_iris(SOURCE_ROOT)
    deprecated = [r for r in release.resources if r.status == "deprecated"]
    assert sum(r.iri in old for r in deprecated) == 1_627
    targets = {iri for r in deprecated for iri in r.native_payload["deprecation"]["useInsteadIris"]}
    assert all(
        r.iri in old or r.notes or r.iri in targets or r.native_payload["deprecation"]["useInsteadIris"]
        for r in deprecated
    )
    assert metadata["relationCounts"] == {
        "madsrdf:hasBroaderAuthority": 301_442,
        "madsrdf:hasNarrowerAuthority": 288,
        "madsrdf:hasReciprocalAuthority": 23_104,
        "madsrdf:useInstead": 1_349,
        "narrowerMirrored": 301_438,
        "reciprocalBlank": 28,
        "reciprocalInactive": 2,
        "reciprocalSelf": 1,
        "useInsteadSelf": 4,
        "useInsteadUnavailable": 3_261,
    }


def test_retains_the_known_deprecated_member_with_lc_status_verbatim(release) -> None:
    """A known deprecated heading keeps its status, useInstead targets and
    deletion note, with its variantLabel as the only preferred label.
    """

    resource = next(r for r in release.resources if r.iri == KNOWN_DEPRECATED_IRI)

    assert resource.status == "deprecated"
    deprecation = resource.native_payload["deprecation"]
    assert deprecation["deprecated"] is True
    assert set(deprecation["useInsteadIris"]) == KNOWN_USE_INSTEAD
    assert deprecation["deletionNote"] is not None
    assert "madsrdf:DeprecatedAuthority" in resource.native_payload["authorityTypes"]
    # A deprecated member's only label is its variantLabel, carried as this
    # release's preferred label; nothing here resolves useInstead into a
    # displayed successor.
    preferred = [label for label in resource.labels if label.role == "preferred"]
    assert len(preferred) == 1
    assert preferred[0].value == "Child concentration camp inmates"


def test_a_current_member_carries_no_deprecation_claim(release) -> None:
    """A current member states deprecated False, no useInstead targets, and no deletion note."""

    resource = next(r for r in release.resources if r.status == "current")

    deprecation = resource.native_payload["deprecation"]
    assert deprecation["deprecated"] is False
    assert deprecation["useInsteadIris"] == []
    assert deprecation["deletionNote"] is None


def test_referenced_deprecated_member_use_instead_targets_are_absolute_iris(release) -> None:
    """Every useInstead target is carried verbatim under the LC authority space, unfiltered by scheme."""
    # A successor is not always another subject: LC sometimes merges a
    # deprecated subject heading into a name authority
    # (id.loc.gov/authorities/names/...). This release does not resolve or
    # filter useInstead by scheme; it carries whatever LC states.
    for resource in release.resources:
        if resource.status != "deprecated":
            continue
        for iri in resource.native_payload["deprecation"]["useInsteadIris"]:
            assert iri.startswith("http://id.loc.gov/authorities/")


def test_consolidated_release_is_cached_across_callers(release) -> None:
    """A second load returns the identical object rather than rebuilding the release."""
    assert load_lcsh_consolidated_release(SOURCE_ROOT) is release


def test_release_declares_every_file_its_selection_actually_reads(release) -> None:
    """The release declares all nine input pins its selection actually reads.

    fix4 review finding 2: the retired endpoint loader declared the bulk pin plus
    its external and selection pins, and ``gather_referenced_lcsh_iris`` reads the
    same shape of sources -- the EuroVoc-LCSH alignment, LC external-links,
    MeSH-LCSH mapping and every pinned FAST archive -- so declaring only the bulk
    pin claimed one file where the release read nine. The bulk file stays first
    because ``generate_atlas_v3_full``'s ``_adapt_registry_release`` keys the
    emitted digest and path off it.
    """

    filenames = [Path(pin.logical_path).name for pin in release.inputs]
    assert len(filenames) == len(set(filenames)), "an input pin repeats"
    # The bulk file stays the primary parse source generate_atlas_v3_full's
    # _adapt_registry_release keys the emitted digest/path off of.
    assert filenames[0] == LCSH_BULK_FILENAME
    assert set(filenames) == {
        LCSH_BULK_FILENAME,
        EUROVOC_LCSH_ALIGNMENT_FILENAME,
        external.LC_EXTERNAL_LINKS_FILENAME,
        mesh_lcsh.LCSH_MESH_MAPPING_FILENAME,
        fast_topical.FAST_TOPICAL_NATIVE_BASE_PIN.filename,
        *(pin.filename for pin in fast_topical.FAST_TOPICAL_CHANGE_PINS),
    }
    assert len(release.inputs) == 9


def test_referenced_selection_pins_are_cached_and_include_fast_inputs() -> None:
    """The eight referenced-selection pins are cached across calls and ordered
    EuroVoc, external, MeSH, then the five FAST pins.
    """

    from refspec.atlas.v3_registry_alignments_lcsh import _lcsh_referenced_selection_pins

    if not HAS_REAL_SOURCES:
        missing_pinned_input("pinned LCSH consolidation sources are not cached")
    first = _lcsh_referenced_selection_pins(SOURCE_ROOT)
    second = _lcsh_referenced_selection_pins(SOURCE_ROOT)
    assert first is second
    assert len(first) == 8  # eurovoc + external + mesh + 5 FAST pins
    assert first[0].logical_path.endswith(EUROVOC_LCSH_ALIGNMENT_FILENAME)
    assert first[1].logical_path.endswith(external.LC_EXTERNAL_LINKS_FILENAME)
    assert first[2].logical_path.endswith(mesh_lcsh.LCSH_MESH_MAPPING_FILENAME)


def test_recipe_closure_pins_this_module() -> None:
    """The adapter recipe's closure must list this module as one of its inputs."""

    generator = _generator_module()
    recipe_inputs = generator._adapter_recipe_inputs(
        key=LCSH_CONSOLIDATED_RELEASE_KEY,
        kind="sourceRelease",
        source_module="refspec.registry.lcsh_topical",
    )
    pinned_paths = {row["path"] for row in recipe_inputs}
    assert "src/refspec/atlas/v3_registry_alignments_lcsh.py" in pinned_paths


def test_recipe_closure_release_keys_constant_is_ready_for_the_group_wiring() -> None:
    """The cross-file fix's constant already exists and names exactly this release, so wiring it is two lines."""
    # The constant the cross-file fix needs to import already exists and names
    # exactly this release, so wiring it up is a two-line change once made.
    assert LCSH_CONSOLIDATED_RELEASE_KEYS == frozenset({LCSH_CONSOLIDATED_RELEASE_KEY})


def test_resource_labels_prefers_authoritative_label_and_deduplicates() -> None:
    """Labels prefer the authoritative preferred label, deduplicate by value,
    and demote variant labels to alternates.
    """

    record = LcshTopicalRecord(
        concept_iri="https://example.test/lcsh/one",
        lccn=None,
        preferred_label=LcshTopicalLabel(value="Main heading", language="en"),
        variant_labels=(
            LcshTopicalLabel(value="Main heading", language="en-Latn"),
            LcshTopicalLabel(value="Search synonym", language="en-Latn"),
            LcshTopicalLabel(value="Terme francais", language="fr"),
        ),
        broader_iris=(),
        authority_types=("madsrdf:Authority",),
        source_url="https://example.test/lcsh.ndjson",
        line_number=1,
        raw_line=b"{}",
    )

    labels = _resource_labels(record)

    assert [(label.value, label.role, label.language) for label in labels] == [
        ("Main heading", "preferred", "en"),
        ("Search synonym", "alternate", "en"),
    ]


def test_resource_labels_uses_variant_label_field_for_a_deprecated_record() -> None:
    """A deprecated record's variantLabel becomes its preferred label, sourced from ``line-1:madsrdf:variantLabel``."""

    record = LcshTopicalRecord(
        concept_iri="https://example.test/lcsh/deprecated-one",
        lccn=None,
        preferred_label=LcshTopicalLabel(value="Old heading", language="en"),
        variant_labels=(),
        broader_iris=(),
        authority_types=("madsrdf:DeprecatedAuthority", "madsrdf:Topic", "madsrdf:Variant"),
        source_url="https://example.test/lcsh.ndjson",
        line_number=1,
        raw_line=b"{}",
        use_instead_iris=("https://example.test/lcsh/new-one",),
    )

    labels = _resource_labels(record)

    assert len(labels) == 1
    assert labels[0].role == "preferred"
    assert labels[0].value == "Old heading"
    assert labels[0].source_path == "line-1:madsrdf:variantLabel"


def test_lcsh_release_preserves_every_note_and_collection_code(release) -> None:
    codes = Counter(code for row in release.resources for code in row.notations if code.startswith("collection_"))
    assert codes["collection_Subdivisions"] == 49_007
    assert codes["collection_LCSHAuthorizedHeadings"] == 463_434
    assert codes["collection_UntracedReference"] == 628
    noted = [row for row in release.resources if row.notes]
    assert len(noted) == 13_308
    assert sum(len(row.notes) for row in noted) == 13_769
    assert sum(len(row.native_payload["catalogingNotes"]) for row in noted) == 3_871
    assert all(row.definition is None for row in noted)
    assert all(list(row.notes) == row.native_payload["notes"] for row in noted)


def test_lcsh_release_checks_hierarchy_and_preserves_only_authored_directions(release) -> None:
    generator = _generator_module()
    remap = str(generator.ATLAS.thesaurusRelated)
    triples = {(URIRef(r.subject), URIRef(r.predicate), URIRef(r.object)): () for r in release.relations}
    assert len(triples) == len(release.relations)
    generator.ATLAS_VALIDATE._check_skos_integrity(triples)
    moved = {(r.subject, r.object) for r in release.relations if r.predicate == remap}
    assert len(moved) == 385
    assert len({frozenset(pair) for pair in moved}) == 205
    assert (
        sum(
            (URIRef(a), SKOS.broader, URIRef(b)) in triples or (URIRef(b), SKOS.broader, URIRef(a)) in triples
            for a, b in moved
        )
        == 23
    )
    del triples

    # Read just the two source fields independently, ignoring embedded graph stubs.
    active = {r.iri for r in release.resources if r.status == "current"}
    members = active.union(r.iri for r in release.resources if r.status == "deprecated")
    associations, successors = set(), set()
    with gzip.open(SOURCE_ROOT / LCSH_BULK_FILENAME, "rb") as raw:
        for line in raw:
            if b'"madsrdf:hasReciprocalAuthority"' not in line and b'"madsrdf:useInstead"' not in line:
                continue
            document = json.loads(line)
            subject = "http://id.loc.gov" + document["@id"]
            authority = next(node for node in document["@graph"] if node["@id"] == subject)
            for key, pairs in (("madsrdf:hasReciprocalAuthority", associations), ("madsrdf:useInstead", successors)):
                refs = authority.get(key, [])
                pairs.update((subject, ref["@id"]) for ref in (refs if isinstance(refs, list) else [refs]))
    assert len(associations) == 23_135
    assert len(successors) == 4_614
    emitted = {(r.subject, r.object) for r in release.relations if r.predicate in {str(SKOS.related), remap}}
    assert emitted == {(s, o) for s, o in associations if s != o and o in active}
    assert sum((o, s) not in emitted for s, o in emitted) == 328
    assert {(r.subject, r.object) for r in release.relations if r.predicate == str(generator.ATLAS.thesaurusUse)} == {
        (s, o) for s, o in successors if s != o and o in members
    }
    assert successors == {
        (r.iri, target) for r in release.resources for target in r.native_payload["deprecation"]["useInsteadIris"]
    }


def _heading(key, **fields):
    return LcshTopicalRecord(
        concept_iri=f"https://example.test/{key}",
        preferred_label=LcshTopicalLabel(key, "en"),
        variant_labels=(),
        source_url="https://example.test/subjects",
        line_number=1,
        raw_line=b"{}",
        **{"broader_iris": (), "authority_types": ("madsrdf:Authority",), "lccn": None, **fields},
    )


def test_lcsh_no_fabricated_reverse_no_duplicate_parent_and_no_new_cycle() -> None:
    a, b, c, d, old, missing = (f"https://example.test/{key}" for key in ("a", "b", "c", "d", "old", "missing"))
    rows = [
        _heading("a", narrower_iris=(b,), reciprocal_iris=(a, c, d, old, missing), blank_reciprocal_count=1),
        _heading("b", broader_iris=(a,), narrower_iris=(c,)),
        _heading("c", narrower_iris=(a, c, missing)),
        _heading("d"),
        _heading("old", authority_types=("madsrdf:DeprecatedAuthority",), use_instead_iris=(d, d, missing, old)),
    ]
    relations, counts = _relations(rows)
    assert len(relations) == 5
    assert {(r.subject, r.predicate, r.object) for r in relations} == {
        (a, "https://refspec.org/ns/atlas/v3#thesaurusRelated", c),
        (a, str(SKOS.related), d),
        (b, str(SKOS.broader), a),
        (b, str(SKOS.narrower), c),
        (old, "https://refspec.org/ns/atlas/v3#thesaurusUse", d),
    }
    assert counts["narrowerCycle"] == 2
    assert counts["narrowerMirrored"] == counts["narrowerUnavailable"] == 1
    assert counts["reciprocalSelf"] == counts["reciprocalBlank"] == 1
    assert counts["reciprocalInactive"] == 2
    assert counts["useInsteadSelf"] == counts["useInsteadUnavailable"] == 1
    moved = next(r for r in relations if r.object == c and r.subject == a)
    assert moved.source_payload["publisherRelation"]["publisherField"] == "madsrdf:hasReciprocalAuthority"
    _generator_module()._transformed_relation_evidence(moved)


def test_lcsh_collection_is_available_in_the_parquet_resource_row() -> None:
    from refspec.atlas.compact_pack import CompactRecordRole
    from refspec.atlas.parquet_tables import parquet_row

    collection = "http://id.loc.gov/authorities/subjects/collection_Subdivisions"
    note = "Use under individual plants."
    record = _heading("subdivision", lccn="sh 123", collection_iris=(collection,), notes=(note,))
    resource = _resource(record)
    assert resource.native_payload["collectionIris"] == [collection]
    assert resource.native_payload["catalogingNotes"] == [note]
    projected = parquet_row(
        CompactRecordRole.RESOURCE,
        {
            "id": resource.iri,
            "sourceRecord": "urn:source",
            "scheme": "urn:scheme",
            "release": LCSH_CONSOLIDATED_ATLAS_RELEASE_IRI,
            "semanticRing": "subject",
            "resourceProfile": "conceptScheme",
            "notations": list(resource.notations),
            "definition": resource.definition,
            "notes": list(resource.notes),
        },
    )
    assert projected["notations"] == ["sh 123", "collection_Subdivisions"]
    assert projected["definition"] is None
    assert projected["notes"] == [note]
