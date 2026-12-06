"""REF-072's agency registry view and its forward successor lookup: derived, sealed, never asserted."""

from __future__ import annotations

import dataclasses
import functools
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from refspec.atlas import agency_projection, parquet_view
from refspec.atlas import v3_registry_alignments_entity as entity
from refspec.atlas.parquet_artifact import canonical_payload_sha256, file_sha256
from refspec.atlas.parquet_tables import (
    AGENCY_PROJECTION_ROLE,
    AGENCY_REGISTRY_ALIAS_ROLE,
    AGENCY_REGISTRY_BRIDGE_ROLE,
    AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE,
    AGENCY_REGISTRY_EVENT_ROLE,
    AGENCY_REGISTRY_NON_EMISSION_ROLE,
    AGENCY_REGISTRY_ORGANIZATION_ROLE,
    AGENCY_REGISTRY_TABLE_SCHEMAS,
    agency_registry_table_relative_path,
)
from refspec.atlas.parquet_view import (
    MANIFEST_FILE,
    AtlasParquetViewError,
    seal_agency_registry_view,
    verify_agency_registry_view,
)
from refspec.atlas.v3_source_data import RegistryMappingEvidence, RegistryMappingRelease, RegistryRelease
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes
from tools import analyze_agency_roster_identifiers as census
from tools import build_agency_registry_view as view_tool

ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _rosters() -> tuple[RegistryRelease, ...]:
    return census.load_five_agency_rosters(ROOT)


def _seal(output: Path, release: RegistryMappingRelease) -> dict:
    # This module pins View 1.5 (REF-081); 1.6 (REF-083) is pinned in test_agency_registry_view_1_6.py.
    return seal_agency_registry_view(output, release, _rosters(), schema_version="1.5")


def _verify(directory: Path, *, expected_manifest_digest: str, release: RegistryMappingRelease) -> dict:
    return verify_agency_registry_view(
        directory, expected_manifest_digest=expected_manifest_digest, release=release, rosters=_rosters()
    )


def _fr(fr_id: int) -> str:
    return f"urn:ref:federal-register-agency:{fr_id}"


@pytest.fixture(scope="module")
def rosters() -> tuple[RegistryRelease, ...]:
    return _rosters()


@pytest.fixture(scope="module")
def release(rosters: tuple[RegistryRelease, ...]) -> RegistryMappingRelease:
    return view_tool.build_release(rosters, schema_version="1.5")


@pytest.fixture(scope="module")
def batch_1_release(rosters: tuple[RegistryRelease, ...]) -> RegistryMappingRelease:
    """The release as batch 1 alone made it: what the 1.1 and 1.0 views were sealed from."""

    return entity.load_agency_registry_mapping_release(rosters, entity.agency_registry_batches()[:1])


@pytest.fixture(scope="module")
def view(release: RegistryMappingRelease) -> agency_projection.AgencyRegistryView:
    return agency_projection.build_agency_registry_view(release)


def test_the_view_rows_are_exactly_the_release(view: agency_projection.AgencyRegistryView) -> None:
    """Pin View 1.5 coverage: 42 bridges, 10 events, 30 non-emissions, and 157 aliases."""

    assert dict(view.coverage) == {
        "aliasCount": 157,
        "bridgeCount": 42,
        "decidedItemCount": 239,
        "eventCount": 10,
        "eventResultRowCount": 15,
        "nonEmissionCount": 30,
    }
    splits = {row["result"]: row for row in view.events if row["event_id"] == "event:fr232"}
    assert set(splits) == {_fr(499), _fr(501), _fr(503)}
    assert all(row["effective_date"] == "2003-03-01" and row["functions_taken"] for row in splits.values())
    assert all(row["public_records"] for row in view.events)
    renames = [row for row in view.events if row["event_id"] == "event:fr150"]
    assert [(row["result"], row["functions_taken"]) for row in renames] == [(_fr(241), None)]
    assert all(row["decision"]["reviewer"] == "urn:ref:reviewer:refspec-owner" for row in (*view.bridges, *view.events))
    assert view.release["key"] == "agency-registry-2026-09-26"
    assert dict(view.release["candidatesDigests"]) == {
        entity.AGENCY_REGISTRY_CANDIDATES_PATH: entity.AGENCY_REGISTRY_CANDIDATES_DIGEST,
        entity.AGENCY_REGISTRY_SUCCESSION_CANDIDATES_PATH: entity.AGENCY_REGISTRY_SUCCESSION_CANDIDATES_DIGEST,
        entity.AGENCY_REGISTRY_ALIAS_CANDIDATES_PATH: entity.AGENCY_REGISTRY_ALIAS_CANDIDATES_DIGEST,
        entity.AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_PATH: entity.AGENCY_REGISTRY_ALIAS_BATCH_2_CANDIDATES_DIGEST,
        entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH: entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_DIGEST,
    }
    (fna,) = (row for row in view.events if row["event_id"] == "event:fr200")
    assert (fna["result"], fna["effective_date"], fna["decision"]["decided_on"]) == (_fr(625), "2026-06-24", "2026-10-03")


