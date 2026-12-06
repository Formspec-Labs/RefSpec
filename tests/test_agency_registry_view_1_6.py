"""Agency Registry View 1.6 (REF-083): rosters beside the August pins, batch 3, LCNAF links and fiscal codes."""

from __future__ import annotations

import functools
import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from refspec.atlas import agency_projection, agency_registry_codes
from refspec.atlas import v3_registry_alignments_entity as entity
from refspec.atlas.parquet_artifact import canonical_payload_sha256, file_sha256
from refspec.atlas.parquet_tables import (
    AGENCY_REGISTRY_1_6_TABLE_SCHEMAS,
    AGENCY_REGISTRY_FISCAL_CODE_ROLE,
    AGENCY_REGISTRY_LCNAF_ROLE,
    AGENCY_REGISTRY_ORGANIZATION_ROLE,
    agency_registry_table_relative_path,
)
from refspec.atlas.parquet_view import (
    MANIFEST_FILE,
    AtlasParquetViewError,
    seal_agency_registry_view,
    verify_agency_registry_view,
)
from refspec.atlas.v3_registry_rosters import load_agency_roster_refresh
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes
from tools import assemble_agency_registry_batch_3 as batch_3
from tools import build_agency_registry_view as view_tool
from tools import independent_agency_codes as independent

ROOT = Path(__file__).resolve().parents[1]
REF_038_PROJECTION_DIGEST = "sha256:0dd32dd5320a0d1553f10818a7a31e95e2c3b9b6567df224dd359a8038e14db4"


def _fr(fr_id: int) -> str:
    return f"urn:ref:federal-register-agency:{fr_id}"


@functools.cache
def _rosters():
    return view_tool.load_rosters("1.6")


@functools.cache
def _release():
    return view_tool.build_release(_rosters(), schema_version="1.6")


