"""Agency Registry View 1.7 (REF-084): View 1.6 plus Federal Register batch 4, the G2 successions."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest

from refspec.atlas import agency_projection
from refspec.atlas import v3_registry_alignments_entity as entity
from refspec.atlas.parquet_artifact import file_sha256
from refspec.atlas.parquet_view import (
    MANIFEST_FILE,
    AtlasParquetViewError,
    seal_agency_registry_view,
    verify_agency_registry_view,
)
from tools import assemble_agency_registry_batch_3 as batch_3
from tools import assemble_agency_registry_batch_4 as batch_4
from tools import build_agency_registry_view as view_tool
from tools import independent_agency_codes as independent

ROOT = Path(__file__).resolve().parents[1]


def _fr(fr_id: int) -> str:
    return f"urn:ref:federal-register-agency:{fr_id}"


@functools.cache
def _rosters():
    return view_tool.load_rosters("1.7")


@functools.cache
def _release():
    return view_tool.build_release(_rosters(), schema_version="1.7")


@pytest.fixture(scope="module")
def sealed(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("view17") / "view"
    seal_agency_registry_view(root, _release(), _rosters(), schema_version="1.7")
    return root


def test_batch_4_candidates_are_current_and_every_result_names_its_functions() -> None:
    """A one-to-one event with no functions reads downstream as a rename; NCLIS and TDPOB must not."""

    assert batch_4.write_or_check(ROOT, write=False) == []
    report = json.loads((ROOT / batch_4.REPORT_JSON).read_text())
    assert report["candidates_digest"] == entity.AGENCY_REGISTRY_BATCH_4_CANDIDATES_DIGEST
    assert [event["event_id"] for event in report["events"]] == ["event:fr320", "event:fr488", "event:fr489"]
    assert all(row["functions_taken"] for row in report["candidates"])
    held = {item["fr_id"]: item for item in report["held"]}
    assert set(held) == {8, 50, 70, 252, 317, 341, 348, 391, 400, 484, 496, 549, 582}
    (fiscal,) = (item for item in batch_3.HELD if item["fr_id"] == 317)
    assert held[317] == fiscal  # carried unchanged; its owner allocation is still open


def test_the_1_7_release_adds_exactly_the_three_events() -> None:
    view = agency_projection.build_agency_registry_view(_release())
    assert dict(view.coverage) == {
        "aliasCount": 157, "bridgeCount": 44, "decidedItemCount": 258, "eventCount": 27,
        "eventResultRowCount": 39, "nonEmissionCount": 30,
    }
    current = agency_projection.current_agency_successors(view.events)
    assert current.of(_fr(489)) == {_fr(80), _fr(164), _fr(188), _fr(573)}
    assert (current.of(_fr(320)), current.of(_fr(488))) == ({_fr(591)}, {_fr(497)})
    dates = {row["event_id"]: row["effective_date"] for row in view.events}
    assert (dates["event:fr489"], dates["event:fr320"], dates["event:fr488"]) == ("2011-10-19", "2010-12-22", "1998-10-28")
    for original in (289, 568, 575, 576):  # View 1.6's walk is untouched
        assert current.of(_fr(original)) == {_fr(627)}


def test_the_sealed_view_is_pinned(sealed: Path) -> None:
    assert file_sha256(sealed / MANIFEST_FILE) == view_tool.LEGACY_1_7_MANIFEST_SHA256
    manifest = json.loads((sealed / MANIFEST_FILE).read_text())
    assert manifest["schemaVersion"] == "1.7"
    assert manifest["counts"] == {
        "agencyProjection": 321, "agencyProjectionUnresolved": 10, "agencyRegistryAliases": 157,
        "agencyRegistryBridges": 44, "agencyRegistryCurrentSuccessors": 38, "agencyRegistryEvents": 39,
        "agencyRegistryFiscalCodeResidue": 809, "agencyRegistryFiscalCodes": 2161, "agencyRegistryLcnafLinks": 79,
        "agencyRegistryNonEmissions": 30, "agencyRegistryOrganizations": 473,
    }
    verify_agency_registry_view(sealed, expected_manifest_digest=view_tool.LEGACY_1_7_MANIFEST_SHA256,
                                release=_release(), rosters=_rosters())
    assert independent.check(sealed, view_tool.LEGACY_1_7_MANIFEST_SHA256) == []


def test_schema_version_and_batch_4_must_agree(tmp_path) -> None:
    with pytest.raises(AtlasParquetViewError, match="1.6 forbids Federal Register Batch 4"):
        seal_agency_registry_view(tmp_path / "a", _release(), _rosters(), schema_version="1.6")
    with pytest.raises(AtlasParquetViewError, match="1.7 requires Federal Register Batch 4"):
        seal_agency_registry_view(
            tmp_path / "b", view_tool.build_release(_rosters(), schema_version="1.6"), _rosters(), schema_version="1.7"
        )
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()


def test_the_1_6_pin_still_rebuilds() -> None:
    assert view_tool.main(["--check", "--schema-version", "1.6"]) == 0
