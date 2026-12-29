"""Unit tests and planted negative controls for agency_crosswalks."""

import csv
import os
from pathlib import Path

import pytest
from agency_crosswalks import (
    CROSSWALK_FILES,
    OPM_AGENCY_MATCHES,
    REQUIRED_COLUMNS,
    SAM_ORG_MATCHES,
    UNMATCHED_AUDIT,
    audit_crosswalk_rows,
    read_agency_crosswalks,
    read_crosswalk,
)
from read import Records, link_agencies


def _write_tsv(path: Path, rows: list[dict[str, str]]) -> Path:
    lines = ["\t".join(REQUIRED_COLUMNS)]
    for row in rows:
        lines.append("\t".join(row[col] for col in REQUIRED_COLUMNS))
    path.write_text("\n".join(lines) + "\n", encoding="utf8")
    return path


class _Sources(dict):
    def __missing__(self, key):
        self[key] = len(self)
        return self[key]


def test_crosswalk_files_export_and_schema():
    assert CROSSWALK_FILES == (SAM_ORG_MATCHES, OPM_AGENCY_MATCHES)
    for source_list, path in (("sam-org", SAM_ORG_MATCHES), ("opm-agency", OPM_AGENCY_MATCHES)):
        rows = read_crosswalk(path)
        assert len(rows) > 100
        checked = audit_crosswalk_rows(rows, source_list=source_list)
        assert len(checked) == len(rows)
        assert len({r["source_key"] for r in rows}) == len(rows)
    # Partition check against unmatched-audit.tsv
    with UNMATCHED_AUDIT.open(encoding="utf8") as file:
        unmatched = list(csv.DictReader(file, delimiter="\t"))
    sam_matched = {r["source_key"] for r in read_crosswalk(SAM_ORG_MATCHES)}
    opm_matched = {r["source_key"] for r in read_crosswalk(OPM_AGENCY_MATCHES)}
    sam_unmatched = {r["source_key"] for r in unmatched if r["list"] == "sam-org"}
    opm_unmatched = {r["source_key"] for r in unmatched if r["list"] == "opm-agency"}
    assert sam_matched.isdisjoint(sam_unmatched)
    assert opm_matched.isdisjoint(opm_unmatched)
    # 45 existing sam-org + 8 existing opm-agency bridges are outside both sets
    assert len(sam_matched) + len(sam_unmatched) + 45 == 907
    assert len(opm_matched) + len(opm_unmatched) + 8 == 798


