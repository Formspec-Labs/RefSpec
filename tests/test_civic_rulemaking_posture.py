"""Unit, contract, FK integrity, and mutation tests for agency-rulemaking-posture (ss-7ntd)."""

from __future__ import annotations

import copy
import json
import re
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pytest

from deploy.ddk import rulemaking_posture_tables as ddk
from refspec.civic import rulemaking_posture as rp

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "rulemaking_posture" / "agency_registry_subset.json"
EXPECTED_VIEW_SHA256 = "sha256:33eff691dd5ca0157d68484c7d06f8d65761ece54114bd8b3d7e06d8d422559c"


@pytest.fixture(scope="module")
def registry_subset() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def posture_doc() -> dict:
    return json.loads(rp.DEFAULT_DATA_PATH.read_text(encoding="utf-8"))


def _write_mutated(tmp_path: Path, doc: dict) -> Path:
    path = tmp_path / "mutated.json"
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def test_real_registry_builds_arrow_table_and_joins_agency_registry(registry_subset):
    assert registry_subset["viewManifestSha256"] == EXPECTED_VIEW_SHA256
    meta, rows = rp.read_rulemaking_posture(
        organizations=registry_subset["organizations"],
        components=registry_subset["components"],
    )
    assert meta["schemaVersion"] == rp.SCHEMA_VERSION
    assert meta["oiraMeetingsThrough"] == "2024-12-20"
    assert meta["agencyRegistryViewSha256"] == EXPECTED_VIEW_SHA256
    assert len(rows) >= 85

    tables = ddk.rulemaking_posture_tables(
        organizations=registry_subset["organizations"],
        components=registry_subset["components"],
    )
    assert list(tables) == [ddk.RULEMAKING_POSTURE]
    table = tables[ddk.RULEMAKING_POSTURE]
    assert table.num_rows == len(rows)
    assert table.schema == ddk.RULEMAKING_POSTURE_SCHEMAS[ddk.RULEMAKING_POSTURE]
    keys = ddk.RULEMAKING_POSTURE_TABLES[ddk.RULEMAKING_POSTURE].keys.split()
    assert keys == ["posture_id"]
    assert table.group_by(keys).aggregate([]).num_rows == table.num_rows
    for field in table.schema:
        if not field.nullable:
            assert table[field.name].null_count == 0
    assert {r["source_sha256"] for r in rows} == {meta["source_sha256"]}


