"""Offline negative checks and an opt-in full rehearsal over the selected public inputs."""

import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from catalog import CATALOG, LINKING_TABLES, ORG, PREFIX, TABLES, build, discovery_record, relationships, table_spec
from ddk.catalog_delivery import load_catalog_artifacts
from publish import R2, stage_data
from sources import PEERS, digest, pinned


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


def test_tables_matched_by_models_say_so(tmp_path):
    path = tmp_path / "table.parquet"
    found = {}
    for name in ("cfr-part-agencies", "cfr-part-authorities"):
        pq.write_table(pa.table({column: ["a"] for column in TABLES[name].keys.split() or ["law"]}), path)
        spec = table_spec(name, path, path.name)
        found[name] = spec.origin, "cautions" in discovery_record(spec)
    assert found == {"cfr-part-agencies": ("model", True), "cfr-part-authorities": ("rule", False)}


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


@pytest.mark.skipif(not os.environ.get("REFSPEC_DDK_CACHE"), reason="requires the selected release and checked peers")
def test_release(tmp_path):
    bundle, files = build(Path(os.environ["REFSPEC_DDK_CACHE"]), tmp_path)
    result = load_catalog_artifacts(bundle.catalog_dir, expected_lock_sha256=bundle.lock_sha256, audience="public")
    catalog = result.catalog
    assert result.report["decision"] == "passed"
    assert catalog["id"] == CATALOG
    assert {row["alias"] for row in catalog["datasets"]} == TABLES.keys()
    assert {rel["target"]["catalog"] for rel in catalog["relationships"] if "catalog" in rel["target"]} == PEERS.keys()
    for version in catalog["versions"]:
        reference = version["reference"]["value"]
        assert digest(files[reference["remoteKey"]]) == reference["sha256"]
    rows = pq.read_table(tmp_path / "data/agency-anchors.parquet").to_pylist()
    assert {"resource_iri": "urn:ref:federal-register-agency:145", "fr_id": 145, "anchor": "fr_agency:145"} in rows
    concepts = set(pq.read_table(tmp_path / "data/atlas-concepts.parquet")["resource"].to_pylist())
    edges = pq.read_table(tmp_path / "data/atlas-relations.parquet")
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
    slugs = set(pq.read_table(files_named(files, ORG), columns=["slug"])["slug"].to_pylist())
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
    from catalog import PUBLISHER_DISCOVERY_EXT, discovery_extension
    from ddk import publication as dp

    usc_path = tmp_path / "usc.parquet"
    atlas_path = tmp_path / "atlas.parquet"
    pq.write_table(pa.table({"title": ["17"], "section": ["105"]}), usc_path)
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
    assert "DOE/OSTI" in by_obj["atlas-concepts"]["terms"][0]["label"]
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
    ds_by_alias = {row["alias"]: row for row in loaded.catalog["datasets"]}
    proj_exts = loaded.catalog["extensions"]["urn:ddk:catalog:assembly"]["projectExtensions"]
    emitted = [row["extensions"][PUBLISHER_DISCOVERY_EXT] for row in proj_exts if PUBLISHER_DISCOVERY_EXT in row["extensions"]]
    assert len(emitted) == 1
    for rec in emitted[0]["records"]:
        obj = rec["target"]["definition"]["object"]
        ds = ds_by_alias[obj]
        assert rec["target"]["datasetId"] == ds["id"]
        assert rec["target"]["definition"]["sourceSha256"] == ds["definition"]["source"]["sha256"]


def test_every_agency_and_atlas_table_names_its_own_sources_with_addresses():
    from catalog import AGENCY_SOURCES, VOCABULARY_SOURCES

    assert set(AGENCY_SOURCES) == {name for name in TABLES if name.startswith("agency-")}
    for sources in [*AGENCY_SOURCES.values(), VOCABULARY_SOURCES]:
        assert all(source["name"] and source["url"].startswith("https://") for source in sources)
        assert len({source["name"] for source in sources}) == len(sources)
