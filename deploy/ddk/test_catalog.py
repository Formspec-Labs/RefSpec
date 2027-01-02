"""Offline negative checks and an opt-in full rehearsal over the selected public inputs."""

import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import catalog as refspec_catalog
import civic_lists
import publish as refspec_publish
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from catalog import (
    CATALOG,
    COLUMNS,
    CONCEPT,
    LINKING_TABLES,
    LOOKUPS,
    ORG,
    PREFIX,
    PUBLISHER_DISCOVERY_EXT,
    PUBLISHERS,
    TABLES,
    build,
    discovery_record,
    relationships,
    table_spec,
)
from civic_lists import FR_TOPIC_PREFIX, PSC_WORKBOOK, committed_civic_tables, source_directory, write_civic_tables
from courts_nos_tables import COURTS_NOS_CAUTIONS, COURTS_NOS_TERMS, COURTS_NOS_UNKNOWNS
from ddk.catalog_access import endpoint_matches_row
from ddk.catalog_delivery import load_catalog_artifacts
from ddk.documents import validate_document
from publish import R2, stage_data
from publisher_discovery import (
    DISCOVERY,
    PROJECT,
    apply_review,
    check_disclosure,
    reviewed_discovery,
)
from publisher_discovery import (
    ROOT as DDK_ROOT,
)
from rulemaking_posture_tables import RULEMAKING_POSTURE_SCHEMAS, RULEMAKING_POSTURE_TERMS
from sources import (
    PACK_ONLY,
    PEERS,
    RELATED_INVERSE,
    ROOT,
    SKOS_RELATED,
    complete_related,
    digest,
    fr_resources,
    pinned,
    validate_related,
    with_fr_resource,
    with_spine_targets,
)

from refspec.atlas.agency_registry_codes import USASPENDING_AGENCY_CODES_PATH, USASPENDING_AGENCY_CODES_URL
from refspec.atlas.v3_registry_alignments_subject import load_fr_topic_lcsh_mapping_release
from refspec.civic.subjects import SPINE_BUNDLE
from refspec.registry.naics_psc_codes import NAICS_CODES_2022_XLSX, NaicsPscSourceDriftError

CIVIC_ROWS = {
    "naics": 2_125,
    "naics-hierarchy": 2_125,
    "psc": 2_344,
    "fec-codes": 129,
    "usc-titles": 53,
    "agency-crosswalks": 467,
    "fr-topic-entity-links": 76,
}
ROSTER_SCHEMES = {
    "sam-org": "urn:ref:atlas-resource-scheme:federal-hierarchy",
    "opm-agency": "urn:ref:atlas-resource-scheme:opm-ehri-workforce-codes:agency-subelement",
    "treasury-account": "urn:ref:atlas-resource-scheme:treasury-account-symbol-structure",
}


def test_publisher_imports_shared_civic_tables_in_a_clean_process():
    subprocess.run(
        [
            sys.executable,
            "-E",
            "-c",
            """
import sys
import publish, catalog, sources
from refspec.civic import tables

assert not any("explorer/data" in path for path in sys.path)
assert publish.build is catalog.build
assert catalog.SCHEMAS is tables.SCHEMAS
assert sources.read_tables is tables.read_tables
""",
        ],
        cwd=Path(__file__).resolve().parent,
        check=True,
    )


def test_cached_bytes_and_traversal_are_refused(tmp_path):
    (tmp_path / "bad").write_bytes(b"stale")
    with pytest.raises(ValueError, match="digest"):
        pinned(tmp_path, "", "bad", "f" * 64)
    with pytest.raises(ValueError, match="outside"):
        pinned(tmp_path, "", "../bad", "f" * 64)


@pytest.mark.parametrize("keys", [["a", "a"], ["a", None]])
def test_agency_identity_requires_unique_nonnull_keys(tmp_path, keys):
    path = tmp_path / "orgs.parquet"
    pq.write_table(pa.table({"resource_iri": keys}), path)
    with pytest.raises(ValueError, match="key"):
        table_spec(ORG, path, path.name)


def test_agency_slug_must_be_a_unique_join_target(tmp_path):
    path = tmp_path / "orgs.parquet"
    pq.write_table(pa.table({"resource_iri": ["urn:example:a", "urn:example:b"], "slug": ["a", "a"]}), path)
    with pytest.raises(ValueError, match="key.*slug"):
        table_spec(ORG, path, path.name)


def test_civic_workbook_digest_drift_is_refused_before_writing_tables(tmp_path):
    path = tmp_path / NAICS_CODES_2022_XLSX.source.filename
    path.write_bytes(b"x" * NAICS_CODES_2022_XLSX.expected_byte_length)
    out = tmp_path / "out"
    with pytest.raises(NaicsPscSourceDriftError, match="digest drift"):
        list(write_civic_tables(out, tmp_path))
    assert not out.exists()


def check_civic_tables(files):
    for name, path in files.items():
        spec = table_spec(name, path, path.name)
        assert spec.members[0].rows == CIVIC_ROWS[name]
        properties = spec.contract["schema"][0]["properties"]
        assert {p["name"]: p.get("description") for p in properties} == COLUMNS[name]
        key = sorted((p for p in properties if p.get("primaryKey")), key=lambda p: p["primaryKeyPosition"])
        assert [p["name"] for p in key] == TABLES[name].keys.split()
        schema = pq.read_schema(path)
        optional = {"naics-hierarchy": {"parent_code"}, "fec-codes": {"description"}}.get(name, set())
        assert {field.name for field in schema if field.nullable} == optional
        assert {p["name"] for p in properties if not p["required"]} == optional
        discovery = discovery_record(spec)
        assert discovery["publishers"] == PUBLISHERS[name]
        if name in {"agency-crosswalks", "fr-topic-entity-links"}:
            assert (spec.role, spec.origin) == ("derived", "model")
            assert "AI reviewers" in discovery["cautions"][0]["summary"]
        elif name == "naics-hierarchy":
            assert (spec.role, spec.origin) == ("derived", "rule")
        else:
            assert (spec.role, spec.origin) == ("source_record", "publisher")
        assert ("kind:linking" in spec.contract.get("tags", [])) == (
            name in {"naics-hierarchy", "agency-crosswalks", "fr-topic-entity-links"}
        )


def test_committed_civic_tables_have_pinned_rows_and_column_descriptions(tmp_path, monkeypatch):
    monkeypatch.setenv("REFSPEC_REGISTRY_SOURCES", str(tmp_path))
    tables = committed_civic_tables()
    assert tables.keys() == {"fec-codes", "usc-titles", "agency-crosswalks", "fr-topic-entity-links"}
    assert ROSTER_SCHEMES.keys().isdisjoint(TABLES)
    files = {}
    for name, table in tables.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(table, path)
        files[name] = path
    check_civic_tables(files)
    titles = tables["usc-titles"]
    assert titles.schema.field("title").type == pa.int32()
    assert titles["title"].to_pylist() == [*range(1, 53), 54]
    assert titles["label"][0].as_py() == "General Provisions"
    fec = table_spec("fec-codes", files["fec-codes"], "fec-codes.parquet")
    assert fec.contract["version"] == "2.0.0"
    descriptions = {(r["kind"], r["code"]): r["description"] for r in pq.read_table(files["fec-codes"]).to_pylist()}
    assert sum(value is None for value in descriptions.values()) == 107
    assert all(value is None or value.strip() for value in descriptions.values())
    assert descriptions["party", "ACE"] is None
    assert descriptions["party", "LRU"] == "Also see RUP"
    code = next(p for p in fec.contract["schema"][0]["properties"] if p["name"] == "code")
    assert next(p["value"] for p in code["customProperties"] if p["property"] == "conceptKind") == "attribute"


def test_fec_v1_files_keep_their_required_description(tmp_path):
    path = tmp_path / "fec-codes.parquet"
    schema = pa.schema([field.with_nullable(False) for field in civic_lists.CIVIC_SCHEMAS["fec-codes"]])
    pq.write_table(schema.empty_table(), path)
    contract = table_spec("fec-codes", path, path.name).contract
    assert contract["version"] == "1.0.0"
    assert all(p["required"] for p in contract["schema"][0]["properties"])


def test_blank_registry_source_directory_uses_default(monkeypatch):
    monkeypatch.setenv("REFSPEC_REGISTRY_SOURCES", "")
    assert source_directory() == civic_lists.DEFAULT_SOURCES