@pytest.fixture(scope="module")
def sealed(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("view16") / "view"
    seal_agency_registry_view(root, _release(), _rosters(), schema_version="1.6")
    return root


def _rows(view: Path, role: str) -> list[dict]:
    return pq.read_table(view / agency_registry_table_relative_path(role)).to_pylist()


def test_refreshed_rosters_sit_beside_the_august_pins() -> None:
    """The refresh adds exactly FR 627 and regulations.gov OA (GA1's diff); the August releases keep their keys."""

    by_key = {release.key: release for release in _rosters()}
    fr_old, fr_new = by_key[agency_projection.FR_RELEASE_KEY], by_key[agency_projection.FR_REFRESH_RELEASE_KEY]
    regs_old = by_key[agency_projection.REGULATIONS_GOV_RELEASE_KEY]
    regs_new = by_key[agency_projection.REGULATIONS_GOV_REFRESH_RELEASE_KEY]
    iris = lambda release: {resource.iri for resource in release.resources}  # noqa: E731
    assert iris(fr_new) - iris(fr_old) == {_fr(627)} and not iris(fr_old) - iris(fr_new)
    assert iris(regs_new) - iris(regs_old) == {"urn:ref:regulations-gov-agency:OA"} and not iris(regs_old) - iris(regs_new)
    assert fr_old.source_release_digest == "sha256:0ab874f045462fa665b9a2ef48aa34f373570dc710bcc8fb1b63db0ad8c7b5e6"
    assert regs_old.source_release_digest == "sha256:ee37934d80f947f7d2d30b3e5bcd50eed753d6ed9b6144e7c26f163d78ae5b83"
    assert {release.key for release in load_agency_roster_refresh(ROOT)} == set(agency_projection.REFRESH_ROSTER_COUNTS)


def test_batch_3_candidates_are_current_and_the_gov_c_holds_are_recorded() -> None:
    assert batch_3.write_or_check(ROOT, write=False) == []
    report = json.loads((ROOT / batch_3.REPORT_JSON).read_text())
    assert report["candidates_digest"] == entity.AGENCY_REGISTRY_BATCH_3_CANDIDATES_DIGEST
    assert {item["fr_id"] for item in report["held"]} == {8, 317, 488}
    (nbs,) = (event for event in report["events"] if event["event_id"] == "event:fr306")
    assert [record["citation"] for record in nbs["public_records"]] == ["61 FR 57890 (1996-11-08), FR Doc 96-28756"]


def test_the_1_6_release_and_its_successor_walk() -> None:
    """Batch 3's bridges reach regulations.gov; MMS 289 now walks through BOEMRE and BOEM/BSEE to MMA 627."""

    view = agency_projection.build_agency_registry_view(_release())
    assert dict(view.coverage) == {
        "aliasCount": 157, "bridgeCount": 44, "decidedItemCount": 255, "eventCount": 24,
        "eventResultRowCount": 33, "nonEmissionCount": 30,
    }
    regs = {row["subject"]: row["object"] for row in view.bridges if row["object_release_key"].startswith("regulations-gov")}
    assert regs == {_fr(627): "urn:ref:regulations-gov-agency:MMA", _fr(2): "urn:ref:regulations-gov-agency:OA"}
    current = agency_projection.current_agency_successors(view.events)
    for original in (289, 568, 575, 576):
        assert current.of(_fr(original)) == {_fr(627)}
    merger = [row for row in view.events if row["event_id"] == "event:fr575+fr576"]
    assert {row["effective_date"] for row in merger} == {"2026-07-10"} and len(merger) == 2
    assert all("not closed" in row["date_basis"] for row in merger)


def test_the_sealed_view_is_pinned_and_its_derived_tables_rebuild(sealed: Path) -> None:
    assert file_sha256(sealed / MANIFEST_FILE) == view_tool.LEGACY_1_6_MANIFEST_SHA256
    manifest = json.loads((sealed / MANIFEST_FILE).read_text())
    assert manifest["schemaVersion"] == "1.6"
    assert manifest["counts"] == {
        "agencyProjection": 321, "agencyProjectionUnresolved": 10, "agencyRegistryAliases": 157,
        "agencyRegistryBridges": 44, "agencyRegistryCurrentSuccessors": 32, "agencyRegistryEvents": 33,
        "agencyRegistryFiscalCodeResidue": 809, "agencyRegistryFiscalCodes": 2161, "agencyRegistryLcnafLinks": 79,
        "agencyRegistryNonEmissions": 30, "agencyRegistryOrganizations": 473,
    }
    # REF-038's projection, its MMA abstention included, is the August one, byte for byte in digest.
    assert manifest["release"]["agencyProjectionDigest"] == REF_038_PROJECTION_DIGEST
    orgs = {row["fr_id"]: row for row in _rows(sealed, AGENCY_REGISTRY_ORGANIZATION_ROLE)}
    assert (orgs[627]["regulations_gov_codes"], orgs[2]["regulations_gov_codes"]) == (["MMA"], ["OA"])
    assert orgs[575]["regulations_gov_codes"] == ["BOEM"]  # BOEM stays open; the walk is derived, not a closure
    verify_agency_registry_view(sealed, expected_manifest_digest=file_sha256(sealed / MANIFEST_FILE),
                                release=_release(), rosters=_rosters())
    assert independent.check(sealed, view_tool.LEGACY_1_6_MANIFEST_SHA256) == []


def test_fiscal_codes_keep_epa_and_treasury_apart(sealed: Path) -> None:
    """EPA is OMB 020 and CGAC 068; CGAC 020 is Treasury's. Only namespaced CGACs land, never a bare 020."""

    codes = _rows(sealed, AGENCY_REGISTRY_FISCAL_CODE_ROLE)
    epa = {row["value"] for row in codes if row["holder_publisher_name"] == "ENVIRONMENTAL PROTECTION AGENCY"}
    assert epa == {"urn:ref:cgac:068", "urn:ref:fpds-agency-code:6800", "urn:ref:frec:6800"}
    cgac_020 = {row["holder_publisher_name"] for row in codes if row["value"] == "urn:ref:cgac:020"}
    assert cgac_020 and "ENVIRONMENTAL PROTECTION AGENCY" not in cgac_020
    assert not any(row["value"].removeprefix("urn:ref:").count(":") != 1 for row in codes)
    with pytest.raises(ValueError, match="closed namespace list"):
        agency_registry_codes.namespaced("omb-agency", "020")
    with pytest.raises(ValueError, match="closed namespace list"):
        agency_registry_codes.namespaced("cgac", "")


def _replant(view: Path, role: str, mutate) -> str:
    """Rewrite one table with a mutated row and re-seal the manifest around it, as a tamperer would."""

    path = view / agency_registry_table_relative_path(role)
    rows = pq.read_table(path).to_pylist()
    mutate(rows)
    pq.write_table(pa.Table.from_pylist(rows, schema=AGENCY_REGISTRY_1_6_TABLE_SCHEMAS[role]), path)
    manifest = json.loads((view / MANIFEST_FILE).read_text())
    member = next(m for m in manifest["members"] if m["path"] == agency_registry_table_relative_path(role))
    member.update(sha256=file_sha256(path), byteLength=path.stat().st_size)
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    (view / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))
    return file_sha256(view / MANIFEST_FILE)