def test_real_crosswalks_respect_non_emissions_and_parent_rules():
    duckdb = pytest.importorskip("duckdb")
    reg_env = os.environ.get("REFSPEC_AGENCY_REGISTRY_TABLES")
    atlas_env = os.environ.get("REFSPEC_ATLAS_TABLES")
    reg_dir = Path(reg_env) if reg_env else None
    atlas_dir = Path(atlas_env) if atlas_env else Path(__file__).resolve().parents[3] / "output/parquet-view/tables"
    if reg_dir is None or not (reg_dir.exists() and atlas_dir.exists()):
        pytest.skip("Pinned local Parquet views unavailable (set REFSPEC_AGENCY_REGISTRY_TABLES and REFSPEC_ATLAS_TABLES)")

    con = duckdb.connect()
    slug_by_iri = dict(
        con.execute(
            f"SELECT resource_iri, slug FROM read_parquet('{reg_dir}/agency-registry-organizations.parquet')"
        ).fetchall()
    )
    blocked_pairs: set[tuple[str, str]] = set()
    blocked_agencies: set[str] = set()
    blocked_sources: set[str] = {"sam-org/500044551"}  # no-fr-bridge:regs:CISA
    for subj, obj in con.execute(
        f"SELECT subject, object FROM read_parquet('{reg_dir}/agency-registry-non-emissions.parquet')"
    ).fetchall():
        if subj and obj and "federal-hierarchy-org:" in obj:
            blocked_pairs.add((f"agency/{slug_by_iri[subj]}", f"sam-org/{obj.rsplit(':', 1)[1]}"))
        elif subj and not obj and subj in slug_by_iri:
            blocked_agencies.add(f"agency/{slug_by_iri[subj]}")

    existing_sam: dict[str, str] = {}
    existing_opm: dict[str, str] = {}
    for subj, obj in con.execute(
        f"SELECT subject, object FROM read_parquet('{reg_dir}/agency-registry-bridges.parquet') "
        "WHERE relation LIKE '%#sameEntityAs'"
    ).fetchall():
        if "federal-hierarchy-org:" in obj:
            existing_sam[f"sam-org/{obj.rsplit(':', 1)[1]}"] = f"agency/{slug_by_iri[subj]}"
        elif "opm-ehri-agency-subelement:" in obj:
            existing_opm[f"opm-agency/{obj.rsplit(':', 1)[1]}"] = f"agency/{slug_by_iri[subj]}"

    # SAM parent map from Atlas statements
    sam_parents = {
        f"sam-org/{s.rsplit(':', 1)[1]}": f"sam-org/{o.rsplit(':', 1)[1]}"
        for s, o in con.execute(
            f"SELECT subject, object FROM read_parquet('{atlas_dir}/statements.parquet') "
            "WHERE predicate = 'https://refspec.org/ns/atlas/v3#parentEntity' "
            "AND subject LIKE 'urn:ref:federal-hierarchy-org:%'"
        ).fetchall()
    }
    opm_codes = {
        r[0].rsplit(":", 1)[1]
        for r in con.execute(
            f"SELECT id FROM read_parquet('{atlas_dir}/resources.parquet') "
            "WHERE scheme = 'urn:ref:atlas-resource-scheme:opm-ehri-workforce-codes:agency-subelement'"
        ).fetchall()
    }
    opm_parents = {
        f"opm-agency/{c}": f"opm-agency/{c[:2] + '00' if c[:2] + '00' in opm_codes else c[:2]}"
        for c in opm_codes
        if len(c) == 4 and not c.endswith("00") and (c[:2] + "00" in opm_codes or c[:2] in opm_codes)
    }

    sam_rows = read_crosswalk(SAM_ORG_MATCHES)
    opm_rows = read_crosswalk(OPM_AGENCY_MATCHES)
    audit_crosswalk_rows(
        sam_rows,
        source_list="sam-org",
        blocked_pairs=blocked_pairs,
        blocked_agencies=blocked_agencies,
        blocked_sources=blocked_sources,
        parent_of_source=sam_parents,
        source_to_agency=existing_sam,
    )
    audit_crosswalk_rows(
        opm_rows,
        source_list="opm-agency",
        blocked_pairs=blocked_pairs,
        blocked_agencies=blocked_agencies,
        blocked_sources=blocked_sources,
        parent_of_source=opm_parents,
        source_to_agency=existing_opm,
    )
    # Neither file duplicates an existing registry bridge source_key
    assert existing_sam.keys().isdisjoint({r["source_key"] for r in sam_rows})
    assert existing_opm.keys().isdisjoint({r["source_key"] for r in opm_rows})

    # Verify every emitted source_name & agency_name matches the pinned tables verbatim
    # via the production read_agency_crosswalks() loader.
    records = Records()
    for slug, name in con.execute(
        f"SELECT slug, name FROM read_parquet('{reg_dir}/agency-registry-organizations.parquet')"
    ).fetchall():
        records.add("agency", slug, name)
    for rid, label in con.execute(
        f"SELECT r.id, l.value FROM read_parquet('{atlas_dir}/resources.parquet') r "
        f"JOIN read_parquet('{atlas_dir}/labels.parquet') l ON l.resource = r.id AND l.label_role = 'preferred' "
        "WHERE r.scheme = 'urn:ref:atlas-resource-scheme:federal-hierarchy'"
    ).fetchall():
        records.add("sam-org", rid.rsplit(":", 1)[1], label)
    for rid, label in con.execute(
        f"SELECT r.id, l.value FROM read_parquet('{atlas_dir}/resources.parquet') r "
        f"JOIN read_parquet('{atlas_dir}/labels.parquet') l ON l.resource = r.id AND l.label_role = 'preferred' "
        "WHERE r.scheme = 'urn:ref:atlas-resource-scheme:opm-ehri-workforce-codes:agency-subelement'"
    ).fetchall():
        records.add("opm-agency", rid.rsplit(":", 1)[1], label)
    sources = _Sources()
    for src_key, ag_key in {**existing_sam, **existing_opm}.items():
        records.edges.append((records.keys[src_key], records.keys[ag_key], "same", "same", sources[("review", "RefSpec", "2026-12-05")]))
    assert read_agency_crosswalks(records, sources) == len(sam_rows) + len(opm_rows)

    # Spot-check key scope cautions stayed excluded
    assert "sam-org/300000070" not in {r["source_key"] for r in sam_rows}
    assert "sam-org/100525516" not in {r["source_key"] for r in sam_rows}
    assert "sam-org/300000224" not in {r["source_key"] for r in sam_rows}
    assert "opm-agency/GW00" not in {r["source_key"] for r in opm_rows}
    assert "opm-agency/SM03" not in {r["source_key"] for r in opm_rows}