@pytest.mark.parametrize(
    ("group", "filename", "change", "error"),
    [
        ("agency-crosswalks", "sam-org", lambda h, a, b: (h, a.rsplit("\t", 1)[0] + "\t ", b), "evidence_note"),
        ("agency-crosswalks", "sam-org", lambda h, a, b: (h, a + "\textra", b), "surplus columns"),
        ("agency-crosswalks", "opm-agency", lambda h, a, b: (h, a.rsplit("\t", 1)[0], b), "truncated columns"),
        (
            "agency-crosswalks",
            "opm-agency",
            lambda h, a, b: (h, a.replace("exact_official_name", "unreviewed"), b),
            "Unknown crosswalk basis",
        ),
        ("agency-crosswalks", "sam-org", lambda h, a, b: (h, a, a), "Duplicate source key"),
        (
            "fr-topic-entity-links",
            "agency",
            lambda h, a, b: (h, a.replace("exactMatch", "broadMatch"), b),
            "Invalid relation.*broadMatch",
        ),
        ("fr-topic-entity-links", "place", lambda h, a, b: (h.replace("provenance", "notes"), a, b), "TSV header"),
        ("fr-topic-entity-links", "place", lambda h, a, b: (h, a, a), "Duplicate Federal Register topic"),
    ],
)
def test_review_file_rejects_same_count_mutations(tmp_path, monkeypatch, group, filename, change, error):
    relative = Path(f"{group}-2026-12-28", f"{filename}-matches.tsv")
    evidence = civic_lists.EVIDENCE
    for path in evidence.glob("*-2026-12-28/*-matches.tsv"):
        if path.name in civic_lists.CIVIC_INPUT_DIGESTS:
            copy = tmp_path / path.relative_to(evidence)
            copy.parent.mkdir(exist_ok=True)
            copy.write_bytes(path.read_bytes())
    monkeypatch.setattr(civic_lists, "EVIDENCE", tmp_path)
    path = tmp_path / relative
    original = path.read_text(encoding="utf-8").splitlines()
    mutated = "\n".join([*change(*original[:3]), *original[3:], ""]).encode()
    assert len(mutated.splitlines()) == len(original)
    path.write_bytes(mutated)
    with pytest.raises(ValueError, match="digest mismatch"):
        committed_civic_tables()
    monkeypatch.setitem(civic_lists.CIVIC_INPUT_DIGESTS, path.name, sha256(mutated).hexdigest())
    with pytest.raises(ValueError, match=error):
        committed_civic_tables()


def test_usc_titles_rejects_duplicate_json_keys(tmp_path, monkeypatch):
    path = tmp_path / "usc-titles.json"
    raw = civic_lists.USC_TITLES.read_bytes().replace(b' "2":', b' "1":')
    path.write_bytes(raw)
    monkeypatch.setattr(civic_lists, "USC_TITLES", path)
    with pytest.raises(ValueError, match="digest mismatch"):
        committed_civic_tables()
    monkeypatch.setitem(civic_lists.CIVIC_INPUT_DIGESTS, path.name, sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="Duplicate key"):
        committed_civic_tables()


def test_civic_workbooks_have_pinned_rows_and_column_descriptions(tmp_path):
    directory = source_directory()
    if not all((directory / filename).is_file() for filename in (NAICS_CODES_2022_XLSX.source.filename, PSC_WORKBOOK)):
        pytest.skip("Set REFSPEC_REGISTRY_SOURCES to the pinned NAICS and PSC workbooks")
    files = dict(write_civic_tables(tmp_path, directory))
    assert set(files) == CIVIC_ROWS.keys()
    check_civic_tables({name: files[name] for name in ("naics", "naics-hierarchy", "psc")})
    psc = table_spec("psc", files["psc"], "psc.parquet")
    category = next(p["description"] for p in psc.contract["schema"][0]["properties"] if p["name"] == "category")
    assert category == (
        "Level 1 procurement category (or parent category code where Level 1 is absent) "
        "as recorded in the April 2025 PSC manual."
    )
    naics = set(pq.read_table(files["naics"])["code"].to_pylist())
    hierarchy = pq.read_table(files["naics-hierarchy"])
    assert set(hierarchy["code"].to_pylist()) == naics
    assert {None} < set(hierarchy["parent_code"].to_pylist()) <= naics | {None}
    assert set(hierarchy["sector_code"].to_pylist()) <= naics


def test_only_linking_tables_are_marked(tmp_path):
    assert LINKING_TABLES <= TABLES.keys()
    path = tmp_path / "table.parquet"
    keys = {name: TABLES[name].keys.split() for name in ("atlas-relations", "atlas-concepts")}
    marked = {}
    for name, columns in keys.items():
        pq.write_table(pa.table({column: ["a"] for column in columns}), path)
        marked[name] = table_spec(name, path, path.name).contract.get("tags")
    assert marked == {"atlas-relations": ["kind:linking"], "atlas-concepts": None}


def test_links_have_their_own_ids_and_start_from_a_published_table():
    links = list(relationships())
    assert len({link["id"] for link in links}) == len(links)
    for link in links:
        assert link["source"]["dataset"] in TABLES
        assert "catalog" in link["target"] or link["target"]["dataset"] in TABLES
        assert len(link["source"]["paths"]) == len(link["target"]["paths"])


def test_only_relations_require_concepts_and_cfr_sections_describe_ranges():
    links = list(relationships())
    assert not any(
        r["source"]["dataset"] == "atlas-concepts" and r["target"]["dataset"] == "atlas-relations" for r in links
    )
    local = [r for r in links if r["source"]["paths"] == [[{"field": "concept_resource"}]]]
    assert {r["source"]["dataset"] for r in local} == {"agency-projection", "civic-hub-policy-spine"}
    for link in local:
        assert link["target"] == {"dataset": "atlas-concepts", "paths": [[{"field": "resource"}]]}
        assert (link["resolution"], link["nulls"]) == ("required", "skip")
    edges = [r for r in links if r["source"]["dataset"] == "atlas-relations"]
    assert {r["source"]["paths"][0][0]["field"] for r in edges} == {"subject", "object"}
    for edge in edges:
        assert edge["target"] == {"dataset": "atlas-concepts", "paths": [[{"field": "resource"}]]}
        assert (edge["cardinality"], edge["resolution"]) == ("many_to_one", "required")
    (sections,) = (
        r
        for r in links
        if r["source"]["dataset"] == "cfr-part-authorities" and r["target"]["dataset"] == "usc-section-names"
    )
    assert "basis = 'cited'" in sections["meaning"]
    assert "removed by this law" in TABLES["law-code-sections"].technical_notes


def test_oracle_links_select_one_current_entry_and_exclude_annual_appendices():
    path = ROOT / "research/evidence/usc-section-oracle-2026-08-24/usc-oracle-sections.parquet"
    rows = pq.read_table(path, filters=[("title", "=", 10), ("section", "in", ["2891", "2892"])]).to_pylist()
    assert sorted((r["section"], r["status"]) for r in rows) == [
        ("2891", "current"),
        ("2891", "repealed"),
        ("2892", "current"),
        ("2892", "repealed"),
    ]
    links = [r for r in relationships() if r["target"]["dataset"] == "usc-oracle-sections"]
    assert sorted(r["source"]["dataset"] for r in links) == [
        "law-code-sections",
        "usc-oracle-annual-sections",
        "usc-oracle-subsections",
    ]
    for link in links:
        source, target = link["source"], link["target"]
        assert link["id"].endswith(":local:usc-oracle-sections:current")
        assert link["cardinality"] == "many_to_one"
        assert source["paths"] == target["paths"] == [[{"field": "title"}], [{"field": "section"}]]
        assert target["when"] == {"field": "status", "equals": "current"}
        assert sorted(r["section"] for r in rows if endpoint_matches_row(target, r)) == ["2891", "2892"]
        if source["dataset"] == "usc-oracle-annual-sections":
            assert endpoint_matches_row(source, {"appendix": False})
            assert not endpoint_matches_row(source, {"appendix": True})
            assert "have no match" not in link["meaning"]


def test_code_links_require_a_section_name_and_explain_historical_targets():
    links = [r for r in relationships() if r["source"]["dataset"] in {"usc-section-moves", "usc-section-references"}]
    assert len(links) == 3
    for link in links:
        assert link["target"]["dataset"] == "usc-section-names"
        assert (link["resolution"], link["nulls"]) == ("required", "skip")
    assert "gone" in refspec_catalog.GUIDANCE["usc-section-references"][1]
    assert "now_at" in refspec_catalog.GUIDANCE["usc-section-moves"][1]


def test_move_key_includes_the_destination_even_when_the_link_is_empty(tmp_path):
    name = "usc-section-moves"
    path = tmp_path / f"{name}.parquet"
    # These two rows would collide on the nullable title and section.
    rows = [
        {"former_title": "10", "former_section": "198", "last_year": 1956, "now_at": cite}
        for cite in (None, "50 U.S.C. § 64a")
    ]
    schema = pa.schema(refspec_catalog.SCHEMAS[name])
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)
    table_spec(name, path, path.name)
    pq.write_table(pa.Table.from_pylist([*rows, rows[0]], schema=schema), path)
    with pytest.raises(ValueError, match="repeated key.*now_at"):
        table_spec(name, path, path.name)


def test_popular_names_and_classifications_each_resolve_to_one_law():
    links = [r for r in relationships() if r["source"]["dataset"] in {"usc-popular-names", "usc-act-sections"}]
    assert sorted(r["source"]["dataset"] for r in links) == ["usc-act-sections", "usc-popular-names"]
    for link in links:
        assert link["source"]["paths"] == [[{"field": "table3_key"}]]
        assert link["target"] == {"dataset": "laws", "paths": [[{"field": "table3_key"}]]}
        assert (link["cardinality"], link["nulls"]) == ("many_to_one", "skip")


