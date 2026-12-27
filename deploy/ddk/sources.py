"""Materialize public RefSpec tables from exact release inputs and from the readers that build the explorer."""

import json
import sqlite3
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from ddk.catalog_delivery import OUTPUT_SET, load_catalog_artifacts

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy/explorer/data"))
from tables import read_tables

BASE = "https://data.spicygov.ai"
AGENT = "RefSpec-DDK/1.0"
RELEASE = "abe73d03fd798e9acd3a49339a69c63b68d1528a889b24f97024cd08626d154c"
RELEASE_KEY = f"refspec/releases/{RELEASE}"
PEERS = json.loads(Path(__file__).with_name("peers.json").read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def pinned(root, url, name, expected):
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"Path outside input cache: {name}")
    if not path.exists():
        request = urllib.request.Request(f"{url}/{name}", headers={"User-Agent": AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Download digest mismatch: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if digest(path) != expected:
        raise ValueError(f"Cached digest mismatch: {name}")
    return path


def load_peer(item):
    folder, pin = item
    lock = pinned(folder, pin["url"], "catalog.lock.json", pin["lockSha256"])
    for output in json.loads(lock.read_bytes())["extensions"][OUTPUT_SET]:
        pinned(folder, pin["url"], output["path"], output["sha256"])
    result = load_catalog_artifacts(folder, expected_lock_sha256=pin["lockSha256"], audience="public")
    if result.catalog["id"] != pin["id"]:
        raise ValueError(f"Wrong catalog for {folder.name}")
    return folder.name, result


def peers(cache):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(load_peer, ((cache / alias, pin) for alias, pin in PEERS.items())))


def registry(cache):
    url = f"{BASE}/{RELEASE_KEY}"
    manifest = json.loads(pinned(cache, url, "release.json", RELEASE).read_bytes())
    files = {}
    for member in manifest["members"]:
        name = member["path"]
        if name.startswith("agency-registry-view/tables/") or name == "vocabulary-pack.sqlite":
            path = pinned(cache, url, name, member["sha256"].removeprefix("sha256:"))
            files[path.stem] = path
    return files


# The pack dictionary stores compact numeric pointers. Export canonical identifiers,
# never release-local row numbers. Native, mapped and derived statements stay distinct.
QUERIES = {
    "atlas-concepts": (
        "resources",
        """
        SELECT r.id AS resource, r.pref_label, r.definition, s.uri AS scheme, v.uri AS source_release,
               r.notations_json, u.prefix || r.src_suffix AS source_record
        FROM resources r JOIN schemes s USING(sid) JOIN releases v USING(rel_id)
        JOIN uri_prefixes u ON u.pfx_id=r.src_pfx ORDER BY r.rid""",
    ),
    "atlas-labels": (
        "labels",
        """
        SELECT u.prefix || l.lbl_suffix AS label_id, r.id AS resource, l.value AS label, l.role, l.language
        FROM labels l JOIN resources r USING(rid) JOIN uri_prefixes u ON u.pfx_id=l.lbl_pfx
        ORDER BY l.rid, label_id""",
    ),
    "atlas-relations": (
        "edges",
        """
        SELECT u.prefix || e.stmt_suffix AS statement_id, a.id AS subject, p.uri AS predicate,
               b.id AS object, p.stmt_type AS assertion_kind, nullif(dr.uri,'') AS derivation_rule,
               e.effective_period_start, e.effective_period_end
        FROM edges e JOIN resources a ON a.rid=e.src_rid JOIN resources b ON b.rid=e.dst_rid
        JOIN predicates p USING(pid) JOIN uri_prefixes u ON u.pfx_id=e.stmt_pfx
        JOIN derivation_rules dr USING(rule_id) ORDER BY statement_id""",
    ),
}


def vocabulary(pack):
    with closing(sqlite3.connect(pack.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        names = json.loads(db.execute("SELECT value FROM pack_meta WHERE key='scheme_labels_json'").fetchone()[0])
        yield (
            "atlas-schemes",
            pa.Table.from_pylist(
                [
                    {"scheme": uri, "name": names.get(uri)}
                    for (uri,) in db.execute("SELECT uri FROM schemes ORDER BY uri")
                ]
            ),
        )
        for name, (source, sql) in QUERIES.items():
            cursor = db.execute(sql)
            columns = [column[0] for column in cursor.description]
            rows = cursor.fetchall()
            if len(rows) != db.execute(f"SELECT count(*) FROM {source}").fetchone()[0]:
                raise ValueError(f"Unresolved dictionary keys in {source}")
            yield (
                name,
                pa.table(
                    {
                        field: pa.array(values, type=pa.string())
                        for field, values in zip(columns, zip(*rows, strict=True), strict=True)
                    }
                ),
            )


def identifiers():
    for path in sorted((ROOT / "src/refspec/resources/spicyentities/definitions").glob("*.json")):
        item = json.loads(path.read_bytes())
        properties = {(p["vendor"], p["property"]): p["value"] for p in item["customProperties"]}
        yield {
            "name": path.stem,
            "concept": properties["ddk", "concept"],
            "description": item.get("description"),
            "pattern": item.get("logicalTypeOptions", {}).get("pattern"),
            "multiplicity": properties.get(("refspec", "multiplicity")),
            "definition_json": json.dumps(item, sort_keys=True, ensure_ascii=False),
            "source_sha256": digest(path),
        }


def inputs(cache, out):
    files = registry(cache)
    pack = files.pop("vocabulary-pack")
    for name, path in files.items():
        yield name, path, f"{RELEASE_KEY}/{path.relative_to(cache)}"
    # Publish the reviewed distributions only. Quarantine rows and native inputs stay out.
    for folder, pattern in (
        ("research/evidence/usc-section-oracle-2026-08-24", "usc-oracle-*.parquet"),
        ("portfolio/distributions/usc-act-index-2026-08-22", "usc-*.parquet"),
    ):
        for path in sorted((ROOT / folder).glob(pattern)):
            yield path.stem, path, f"ddk-catalogs/refspec/data/{digest(path)}/{path.name}"

    orgs = pq.read_table(files["agency-registry-organizations"], columns=["resource_iri", "fr_id"])
    anchors = orgs.append_column("anchor", pa.array([f"fr_agency:{i}" for i in orgs["fr_id"].to_pylist()]))
    out.mkdir(parents=True, exist_ok=True)
    for name, table in (
        ("agency-anchors", anchors),
        ("identifier-definitions", pa.Table.from_pylist(list(identifiers()))),
        *vocabulary(pack),
        *read_tables().items(),
    ):
        path = out / f"{name}.parquet"
        pq.write_table(table, path, compression="snappy")
        yield name, path, f"ddk-catalogs/refspec/data/{digest(path)}/{path.name}"