def test_negative_control_drifted_source_label_stops_build(tmp_path):
    tsv = _write_tsv(
        tmp_path / "sam.tsv",
        [
            {
                "source_key": "sam-org/100000000",
                "source_name": "DEPT OF DEFENSE",
                "agency_key": "agency/defense-department",
                "agency_name": "Defense Department",
                "basis": "unique_fiscal_code_and_reviewed_variant",
                "evidence_note": "Planted test row.",
            }
        ],
    )
    records = Records()
    records.add("sam-org", "100000000", "RENAMED DEPARTMENT")
    records.add("agency", "defense-department", "Defense Department")
    with pytest.raises(SystemExit, match="sam-org/100000000 is 'RENAMED DEPARTMENT'"):
        read_agency_crosswalks(records, _Sources(), paths={"sam-org": tsv})
    assert records.edges == []


def test_negative_control_drifted_agency_label_and_missing_key_stop_build(tmp_path):
    tsv = _write_tsv(
        tmp_path / "opm.tsv",
        [
            {
                "source_key": "opm-agency/AG",
                "source_name": "DEPARTMENT OF AGRICULTURE",
                "agency_key": "agency/agriculture-department",
                "agency_name": "Agriculture Department",
                "basis": "exact_official_name",
                "evidence_note": "Planted test row.",
            }
        ],
    )
    records = Records()
    records.add("opm-agency", "AG", "DEPARTMENT OF AGRICULTURE")
    records.add("agency", "agriculture-department", "Department of Farming")
    with pytest.raises(SystemExit, match="agency/agriculture-department is 'Department of Farming'"):
        read_agency_crosswalks(records, _Sources(), paths={"opm-agency": tsv})

    missing = Records()
    missing.add("opm-agency", "OTHER", "Other")
    missing.add("agency", "agriculture-department", "Agriculture Department")
    with pytest.raises(SystemExit, match="opm-agency/AG is None"):
        read_agency_crosswalks(missing, _Sources(), paths={"opm-agency": tsv})


def test_negative_control_duplicate_source_key_stops_build(tmp_path):
    tsv = _write_tsv(
        tmp_path / "sam.tsv",
        [
            {
                "source_key": "sam-org/100006809",
                "source_name": "AGRICULTURE, DEPARTMENT OF",
                "agency_key": "agency/agriculture-department",
                "agency_name": "Agriculture Department",
                "basis": "unique_fiscal_code_and_name",
                "evidence_note": "First row.",
            },
            {
                "source_key": "sam-org/100006809",
                "source_name": "AGRICULTURE, DEPARTMENT OF",
                "agency_key": "agency/forest-service",
                "agency_name": "Forest Service",
                "basis": "unique_fiscal_code_and_name",
                "evidence_note": "Duplicate conflicting row.",
            },
        ],
    )
    records = Records()
    records.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    records.add("agency", "agriculture-department", "Agriculture Department")
    records.add("agency", "forest-service", "Forest Service")
    with pytest.raises(SystemExit, match="Duplicate source_key 'sam-org/100006809'"):
        read_agency_crosswalks(records, _Sources(), paths={"sam-org": tsv})