def test_covers_all_required_non_fdms_exempt_and_cabinet_portals(registry_subset):
    _, rows = rp.read_rulemaking_posture(
        organizations=registry_subset["organizations"],
        components=registry_subset["components"],
    )
    by_id = {row["posture_id"]: row for row in rows}

    required_ids = {
        # 15 non-FDMS / statutory / EO 12866 / judicial / foreign-affairs / MOA regimes
        "sec",
        "cftc",
        "frs",
        "fhfa",
        "fcc",
        "ferc",
        "stb",
        "fmc",
        "usitc",
        "prc",
        "fec",
        "usps",
        "ussc",
        "dos-ddtc",
        "irs",
        # Independent regulatory / non-Cabinet peers
        "fdic",
        "ncua",
        "cfpb",
        "ftc",
        "nlrb",
        "nrc",
        "cpsc",
        "fca",
        "ntsb",
        "ssa",
        "epa",
        # All 19 Cabinet domains & key sub-agencies
        "hhs",
        "cms",
        "fda",
        "nih",
        "cdc",
        "treas",
        "occ",
        "fincen",
        "ofac",
        "ttb",
        "dod",
        "dod-dha",
        "dars",
        "far",
        "usace",
        "doc",
        "ita",
        "bis",
        "noaa",
        "pto",
        "ustr",
        "omb",
        "doj",
        "doj-atr",
        "eoir",
        "atf",
        "dea",
        "dol",
        "osha",
        "whd",
        "ebsa",
        "msha",
        "usda",
        "fsa",
        "rma",
        "fsis",
        "fns",
        "fna",
        "usfs",
        "hud",
        "dot",
        "faa",
        "phmsa",
        "nhtsa",
        "fmcsa",
        "fra",
        "fta",
        "fhwa",
        "dhs",
        "cisa",
        "tsa",
        "fema",
        "uscg",
        "uscis",
        "uscbp",
        "ed",
        "doi",
        "blm",
        "bia",
        "nps",
        "fws",
        "boem",
        "bsee",
        "mma",
        "bor",
        "doe",
        "dos",
        "va",
    }
    assert required_ids <= set(by_id)

    # Specific statutory, exemption, portal, and succession assertions
    assert by_id["fhfa"]["rin_prefixes"] == ["2590-"]
    assert by_id["fhfa"]["fdms_participant"] is False
    assert by_id["fhfa"]["portal_url"] == "https://www.fhfa.gov/regulation/rulemaking"

    assert by_id["fcc"]["indexed_status"] == "partial_withheld"
    assert by_id["fcc"]["fdms_participant"] is False

    assert by_id["frs"]["agency_code"] == "FRS"
    assert "FED" in by_id["frs"]["search_aliases"]
    assert by_id["frs"]["oira_posture"] == "exempt_fed_monetary_policy"

    assert by_id["usitc"]["agency_code"] == "USITC"
    assert "3117-" in by_id["usitc"]["rin_prefixes"]

    assert by_id["fec"]["oira_exempt"] is True
    assert "3502(1)(B)" in by_id["fec"]["exemption_basis"]

    assert by_id["usps"]["fdms_participant"] is False
    assert by_id["usps"]["oira_exempt"] is True
    assert by_id["usps"]["cra_exempt"] is True
    assert "39 U.S.C. § 410(a)" in by_id["usps"]["exemption_basis"]
    assert "B-338071" in by_id["usps"]["exemption_basis"]

    assert by_id["ussc"]["branch"] == "judicial"
    assert by_id["ussc"]["fdms_participant"] is False
    assert by_id["ussc"]["oira_exempt"] is True
    assert by_id["ussc"]["cra_exempt"] is True
    assert "804(1)" in by_id["ussc"]["exemption_basis"]
    assert "551(1)(B)" in by_id["ussc"]["exemption_basis"]

    assert by_id["dos-ddtc"]["submit_target_kind"] == "email_only_per_notice"
    assert by_id["dos-ddtc"]["comment_email"] == "DDTCPublicComments@state.gov"
    assert "553(a)(1)" in by_id["dos-ddtc"]["exemption_basis"]
    assert "3(d)(2)" in by_id["dos-ddtc"]["exemption_basis"]
    assert by_id["dos-ddtc"]["fdms_participant"] is False
    assert by_id["dos-ddtc"]["oira_exempt"] is True

    assert by_id["irs"]["oira_exempt"] is False
    assert by_id["irs"]["oira_posture"] == "treasury_omb_moa_conditional"
    assert "Apr. 11, 2018" in by_id["irs"]["exemption_basis"]
    assert "June 9, 2023" in by_id["irs"]["exemption_basis"]
    assert "July 2025" in by_id["irs"]["exemption_basis"]
    assert by_id["irs"]["portal_url"] == "https://www.irs.gov/irb"
    assert "July 2025" in by_id["treas"]["exemption_basis"]

    assert {"2000-", "2020-", "2040-", "2050-", "2060-", "2070-"} <= set(by_id["epa"]["rin_prefixes"])
    assert {"1900-", "1901-", "1904-", "1990-", "1994-"} <= set(by_id["doe"]["rin_prefixes"])
    assert "1902-" not in by_id["doe"]["rin_prefixes"]
    assert "1902-" in by_id["ferc"]["rin_prefixes"]
    assert any(
        p["url"] == "https://www.usace.army.mil/Missions/Civil-Works/Regulatory-Program-and-Permits/"
        for p in by_id["usace"]["sub_regulatory_portals"]
    )

    assert by_id["occ"]["oira_exempt"] is True
    assert "3502(5)" in by_id["occ"]["exemption_basis"]

    assert by_id["osha"]["state_delegation_flag"] == "osha_state_plans_22_private_7_public"
    assert "22" in by_id["osha"]["state_delegation_note"]
    assert "7" in by_id["osha"]["state_delegation_note"]

    assert by_id["epa"]["state_delegation_flag"] == "epa_primacy_and_sips"
    assert by_id["epa"]["morning_pi_parent_tag_only"] is True

    assert by_id["cms"]["state_delegation_flag"] == "medicaid_state_plan_1115_waivers"
    assert "HPMS" in by_id["cms"]["scope_note"]
    assert "SMDL" in by_id["cms"]["scope_note"]

    assert by_id["faa"]["has_airworthiness_noise_toggle"] is True
    assert "Part 39" in by_id["faa"]["routine_noise_note"]

    assert by_id["omb"]["submit_target_kind"] == "reginfo_omb_30day"
    assert any("grants.gov" in p["url"] for p in by_id["omb"]["sub_regulatory_portals"])

    assert by_id["cisa"]["agency_registry_table"] == "agency-registry-components"
    assert by_id["cisa"]["agency_slug"] is None
    assert by_id["cisa"]["agency_resource_iri"] == "urn:ref:federal-hierarchy-org:500044551"

    # Bitemporal agency succession preserved straight from Agency Registry View 1.9
    assert by_id["fns"]["current_successor_iris"] == [by_id["fna"]["agency_resource_iri"]]
    assert by_id["boem"]["current_successor_iris"] == [by_id["mma"]["agency_resource_iri"]]
    assert by_id["bsee"]["current_successor_iris"] == [by_id["mma"]["agency_resource_iri"]]

    # All 19 Cabinet domains are represented via cabinet_domain groupings
    domains = {row["cabinet_domain"] for row in rows}
    assert len(domains) >= 20