def test_laws_allow_missing_table3_keys_but_reject_repeated_values(tmp_path):
    path = tmp_path / "laws.parquet"
    laws = ["111-154", "b", "c"]
    pq.write_table(pa.table({"law": laws, "table3_key": ["111-154", None, None]}), path)
    table_spec("laws", path, path.name)
    pq.write_table(pa.table({"law": laws, "table3_key": ["111-154", None, "111-154"]}), path)
    with pytest.raises(ValueError, match="key.*table3_key"):
        table_spec("laws", path, path.name)


def test_related_inverses_preserve_evidence_and_fail_closed():
    def edge(src, dst, predicate=SKOS_RELATED):
        return {
            "statement_id": f"urn:test:{src}-{dst}",
            "subject": src,
            "object": dst,
            "predicate": predicate,
            "assertion_kind": "NativeRelationAssertion",
            "derivation_rule": None,
            "effective_period_start": "2025-04-01",
            "effective_period_end": "2026-04-01",
        }

    original = [edge("a", "b"), edge("b", "a"), edge("b", "c"), edge("c", "d", SKOS_RELATED + "Match")]
    schema = pa.schema([(k, pa.string()) for k in original[0]])
    table = pa.Table.from_pylist(original, schema=schema)
    with pytest.raises(ValueError, match="Missing skos:related inverse"):
        validate_related(table)
    with pytest.raises(ValueError, match="skos:related self-loop"):
        validate_related(pa.Table.from_pylist([edge("a", "a")], schema=schema))
    closed = complete_related(table)
    validate_related(closed)
    assert closed.to_pylist() == [
        *original,
        edge("c", "b")
        | {
            "statement_id": RELATED_INVERSE + "urn:test:b-c",
            "assertion_kind": "DerivedRelation",
            "derivation_rule": "https://www.w3.org/TR/skos-reference/#S23",
        },
    ]
    assert complete_related(closed).equals(closed)


def test_packaged_thesaurus_gains_only_the_missing_reverse_directions():
    from refspec.registry.federal_register_thesaurus_2025 import load_packaged_federal_register_thesaurus_2025

    rows = [
        (
            link.relation_id,
            link.source_concept_id,
            SKOS_RELATED,
            link.target_concept_id,
            "NativeRelationAssertion",
            None,
        )
        for link in load_packaged_federal_register_thesaurus_2025().related_references
        if link.resolution_status == "resolved"
    ]
    fields = ("statement_id", "subject", "predicate", "object", "assertion_kind", "derivation_rule")
    raw = pa.table({k: pa.array(v, pa.string()) for k, v in zip(fields, zip(*rows, strict=True), strict=True)})
    closed = complete_related(raw)
    assert len(raw) == 1_451 and len(closed) == 1_560
    assert closed.slice(0, len(raw)).equals(raw)
    validate_related(closed)
    with pytest.raises(ValueError, match="Missing skos:related inverse"):
        validate_related(closed.slice(0, len(closed) - 1))


def test_agency_keys_preserve_held_decisions_and_reject_unknown_targets():
    rows = [*PACK_ONLY.items(), ("NSA", "urn:ref:federal-register-agency:369")]
    projection = pa.table(dict(zip(["source_value", "org"], zip(*rows, strict=True), strict=True)))
    result = with_fr_resource(projection, {rows[-1][1]: rows[-1][1]})
    assert result["fr_resource"].null_count == len(rows)
    assert result["concept_resource"].to_pylist() == [*PACK_ONLY.values(), None]
    with pytest.raises(ValueError, match="agency-projection target"):
        with_fr_resource(pa.table({"source_value": ["OTHER"], "org": [PACK_ONLY["CISA"]]}), {})


def test_spine_uses_reviewed_agencies_and_preserves_full_atlas_ids():
    from refspec.civic.tables import SCHEMAS, as_table, civic_spine_rows

    spine = as_table(civic_spine_rows(), SCHEMAS["civic-hub-policy-spine"])
    epa = "urn:ref:federal-hierarchy-org:100081847"
    external = {"urn:ref:opm-ehri-agency-subelement:" + code for code in ("HW00", "ZP00")}
    sample = spine.filter(pc.is_in(spine["target_resource"], value_set=pa.array([epa, *external])))
    identities = {epa: "urn:ref:federal-register-agency:145"}
    resolved = with_spine_targets(sample, identities)
    assert resolved.select(sample.column_names).equals(sample)
    assert dict(
        zip(resolved["target_resource"].to_pylist(), resolved["concept_resource"].to_pylist(), strict=True)
    ) == {**identities, **dict.fromkeys(external)}
    with pytest.raises(ValueError, match=epa):
        with_spine_targets(sample, {})


def _original_fr_keys(projection, organizations, bridges):
    """Keep the reviewed org. Only follow a unique identity link to a listed Federal Register agency."""
    listed = set(organizations["resource_iri"].to_pylist())
    matches = defaultdict(set)
    for row in bridges.select(["subject", "object", "relation"]).to_pylist():
        if row["relation"] == "https://refspec.org/ns/atlas/v3#sameEntityAs" and row["subject"] in listed:
            matches[row["object"]].add(row["subject"])

    def resolve(code, org):
        # View 1.9 equates two different agencies on initials alone (issue 44).
        if (code, org) == ("NSA", "urn:ref:federal-register-agency:369"):
            return None
        if org in listed:
            return org
        candidates = matches.get(org, ())
        return next(iter(candidates)) if len(candidates) == 1 else None

    return [resolve(row["source_value"], row["org"]) for row in projection.select(["source_value", "org"]).to_pylist()]


def test_agency_join_uses_only_unique_reviewed_identities():
    same = "https://refspec.org/ns/atlas/v3#sameEntityAs"
    shipping = "urn:ref:federal-register-agency:369"
    projection = pa.table(
        {"source_value": ["A", "B", "C", "D", "E", "NSA"], "org": ["fr1", "b", "c", "d", "e", shipping]}
    )
    orgs = pa.table({"resource_iri": ["fr1", "fr2", shipping]})
    bridges = pa.table(
        {
            "subject": ["fr2", "fr1", "fr2", "fr2", "unknown"],
            "object": ["b", "c", "c", "d", "e"],
            "relation": [same, same, same, "partOf", same],
        }
    )
    identities = fr_resources(orgs, bridges)
    assert [identities.get(org) for org in projection["org"].to_pylist()] == ["fr1", "fr2", None, None, None, shipping]
    assert _original_fr_keys(projection, orgs, bridges) == ["fr1", "fr2", None, None, None, None]
    # A new unmapped code now stops export instead of silently adding another null join.
    for i in (2, 3, 4):
        with pytest.raises(ValueError, match="agency-projection target"):
            with_fr_resource(projection.slice(i, 1), identities)
    admitted = projection.take([0, 1, 5])
    result = with_fr_resource(admitted, identities)
    assert result["org"] == admitted["org"]
    assert result["fr_resource"].to_pylist() == _original_fr_keys(admitted, orgs, bridges)
    assert result["concept_resource"] == result["fr_resource"]
    (link,) = (
        r for r in relationships() if r["source"]["dataset"] == "agency-projection" and r["target"]["dataset"] == ORG
    )
    assert link["source"]["paths"] == [[{"field": "fr_resource"}]]
    assert link["target"]["paths"] == [[{"field": "resource_iri"}]]


def assert_indexed_zstd(path):
    metadata = pq.read_metadata(path)
    for group in range(metadata.num_row_groups):
        for i in range(metadata.num_columns):
            col = metadata.row_group(group).column(i)
            assert col.compression == "ZSTD", (path.name, col.path_in_schema)
            assert col.has_column_index and col.has_offset_index, (path.name, col.path_in_schema)


def test_registry_exports_never_pass_through_the_sealed_parquet(tmp_path, monkeypatch):
    import sources

    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    files = {}
    fiscal = "agency-registry-fiscal-code-residue"
    for name, columns in {
        ORG: {"resource_iri": ["fr1"], "fr_id": [1]},
        "agency-registry-bridges": {"subject": ["fr1"], "object": ["e1"], "relation": ["partOf"]},
        "agency-projection": {"source_value": ["A"], "org": ["fr1"]},
        fiscal: {"row_locator": [f"{USASPENDING_AGENCY_CODES_PATH}#row=19"]},
        "agency-registry-events": {
            "event_id": ["event:fr510"],
            "originals": [["fr510"]],
            "result": ["urn:ref:federal-register-agency:476"],
            "date_basis": ["date review"],
            "reasoning": ["the owner"],
            "effective_date": ["1999-10-01"],
        },
    }.items():
        files[name] = cache / f"{name}.parquet"
        pq.write_table(pa.table(columns), files[name], compression="snappy", write_page_index=False)
    before = {name: digest(path) for name, path in files.items()}
    monkeypatch.setattr(sources, "registry", lambda _: files | {"vocabulary-pack": None})
    outputs = {}
    for name, path, key in sources.inputs(cache, out):
        assert path.parent == out
        assert key == f"{PREFIX}/data/{digest(path)}/{path.name}"
        assert_indexed_zstd(path)
        outputs[name] = pq.read_table(path)
        if name == "agency-anchors":
            break
    assert {name: digest(path) for name, path in files.items()} == before
    assert outputs[fiscal]["row_locator"].to_pylist() == [f"{USASPENDING_AGENCY_CODES_URL}#row=19"]
    event = outputs["agency-registry-events"].to_pylist()[0]
    assert "Secretary of State" in event["reasoning"] and "earlier date" in event["date_basis"]
    assert event["effective_date"] == "1999-10-01"