def test_negative_control_subbureau_and_non_emission_rejected_by_audit_validator():
    # Sub-bureau AG11 (Forest Service) mistakenly mapped to parent cabinet department (AG -> agriculture-department)
    with pytest.raises(SystemExit, match="Sub-bureau 'opm-agency/AG11'"):
        audit_crosswalk_rows(
            [
                {
                    "source_key": "opm-agency/AG",
                    "source_name": "DEPARTMENT OF AGRICULTURE",
                    "agency_key": "agency/agriculture-department",
                    "agency_name": "Agriculture Department",
                    "basis": "exact_official_name",
                    "evidence_note": "Department row.",
                },
                {
                    "source_key": "opm-agency/AG11",
                    "source_name": "FOREST SERVICE",
                    "agency_key": "agency/agriculture-department",
                    "agency_name": "Agriculture Department",
                    "basis": "exact_official_name",
                    "evidence_note": "Planted conflation.",
                },
            ],
            source_list="opm-agency",
            parent_of_source={"opm-agency/AG11": "opm-agency/AG"},
        )

    # Explicitly held non-emission pair (same:fr296:fh:300000070)
    with pytest.raises(SystemExit, match="Blocked non-emission pair"):
        audit_crosswalk_rows(
            [
                {
                    "source_key": "sam-org/300000070",
                    "source_name": "MORRIS K. UDALL FOUNDATION",
                    "agency_key": "agency/morris-k-udall-and-stewart-l-udall-foundation",
                    "agency_name": "Morris K. Udall and Stewart L. Udall Foundation",
                    "basis": "verified_alias",
                    "evidence_note": "Planted non-emission pair.",
                }
            ],
            source_list="sam-org",
            blocked_pairs={("agency/morris-k-udall-and-stewart-l-udall-foundation", "sam-org/300000070")},
        )

    # Explicitly blocked non-emission agency (batch2:fr258) and source (CISA)
    with pytest.raises(SystemExit, match="Blocked non-emission agency"):
        audit_crosswalk_rows(
            [
                {
                    "source_key": "sam-org/100525439",
                    "source_name": "INTL DEVELOPMENT COOPERATION AGENCY (EXCLUDES OPIC)",
                    "agency_key": "agency/international-development-cooperation-agency",
                    "agency_name": "International Development Cooperation Agency",
                    "basis": "exact_official_name",
                    "evidence_note": "Planted batch2 non-emission.",
                }
            ],
            source_list="sam-org",
            blocked_agencies={"agency/international-development-cooperation-agency"},
        )

    with pytest.raises(SystemExit, match="Blocked non-emission source"):
        audit_crosswalk_rows(
            [
                {
                    "source_key": "sam-org/500044551",
                    "source_name": "Cybersecurity and Infrastructure Security Agency",
                    "agency_key": "agency/homeland-security-department",
                    "agency_name": "Homeland Security Department",
                    "basis": "reviewed_publisher_variant",
                    "evidence_note": "Planted CISA non-emission.",
                }
            ],
            source_list="sam-org",
            blocked_sources={"sam-org/500044551"},
        )

    # Unknown basis rejected
    with pytest.raises(SystemExit, match="Unknown crosswalk basis"):
        audit_crosswalk_rows(
            [
                {
                    "source_key": "sam-org/1",
                    "source_name": "X",
                    "agency_key": "agency/x",
                    "agency_name": "X",
                    "basis": "fuzzy_guess",
                    "evidence_note": "Planted invalid basis.",
                }
            ],
            source_list="sam-org",
        )