def _set(index: int, **values):
    def mutate(rows: list[dict]) -> None:
        assert any(rows[index][key] != value for key, value in values.items()), "the plant must change the row"
        rows[index].update(values)
    return mutate


def _relabel_first_cgac(rows: list[dict]) -> None:
    row = next(row for row in rows if row["namespace"] == "cgac")
    row.update(namespace="fpds-agency-code", kind="identifier")


@pytest.mark.parametrize(("role", "mutate", "message"), [
    # A bare three-digit code: the namespace guard names it before any row comparison.
    (AGENCY_REGISTRY_FISCAL_CODE_ROLE, _set(1, value="068"), "not namespaced"),
    # A namespace inferred from the value's shape: a CGAC-shaped value relabelled as an FPDS code.
    (AGENCY_REGISTRY_FISCAL_CODE_ROLE, _relabel_first_cgac, "not namespaced"),
    # A wrong but well-formed value.
    (AGENCY_REGISTRY_FISCAL_CODE_ROLE, _set(0, value="urn:ref:cgac:999"), "rows are not what the pinned rosters rebuild"),
    ("agencyRegistryFiscalCodeResidue", _set(0, reason="levelRuleNotOne"), "rows are not what the pinned rosters rebuild"),
    (AGENCY_REGISTRY_LCNAF_ROLE, _set(0, lcnaf_id="n00000000"), "rows are not what the pinned rosters rebuild"),
])
def test_a_planted_wrong_value_is_refused_by_both_readers(tmp_path, sealed, role, mutate, message) -> None:
    view = tmp_path / "view"
    shutil.copytree(sealed, view)
    digest = _replant(view, role, mutate)
    with pytest.raises(AtlasParquetViewError, match=message):
        verify_agency_registry_view(view, expected_manifest_digest=digest, release=_release(), rosters=_rosters())
    assert independent.check(view, digest)


def test_schema_version_and_batch_3_must_agree(tmp_path) -> None:
    august = view_tool.load_rosters("1.5")
    with pytest.raises(AtlasParquetViewError, match="1.5 forbids Federal Register Batch 3"):
        seal_agency_registry_view(tmp_path / "a", _release(), _rosters(), schema_version="1.5")
    with pytest.raises(AtlasParquetViewError, match="1.6 requires Federal Register Batch 3"):
        seal_agency_registry_view(
            tmp_path / "b", view_tool.build_release(august, schema_version="1.5"), _rosters(), schema_version="1.6"
        )
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()


def test_the_legacy_pins_still_rebuild() -> None:
    for version in ("1.5", "1.4"):
        assert view_tool.main(["--check", "--schema-version", version]) == 0
