"""Independent check of the Agency Registry View 1.6 code tables (REF-083); no refspec imports.

Re-derives the three tables 1.6 adds from raw bytes alone -- USAspending's
agency_codes.csv, the Federal Hierarchy page captures, the refreshed Federal
Register roster and the LCNAF batch-1 plans files -- and compares them row for
row with a sealed view. It is the second reader of ``agency_registry_codes``:
written apart from it (stdlib + pyarrow), never importing it, so a shared
mistake would have to be made twice. ``tools/atlas_independent_agency.py``
checks the Atlas 3.1 view and its mapping pack; 1.6 is a standalone view,
like 1.5 (REF-081), so its new tables are checked here.

    uv run python tools/independent_agency_codes.py <view-dir> --expected-manifest-sha256 sha256:...
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
CSV = "tests/fixtures/usaspending_agency_codes/agency-codes-2026-09-17.csv"
FH_PAGES = "tests/fixtures/federal_hierarchy_complete"
FR_ROSTER = "tests/fixtures/federal_register_native_controls/fr-agencies-2026-12-05.json"
LCNAF = ("plans/agency-registry-lcnaf-batch-1-candidates.json", "plans/agency-registry-lcnaf-batch-1-decisions.json")
PREFIX = {"fpds-agency-code": "urn:ref:fpds-agency-code:", "cgac": "urn:ref:cgac:", "frec": "urn:ref:frec:"}
TABLES = {
    "lcnaf": "tables/agency-registry-lcnaf-links.parquet",
    "codes": "tables/agency-registry-fiscal-codes.parquet",
    "residue": "tables/agency-registry-fiscal-code-residue.parquet",
}


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def expected_fiscal(root: Path) -> tuple[list[dict], list[dict]]:
    """Exact code joins only: one FH record, or the one whose level TOPTIER_FLAG names; the rest is residue."""

    holders = defaultdict(list)
    for page in sorted((root / FH_PAGES).glob("fh-orgs-all-page-*.json")):
        for org in json.loads(page.read_text())["orglist"]:
            if org.get("agencycode"):
                holders[org["agencycode"]].append(org)
    text = (root / CSV).read_bytes().decode("utf-8-sig")
    codes, residue = [], []
    for number, row in enumerate(csv.DictReader(io.StringIO(text, newline="")), start=1):
        where = {"source_release": "usaspending-agency-codes-2026-09-17", "row_locator": f"{CSV}#row={number}"}
        code = row["SUBTIER CODE"]
        if not code:
            residue.append({**where, "value": None, "reason": "noSubtierCode"})
            continue
        found, rule = holders.get(code, []), "exactSingle"
        if len(found) > 1:
            level = "Department/Ind. Agency" if row["TOPTIER_FLAG"] == "TRUE" else "Sub-Tier"
            found, rule = [org for org in found if org["fhorgtype"] == level], "levelDisambiguated"
        if len(found) != 1:
            reason = "noFederalHierarchyRecord" if rule == "exactSingle" else "levelRuleNotOne"
            residue.append({**where, "value": PREFIX["fpds-agency-code"] + code, "reason": reason})
            continue
        org = found[0]
        base = {"holder": f"urn:ref:federal-hierarchy-org:{org['fhorgid']}", "holder_publisher_name": org["fhorgname"],
                **where, "attach_rule": rule}
        pairs = [("fpds-agency-code", "identifier", code)]
        if row["CGAC AGENCY CODE"]:
            pairs.append(("cgac", "attribute", row["CGAC AGENCY CODE"]))
        if row["FREC"] and row["FREC CGAC ASSOCIATION"] == "TRUE":
            pairs.append(("frec", "attribute", row["FREC"]))
        codes += [{**base, "namespace": ns, "kind": kind, "value": PREFIX[ns] + value} for ns, kind, value in pairs]
    return codes, residue


def expected_lcnaf(root: Path) -> list[dict]:
    """The mechanical links the category decision covers, each FR side read from the refreshed roster."""

    plan = json.loads((root / LCNAF[0]).read_text())
    decision_doc = json.loads((root / LCNAF[1]).read_text())
    decision = decision_doc["category_decision"]
    mechanical = [link for link in plan["links"] if link["mechanical"]]
    digests = [link["content_digest"] for link in mechanical]
    if _sha(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()) != decision["mechanical_digest"]:
        raise ValueError("the LCNAF decision does not cover these mechanical links")
    roster = {agency["id"]: agency for agency in json.loads((root / FR_ROSTER).read_text())}
    rows = []
    for link in mechanical:
        agency = roster[link["fr_agency_id"]]
        parent = roster.get(agency.get("parent_id")) if agency.get("parent_id") else None
        if (agency["name"], parent and parent["name"]) != (link["fr_publisher_name"], link["fr_parent_publisher_name"]):
            raise ValueError(f"{link['link_id']} FR side differs from the refreshed roster")
        rows.append({
            "link_id": link["link_id"], "fr_resource": f"urn:ref:federal-register-agency:{agency['id']}",
            "fr_publisher_name": agency["name"], "lcnaf_id": link["lcnaf_id"], "wikidata_item": link["wikidata_item"],
            "basis": link["basis"], "parent_agreement": link["parent_agreement"], "evidence_tier": "E3",
            "decision": {"answer": decision["answer"], "channel": decision["channel"],
                         "content_digest": decision["mechanical_digest"], "decided_on": decision["decided_on"],
                         "note": decision["note"], "reviewer": decision_doc["reviewer_iri"]},
        })
    return rows


def _key(row: dict) -> str:
    return json.dumps(row, sort_keys=True)


def check(view: Path, expected_manifest_sha256: str, root: Path = ROOT) -> list[str]:
    """Every difference between the sealed tables and the independently derived rows; empty when they agree."""

    manifest_bytes = (view / "view-manifest.json").read_bytes()
    if _sha(manifest_bytes) != expected_manifest_sha256:
        return ["view manifest is not the pinned one"]
    members = {m["path"]: m for m in json.loads(manifest_bytes)["members"]}
    problems = []
    codes, residue = expected_fiscal(root)
    expected = {"lcnaf": expected_lcnaf(root), "codes": codes, "residue": residue}
    for name, path in TABLES.items():
        raw = (view / path).read_bytes()
        if members.get(path, {}).get("sha256") != _sha(raw):
            problems.append(f"{path}: bytes are not the manifest's")
            continue
        actual = pq.read_table(io.BytesIO(raw)).to_pylist()
        if sorted(map(_key, actual)) != sorted(map(_key, expected[name])):
            missing = len({_key(r) for r in expected[name]} - {_key(r) for r in actual})
            extra = len({_key(r) for r in actual} - {_key(r) for r in expected[name]})
            problems.append(f"{path}: {missing} expected rows absent, {extra} rows not derivable")
    for row in pq.read_table(view / TABLES["codes"]).to_pylist():
        if not row["value"].startswith(PREFIX.get(row["namespace"], "\0")) or row["value"] == PREFIX[row["namespace"]]:
            problems.append(f"{row['row_locator']}: value {row['value']!r} is not namespaced as {row['namespace']}")
    identifiers = sum(row["kind"] == "identifier" for row in codes)
    if identifiers + len(residue) != len(list(csv.DictReader(io.StringIO((root / CSV).read_bytes().decode("utf-8-sig"))))):
        problems.append("parity: source rows differ from attached identifiers plus residue")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("view", type=Path)
    parser.add_argument("--expected-manifest-sha256", required=True)
    args = parser.parse_args(argv)
    problems = check(args.view, args.expected_manifest_sha256)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print("agency registry view 1.6 code tables agree with the independent derivation")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