def test_every_table_has_lookup_keys_and_typed_fields():
    assert len(TABLES) == 57
    keys = {(entry["dataset"], tuple(entry["fields"])) for entry in LOOKUPS}
    assert len(keys) == len(LOOKUPS)
    assert {name for name, _ in keys} == {name for name, _ in CONCEPT} == TABLES.keys()
    assert ("agency-projection", ("source_value",)) in keys
    assert ("cfr-part-citations", ("cited_title", "cited_part")) in keys
    assert ("county-succession", ("county_fips",)) in keys
    assert {
        ("us-states", ("state_fips",)),
        ("us-counties", ("county_fips",)),
        ("courtlistener-courts", ("court_id",)),
        ("nature-of-suit-authorities", ("nos_code",)),
        ("civic-hub-policy-spine", ("candidate_id",)),
    } <= keys
    assert CONCEPT["agency-registry-bridges", "subject"] == CONCEPT[ORG, "resource_iri"] != CONCEPT[ORG, "slug"]
    for field in ("later_order", "earlier_order"):
        assert CONCEPT["executive-order-changes", field] == CONCEPT["executive-orders", "executive_order"]


def test_tables_matched_by_models_say_so(tmp_path):
    path = tmp_path / "table.parquet"
    found = {}
    for name in ("cfr-part-agencies", "cfr-part-authorities"):
        pq.write_table(pa.table({column: ["a"] for column in TABLES[name].keys.split() or ["law"]}), path)
        spec = table_spec(name, path, path.name)
        found[name] = spec.origin, "cautions" in discovery_record(spec)
    assert found == {"cfr-part-agencies": ("model", True), "cfr-part-authorities": ("rule", False)}


def test_every_column_of_the_two_laws_tables_is_described():
    index = ROOT / "portfolio/distributions/usc-act-index-2026-08-22"
    for name in ("usc-popular-names", "usc-act-sections"):
        path = index / f"{name}.parquet"
        (table,) = table_spec(name, path, path.name).contract["schema"]
        assert {column["name"]: column.get("description") for column in table["properties"]} == COLUMNS[name]


def test_section_laws_and_laws_carry_model_check_cautions(tmp_path):
    path = tmp_path / "table.parquet"
    records = {}
    for name in ("usc-section-laws", "laws"):
        pq.write_table(pa.schema(refspec_catalog.SCHEMAS[name]).empty_table(), path)
        records[name] = discovery_record(table_spec(name, path, path.name))
    assert "82" in records["usc-section-laws"]["cautions"][0]["details"]
    assert "51" in records["usc-section-laws"]["cautions"][0]["details"]
    caution = records["laws"]["cautions"][0]
    assert "13 Claude-checked whole-law names" in caution["summary"]
    assert "51 index names without individual verification" in caution["summary"]
    assert "unique whole-law short title from the U.S. Code" in caution["details"]


def test_reject_writes_outside_prefix_or_without_precondition(tmp_path):
    store = object.__new__(R2)
    for key in ("refspec/latest.json", f"{PREFIX}/../current.json", f"{PREFIX}/current.json"):
        with pytest.raises(ValueError):
            store.put_bytes(key, b"", content_type="application/json")
    changed = tmp_path / "table.parquet"
    changed.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed table"):
        stage_data(store, {f"{PREFIX}/data/wrong/table.parquet": changed})


def files_named(files, name):
    return next(path for path in files.values() if path.stem == name)


@pytest.mark.parametrize(
    ("dataset", "field"),
    [
        ("civic-hub-policy-spine", "source_resource"),
        ("civic-hub-policy-spine", "concept_resource"),
        ("agency-projection", "concept_resource"),
    ],
)
def test_catalog_rejects_an_unresolved_concept(tmp_path, monkeypatch, dataset, field):
    known = "urn:ref:gao-topic:education"
    empty = pa.array([None], type=pa.string())
    rows = {
        "atlas-concepts": {"resource": [known]},
        "civic-hub-policy-spine": {"candidate_id": ["candidate"], "source_resource": [known], "concept_resource": empty},
        "agency-projection": {"source_value": ["NSA"], "concept_resource": empty},
    }
    rows[dataset][field] = ["urn:ref:gao-topic:unresolved"]
    files = []
    for name, columns in rows.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(pa.table(columns), path)
        files.append((name, path, path.name))
    monkeypatch.setattr(refspec_catalog, "TABLES", {name: TABLES[name] for name in rows})
    monkeypatch.setattr(refspec_catalog, "peers", lambda cache: {})
    monkeypatch.setattr(refspec_catalog, "inputs", lambda *args, **kwargs: files)
    with pytest.raises(ValueError, match=rf"{dataset}\.{field}.*urn:ref:gao-topic:unresolved"):
        build(tmp_path, tmp_path / "out")


def test_policy_spine_credits_the_source_publishers():
    assert {(p["name"], p["url"]) for p in PUBLISHERS["civic-hub-policy-spine"]} == {
        (
            "Library of Congress and Congressional Research Service (Congress.gov)",
            "https://www.congress.gov/help/field-values",
        ),
        ("Library of Congress (Subject Headings)", "https://id.loc.gov/authorities/subjects.html"),
        ("Office of the Federal Register (topics)", "https://www.federalregister.gov/topics"),
        ("Government Accountability Office", "https://www.gao.gov/"),
        ("U.S. Congress lobbying disclosures (LDA.gov)", "https://lda.gov/"),
        ("Office of the Federal Register (agency list)", "https://www.federalregister.gov/agencies"),
        ("General Services Administration (SAM.gov Federal Hierarchy)", "https://open.gsa.gov/api/fh-public-api/"),
        ("Office of the Federal Register (eCFR agency list)", "https://www.ecfr.gov/agencies"),
        ("Office of Personnel Management (workforce codes)", "https://data.opm.gov/data-standards/ehri-data-standards"),
        ("Formspec Labs LLC (RefSpec)", "https://github.com/Formspec-Labs/RefSpec"),
    }


