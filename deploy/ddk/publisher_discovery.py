"""Apply the D36 review to publisher records while DDK owns the full disclosure policy."""

import json
from hashlib import sha256
from pathlib import Path

from ddk.documents import json_dumps

DISCOVERY = "urn:ddk:publisher:discovery"
PROJECT = {"id": "urn:refspec:project:public", "version": "1.0.0"}
ROOT = Path(__file__).parent
# D3_CLEAR_430_D36_REVIEWS. Only a new review can change the default, exceptions or holds.
REVIEW_SHA256 = "a1fb0f7e5fa803c0370753af7228a15d96d1c183e2d5f86c80bdc802fe900d31"


def reviewed_discovery(root: Path) -> dict:
    grant = json.loads((root / "refspec.policy_grant.json").read_bytes())
    if grant != {
        "identifiers": [PROJECT["id"]],
        "projectExtensions": [{"project": PROJECT, "extensions": [DISCOVERY]}],
    }:
        raise ValueError("Missing or changed RefSpec discovery grant")
    data = (root / "refspec.discovery.json").read_bytes()
    if sha256(data).hexdigest() != REVIEW_SHA256:
        raise ValueError("RefSpec terms or holds changed. Restore the reviewed discovery file.")
    return json.loads(data)


def dataset_target(spec) -> dict:
    """Bind to the contract being built. DDK checks and rebinds it after staging."""
    contract = spec.contract
    return {
        "kind": "dataset",
        "datasetId": spec.catalog_id or f"urn:ddk:dataset:{spec.table_name}",
        "definition": {
            "contractId": contract["id"],
            "version": contract["version"],
            "object": spec.table_name,
            "sourceSha256": sha256((json_dumps(contract) + "\n").encode("utf-8")).hexdigest(),
        },
    }


def apply_review(
    records: list[dict],
    *,
    root: Path = ROOT,
    require_all: bool = False,
    reviewed_additions: dict[str, list[dict]] | None = None,
) -> dict:
    """Keep current credits and cautions. Tables outside the review inherit review-only terms."""
    review = reviewed_discovery(root)
    additions = reviewed_additions or {}
    by_name = {r["target"]["definition"]["object"]: r for r in review["records"]}
    seen = set()
    merged = []
    for record in records:
        target = record["target"]
        definition = target["definition"]
        name = definition["object"]
        if target["datasetId"] in seen:
            raise ValueError(f"Duplicate discovery target for {name}")
        seen.add(target["datasetId"])
        if name not in by_name:
            if target["datasetId"] != f"urn:ddk:dataset:{name}":
                raise ValueError(f"Unreviewed terms or dataset identity for {name}")
            if "terms" in record and record["terms"] != additions.get(name):
                raise ValueError(f"Unreviewed terms or dataset identity for {name}")
            merged.append(record)
            continue
        approved = by_name.pop(name)
        expected = approved["target"]
        binding = expected["definition"] | {"sourceSha256": definition["sourceSha256"]}
        if target != expected | {"definition": binding}:
            raise ValueError(f"Discovery identity changed for {name}")
        # The current builder owns credits and model warnings. D3 adds the Atlas
        # restrictions, the unresolved rights notices and the exact scoped terms.
        if any(term not in approved["terms"] for term in record.get("terms", [])):
            raise ValueError(f"Review conflicting terms for {name}")
        result = approved | record | {"terms": approved["terms"]}
        for field in ("publishers", "cautions", "unknowns"):
            if field not in approved or field not in record:
                continue
            retained = list(record[field])
            for item in approved[field]:
                # The current agency warning explains a later, reviewed exception.
                if field == "cautions" and item not in retained:
                    item = item | {"summary": "Earlier publisher warning. " + item["summary"]}
                if item not in retained:
                    retained.append(item)
            result[field] = retained
        merged.append(result)
    if require_all and by_name:
        raise ValueError(f"Missing reviewed datasets: {sorted(by_name)}")
    return {"schemaVersion": 1, "defaults": review["defaults"], "records": merged}


def check_disclosure(catalog_dir: Path, expected: dict) -> None:
    """DDK grants all supplied extensions together. Never replace that policy with the fragment."""
    catalog = json.loads((catalog_dir / "catalog.ddk.json").read_bytes())
    rows = catalog["extensions"]["urn:ddk:catalog:assembly"]["projectExtensions"]
    roots = [row["extensions"] for row in rows if row["namespace"] == "" and row["project"] == PROJECT]
    if catalog["project"] != PROJECT or len(roots) != 1 or DISCOVERY not in roots[0]:
        raise ValueError("DDK withheld the RefSpec discovery grant")
    # DDK can add concept links to the contract and change its hash during assembly.
    digests = {d["id"]: d["definition"]["source"]["sha256"] for d in catalog["datasets"]}
    records = []
    for record in expected["records"]:
        target = record["target"]
        definition = target["definition"] | {"sourceSha256": digests[target["datasetId"]]}
        records.append(record | {"target": target | {"definition": definition}})
    if roots[0][DISCOVERY] != expected | {"records": records}:
        raise ValueError("DDK changed the reviewed RefSpec discovery metadata")
