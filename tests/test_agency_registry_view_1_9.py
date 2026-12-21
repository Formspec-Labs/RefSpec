"""REF-089 adds precisely the owner-approved Group A bridges, preserving all earlier judgements."""

import csv
import json
from pathlib import Path
from urllib.parse import urlparse

import pyarrow.parquet as pq
import pytest

from refspec.atlas import v3_registry_alignments_entity as entity
from refspec.atlas.parquet_artifact import file_sha256
from refspec.atlas.parquet_view import MANIFEST_FILE, AtlasParquetViewError, seal_agency_registry_view
from tools import build_agency_registry_view as tool
from tools import independent_agency_codes
from tools.assemble_agency_registry_batch_1 import content_digest

ROOT = Path(__file__).resolve().parents[1]


def _questions():
    return json.loads((ROOT / entity.AGENCY_REGISTRY_BATCH_5_CANDIDATES_PATH).read_bytes())


def test_approved_questions_match_native_records_and_filing_levels():
    """Follow each retained locator. JSON indices are zero-based, CSV row 1 follows the header."""
    records, digests = {}, {}

    def original(item):
        path, locator = item["source_locator"].split("#")
        raw = records[path]
        if locator.startswith("row="):
            return raw[int(locator.removeprefix("row=")) - 1]
        for part in locator.removeprefix("/").split("/"):
            raw = raw[int(part)] if isinstance(raw, list) else raw[part]
        return raw

    report = _questions()
    assert len(report["candidates"]) == 29
    for question in report["candidates"]:
        assert question["content_digest"] == content_digest(question)
        assert question["registry_manifest_sha256"] == tool.LEGACY_1_8_MANIFEST_SHA256
        assert question["group"] == "A" and question["proposed_relation"] == "sameEntityAs"
        for path, digest in question["source_pins"].items():
            if path not in records:
                digests[path] = file_sha256(ROOT / path)
                with (ROOT / path).open(newline="") as stream:
                    records[path] = list(csv.DictReader(stream)) if path.endswith(".csv") else json.load(stream)
            assert digests[path] == digest

        fr, fh, usa, regs = (original(question[key]) for key in ("source", "target", "usaspending", "regulations_gov"))
        (filing,) = map(original, question["alternative_fh_filings"])
        assert question["candidate_id"] == f"same:fr{fr['id']}:fh:{fh['fhorgid']}"
        assert fr["parent_id"] is None and fh["fhorgtype"] == "Department/Ind. Agency" and fh["status"] == "ACTIVE"
        assert filing["fhorgtype"] == "Sub-Tier" and filing["fhorgid"] != fh["fhorgid"]
        assert filing["fhdeptindagencyorgid"] == fh["fhorgid"] == fh["fhdeptindagencyorgid"]
        assert filing["agencycode"] == fh["agencycode"] == usa["SUBTIER CODE"]
        assert usa["TOPTIER_FLAG"] == "TRUE"
        assert fr["short_name"] == usa["AGENCY ABBREVIATION"] == regs["id"]
        assert regs["attributes"]["parent"] is None and regs["attributes"]["agencyType"] == "Federal"
        fr_host = urlparse(fr["agency_url"]).hostname.removeprefix("www.")
        assert fr_host == urlparse(usa["WEBSITE"]).hostname.removeprefix("www.")


@pytest.fixture(scope="module")
def rosters():
    return tool.load_rosters()


def test_group_a_is_the_only_delta(tmp_path, rosters):
    old, new = tmp_path / "old", tmp_path / "new"
    for root, version in ((old, "1.8"), (new, "1.9")):
        release = tool.build_release(rosters, schema_version=version)
        seal_agency_registry_view(root, release, rosters, schema_version=version, deep_verify=True)
        assert file_sha256(root / MANIFEST_FILE) == tool.PINS[version]
    assert independent_agency_codes.check(new, tool.VIEW_MANIFEST_SHA256) == []
    before, after = (json.loads((root / MANIFEST_FILE).read_bytes()) for root in (old, new))
    bridges = "tables/agency-registry-bridges.parquet"
    assert [m for m in after["members"] if m["path"] != bridges] == [
        m for m in before["members"] if m["path"] != bridges
    ]
    prior, current = (pq.read_table(root / bridges).to_pylist() for root in (old, new))
    remaining = {row["candidate_id"]: row for row in current}
    assert len(remaining) == len(current)
    for row in prior:
        assert remaining.pop(row["candidate_id"]) == row
    questions = {row["candidate_id"]: row for row in _questions()["candidates"]}
    assert set(remaining) == set(questions) and len(remaining) == 29
    for key, row in remaining.items():
        question = questions[key]
        assert row["subject"] == f"urn:ref:federal-register-agency:{question['source']['id']}"
        assert row["object"] == f"urn:ref:federal-hierarchy-org:{question['target']['fhorgid']}"
        assert row["subject_parent"] is row["object_parent"] is None
        assert row["decision"]["content_digest"] == question["content_digest"]
        assert row["decision"]["decided_on"] == "2026-12-20" and row["decision"]["answer"] == "yes"
    assert all(row["object"] != "urn:ref:federal-hierarchy-org:500044551" for row in current)


def test_refuse_stale_approval_and_substitute_filing():
    report = _questions()
    decisions = json.loads((ROOT / entity.AGENCY_REGISTRY_BATCH_5_DECISIONS_PATH).read_bytes())
    digest = entity.AGENCY_REGISTRY_BATCH_5_CANDIDATES_DIGEST
    first, second = report["candidates"][:2]
    answer = decisions["decisions"][first["candidate_id"]]
    answer["content_digest"] = second["content_digest"]
    with pytest.raises(ValueError, match="stale decisions"):
        entity.agency_registry_outcomes(report, decisions, decided_digest=digest)
    answer["content_digest"] = first["content_digest"]
    first["target"] = first["alternative_fh_filings"][0]
    with pytest.raises(ValueError, match="not the decided"):
        entity.agency_registry_outcomes(report, decisions, decided_digest=digest)


@pytest.mark.parametrize(("source", "schema", "error"), [("1.8", "1.9", "requires"), ("1.9", "1.8", "forbids")])
def test_refuse_batch_and_version_mismatch(tmp_path, rosters, source, schema, error):
    release = tool.build_release(rosters, schema_version=source)
    with pytest.raises(AtlasParquetViewError, match=f"{schema} {error} Federal Register Batch 5"):
        seal_agency_registry_view(tmp_path / "view", release, rosters, schema_version=schema)
    assert not (tmp_path / "view").exists()