@pytest.mark.skipif(not os.environ.get("REFSPEC_DDK_CACHE"), reason="requires the selected release and checked peers")
def test_release(tmp_path, monkeypatch, caplog):
    civic_sources = source_directory()
    monkeypatch.setenv("REFSPEC_COURTLISTENER_JURISDICTIONS_PATH", str(tmp_path / "unused.html"))
    bundle, files = build(Path(os.environ["REFSPEC_DDK_CACHE"]), tmp_path, civic_sources_dir=civic_sources)
    result = load_catalog_artifacts(bundle.catalog_dir, expected_lock_sha256=bundle.lock_sha256, audience="public")
    catalog = result.catalog
    assert result.report["decision"] == "passed"
    assert catalog["id"] == CATALOG
    (observed_at,) = [row["observedAt"] for row in catalog["selections"] if row["authority"] == "urn:refspec"]
    topic_release = load_fr_topic_lcsh_mapping_release()
    spine_bundle = json.loads(SPINE_BUNDLE.read_bytes())
    attested_at = [
        *(proof.attested_at for row in topic_release.mappings for proof in row.evidence),
        *(proof["attestedAt"] for row in spine_bundle["candidates"] for proof in row["validations"]),
        *(
            row["observedAt"]
            for alias in PEERS
            for row in json.loads(
                (Path(os.environ["REFSPEC_DDK_CACHE"]) / "peers" / alias / "catalog.ddk.json").read_bytes()
            ).get("selections", ())
            if row.get("observedAt")
        ),
    ]
    assert datetime.fromisoformat(observed_at) >= max(map(datetime.fromisoformat, attested_at))
    assert {row["alias"] for row in catalog["datasets"]} == TABLES.keys()
    law_keys = [key["fields"][0]["path"] for key in catalog["identities"] if key["dataset"] == "laws"]
    assert law_keys == [[{"field": "law"}], [{"field": "table3_key"}]]
    projects = catalog["extensions"]["urn:ddk:catalog:assembly"]["projectExtensions"]
    (discovery,) = [
        row["extensions"][PUBLISHER_DISCOVERY_EXT] for row in projects if PUBLISHER_DISCOVERY_EXT in row["extensions"]
    ]
    records = {row["target"]["definition"]["object"]: row for row in discovery["records"]}
    assert len(discovery["records"]) == 57 and records.keys() == TABLES.keys()
    for record in records.values():
        assert record["publishers"]
        assert all(set(publisher) == {"name", "url"} for publisher in record["publishers"])
        assert all(isinstance(caution, dict) and caution["summary"] for caution in record.get("cautions", []))
    for name, terms in COURTS_NOS_TERMS.items():
        assert records[name]["terms"] == terms
        assert records[name]["cautions"] == COURTS_NOS_CAUTIONS[name]
    court = records["courtlistener-courts"]
    assert all("public domain" not in term["label"].casefold() for term in court["terms"])
    assert court["unknowns"] == COURTS_NOS_UNKNOWNS["courtlistener-courts"]
    assert "rightsStatus='notStated'" in court["unknowns"][0]["reason"]
    for name, count in {
        "usc-popular-names": 20_863,
        "laws": 30_180,
        "us-states": 60,
        "us-counties": 3235,
        "courtlistener-courts": 3359,
        "nature-of-suit-authorities": 42,
        "subject-headings": 876,
        "civic-hub-policy-spine": 1166,
    }.items():
        assert pq.read_metadata(files_named(files, name)).num_rows == count
    for path in files.values():
        assert path.parent == tmp_path / "data"
        assert_indexed_zstd(path)
    assert pq.read_metadata(files_named(files, "usc-oracle-subsections")).num_rows == 159_845
    for name, count in [("agency-registry-fiscal-code-residue", 809), ("agency-registry-fiscal-codes", 2161)]:
        locators = pq.read_table(files_named(files, name), columns=["row_locator"])["row_locator"].to_pylist()
        assert len(locators) == count
        assert all(re.fullmatch(re.escape(USASPENDING_AGENCY_CODES_URL) + r"#row=[1-9]\d*", loc) for loc in locators)
    projection = pq.read_table(files_named(files, "agency-projection"))
    assert projection["fr_resource"].to_pylist() == _original_fr_keys(
        projection, pq.read_table(files_named(files, ORG)), pq.read_table(files_named(files, "agency-registry-bridges"))
    )
    agencies = projection.to_pylist()
    assert sum(bool(r["fr_resource"]) and r["fr_resource"] != r["org"] for r in agencies) == 14
    assert {r["source_value"] for r in agencies if not r["fr_resource"]} == {"NSA", "CISA", "MEXICO", "MKU", "EIB"}
    for row in pq.read_table(files_named(files, "agency-registry-events")).to_pylist():
        assert not re.search(r"the owner|sealed name|REF-072|G2 date-basis", row["date_basis"] + row["reasoning"])
    columns = {path.stem: set(pq.read_schema(path).names) for path in files.values()}
    for entry in LOOKUPS:
        assert set(entry["fields"]) <= columns[entry["dataset"]]
    for name, field in CONCEPT:
        assert field in columns[name]
    assert {rel["target"]["catalog"] for rel in catalog["relationships"] if "catalog" in rel["target"]} == PEERS.keys()
    for version in catalog["versions"]:
        reference = version["reference"]["value"]
        assert digest(files[reference["remoteKey"]]) == reference["sha256"]
    rows = pq.read_table(tmp_path / "data/agency-anchors.parquet").to_pylist()
    assert {"resource_iri": "urn:ref:federal-register-agency:145", "fr_id": 145, "anchor": "fr_agency:145"} in rows
    atlas = pq.read_table(tmp_path / "data/atlas-concepts.parquet", columns=["resource", "pref_label", "scheme"])
    concepts = set(atlas["resource"].to_pylist())
    spine = pq.read_table(files_named(files, "civic-hub-policy-spine"))
    assert all(field.type == pa.string() and field.nullable == (field.name == "concept_resource") for field in spine.schema)
    assert set(spine["source_resource"].to_pylist()) <= concepts
    assert sum(target in concepts for target in spine["target_resource"].to_pylist()) == 412
    assert set(spine["eligibility"].to_pylist()) == {"rkaf:searchOnly"}
    assert {r["source_value"] for r in agencies if not r["concept_resource"]} == {"NSA"}
    assert {r["concept_resource"] for r in agencies} - {None} <= concepts
    agency_targets = [r for r in spine.to_pylist() if r["target_scheme"] == "agency"]
    assert len(agency_targets) == 76
    assert sum(r["target_resource"] != r["concept_resource"] for r in agency_targets if r["concept_resource"]) == 30
    assert sum(bool(r["concept_resource"]) for r in agency_targets) == 74
    assert set(spine["concept_resource"].to_pylist()) - {None} <= concepts
    (source_link,) = [
        rel for rel in catalog["relationships"] if rel["source"]["dataset"] == "civic-hub-policy-spine"
        and rel["source"]["paths"] == [[{"field": "source_resource"}]]
    ]
    assert source_link["target"]["dataset"] == "atlas-concepts"
    assert source_link["target"]["paths"] == [[{"field": "resource"}]]
    assert source_link["resolution"] == "required"
    assert "unresolvedReason" not in source_link
    assert not any(
        "CATALOG-REVIEW-COLUMN-UNREADABLE" in message and "civic-hub-policy-spine" in message
        for message in caplog.messages
    )
    # The selected civic pack omits the roster schemes except Treasury accounts.
    # Two SAM entities appear only as retained agency endpoints.
    schemes = atlas["scheme"].to_pylist()
    assert {slug: schemes.count(scheme) for slug, scheme in ROSTER_SCHEMES.items()} == {
        "sam-org": 0,
        "opm-agency": 0,
        "treasury-account": 3_581,
    }
    assert sum(resource.startswith("urn:ref:federal-hierarchy-org:") for resource in concepts) == 2
    edges = pq.read_table(tmp_path / "data/atlas-relations.parquet")
    related = edges.filter(pc.equal(edges["predicate"], SKOS_RELATED)).to_pylist()
    assert len(related) == 3_112
    assert sum(row["statement_id"].startswith(RELATED_INVERSE) for row in related) == 234
    pairs = {(row["subject"], row["object"]) for row in related}
    assert len(pairs) == len(related) and pairs == {(b, a) for a, b in pairs}
    assert set(edges["assertion_kind"].to_pylist()) == {
        "NativeRelationAssertion",
        "DerivedRelation",
        "MappingAssertion",
        "CrossRingRelationAssertion",
    }
    for column in ("subject", "object"):
        assert set(edges[column].to_pylist()) <= concepts
    parts = set(pq.read_table(tmp_path / "data/cfr-parts.parquet")["resource"].to_pylist())
    indexed = {concept for concept in concepts if concept.startswith("urn:ref:cfr-part:")}
    assert indexed and indexed <= parts
    subjects = pq.read_table(tmp_path / "data/cfr-subjects.parquet").to_pylist()
    topics = {
        r["resource"]: r["pref_label"].casefold()
        for r in atlas.to_pylist()
        if r["resource"].startswith("urn:ref:source-concept:v2:federal-register-api:")
    }
    assert len(subjects) == 369 and all(topics[r["topic_resource"]] == r["topic"].casefold() for r in subjects)
    assert not {f"urn:ref:cfr-part:{r['cfr_title']}:{r['cfr_part']}" for r in subjects} & indexed
    assert pq.read_metadata(tmp_path / "data/county-succession.parquet").num_rows == 37
    definitions = catalog["extensions"]["urn:ddk:catalog:assembly"]["datasetDefinitions"]
    events = next(p for p in definitions["county-succession"]["properties"] if p["name"] == "events")
    assert (events["logicalType"], events["items"]["logicalType"]) == ("array", "object")
    assert "nested JSON" in events["description"] and "county_fips" in events["description"]
    slugs = set(pq.read_table(files_named(files, ORG), columns=["slug"])["slug"].to_pylist())
    assert set(pq.read_table(files_named(files, "agency-crosswalks"))["agency_slug"].to_pylist()) <= slugs
    titles = set(pq.read_table(files_named(files, "usc-titles"))["title"].to_pylist())
    assert set(pq.read_table(files_named(files, "usc-section-names"), columns=["title"])["title"].to_pylist()) <= titles
    entity_links = pq.read_table(files_named(files, "fr-topic-entity-links")).to_pylist()
    assert all(row["topic_resource"] == FR_TOPIC_PREFIX + row["topic"] for row in entity_links)
    assert {row["topic_resource"] for row in entity_links} <= concepts
    assert sum(row["target_iri"] in concepts for row in entity_links) == 22
    assert all(
        row["target_iri"].startswith(("http://eurovoc.europa.eu/", "https://id.nlm.nih.gov/mesh/"))
        for row in entity_links
        if row["target_iri"] not in concepts
    )
    for name, columns in {"ecfr-agencies": ("same_agency", "belongs_to"), "cfr-part-agencies": ("agency",)}.items():
        table = pq.read_table(tmp_path / f"data/{name}.parquet")
        for column in columns:
            assert set(table[column].to_pylist()) - {None} <= slugs
    registration = json.loads(Path(__file__).with_name("registration.json").read_bytes())
    assert registration["catalogId"] == CATALOG
    assert registration["pointerKey"] == bundle.destination.pointer_key


def test_receipt_preserves_readback_artifacts_as_sorted_json():
    from publish import publication_summary

    summary = publication_summary(
        {
            "status": "committed",
            "parquet_referenced": ["refspec/a.parquet"],
            "readback": {
                "release_id": "release",
                "lock_sha256": "lock",
                "etag": "etag",
                "catalog_artifacts": {"catalog.lock.json", "catalog.ddk.json"},
            },
        }
    )
    assert json.loads(json.dumps(summary))["catalog_artifacts"] == ["catalog.ddk.json", "catalog.lock.json"]