def test_each_event_row_states_its_originals_roster_parents(
    view: agency_projection.AgencyRegistryView,
    rosters: tuple[RegistryRelease, ...],
) -> None:
    """Pin F6: an event row names each original's parent as the Register's roster states it, null for a top-level one.

    Read here from the roster directly, not from the candidates the release
    re-derives it from: six of batch 1's nine originals have a parent, and FNS, the succession batch's one, has.
    """

    fr_roster = next(roster for roster in rosters if roster.key == agency_projection.FR_RELEASE_KEY)
    roster_parents = agency_projection.parent_by_subject(fr_roster)
    for row in view.events:
        assert list(row["original_parents"]) == [roster_parents.get(original) for original in row["originals"]]
    stated = {
        original: parent
        for row in view.events
        for original, parent in zip(row["originals"], row["original_parents"], strict=True)
    }
    assert stated == {
        _fr(96): _fr(497),
        _fr(150): _fr(54),
        _fr(200): _fr(12),
        _fr(232): _fr(268),
        _fr(259): _fr(497),
        _fr(404): _fr(271),
        _fr(510): None,
        _fr(543): None,
        _fr(559): _fr(221),
        _fr(564): None,
    }


LEGACY_1_0_VIEW = ROOT / "tests" / "fixtures" / "agency_registry_view_1_0"
# The dev21 view, byte for byte (design note section 8's earlier table).
LEGACY_1_0_VIEW_MANIFEST_SHA256 = "sha256:77b357cc06fe3e67bcacb0591833884087572727064f89643e10aa2a28ad6b87"
LEGACY_1_1_VIEW = ROOT / "tests" / "fixtures" / "agency_registry_view_1_1"
# The 1.1 view spicy-regs vendors until it re-vendors 1.2, byte for byte.
LEGACY_1_1_VIEW_MANIFEST_SHA256 = "sha256:c7dc9310f9c11cd346245d7cf882f9eaf69b70b25f59841ae6004dca4944866e"


def test_the_sealed_view_is_schema_1_5_and_the_1_1_and_1_0_views_still_verify(
    tmp_path: Path, release: RegistryMappingRelease, batch_1_release: RegistryMappingRelease
) -> None:
    """Pin the versions: new views are 1.5; 1.1 (no derived successors) and 1.0 (no original_parents) still verify.

    They verify against batch 1 alone, the release they were sealed from, and never against both batches.
    """

    sealed = _seal(tmp_path / "view", release)
    assert sealed["schemaVersion"] == "1.5"
    assert batch_1_release.source_release_digest == (
        "sha256:69001a4381ddf35cdba6d44fa52f579d7dfa07627c4c74da3dde2b0d8a39f8f0"
    ) != release.source_release_digest
    vendored = _verify(
        LEGACY_1_1_VIEW, expected_manifest_digest=LEGACY_1_1_VIEW_MANIFEST_SHA256, release=batch_1_release
    )
    assert vendored["schemaVersion"] == "1.1"
    assert vendored["digest"] == agency_projection.build_agency_registry_view(batch_1_release).digest != sealed["digest"]
    legacy = _verify(
        LEGACY_1_0_VIEW, expected_manifest_digest=LEGACY_1_0_VIEW_MANIFEST_SHA256, release=batch_1_release
    )
    assert legacy["schemaVersion"] == parquet_view.LEGACY_AGENCY_REGISTRY_VIEW_SCHEMA_VERSION == "1.0"
    with pytest.raises(AtlasParquetViewError, match="names one batch"):
        _verify(
            LEGACY_1_1_VIEW, expected_manifest_digest=LEGACY_1_1_VIEW_MANIFEST_SHA256, release=release
        )
    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        _verify(
            LEGACY_1_0_VIEW,
            expected_manifest_digest=LEGACY_1_0_VIEW_MANIFEST_SHA256,
            release=_with_evidence(batch_1_release, SHORT_EVIDENCE["warrant"]),
        )


@pytest.mark.parametrize(
    ("version", "message"),
    (("1.1", "members or counts differ"), ("1.0", "table schema differs"), ("0.9", "unsupported")),
)
def test_a_view_stating_another_version_is_refused(
    tmp_path: Path, release: RegistryMappingRelease, version: str, message: str
) -> None:
    """Pin that a 1.2 view relabelled 1.1 fails on its membership, as 1.0 on its events schema; an unknown version fails outright."""

    root = tmp_path / "view"
    _seal(root, release)
    manifest = json.loads((root / MANIFEST_FILE).read_text())
    manifest["schemaVersion"] = version
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    (root / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))

    with pytest.raises(AtlasParquetViewError, match=message):
        _verify(root, expected_manifest_digest=file_sha256(root / MANIFEST_FILE), release=release)


@pytest.mark.parametrize(("actual", "wrong", "message"), [
    ("1.5", "1.4", "1.4 forbids Federal Register Batch 2"),
    ("1.4", "1.5", "1.5 requires Federal Register Batch 2"),
])
def test_schema_version_and_fr_batch_2_must_agree(tmp_path, rosters, actual, wrong, message):
    release = view_tool.build_release(rosters, schema_version=actual)
    root = tmp_path / "view"
    with pytest.raises(AtlasParquetViewError, match=message):
        seal_agency_registry_view(root, release, rosters, schema_version=wrong)
    assert not root.exists()

    manifest = seal_agency_registry_view(root, release, rosters, schema_version=actual)
    path = root / MANIFEST_FILE
    assert view_tool.main(["--verify", str(root), "--expected-manifest-sha256", file_sha256(path)]) == 0
    manifest["schemaVersion"] = wrong
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    path.write_bytes(canonical_json_bytes(manifest))
    with pytest.raises(AtlasParquetViewError, match=message):
        _verify(root, expected_manifest_digest=file_sha256(path), release=release)


