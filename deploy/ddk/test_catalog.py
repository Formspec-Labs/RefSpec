"""Offline negative checks and an opt-in full rehearsal over the selected public inputs."""

import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from catalog import CATALOG, ORG, PREFIX, TABLES, build, table_spec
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


def test_reject_writes_outside_prefix_or_without_precondition(tmp_path):
    store = object.__new__(R2)
    for key in ("refspec/latest.json", f"{PREFIX}/../current.json", f"{PREFIX}/current.json"):
        with pytest.raises(ValueError):
            store.put_bytes(key, b"", content_type="application/json")
    changed = tmp_path / "table.parquet"
    changed.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed table"):
        stage_data(store, {f"{PREFIX}/data/wrong/table.parquet": changed})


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
    }
    for column in ("subject", "object"):
        assert set(edges[column].to_pylist()) <= concepts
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