def test_existing_bridge_is_idempotent_and_conflict_stops_build(tmp_path):
    tsv = _write_tsv(
        tmp_path / "sam.tsv",
        [
            {
                "source_key": "sam-org/100035122",
                "source_name": "COMMERCE, DEPARTMENT OF",
                "agency_key": "agency/commerce-department",
                "agency_name": "Commerce Department",
                "basis": "unique_fiscal_code_and_name",
                "evidence_note": "Already bridged.",
            }
        ],
    )
    records = Records()
    records.add("sam-org", "100035122", "COMMERCE, DEPARTMENT OF")
    records.add("agency", "commerce-department", "Commerce Department")
    records.add("agency", "other-department", "Other Department")
    sources = _Sources()
    records.edges.append((records.keys["agency/commerce-department"], records.keys["sam-org/100035122"], "same", "same", sources[("review", "RefSpec", "2026-12-05")]))
    assert read_agency_crosswalks(records, sources, paths={"sam-org": tsv}) == 0
    assert len(records.edges) == 1

    # Conflict with a different existing agency stops the build
    records.edges = [(records.keys["agency/other-department"], records.keys["sam-org/100035122"], "same", "same", sources[("review", "RefSpec", "2026-12-05")])]
    with pytest.raises(SystemExit, match="already links to agency/other-department"):
        read_agency_crosswalks(records, sources, paths={"sam-org": tsv})


def test_without_flags_skip_gracefully():
    empty = Records()
    assert read_agency_crosswalks(empty, _Sources()) == 0
    only_agency = Records()
    only_agency.add("agency", "agriculture-department", "Agriculture Department")
    assert read_agency_crosswalks(only_agency, _Sources()) == 0
    only_sam = Records()
    only_sam.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    assert read_agency_crosswalks(only_sam, _Sources()) == 0


def test_sam_org_treasury_accounts_propagate_through_link_agencies(tmp_path):
    tsv = _write_tsv(
        tmp_path / "sam.tsv",
        [
            {
                "source_key": "sam-org/100006809",
                "source_name": "AGRICULTURE, DEPARTMENT OF",
                "agency_key": "agency/agriculture-department",
                "agency_name": "Agriculture Department",
                "basis": "unique_fiscal_code_and_name",
                "evidence_note": "FPDS=1200.",
            }
        ],
    )
    records = Records()
    records.add("sam-org", "100006809", "AGRICULTURE, DEPARTMENT OF")
    records.add("agency", "agriculture-department", "Agriculture Department")
    records.add("treasury-account", "012X0100", "USDA General Account")
    records.add("treasury-account", "012X0200", "USDA Already Linked Account")
    records.add("regsgov", "USDA", "Department of Agriculture")

    sources = _Sources()
    sam_idx = records.keys["sam-org/100006809"]
    ag_idx = records.keys["agency/agriculture-department"]
    tas1 = records.keys["treasury-account/012X0100"]
    tas2 = records.keys["treasury-account/012X0200"]
    regs = records.keys["regsgov/USDA"]

    records.edges = [
        (sam_idx, tas1, "accounts", "holders", sources[("stated", "SAM.gov", "2026-08-15")]),
        (sam_idx, tas2, "accounts", "holders", sources[("stated", "SAM.gov", "2026-08-15")]),
        (ag_idx, tas2, "accounts", "holders", sources[("stated", "SAM.gov", "2026-08-15")]),
        (regs, sam_idx, "same", "same", sources[("review", "RefSpec", "2026-08-15")]),
    ]

    added = read_agency_crosswalks(records, sources, paths={"sam-org": tsv})
    assert added == 1
    before_link = len(records.edges)
    link_agencies(
        records,
        sources,
        {"sam-org": {"date": "2026-08-15", "publisher": "SAM.gov"}, "opm-agency": {"date": "2026-08-04", "publisher": "OPM"}},
    )
    propagated = records.edges[before_link:]
    by_source = {idx: key for key, idx in sources.items()}
    assert any(a == ag_idx and b == tas1 and grp == "accounts" and "via SAM.gov" in by_source[s][1] for a, b, grp, _, s in propagated)
    # tas2 was already linked directly to ag_idx, so it is not duplicated
    assert not any(a == ag_idx and b == tas2 and grp == "accounts" for a, b, grp, _, _ in propagated)
    # Two-step regsgov -> sam-org -> agency also resolves cleanly
    assert any(a == regs and b == ag_idx and grp == "same" for a, b, grp, _, _ in propagated)
    assert records.rows[ag_idx]["x"]["codes"] == [["Regulations.gov", "USDA"]]