def test_an_event_decision_without_its_originals_parents_is_refused(
    tmp_path: Path, release: RegistryMappingRelease
) -> None:
    """Pin the error path: a release whose event decision lacks originalParents is refused, and the verifier says so."""

    decisions = [
        {key: value for key, value in row.items() if key != "originalParents"} for row in release.metadata["decisions"]
    ]
    bare = dataclasses.replace(release, metadata={**release.metadata, "decisions": decisions})
    with pytest.raises(ValueError, match="states no originals' parents"):
        agency_projection.build_agency_registry_view(bare)
    root = tmp_path / "view"
    _seal(root, release)
    with pytest.raises(AtlasParquetViewError, match="release does not project: .*states no originals' parents"):
        _verify(root, expected_manifest_digest=file_sha256(root / MANIFEST_FILE), release=bare)


def test_the_view_builder_reads_the_registry_release_only(rosters: tuple[RegistryRelease, ...]) -> None:
    """Pin that REF-038's release does not feed the registry view, as the registry release does not feed REF-038's."""

    with pytest.raises(ValueError, match="agency-registry release only"):
        agency_projection.build_agency_registry_view(
            entity.load_regulations_gov_agency_identity_mapping_release(rosters)
        )


def test_the_sealed_view_is_deterministic_and_pinned(tmp_path: Path, release, view) -> None:
    """Pin the manifest digest the design note names, reproduced twice from the same release."""

    first = _seal(tmp_path / "a", release)
    second = _seal(tmp_path / "b", release)
    assert first == second
    assert file_sha256(tmp_path / "a" / MANIFEST_FILE) == view_tool.LEGACY_1_5_MANIFEST_SHA256
    assert {member["path"]: member["rowCount"] for member in first["members"]} == {
        "tables/agency-registry-bridges.parquet": 42,
        "tables/agency-registry-events.parquet": 15,
        "tables/agency-registry-non-emissions.parquet": 30,
        "tables/agency-registry-current-successors.parquet": 15,
        "tables/agency-registry-aliases.parquet": 157,
        "tables/agency-registry-organizations.parquet": 472,
        "tables/agency-projection.parquet": 321,
        "tables/agency-projection-unresolved.parquet": 10,
    }
    assert first["digest"] == view.digest


def test_a_resealed_row_edit_is_refused(tmp_path: Path, release) -> None:
    """Pin that a table rewritten and re-pinned in the manifest still fails on the rows' logical digest."""

    root = tmp_path / "view"
    _seal(root, release)
    table = root / agency_registry_table_relative_path(AGENCY_REGISTRY_EVENT_ROLE)
    rows = pq.read_table(table).to_pylist()
    rows[0]["effective_date"] = "1900-01-01"
    table.unlink()
    pq.write_table(pa.Table.from_pylist(rows, schema=AGENCY_REGISTRY_TABLE_SCHEMAS[AGENCY_REGISTRY_EVENT_ROLE]), table)
    manifest = json.loads((root / MANIFEST_FILE).read_text())
    for member in manifest["members"]:
        if member["path"] == agency_registry_table_relative_path(AGENCY_REGISTRY_EVENT_ROLE):
            member["sha256"] = file_sha256(table)
            member["byteLength"] = table.stat().st_size
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    (root / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))

    with pytest.raises(AtlasParquetViewError, match="logical-content digest differs"):
        _verify(root, expected_manifest_digest=file_sha256(root / MANIFEST_FILE), release=release)