def test_zero_home_path_leaks_or_secret_urls():
    # Build dynamically so import-boundary static scans do not flag the assertion literal itself.
    macos_home_prefix = "/" + "Users/"
    for path in (rp.DEFAULT_DATA_PATH, FIXTURE_PATH, Path(__file__)):
        raw = path.read_text(encoding="utf-8")
        if path == Path(__file__):
            continue
        assert macos_home_prefix not in raw
        assert "~/" not in raw
        assert not re.search(r"(?i)file://|https?://[^/\s]+@|[?&](?:api[_-]?key|token|signature)=", raw)
        assert "http://" not in raw


def test_ddk_metadata_and_relationships_match_schema():
    name = ddk.RULEMAKING_POSTURE
    schema = ddk.RULEMAKING_POSTURE_SCHEMAS[name]
    assert set(ddk.RULEMAKING_POSTURE_COLUMNS[name]) == set(schema.names)
    assert all(ddk.RULEMAKING_POSTURE_COLUMNS[name].values())
    assert schema.field("fdms_participant") == pa.field("fdms_participant", pa.bool_(), False)
    assert schema.field("oira_exempt") == pa.field("oira_exempt", pa.bool_(), False)
    assert schema.field("cra_exempt") == pa.field("cra_exempt", pa.bool_(), False)
    assert schema.field("agency_slug").nullable is True
    assert ddk.RULEMAKING_POSTURE_DERIVED_TABLES == frozenset({name})
    assert ddk.RULEMAKING_POSTURE_TERMS[name][0]["scope"] == "data"
    assert ddk.RULEMAKING_POSTURE_TERMS[name][1]["scope"] == "derivedView"
    assert all(set(p) == {"name", "url"} for p in ddk.RULEMAKING_POSTURE_PUBLISHERS[name])
    assert all(set(c) == {"summary", "details"} for c in ddk.RULEMAKING_POSTURE_CAUTIONS[name])
    targets = [(r["source"]["dataset"], r["target"]["dataset"]) for r in ddk.RULEMAKING_POSTURE_RELATIONSHIPS]
    assert targets == [
        (name, "agency-registry-organizations"),
        (name, "agency-registry-components"),
        (name, "agency-registry-organizations"),
        (name, "agency-registry-organizations"),
    ]
    assert ddk.RULEMAKING_POSTURE_RELATIONSHIPS[0]["resolution"] == "required"
    assert ddk.RULEMAKING_POSTURE_RELATIONSHIPS[1]["resolution"] == "required"


@pytest.mark.parametrize(
    ("mutator", "error_pattern"),
    [
        (lambda e: e.update(portal_url="http://www.sec.gov/rules"), "must use https://"),
        (lambda e: e.update(portal_url="https://example.com/rules"), "must be .gov, .mil"),
        (lambda e: e.update(portal_url="https://user@www.sec.gov/rules"), "credentials"),
        (lambda e: e.update(portal_url="https://www.sec.gov/rules?api_key=leak"), "credential query"),
        (lambda e: e.update(scope_note="See /Users/alice/notes.md"), "home path"),
        (lambda e: e.update(collector_type="invented_portal"), "not in"),
        (lambda e: e.update(oira_exempt=True, oira_posture="covered"), "cannot have oira_posture='covered'"),
        (lambda e: e.update(oira_exempt=True, exemption_basis=None), "requires exemption_basis"),
        (lambda e: e.update(cra_exempt=True, exemption_basis=None), "requires exemption_basis"),
        (lambda e: e.update(submit_target_kind="email_only_per_notice", comment_email=None), "requires comment_email"),
        (
            lambda e: e.update(submit_target_kind="email_only_per_notice", comment_email="tips@gmail.com"),
            r"\.gov/\.mil address",
        ),
        (
            lambda e: e.update(
                submit_target_kind="email_only_per_notice",
                comment_email="tips@sec.gov",
                fdms_participant=True,
                collector_type="mixed_fdms_and_off_fdms",
            ),
            "cannot set fdms_participant=True",
        ),
        (
            lambda e: e.update(submit_target_kind="regulations_gov", fdms_participant=False),
            "requires fdms_participant=True",
        ),
        (
            lambda e: e.update(submit_target_kind="agency_portal", portal_url=None),
            "requires portal_url",
        ),
        (lambda e: e.update(verified_as_of="2027-02-30"), "not ISO YYYY-MM-DD"),
        (lambda e: e.update(rin_prefixes=["2590"]), "must match ####-"),
        (lambda e: e.update(state_delegation_flag="flag_only", state_delegation_note=None), "must be set together"),
        (
            lambda e: e.update(has_airworthiness_noise_toggle=True, routine_noise_note=None),
            "requires routine_noise_note",
        ),
        (
            lambda e: e.update(branch="judicial", cra_exempt=False),
            "judicial branch posture must be FDMS/OIRA/CRA exempt",
        ),
    ],
)
def test_negative_controls_reject_invalid_posture_rows(tmp_path, posture_doc, mutator, error_pattern):
    doc = copy.deepcopy(posture_doc)
    target = next(e for e in doc["entries"] if e["posture_id"] == "sec")
    mutator(target)
    with pytest.raises(rp.RulemakingPostureError, match=error_pattern):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, doc))