def test_discovery_extension_binds_exact_contract_digests_and_honest_atlas_terms(tmp_path):
    from catalog import discovery_extension
    from ddk import publication as dp

    usc_path = tmp_path / "usc.parquet"
    atlas_path = tmp_path / "atlas.parquet"
    pq.write_table(pa.table({"title": [17], "section": ["105"], "status": ["current"]}), usc_path)
    pq.write_table(pa.table({"resource": ["urn:test:c1"], "scheme": ["urn:test:s1"]}), atlas_path)
    specs = [
        table_spec("usc-oracle-sections", usc_path, "refspec/usc.parquet"),
        table_spec("atlas-concepts", atlas_path, "refspec/atlas.parquet"),
    ]
    disc = discovery_extension(specs)
    assert disc["schemaVersion"] == 1
    assert len(disc["records"]) == 2
    by_obj = {r["target"]["definition"]["object"]: r for r in disc["records"]}
    assert "17 U.S.C." in by_obj["usc-oracle-sections"]["terms"][0]["label"]
    atlas_terms = by_obj["atlas-concepts"]["terms"]
    assert atlas_terms[0] == disc["defaults"]["terms"][0]
    assert "CourtListener" in atlas_terms[1]["label"]
    assert by_obj["atlas-concepts"]["cautions"]
    assert by_obj["atlas-concepts"]["unknowns"]

    # Round-trip through build_external_generation_bundle to prove contract SHA-256 bindings match byte-for-byte.
    dest = dp.RemoteDestination(
        owned_prefix="s3://spicy-regs",
        release_prefix="ddk-catalogs/refspec/releases",
        pointer_key="ddk-catalogs/refspec/current.json",
        properties={"public_base_url": "https://data.spicygov.ai", "bucket": "spicy-regs"},
    )
    bundle = dp.build_external_generation_bundle(
        dataset="refspec",
        catalog_id=CATALOG,
        project_id="urn:refspec:project:public",
        authority="urn:refspec",
        tables=specs,
        destination=dest,
        output_dir=tmp_path / "catalog",
        bundle_dir=tmp_path / "bundle",
        observed_at="2026-12-17T00:00:00Z",
        local_parquet_paths={"refspec/usc.parquet": usc_path, "refspec/atlas.parquet": atlas_path},
        extensions={PUBLISHER_DISCOVERY_EXT: disc},
        synthesize_iceberg=False,
    )
    loaded = load_catalog_artifacts(bundle.catalog_dir, expected_lock_sha256=bundle.lock_sha256, audience="public")
    assert loaded.report["decision"] == "passed"
    check_disclosure(bundle.catalog_dir, disc)
    ds_by_alias = {row["alias"]: row for row in loaded.catalog["datasets"]}
    raw = json.loads((bundle.catalog_dir / "catalog.ddk.json").read_bytes())
    proj_exts = raw["extensions"]["urn:ddk:catalog:assembly"]["projectExtensions"]
    emitted = [
        row["extensions"][PUBLISHER_DISCOVERY_EXT] for row in proj_exts if PUBLISHER_DISCOVERY_EXT in row["extensions"]
    ]
    assert len(emitted) == 1
    for rec in emitted[0]["records"]:
        obj = rec["target"]["definition"]["object"]
        ds = ds_by_alias[obj]
        assert rec["target"]["datasetId"] == ds["id"]
        assert rec["target"]["definition"]["sourceSha256"] == ds["definition"]["source"]["sha256"]

    # Even a schema-valid omission would silently hide the mixed vocabulary terms.
    atlas = next(r for r in emitted[0]["records"] if r["target"]["definition"]["object"] == "atlas-concepts")
    del atlas["terms"]
    (tmp_path / "catalog.ddk.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="changed the reviewed"):
        check_disclosure(tmp_path, disc)


def test_every_agency_and_atlas_table_names_its_own_sources_with_addresses():
    from catalog import AGENCY_SOURCES, VOCABULARY_SOURCES

    assert set(AGENCY_SOURCES) == {name for name in TABLES if name.startswith("agency-") and name not in PUBLISHERS}
    for sources in [*AGENCY_SOURCES.values(), VOCABULARY_SOURCES]:
        assert all(source["name"] and source["url"].startswith("https://") for source in sources)
        assert len({source["name"] for source in sources}) == len(sources)


def test_se2_relationship_adapts_to_both_v1_and_se2_bound_peers(tmp_path):
    from ddk import publication as dp

    org_path = tmp_path / "org.parquet"
    pq.write_table(pa.table({"resource_iri": ["urn:ref:fr:1"], "slug": ["epa"]}), org_path)
    org_spec = table_spec(ORG, org_path, "refspec/org.parquet")

    # Build a realistic v1 peer stub (BOTH organization-crosswalk AND v1 entity-identifiers)
    # and an SE2 peer stub, verifying BOTH compile cleanly via build_external_generation_bundle.
    cases = [
        (
            "v1",
            tmp_path / "v1_peer",
            [
                ("organization-crosswalk", pa.table({"agency_id": ["epa"]})),
                (
                    "entity-identifiers",
                    pa.table(
                        {
                            "entity_id": ["org:1"],
                            "source_system": ["federal_agencies"],
                            "source_identifier": ["epa"],
                        }
                    ),
                ),
            ],
            "organization-crosswalk",
            "agency_id",
            None,
        ),
        (
            "se2",
            tmp_path / "se2_peer",
            [
                (
                    "entity-identifiers",
                    pa.table(
                        {
                            "entity_id": ["org:1"],
                            "scheme": ["federal_agencies"],
                            "identifier_value": ["epa"],
                        }
                    ),
                ),
            ],
            "entity-identifiers",
            "identifier_value",
            {"field": "scheme", "equals": "federal_agencies"},
        ),
    ]
    from ddk.docspec_recipe_gate import pyarrow_schema_to_odcs

    for label, pdir, table_defs, expected_ds, expected_col, expected_when in cases:
        pdir.mkdir(parents=True, exist_ok=True)
        peer_specs = []
        local_peer_paths = {}
        for ds_name, tbl in table_defs:
            pq_file = pdir / f"{ds_name}.parquet"
            pq.write_table(tbl, pq_file)
            props = pyarrow_schema_to_odcs(tbl.schema, pa)
            contract = {
                "apiVersion": "v3.2.0",
                "kind": "DataContract",
                "id": f"urn:se:odcs:{ds_name}",
                "name": ds_name,
                "version": "1.0.0",
                "status": "active",
                "schema": [{"id": ds_name, "name": ds_name, "logicalType": "object", "properties": props}],
            }
            rel_key = f"se/{ds_name}.parquet"
            local_peer_paths[rel_key] = pq_file
            peer_specs.append(
                dp.ExternalTableSpec(
                    ds_name,
                    contract,
                    (
                        dp.ExternalParquetObjectSpec(
                            ds_name,
                            rel_key,
                            digest(pq_file),
                            pq_file.stat().st_size,
                            tbl.num_rows,
                            url=f"https://data.spicygov.ai/{rel_key}",
                        ),
                    ),
                )
            )
        peer_bundle = dp.build_external_generation_bundle(
            dataset="spicyentities",
            catalog_id="urn:spicyentities:catalog:public",
            project_id="urn:spicyentities:project:public",
            authority="urn:spicyentities",
            tables=peer_specs,
            destination=dp.RemoteDestination(
                owned_prefix="s3://spicy-regs",
                release_prefix=f"se-{label}/releases",
                pointer_key=f"se-{label}/current.json",
                properties={"public_base_url": "https://data.spicygov.ai"},
            ),
            output_dir=pdir / "catalog",
            bundle_dir=pdir / "bundle",
            observed_at="2026-12-28T00:00:00Z",
            local_parquet_paths=local_peer_paths,
            synthesize_iceberg=False,
        )
        loaded_peer = load_catalog_artifacts(
            peer_bundle.catalog_dir, expected_lock_sha256=peer_bundle.lock_sha256, audience="public"
        )
        se2_rels = [
            r
            for r in relationships(peer_catalogs={"spicyentities": loaded_peer})
            if r["target"].get("catalog") == "spicyentities"
        ]
        assert len(se2_rels) == 1
        rel = se2_rels[0]
        assert rel["source"]["dataset"] == ORG
        assert rel["target"]["dataset"] == expected_ds
        assert rel["target"]["paths"] == [[{"field": expected_col}]]
        assert rel["target"].get("when") == expected_when

        # Verify bundle compilation preserves the relationship and passes every check!
        ref_bundle = dp.build_external_generation_bundle(
            dataset="refspec",
            catalog_id=CATALOG,
            project_id="urn:refspec:project:public",
            authority="urn:refspec",
            tables=[org_spec],
            destination=dp.RemoteDestination(
                owned_prefix="s3://spicy-regs",
                release_prefix=f"ref-{label}/releases",
                pointer_key=f"ref-{label}/current.json",
                properties={"public_base_url": "https://data.spicygov.ai"},
            ),
            output_dir=pdir / "ref_catalog",
            bundle_dir=pdir / "ref_bundle",
            observed_at="2026-12-28T00:00:00Z",
            local_parquet_paths={"refspec/org.parquet": org_path},
            imports={
                "spicyentities": {
                    "id": loaded_peer.catalog["id"],
                    "audience": "public",
                    "lockSha256": peer_bundle.lock_sha256,
                }
            },
            peer_catalogs={"spicyentities": loaded_peer},
            relationships=[rel],
            synthesize_iceberg=False,
        )
        ref_loaded = load_catalog_artifacts(
            ref_bundle.catalog_dir, expected_lock_sha256=ref_bundle.lock_sha256, audience="public"
        )
        assert ref_loaded.report["decision"] == "passed"
        assert len(ref_loaded.catalog["relationships"]) == 1
        assert all(c["status"] == "passed" for c in ref_loaded.report["checks"])


def test_ontology_concepts_cover_at_least_20_canonical_concepts():
    uniq = set(CONCEPT.values())
    assert len(uniq) >= 20
    assert CONCEPT[("laws", "law")] == "urn:ddk:legislative:concept:public-law"
    assert CONCEPT[("executive-orders", "executive_order")] == "urn:ddk:regulatory:concept:executive-order-number"
    assert ("agency-registry-fiscal-codes", "value") not in CONCEPT
    for (table_name, column), iri in CONCEPT.items():
        assert table_name in TABLES, f"Unknown concept table: {table_name}"
        assert column and iri.startswith("urn:")


def test_atlas_relation_effective_period_backfill_and_guards():
    from sources import backfill_atlas_relation_effective_periods

    cols = [
        "statement_id",
        "subject",
        "predicate",
        "object",
        "assertion_kind",
        "derivation_rule",
        "effective_period_start",
        "effective_period_end",
        "source_release",
    ]
    rows = [
        (
            "s1",
            "a",
            "p",
            "b",
            "NativeRelationAssertion",
            None,
            "2024-01-01T00:00:00+00:00",
            "2024-12-31T00:00:00+00:00",
            "urn:rel:2026-01-01",
        ),
        ("s2", "a", "p", "c", "NativeRelationAssertion", None, "   ", "", "urn:rel:fr-topics:2025-06-15"),
        ("s3", "a", "p", "d", "NativeRelationAssertion", None, None, None, "urn:rel:undated"),
    ]
    out_cols, out_rows = backfill_atlas_relation_effective_periods(cols, rows)
    assert "source_release" not in out_cols
    assert out_rows[0][6:] == ("2024-01-01T00:00:00+00:00", "2024-12-31T00:00:00+00:00")
    assert out_rows[1][6:] == ("2025-06-15T00:00:00+00:00", None)
    assert out_rows[2][6:] == (None, None)

    with pytest.raises(ValueError, match="without start"):
        backfill_atlas_relation_effective_periods(
            cols,
            [("s4", "a", "p", "b", "NativeRelationAssertion", None, " ", "2025-01-01T00:00:00+00:00", None)],
        )
    # Z vs +00:00 instant comparison must detect end < start accurately.
    with pytest.raises(ValueError, match="< start"):
        backfill_atlas_relation_effective_periods(
            cols,
            [
                (
                    "s5",
                    "a",
                    "p",
                    "b",
                    "NativeRelationAssertion",
                    None,
                    "2025-05-01T01:00:00+00:00",
                    "2025-05-01T00:30:00Z",
                    None,
                )
            ],
        )
    # Invalid calendar dates must be rejected even on pre-existing strings.
    with pytest.raises(ValueError, match="valid ISO"):
        backfill_atlas_relation_effective_periods(
            cols,
            [("s6", "a", "p", "b", "NativeRelationAssertion", None, "2024-02-30T00:00:00+00:00", None, None)],
        )


def test_agency_registry_events_acyclicity_and_disjoint_check():
    from sources import validate_agency_registry_events

    validate_agency_registry_events(
        [
            {"event_id": "e1", "originals": ["a"], "result": "b"},
            {"event_id": "e2", "originals": ["b"], "result": "c"},
        ]
    )
    for bad_rows in (
        [{"event_id": "e-self", "originals": ["a", "b"], "result": "b"}],
        [{"event_id": "e-ws", "originals": ["a"], "result": "   "}],
        [{"event_id": "e-nonstr", "originals": [123], "result": "b"}],
        [{"event_id": "e-str", "originals": "abc", "result": "d"}],
        [{"event_id": "e-none", "originals": ["a"], "result": None}],
    ):
        with pytest.raises(ValueError):
            validate_agency_registry_events(bad_rows)
    with pytest.raises(ValueError, match="cycle"):
        validate_agency_registry_events(
            [
                {"event_id": "e1", "originals": ["a"], "result": "b"},
                {"event_id": "e2", "originals": ["b"], "result": "a"},
            ]
        )


def test_discovery_preserves_the_reviewed_d36_records_and_grant():
    for filename, expected_sha in (
        ("refspec.discovery.json", "a96f552980bd751c389c2a760354a18662b26221dc0bce65ad358904266839b7"),
        ("refspec.policy_grant.json", "4345d11ec627081e0df17eaecaa7ee7ecd1540e253138760dc7d663a1c02c9c9"),
    ):
        path = DDK_ROOT / filename
        raw = path.read_bytes()
        assert not path.is_symlink() and sha256(raw).hexdigest() == expected_sha
        assert str(Path.home()).encode() + b"/" not in raw
        assert not re.search(rb"(?i)file://|https?://[^/\s]+@|[?&](?:api[_-]?key|token|signature)=", raw)

    # The original D36 file, before the catalog additions, remains byte-for-byte reproducible.
    data = reviewed_discovery(DDK_ROOT)
    data["records"] = data["records"][:40]
    original = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    assert sha256(original.encode()).hexdigest() == "a1fb0f7e5fa803c0370753af7228a15d96d1c183e2d5f86c80bdc802fe900d31"


def test_discovery_names_every_catalog_table_exactly_once():
    records = json.loads((DDK_ROOT / "refspec.discovery.json").read_bytes())["records"]
    assert sorted(r["target"]["definition"]["object"] for r in records) == sorted(TABLES)
    for record in records:
        target = record["target"]
        name = target["definition"]["object"]
        assert target["datasetId"] == f"urn:ddk:dataset:{name}"
        assert target["definition"]["contractId"] == f"urn:refspec:odcs:{name}"


def test_all_reviewed_terms_match_d3_and_new_tables_require_review(tmp_path):
    from catalog import discovery_extension

    expected = reviewed_discovery(DDK_ROOT)
    records = [{"target": r["target"]} for r in expected["records"]]
    assert apply_review(records, require_all=True) == expected
    path = tmp_path / "empty.parquet"
    specs = []
    for name, table in TABLES.items():
        if name in refspec_catalog.SCHEMAS:
            schema = pa.schema(refspec_catalog.SCHEMAS[name])
        elif name in civic_lists.CIVIC_SCHEMAS:
            schema = civic_lists.CIVIC_SCHEMAS[name]
        elif name in RULEMAKING_POSTURE_SCHEMAS:
            schema = RULEMAKING_POSTURE_SCHEMAS[name]
        else:
            cols = (table.keys.split() or ["id"]) + (["slug"] if name == ORG else [])
            schema = pa.schema([(key, pa.string()) for key in cols])
        pq.write_table(schema.empty_table(), path)
        specs.append(table_spec(name, path, name + ".parquet"))
    assert refspec_catalog.GUIDANCE.keys() == TABLES.keys()
    for spec in specs:
        assert validate_document(spec.contract) == [], spec.table_name
        description = spec.contract["description"]
        assert description["purpose"] == TABLES[spec.table_name].description
        assert all(description[key].strip() for key in ("usage", "limitations"))
        assert len(set(description.values())) == 3
    staged = discovery_extension(specs, require_all=True)
    assert staged["defaults"] == expected["defaults"]
    assert "No open license" in staged["defaults"]["terms"][0]["label"]
    actual = {r["target"]["datasetId"]: r for r in staged["records"]}
    assert len(actual) == len(TABLES)
    held = set()
    for prior in expected["records"]:
        record = actual[prior["target"]["datasetId"]]
        assert record["publishers"] == prior["publishers"]
        name = prior["target"]["definition"]["object"]
        if name.startswith("atlas-"):
            # Only the examples change. Preserve the D36 hold and packaging grant verbatim.
            hold, upstream, packaging = prior["terms"]
            current_hold, current_upstream, current_packaging = record["terms"]
            assert (current_hold, current_packaging) == (hold, packaging)
            assert current_upstream | {"label": upstream["label"]} == upstream
            assert (
                "Free Law Project has not stated reuse terms for the CourtListener courts" in current_upstream["label"]
            )
            assert "notStated" in record["unknowns"][0]["reason"]
            assert "packaging" in record["cautions"][0]["details"]
            for absent in ("FAST", "ELSST", "MeSH", "DOE/OSTI"):
                assert absent not in json.dumps(record)
        else:
            assert record.get("terms") == prior.get("terms")
            assert record.get("unknowns") == prior.get("unknowns")
        if prior["target"]["definition"]["object"] in {"ecfr-agencies", "cfr-part-agencies"}:
            current, earlier = record["cautions"]
            assert "match_basis" in current["details"]
            assert earlier["summary"].startswith("Earlier publisher warning.")
            assert earlier["details"] == prior["cautions"][0]["details"]
        if any(u["fact"] == "Redistribution clearance" for u in record.get("unknowns", [])):
            held.add(name)
    assert held == {"atlas-concepts", "atlas-schemes", "atlas-labels", "atlas-relations"}
    for addition in expected["records"][40:]:
        name = addition["target"]["definition"]["object"]
        if name not in COURTS_NOS_TERMS and name not in RULEMAKING_POSTURE_TERMS:
            assert "terms" not in actual[addition["target"]["datasetId"]]
    for name in ("subject-headings", "civic-hub-policy-spine"):
        record = actual[f"urn:ddk:dataset:{name}"]
        assert record["cautions"]
        assert all(set(publisher) == {"name", "url"} for publisher in record["publishers"])
    for name, expected_terms in (COURTS_NOS_TERMS | RULEMAKING_POSTURE_TERMS).items():
        assert actual[f"urn:ddk:dataset:{name}"]["terms"] == expected_terms


@pytest.mark.parametrize("damage", ["drop", "default", "grant"])
def test_d36_rejects_altered_atlas_terms_or_missing_grant(tmp_path, damage):
    from catalog import discovery_extension

    data = reviewed_discovery(DDK_ROOT)
    atlas = next(r for r in data["records"] if r["target"]["definition"]["object"] == "atlas-concepts")
    grant = json.loads((DDK_ROOT / "refspec.policy_grant.json").read_bytes())
    if damage == "grant":
        grant["projectExtensions"].clear()
    elif damage == "drop":
        del atlas["terms"]
    else:
        atlas["terms"] = data["defaults"]["terms"]
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    (tmp_path / "refspec.discovery.json").write_text(raw, encoding="utf-8")
    (tmp_path / "refspec.policy_grant.json").write_text(json.dumps(grant), encoding="utf-8")
    with pytest.raises(ValueError, match="discovery grant" if damage == "grant" else "terms or holds"):
        discovery_extension([], root=tmp_path, require_all=True)


def test_d36_refuses_a_missing_target_changed_identity_and_withheld_extension(tmp_path):
    data = reviewed_discovery(DDK_ROOT)
    records = data["records"][1:]
    with pytest.raises(ValueError, match="Missing reviewed datasets"):
        apply_review(records, require_all=True)
    with pytest.raises(ValueError, match="Missing discovery record"):
        apply_review([{"target": {"datasetId": "urn:ddk:dataset:extra", "definition": {"object": "extra"}}}])
    inherited = next(r for r in records if "terms" not in r)
    with pytest.raises(ValueError, match="conflicting terms"):
        apply_review([inherited | {"terms": [{"scope": "data", "label": "unreviewed"}]}])
    records[0]["target"]["datasetId"] = "urn:other:dataset"
    with pytest.raises(ValueError, match="identity changed"):
        apply_review(records)
    row = {"namespace": "", "project": PROJECT, "extensions": {"urn:ddk:catalog:lookup-keys": []}}
    assembly = {"projectExtensions": [row]}
    catalog = {"project": PROJECT, "extensions": {"urn:ddk:catalog:assembly": assembly}}
    (tmp_path / "catalog.ddk.json").write_text(json.dumps(catalog), encoding="utf-8")
    assert DISCOVERY not in row["extensions"]
    with pytest.raises(ValueError, match="discovery grant"):
        check_disclosure(tmp_path, data)


def test_publish_main_isolates_stdout_and_writes_rehearsal_json_out(tmp_path, monkeypatch, capsys):
    lock_sha = "e" * 64
    release_id = "9" * 64
    fake_bundle = SimpleNamespace(
        plan="plan",
        destination="dest",
        release_id=release_id,
        lock_sha256=lock_sha,
    )

    def fake_build(cache, out, prior, expected):
        print("  779 popular names point nowhere in the source and are left out")
        print("  741 laws found by page, 9 misprinted law numbers set right, 1,064 other parts cited")
        return fake_bundle, {}

    def fake_dry_run(*args, **kwargs):
        print("diagnostic dry-run message")
        return {"status": "dry_run_accepted"}

    monkeypatch.setattr(refspec_publish, "build", fake_build)
    monkeypatch.setattr(refspec_publish.dp, "dry_run_remote_publication", fake_dry_run)

    json_out = tmp_path / "receipts" / "rehearsal.json"
    refspec_publish.main(
        [
            "--cache",
            str(tmp_path / "cache"),
            "--output",
            str(tmp_path / "out"),
            "--json-out",
            str(json_out),
        ]
    )

    captured = capsys.readouterr()
    assert "741 laws found by page" not in captured.out
    assert "741 laws found by page" in captured.err
    assert "diagnostic dry-run message" in captured.err
    expected = {"release": release_id, "lock": lock_sha, "rehearsal": "dry_run_accepted"}
    assert json.loads(captured.out) == expected
    assert json.loads(json_out.read_text(encoding="utf-8")) == expected


def test_publish_main_publish_mode_routes_diagnostics_and_fails_closed(tmp_path, monkeypatch, capsys):
    lock_sha = "a" * 64
    release_id = "b" * 64
    fake_bundle = SimpleNamespace(
        plan="plan",
        destination="dest",
        release_id=release_id,
        lock_sha256=lock_sha,
    )

    def fake_build(cache, out, prior, expected):
        print("  741 laws found by page, 9 misprinted law numbers set right, 1,064 other parts cited")
        return fake_bundle, {}

    def fake_dry_run(*args, **kwargs):
        return {"status": "dry_run_accepted"}

    class FakeR2:
        def __init__(self):
            print("r2 init diagnostic")

    def fake_stage_data(store, paths):
        print("stage data diagnostic")

    def fake_publish(*args, **kwargs):
        print("publish readback diagnostic")
        return {
            "status": "committed",
            "readback": {
                "release_id": release_id,
                "lock_sha256": lock_sha,
                "etag": "etag-1",
                "catalog_artifacts": ["current.json"],
            },
            "parquet_referenced": ["ddk-catalogs/refspec/data/example.parquet"],
        }

    monkeypatch.setattr(refspec_publish, "build", fake_build)
    monkeypatch.setattr(refspec_publish.dp, "dry_run_remote_publication", fake_dry_run)
    monkeypatch.setattr(refspec_publish, "R2", FakeR2)
    monkeypatch.setattr(refspec_publish, "stage_data", fake_stage_data)
    monkeypatch.setattr(refspec_publish.dp, "publish_and_verify_remote_publication", fake_publish)

    json_out = tmp_path / "publish.json"
    out_dir = tmp_path / "published-out"
    refspec_publish.main(
        [
            "--cache",
            str(tmp_path / "cache"),
            "--output",
            str(out_dir),
            "--publish",
            lock_sha,
            "--json-out",
            str(json_out),
        ]
    )

    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"release": release_id, "lock": lock_sha, "rehearsal": "dry_run_accepted"}
    assert json.loads(lines[1]) == {"release": release_id, "publication": "committed"}
    assert "741 laws found by page" in captured.err
    assert "r2 init diagnostic" in captured.err
    assert "stage data diagnostic" in captured.err
    assert "publish readback diagnostic" in captured.err
    assert json.loads(json_out.read_text(encoding="utf-8")) == {
        "release": release_id,
        "publication": "committed",
    }
    pub_summary = json.loads((out_dir / "publication.json").read_text(encoding="utf-8"))
    assert pub_summary["status"] == "committed"
    assert pub_summary["parquet_referenced"] == ["ddk-catalogs/refspec/data/example.parquet"]

    # Negative controls: mismatched or empty --publish lock fails closed before writing --json-out or publication.json.
    for idx, bad_lock in enumerate(("f" * 64, "")):
        bad_json_out = tmp_path / f"bad-publish-{idx}.json"
        bad_out_dir = tmp_path / f"bad-out-{idx}"
        with pytest.raises(ValueError, match="exact rehearsed release"):
            refspec_publish.main(
                [
                    "--cache",
                    str(tmp_path / "cache"),
                    "--output",
                    str(bad_out_dir),
                    "--publish",
                    bad_lock,
                    "--json-out",
                    str(bad_json_out),
                ]
            )
        assert not bad_json_out.exists()
        assert not (bad_out_dir / "publication.json").exists()

    # Negative control: mid-publish failure writes neither --json-out nor publication.json and restores sys.stdout.
    def failing_publish(*args, **kwargs):
        print("mid-publish diagnostic before failure")
        raise RuntimeError("simulated R2 CAS failure")

    monkeypatch.setattr(refspec_publish.dp, "publish_and_verify_remote_publication", failing_publish)
    capsys.readouterr()
    failed_json_out = tmp_path / "failed-publish.json"
    failed_out_dir = tmp_path / "failed-out"
    stdout_before = sys.stdout
    with pytest.raises(RuntimeError, match="simulated R2 CAS failure"):
        refspec_publish.main(
            [
                "--cache",
                str(tmp_path / "cache"),
                "--output",
                str(failed_out_dir),
                "--publish",
                lock_sha,
                "--json-out",
                str(failed_json_out),
            ]
        )
    assert sys.stdout is stdout_before
    assert not failed_json_out.exists()
    assert not (failed_out_dir / "publication.json").exists()
    print("post-failure stdout check")
    after_failure = capsys.readouterr()
    assert "mid-publish diagnostic before failure" in after_failure.err
    assert "mid-publish diagnostic before failure" not in after_failure.out
    assert "post-failure stdout check" in after_failure.out