def test_the_verify_command_checks_a_view_on_disk_against_the_release_it_rebuilds(
    tmp_path: Path, release: RegistryMappingRelease, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin --verify, qualification's agency-view phase: the release's own view passes, a resealed edit is refused."""

    root = tmp_path / "view"
    _seal(root, release)
    pin = file_sha256(root / MANIFEST_FILE)
    table_reads = []
    read_table_pin = parquet_view.read_verified_file_pin

    def count_table_read(path, **kwargs):
        if path.suffix == ".parquet":
            table_reads.append(path)
        return read_table_pin(path, **kwargs)

    monkeypatch.setattr(parquet_view, "read_verified_file_pin", count_table_read)
    with pytest.raises(AtlasParquetViewError, match="JSON input digest differs"):
        view_tool.main(["--verify", str(root), "--expected-manifest-sha256", "sha256:" + "0" * 64])
    linked = tmp_path / "linked-view"
    linked.mkdir()
    (linked / MANIFEST_FILE).symlink_to(root / MANIFEST_FILE)
    with pytest.raises(AtlasParquetViewError, match="JSON input is missing or unsafe"):
        view_tool.main(["--verify", str(linked), "--expected-manifest-sha256", pin])
    assert table_reads == []
    assert view_tool.main(["--verify", str(root), "--expected-manifest-sha256", pin]) == 0
    assert sorted(table_reads) == sorted(root.glob("tables/*.parquet"))

    def edit(rows: dict[str, list[dict]]) -> None:
        rows[AGENCY_REGISTRY_BRIDGE_ROLE][0]["warrant"] = "publisherAssertion"

    resealed = _resealed_rows(root, edit)
    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        view_tool.main(["--verify", str(root), "--expected-manifest-sha256", resealed])
    with pytest.raises(SystemExit):
        view_tool.main(["--verify", str(root)])


def _resealed_rows(root: Path, mutate: Callable[[dict[str, list[dict]]], None]) -> str:
    """Rewrite the view's rows and re-seal EVERYTHING around them: members, counts, coverage, digest, payload.

    What remains to refuse the edit is only the row-level rule under test, not a
    stale digest.
    """

    rows = {
        role: pq.read_table(root / agency_registry_table_relative_path(role)).to_pylist()
        for role in AGENCY_REGISTRY_TABLE_SCHEMAS
    }
    mutate(rows)
    # The derived table follows the edited events, so only the rule under test is left to refuse.
    rows[AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE] = list(
        agency_projection.current_successor_rows(rows[AGENCY_REGISTRY_EVENT_ROLE])
    )
    for role, schema in AGENCY_REGISTRY_TABLE_SCHEMAS.items():
        table = root / agency_registry_table_relative_path(role)
        table.unlink()
        pq.write_table(pa.Table.from_pylist(rows[role], schema=schema), table)
    manifest = json.loads((root / MANIFEST_FILE).read_text())
    manifest["members"], manifest["counts"] = parquet_view._agency_registry_members(root)
    bridges, events, non_emissions = (
        rows[role] for role in (AGENCY_REGISTRY_BRIDGE_ROLE, AGENCY_REGISTRY_EVENT_ROLE, AGENCY_REGISTRY_NON_EMISSION_ROLE)
    )
    manifest["digest"] = agency_projection.agency_registry_view_digest(
        bridges, events, non_emissions, manifest["coverage"], rows.get(AGENCY_REGISTRY_ALIAS_ROLE)
    )
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    (root / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))
    return file_sha256(root / MANIFEST_FILE)


@pytest.mark.parametrize(
    ("role", "field", "value"),
    (
        (AGENCY_REGISTRY_BRIDGE_ROLE, "warrant", "publisherAssertion"),
        (AGENCY_REGISTRY_BRIDGE_ROLE, "evidence_tier", "E3"),
        (AGENCY_REGISTRY_EVENT_ROLE, "warrant", "publisherAssertion"),
        (AGENCY_REGISTRY_EVENT_ROLE, "originals", []),
        (AGENCY_REGISTRY_EVENT_ROLE, "original_parents", [None]),
        (AGENCY_REGISTRY_NON_EMISSION_ROLE, "decision", {"reviewer": "urn:ref:reviewer:someone-else"}),
    ),
)
def test_a_resealed_row_that_is_not_its_release_is_refused(
    tmp_path: Path,
    release: RegistryMappingRelease,
    role: str,
    field: str,
    value: object,
) -> None:
    """Pin that the verifier compares the rows with the release, with every digest re-sealed so nothing else refuses."""

    root = tmp_path / "view"
    _seal(root, release)

    def edit(rows: dict[str, list[dict]]) -> None:
        rows[role][0][field] = {**rows[role][0][field], **value} if isinstance(value, dict) else value

    pin = _resealed_rows(root, edit)
    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        _verify(root, expected_manifest_digest=pin, release=release)


def _with_evidence(
    release: RegistryMappingRelease,
    change: Callable[[RegistryMappingEvidence], RegistryMappingEvidence],
    *,
    claims: slice = slice(None),
) -> RegistryMappingRelease:
    """The release with ``change`` applied to every approval of the bridges and events ``claims`` selects."""

    def changed(claim):
        return dataclasses.replace(claim, evidence=tuple(change(item) for item in claim.evidence))

    mappings, events = list(release.mappings), list(release.change_events)
    mappings[claims] = [changed(mapping) for mapping in mappings[claims]]
    events[claims] = [changed(event) for event in events[claims]]
    return dataclasses.replace(release, mappings=tuple(mappings), change_events=tuple(events))


SHORT_EVIDENCE = {
    "evidence_tier": lambda item: dataclasses.replace(item, native_payload={**item.native_payload, "evidenceTier": "E3"}),
    "warrant": lambda item: dataclasses.replace(item, review_warrant="operatorAdoption"),
    "reviewer": lambda item: dataclasses.replace(item, reviewer_iri="urn:ref:reviewer:someone-else"),
}
SHORT_VALUES = {"evidence_tier": "E3", "warrant": "operatorAdoption", "reviewer": "urn:ref:reviewer:someone-else"}


@pytest.mark.parametrize("field", SHORT_EVIDENCE)
def test_the_view_states_what_its_releases_evidence_states(release: RegistryMappingRelease, field: str) -> None:
    """Pin F3: tier, warrant and reviewer are read off the release's approvals, so a short release shows as short."""

    view = agency_projection.build_agency_registry_view(_with_evidence(release, SHORT_EVIDENCE[field]))

    for row in (*view.bridges, *view.events, *(view.non_emissions if field == "reviewer" else ())):
        stated = row["decision"]["reviewer"] if field == "reviewer" else row[field]
        assert stated == SHORT_VALUES[field]


@pytest.mark.parametrize("field", SHORT_EVIDENCE)
def test_the_verifier_refuses_a_view_whose_release_states_less(
    tmp_path: Path, release: RegistryMappingRelease, field: str
) -> None:
    """Pin F3: the view sealed from the owner's E4 release is refused as the view of a release whose evidence differs."""

    root = tmp_path / "view"
    _seal(root, release)

    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        _verify(
            root,
            expected_manifest_digest=file_sha256(root / MANIFEST_FILE),
            release=_with_evidence(release, SHORT_EVIDENCE[field]),
        )


def test_the_view_refuses_approvals_that_do_not_state_one_review(release: RegistryMappingRelease) -> None:
    """Pin that one claim's approvals must agree, and that the release must name one reviewer for its non-emissions."""

    def first_approval_e3(item: RegistryMappingEvidence) -> RegistryMappingEvidence:
        if item.native_payload.get("endpointRole") != "subject":
            return item
        return SHORT_EVIDENCE["evidence_tier"](item)

    with pytest.raises(ValueError, match="approvals differ in evidence tier, warrant or reviewer"):
        agency_projection.build_agency_registry_view(_with_evidence(release, first_approval_e3, claims=slice(0, 1)))
    with pytest.raises(ValueError, match="approvals name 2 reviewers"):
        agency_projection.build_agency_registry_view(
            _with_evidence(release, SHORT_EVIDENCE["reviewer"], claims=slice(0, 1))
        )
    # No valid release has no approval -- every claim carries one -- so the
    # wording for none is pinned on the reader alone.
    with pytest.raises(ValueError, match="approvals name no reviewer"):
        agency_projection._release_reviews(SimpleNamespace(mappings=(), change_events=()))


def _e4_row_rule_oracle(rows: dict[str, list[dict]]) -> bool:
    """The verifier's row rule before F3, copied rather than imported: accept only E4 human-review rows with originals."""

    bridges, events = rows[AGENCY_REGISTRY_BRIDGE_ROLE], rows[AGENCY_REGISTRY_EVENT_ROLE]
    return not (
        any(
            row["evidence_tier"] != "E4" or row["warrant"] != "humanReview" or row["originals"] == []
            for row in events
        )
        or any(row["evidence_tier"] != "E4" or row["warrant"] != "humanReview" for row in bridges)
    )


# Where the release comparison and the literal rule part on purpose: the view
# must state what its release states. An E4 view of a release whose evidence
# says less is refused now and was accepted; an honest view of that release is
# accepted now and was refused; and the reviewer was never checked at all.
DELIBERATE_E4_RULE_DIVERGENCES = frozenset(
    {
        ("owner view of a short release", "evidence_tier"),
        ("owner view of a short release", "warrant"),
        ("owner view of a short release", "reviewer"),
        ("honest view of a short release", "evidence_tier"),
        ("honest view of a short release", "warrant"),
        ("resealed row edit", "non-emission reviewer"),
    }
)


def test_the_release_comparison_agrees_with_the_e4_rule_it_replaced_except_where_listed(
    tmp_path: Path, release: RegistryMappingRelease
) -> None:
    """Pin verdict agreement with the replaced literal rule over the real view and a mutation battery; list the rest."""

    def verdicts(label: str, root: Path, pin: str, against: RegistryMappingRelease) -> tuple[str, bool, bool]:
        rows = {
            role: pq.read_table(root / agency_registry_table_relative_path(role)).to_pylist()
            for role in AGENCY_REGISTRY_TABLE_SCHEMAS
        }
        try:
            _verify(root, expected_manifest_digest=pin, release=against)
        except AtlasParquetViewError:
            return label, _e4_row_rule_oracle(rows), False
        return label, _e4_row_rule_oracle(rows), True

    def sealed(name: str, of: RegistryMappingRelease) -> tuple[Path, str]:
        _seal(tmp_path / name, of)
        return tmp_path / name, file_sha256(tmp_path / name / MANIFEST_FILE)

    battery = [verdicts("real", *sealed("real", release), release)]
    for role, field, value, label in (
        (AGENCY_REGISTRY_BRIDGE_ROLE, "warrant", "publisherAssertion", "bridge warrant"),
        (AGENCY_REGISTRY_BRIDGE_ROLE, "evidence_tier", "E3", "bridge tier"),
        (AGENCY_REGISTRY_EVENT_ROLE, "warrant", "publisherAssertion", "event warrant"),
        (AGENCY_REGISTRY_EVENT_ROLE, "originals", [], "event originals"),
        (AGENCY_REGISTRY_NON_EMISSION_ROLE, "decision", "urn:ref:reviewer:someone-else", "non-emission reviewer"),
    ):
        root, _ = sealed(label, release)

        def edit(rows: dict[str, list[dict]], role=role, field=field, value=value) -> None:
            row = rows[role][0]
            row[field] = {**row[field], "reviewer": value} if field == "decision" else value

        battery.append(verdicts(("resealed row edit", label), root, _resealed_rows(root, edit), release))
    for field, change in SHORT_EVIDENCE.items():
        short = _with_evidence(release, change)
        battery.append(verdicts(("owner view of a short release", field), *sealed(f"owner-{field}", release), short))
        battery.append(verdicts(("honest view of a short release", field), *sealed(f"honest-{field}", short), short))

    assert battery[0] == ("real", True, True)
    divergences = {label for label, old, new in battery if old != new}
    assert divergences == DELIBERATE_E4_RULE_DIVERGENCES


def test_a_resealed_non_emission_reason_outside_the_vocabulary_is_refused(tmp_path: Path, release) -> None:
    """Pin the verifier's closed non-emission reasons, with every digest re-sealed so nothing else refuses."""

    root = tmp_path / "view"
    _seal(root, release)

    def edit(rows: dict[str, list[dict]]) -> None:
        rows[AGENCY_REGISTRY_NON_EMISSION_ROLE][0]["reason"] = "notReviewedYet"

    pin = _resealed_rows(root, edit)
    with pytest.raises(AtlasParquetViewError, match="outside the closed vocabulary"):
        _verify(root, expected_manifest_digest=pin, release=release)


def test_the_view_refuses_rows_that_are_not_exactly_the_release(release: RegistryMappingRelease) -> None:
    """Pin both equality checks: a bridge or an event the release does not carry is refused, not served."""

    with pytest.raises(ValueError, match="bridge rows are not exactly the release's mappings"):
        agency_projection.build_agency_registry_view(dataclasses.replace(release, mappings=release.mappings[1:]))
    with pytest.raises(ValueError, match="event rows are not exactly the release's change events"):
        agency_projection.build_agency_registry_view(
            dataclasses.replace(release, change_events=release.change_events[1:])
        )


def test_current_successors_of_a_rename_and_a_split(view) -> None:
    """Pin the forward lookup on real events: a rename yields one successor, a split every result."""

    successors = agency_projection.current_agency_successors(view.events)
    assert successors.of(_fr(150)) == {_fr(241)}
    assert successors.of(_fr(564)) == {_fr(409)}
    assert successors.of(_fr(232)) == {_fr(499), _fr(501), _fr(503)}
    assert successors.of(_fr(96)) == {_fr(501), _fr(503)}
    assert successors.of(_fr(510)) == {_fr(41), _fr(476)}
    assert successors.of(_fr(200)) == {_fr(625)}


def test_current_successors_walk_a_chain_to_its_end() -> None:
    """Pin a chain -- batch 1 has none, so the rows are synthetic: a split whose one result is renamed later."""

    rows = [
        {"originals": ["urn:ref:test:a"], "result": "urn:ref:test:b"},
        {"originals": ["urn:ref:test:a"], "result": "urn:ref:test:c"},
        {"originals": ["urn:ref:test:b"], "result": "urn:ref:test:d"},
    ]
    successors = agency_projection.current_agency_successors(rows)
    assert successors.of("urn:ref:test:a") == {"urn:ref:test:c", "urn:ref:test:d"}
    assert successors.of("urn:ref:test:b") == {"urn:ref:test:d"}
    with pytest.raises(ValueError, match="cycle"):
        agency_projection.current_agency_successors([*rows, {"originals": ["urn:ref:test:d"], "result": "urn:ref:test:a"}])


def test_current_successors_walk_a_chain_longer_than_the_recursion_limit() -> None:
    """Pin the iterative walk: a 5,000-link chain resolves to its last organization without recursing."""

    rows = [{"originals": [f"urn:ref:test:{index}"], "result": f"urn:ref:test:{index + 1}"} for index in range(5_000)]
    successors = agency_projection.current_agency_successors(rows)
    assert successors.of("urn:ref:test:0") == {"urn:ref:test:5000"}
    assert successors.of("urn:ref:test:4999") == {"urn:ref:test:5000"}


def test_an_unknown_or_undefunct_organization_has_no_successors(view) -> None:
    """Pin that an id no event names as an original -- unknown, or a result still current -- has none."""

    successors = agency_projection.current_agency_successors(view.events)
    assert successors.of("urn:ref:federal-register-agency:999999") == frozenset()
    assert successors.of(_fr(409)) == frozenset()
    assert set(successors.current) == {_fr(fr_id) for fr_id in (96, 150, 200, 232, 259, 404, 510, 543, 559, 564)}


def test_the_view_seals_its_events_current_successors_and_refuses_any_other(tmp_path: Path, release, view) -> None:
    """Pin RF1: the derived table is current_agency_successors() of the sealed events, outside the logical digest.

    A table rewritten and re-pinned in the manifest still fails, because the verifier walks the events again.
    """

    root = tmp_path / "view"
    _seal(root, release)
    table = root / agency_registry_table_relative_path(AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE)
    rows = pq.read_table(table).to_pylist()
    walked = agency_projection.current_agency_successors(view.events).current
    assert {(row["original"], row["successor"]) for row in rows} == {
        (original, successor) for original, successors in walked.items() for successor in successors
    }
    assert {(_fr(559), _fr(45)), (_fr(200), _fr(625))} <= {(row["original"], row["successor"]) for row in rows}
    rows[0]["successor"] = rows[1]["successor"]
    table.unlink()
    pq.write_table(
        pa.Table.from_pylist(rows, schema=AGENCY_REGISTRY_TABLE_SCHEMAS[AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE]), table
    )
    manifest = json.loads((root / MANIFEST_FILE).read_text())
    for member in manifest["members"]:
        if member["path"] == agency_registry_table_relative_path(AGENCY_REGISTRY_CURRENT_SUCCESSOR_ROLE):
            member["sha256"] = file_sha256(table)
            member["byteLength"] = table.stat().st_size
    manifest.pop("canonicalPayloadDigest")
    manifest["canonicalPayloadDigest"] = canonical_payload_sha256(manifest)
    (root / MANIFEST_FILE).write_bytes(canonical_json_bytes(manifest))

    with pytest.raises(AtlasParquetViewError, match="current successors are not its events' walk"):
        _verify(root, expected_manifest_digest=file_sha256(root / MANIFEST_FILE), release=release)


LEGACY_1_2_VIEW = ROOT / "tests" / "fixtures" / "agency_registry_view_1_2"
# The 1.2 view spicy-regs vendors until it re-vendors 1.3, byte for byte (RefSpec f1c23b91).
LEGACY_1_2_VIEW_MANIFEST_SHA256 = "sha256:0b39812de31930f267dea2d7d51039d71b0a1852606387d5aba64aa75d25ec17"


def test_the_1_2_view_still_verifies_against_the_release_without_the_alias_batch(release: RegistryMappingRelease) -> None:
    """Pin REF-075's compatibility: the vendored 1.2 view verifies against batch 1 and the succession batch, not against three."""

    before_aliases = entity.load_agency_registry_mapping_release(_rosters(), entity.agency_registry_batches()[:2])
    vendored = verify_agency_registry_view(
        LEGACY_1_2_VIEW, expected_manifest_digest=LEGACY_1_2_VIEW_MANIFEST_SHA256, release=before_aliases
    )
    assert vendored["schemaVersion"] == "1.2"
    assert "aliasCount" not in before_aliases.metadata
    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        verify_agency_registry_view(LEGACY_1_2_VIEW, expected_manifest_digest=LEGACY_1_2_VIEW_MANIFEST_SHA256, release=release)


def test_the_1_3_view_carries_every_fr_agency_and_ref_038_as_the_rosters_rebuild_them(tmp_path: Path, release) -> None:
    """Pin the derived tables: 472 FR agencies, REF-038's 321 + 10 rows, and the identity naming what they came from."""

    root = tmp_path / "view"
    manifest = _seal(root, release)
    # The REF-038 projection digest the Atlas parquet-view (and spicy-regs' vendored copy) names.
    assert manifest["release"]["agencyProjectionDigest"] == (
        "sha256:0dd32dd5320a0d1553f10818a7a31e95e2c3b9b6567df224dd359a8038e14db4"
    )
    assert manifest["release"]["nameKeyVersion"] == agency_projection.NAME_KEY_VERSION
    organizations = {
        row["fr_id"]: row
        for row in pq.read_table(root / agency_registry_table_relative_path(AGENCY_REGISTRY_ORGANIZATION_ROLE)).to_pylist()
    }
    assert len(organizations) == 472
    assert organizations[200]["current_successors"] == [_fr(625)]
    assert (organizations[275]["name"], organizations[275]["short_name"], organizations[275]["parent"]) == (
        "Land Management Bureau", "BLM", _fr(253),
    )
    assert "VA" in organizations[520]["regulations_gov_codes"]
    with pytest.raises(AtlasParquetViewError, match="verified against the pinned rosters too"):
        verify_agency_registry_view(root, expected_manifest_digest=file_sha256(root / MANIFEST_FILE), release=release)


@pytest.mark.parametrize(
    ("role", "field", "value"),
    (
        (AGENCY_REGISTRY_ORGANIZATION_ROLE, "short_name", "XYZ"),
        (AGENCY_PROJECTION_ROLE, "basis", "exactPublisherNameEquality"),
    ),
)
def test_a_resealed_derived_row_is_refused(tmp_path: Path, release, role: str, field: str, value: str) -> None:
    """Pin that the organizations and REF-038 rows are checked against the rosters, with every digest re-sealed."""

    root = tmp_path / "view"
    _seal(root, release)

    def edit(rows: dict[str, list[dict]]) -> None:
        rows[role][0][field] = value

    pin = _resealed_rows(root, edit)
    with pytest.raises(AtlasParquetViewError, match="not what the pinned rosters rebuild"):
        _verify(root, expected_manifest_digest=pin, release=release)


def test_a_resealed_alias_row_that_is_not_its_release_is_refused(tmp_path: Path, release) -> None:
    """Pin that the alias table joins the logical digest and the release comparison."""

    root = tmp_path / "view"
    _seal(root, release)

    def edit(rows: dict[str, list[dict]]) -> None:
        rows[AGENCY_REGISTRY_ALIAS_ROLE][0]["fr_relation"] = "same" if rows[AGENCY_REGISTRY_ALIAS_ROLE][0]["fr_relation"] != "same" else "partOf"

    pin = _resealed_rows(root, edit)
    with pytest.raises(AtlasParquetViewError, match="differs from what its release states"):
        _verify(root, expected_manifest_digest=pin, release=release)


def test_batch_2_bridges_and_non_emissions(view, rosters):
    sheet = json.loads((ROOT / entity.AGENCY_REGISTRY_BATCH_2_CANDIDATES_PATH).read_text())
    bridges = [row for row in view.bridges if row["candidate_id"].startswith("batch2:")]
    assert {(row["subject"], row["object"], row["basis"], row["decision"]["content_digest"]) for row in bridges} == {
        (item["source"]["resource_iri"], item["target"]["resource_iri"], item["proposed_basis"], item["content_digest"])
        for item in sheet["candidates"]
    }
    assert {row["subject"] for row in bridges} == {_fr(i) for i in (588, 196, 591, 589, 609, 372, 448, 600, 143, 604, 581)}
    _, projection = parquet_view._derived_inputs(rosters)
    coded = {row.org for row in projection.rows}
    assert not coded.intersection(end for row in bridges for end in (row["subject"], row["object"]))
    by_reason = {
        reason: {row["subject"] for row in view.non_emissions if row["reason"] == reason}
        for reason in ("later_succession_batch", "noCounterpartInHeldRosters")
    }
    assert by_reason["later_succession_batch"] == {_fr(i) for i in (198, 258, 140, 568, 452, 31, 290)}
    assert by_reason["noCounterpartInHeldRosters"] == {_fr(i) for i in (223, 495, 601, 351, 33, 597, 380, 598, 618, 509, 400, 592)}
    withheld = set().union(*by_reason.values())
    assert withheld.isdisjoint(row["subject"] for row in view.bridges)
    assert withheld.isdisjoint(original for row in view.events for original in row["originals"])


def test_seal_agency_registry_view_skips_immediate_rebuild_unless_deep_verify(
    tmp_path: Path,
    release: RegistryMappingRelease,
    rosters: tuple[RegistryRelease, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """seal_agency_registry_view skips immediate rebuild+diff by default and honors deep_verify=True."""
    calls: list[Path] = []
    original_verify = parquet_view.verify_agency_registry_view

    def spy_verify(directory: Path, **kwargs):
        calls.append(directory)
        return original_verify(directory, **kwargs)

    monkeypatch.setattr(parquet_view, "verify_agency_registry_view", spy_verify)
    fast_root = tmp_path / "fast"
    manifest_fast = seal_agency_registry_view(fast_root, release, rosters, schema_version="1.5")
    assert calls == []
    # Explicit external verification still succeeds byte-for-byte.
    assert original_verify(
        fast_root,
        expected_manifest_digest=file_sha256(fast_root / MANIFEST_FILE),
        release=release,
        rosters=rosters,
    ) == manifest_fast

    deep_root = tmp_path / "deep"
    manifest_deep = seal_agency_registry_view(deep_root, release, rosters, schema_version="1.5", deep_verify=True)
    assert len(calls) == 1
    assert manifest_deep == manifest_fast


def test_read_pinned_agency_registry_manifest_copy_to_safety_and_atomicity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """copy_to refuses existing/symlinked/overlapping targets and cleans up staging on error."""
    source = LEGACY_1_1_VIEW
    pin = LEGACY_1_1_VIEW_MANIFEST_SHA256

    # 1. Pre-existing directory is refused and left untouched.
    existing = tmp_path / "existing"
    existing.mkdir()
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep")
    with pytest.raises(AtlasParquetViewError, match="refusing to replace existing output"):
        parquet_view.read_pinned_agency_registry_manifest(source, expected_manifest_digest=pin, copy_to=existing)
    assert sentinel.read_text() == "keep"
    assert not list(tmp_path.glob(".existing.*"))

    # 2. Symlinked target (both live and dangling) and symlinked parent are refused.
    live_link = tmp_path / "live-link"
    live_link.symlink_to(existing)
    with pytest.raises(AtlasParquetViewError, match="refusing to replace existing output"):
        parquet_view.read_pinned_agency_registry_manifest(source, expected_manifest_digest=pin, copy_to=live_link)

    dangling_link = tmp_path / "dangling-link"
    dangling_link.symlink_to(tmp_path / "does-not-exist")
    with pytest.raises(AtlasParquetViewError, match="refusing to replace existing output"):
        parquet_view.read_pinned_agency_registry_manifest(source, expected_manifest_digest=pin, copy_to=dangling_link)

    parent_real = tmp_path / "parent-real"
    parent_real.mkdir()
    parent_link = tmp_path / "parent-link"
    parent_link.symlink_to(parent_real)
    with pytest.raises(AtlasParquetViewError, match="symlinked parent"):
        parquet_view.read_pinned_agency_registry_manifest(
            source, expected_manifest_digest=pin, copy_to=parent_link / "child"
        )
    assert list(parent_real.iterdir()) == []

    # 3. Overlapping target inside source is refused.
    with pytest.raises(AtlasParquetViewError, match="overlaps source view"):
        parquet_view.read_pinned_agency_registry_manifest(
            source, expected_manifest_digest=pin, copy_to=source / "nested-copy"
        )

    # 4. Mid-copy failure cleans up sibling staging directory cleanly (zero partial files left).
    fail_dir = tmp_path / "fail-case"
    fail_dir.mkdir()
    fail_target = fail_dir / "copied"
    orig_write_bytes = Path.write_bytes
    write_count = 0

    def failing_write(self: Path, data: bytes) -> int:
        nonlocal write_count
        write_count += 1
        if write_count == 2:
            raise OSError("injected mid-copy failure")
        return orig_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", failing_write)
    with pytest.raises(OSError, match="injected mid-copy failure"):
        parquet_view.read_pinned_agency_registry_manifest(source, expected_manifest_digest=pin, copy_to=fail_target)
    monkeypatch.undo()
    assert not fail_target.exists()
    assert list(fail_dir.iterdir()) == []

    # 5. Happy path promotes atomically with no leftover staging directory.
    ok_dir = tmp_path / "ok-case"
    ok_dir.mkdir()
    ok_target = ok_dir / "copied"
    manifest, _ = parquet_view.read_pinned_agency_registry_manifest(
        source, expected_manifest_digest=pin, copy_to=ok_target
    )
    assert [p.name for p in ok_dir.iterdir()] == ["copied"]
    assert file_sha256(ok_target / MANIFEST_FILE) == pin
    for member in manifest["members"]:
        assert file_sha256(ok_target / member["path"]) == member["sha256"]