@pytest.mark.parametrize(
    ("mutator", "error_pattern"),
    [
        (lambda e: e.update(agency_resource_iri="urn:ref:federal-register-agency:999999"), "missing from"),
        (lambda e: e.update(agency_slug="wrong-orphan-slug"), "slug .* != registry"),
        (lambda e: e.update(regulations_gov_code="FAKE"), "regulations_gov_code"),
        (lambda e: e.update(current_successor_iris=["urn:ref:federal-register-agency:999999"]), "current_successor"),
        (lambda e: e.update(org_name="Invented Commission"), "org_name"),
    ],
)
def test_negative_controls_reject_orphan_or_mismatched_registry_fks(
    tmp_path, posture_doc, registry_subset, mutator, error_pattern
):
    doc = copy.deepcopy(posture_doc)
    target = next(e for e in doc["entries"] if e["posture_id"] == "sec")
    mutator(target)
    with pytest.raises(rp.RulemakingPostureError, match=error_pattern):
        rp.read_rulemaking_posture(
            _write_mutated(tmp_path, doc),
            organizations=registry_subset["organizations"],
            components=registry_subset["components"],
        )


def test_negative_controls_reject_duplicate_id_and_duplicate_json_key(tmp_path, posture_doc):
    doc = copy.deepcopy(posture_doc)
    doc["entries"].append(copy.deepcopy(doc["entries"][0]))
    with pytest.raises(rp.RulemakingPostureError, match="Duplicate posture_id"):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, doc))

    dup_path = tmp_path / "dup.json"
    dup_path.write_text('{"schemaVersion": "x", "schemaVersion": "y"}\n', encoding="utf-8")
    with pytest.raises(rp.RulemakingPostureError, match="Duplicate JSON key"):
        rp.read_rulemaking_posture(dup_path)


def test_requires_both_registry_tables_together_for_fk_check(registry_subset):
    with pytest.raises(rp.RulemakingPostureError, match="both organizations and components"):
        rp.read_rulemaking_posture(organizations=registry_subset["organizations"])


def test_negative_controls_reject_ambiguous_shared_keys_and_orphan_sub_office(tmp_path, posture_doc):
    # Duplicate agency_code across distinct posture_id rows
    dup_code = copy.deepcopy(posture_doc)
    extra = copy.deepcopy(next(e for e in dup_code["entries"] if e["posture_id"] == "sec"))
    extra["posture_id"] = "sec-copy"
    dup_code["entries"].append(extra)
    with pytest.raises(rp.RulemakingPostureError, match="Duplicate agency_code"):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, dup_code))

    # Duplicate org-default row (sub_office_name is None) sharing the same IRI
    dup_default = copy.deepcopy(posture_doc)
    sec_alt = copy.deepcopy(next(e for e in dup_default["entries"] if e["posture_id"] == "sec"))
    sec_alt["posture_id"] = "sec-alt"
    sec_alt["agency_code"] = "SEC-ALT"
    dup_default["entries"].append(sec_alt)
    with pytest.raises(rp.RulemakingPostureError, match="Duplicate org-default row"):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, dup_default))

    # Duplicate org-default row sharing the same regulations_gov_code across different IRIs
    dup_regs = copy.deepcopy(posture_doc)
    cftc_row = next(e for e in dup_regs["entries"] if e["posture_id"] == "cftc")
    cftc_row["regulations_gov_code"] = "SEC"
    with pytest.raises(rp.RulemakingPostureError, match="Duplicate org-default row for regulations_gov_code"):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, dup_regs))

    # Sub-office row without a paired org-default row for the same IRI
    orphan_sub = copy.deepcopy(posture_doc)
    orphan_sub["entries"] = [e for e in orphan_sub["entries"] if e["posture_id"] != "dos"]
    with pytest.raises(rp.RulemakingPostureError, match="sub-office row requires an org-default row"):
        rp.read_rulemaking_posture(_write_mutated(tmp_path, orphan_sub))


def test_source_sha256_matches_raw_file_bytes():
    raw = rp.DEFAULT_DATA_PATH.read_bytes()
    meta, _ = rp.read_rulemaking_posture()
    assert meta["source_sha256"] == sha256(raw).hexdigest()
