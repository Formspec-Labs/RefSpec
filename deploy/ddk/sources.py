"""Materialize public RefSpec tables from exact release inputs and from the readers that build the explorer."""

import json
import re
import sqlite3
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from refspec.atlas.agency_projection import ATLAS_SAME_ENTITY_AS
from refspec.atlas.agency_registry_codes import (
    assert_no_test_fixture_row_locators,
    sanitize_fiscal_row_locator,
)
from refspec.atlas.us_civic_pack import ALL_SCHEME_LABELS
from refspec.atlas.v3_registry_large import SKOS_RELATED
from refspec.civic.agency_history import CONFLICTING_CODE, public_event
from refspec.civic.tables import read_tables
from refspec.parquet_layout import write_parquet_table
from refspec.text_norm import iterative_tarjan_sccs
from refspec.usc_hygiene import (
    clean_act_sections_table,
    clean_popular_names_table,
    filter_subsection_oracle_table,
)

if __package__:
    from .civic_lists import civic_tables
    from .county_roster_tables import county_roster_tables
    from .courts_nos_tables import courts_nos_tables
    from .rulemaking_posture_tables import rulemaking_posture_tables
else:
    from civic_lists import civic_tables
    from county_roster_tables import county_roster_tables
    from courts_nos_tables import courts_nos_tables
    from rulemaking_posture_tables import rulemaking_posture_tables

ROOT = Path(__file__).resolve().parents[2]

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
    from ddk.catalog_delivery import OUTPUT_SET, load_catalog_artifacts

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
               e.effective_period_start, e.effective_period_end,
               ra.uri AS source_release
        FROM edges e JOIN resources a ON a.rid=e.src_rid JOIN resources b ON b.rid=e.dst_rid
        JOIN releases ra ON ra.rel_id=a.rel_id
        JOIN predicates p USING(pid) JOIN uri_prefixes u ON u.pfx_id=e.stmt_pfx
        JOIN derivation_rules dr USING(rule_id) ORDER BY statement_id""",
    ),
}

_ISO_DATE_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})-(\d{2})-(\d{2})(?!\d)")


def extract_iso_period_start(*candidates):
    """Return canonical UTC midnight timestamp only when a real calendar date appears in source metadata."""
    for text in candidates:
        if not text:
            continue
        for match in _ISO_DATE_RE.finditer(str(text)):
            y, m, d = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
            try:
                parsed = date(y, m, d)
            except ValueError:
                continue
            return f"{parsed.isoformat()}T00:00:00+00:00"
    return None


def _normalize_optional_text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    return stripped or None


def _parse_utc_instant(value, label):
    raw = _normalize_optional_text(value)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{label} must be an ISO date/timestamp string, got {value!r}")
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        if "T" in candidate:
            parsed = datetime.fromisoformat(candidate)
            if parsed.tzinfo is None:
                raise ValueError("timestamp must include timezone")
            return parsed.astimezone(UTC)
        d = date.fromisoformat(candidate)
        return datetime(d.year, d.month, d.day, tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid ISO date/timestamp: {value!r}") from exc


def backfill_atlas_relation_effective_periods(columns, rows):
    """Backfill missing effective_period_start strictly from real dates in source_release/statement_id."""
    col_idx = {name: i for i, name in enumerate(columns)}
    s_idx = col_idx["effective_period_start"]
    e_idx = col_idx["effective_period_end"]
    rel_idx = col_idx.get("source_release")
    id_idx = col_idx["statement_id"]
    out_cols = [c for c in columns if c != "source_release"]
    out_rows = []
    for row in rows:
        vals = list(row)
        stmt_id = vals[id_idx]
        start_raw = _normalize_optional_text(vals[s_idx])
        end_raw = _normalize_optional_text(vals[e_idx])
        if start_raw is None and end_raw is not None:
            raise ValueError(f"atlas-relations row {stmt_id!r} has effective_period_end without start")
        if start_raw is None:
            rel_uri = vals[rel_idx] if rel_idx is not None else None
            start_raw = extract_iso_period_start(rel_uri, stmt_id)
        start_dt = _parse_utc_instant(start_raw, f"atlas-relations[{stmt_id!r}].effective_period_start")
        end_dt = _parse_utc_instant(end_raw, f"atlas-relations[{stmt_id!r}].effective_period_end")
        if start_dt is not None and end_dt is not None and end_dt < start_dt:
            raise ValueError(
                f"atlas-relations row {stmt_id!r} has effective_period_end {end_raw!r} < start {start_raw!r}"
            )
        vals[s_idx] = start_raw
        vals[e_idx] = end_raw
        if rel_idx is not None:
            del vals[rel_idx]
        out_rows.append(tuple(vals))
    return out_cols, out_rows


def validate_agency_registry_events(rows):
    """Fail-closed check: original ∩ resulting == empty and 0 Tarjan SCC cycles."""
    adjacency = defaultdict(set)
    for row in rows:
        event_id = row.get("event_id")
        raw_originals = row.get("originals")
        result = row.get("result")
        if not isinstance(result, str) or not result.strip():
            raise ValueError(f"agency-registry-events row {event_id!r} has invalid/empty result: {result!r}")
        if isinstance(raw_originals, (str, bytes)) or not isinstance(raw_originals, (list, tuple)) or not raw_originals:
            raise ValueError(f"agency-registry-events row {event_id!r} missing originals sequence")
        norm_originals = []
        for orig in raw_originals:
            if not isinstance(orig, str) or not orig.strip():
                raise ValueError(f"agency-registry-events row {event_id!r} contains invalid/empty original: {orig!r}")
            norm_originals.append(orig.strip())
        norm_result = result.strip()
        if norm_result in norm_originals:
            raise ValueError(
                f"agency-registry-events row {event_id!r} violates original ∩ resulting == empty: {norm_result!r}"
            )
        for orig in norm_originals:
            adjacency[orig].add(norm_result)

    # Keep lexical traversal and diagnostics while using the pack's integer graph.
    # The overlap check above already rejects single-node cycles.
    nodes = sorted(set(adjacency) | {dst for dsts in adjacency.values() for dst in dsts})
    ids = {node: i for i, node in enumerate(nodes)}
    adj = {i: sorted(ids[dst] for dst in adjacency.get(node, ())) for i, node in enumerate(nodes)}
    cycles = [[nodes[i] for i in sorted(component)] for component in iterative_tarjan_sccs(adj)]
    if cycles:
        raise ValueError(f"agency-registry-events contains cycle(s): {cycles}")


def _scheme_rows(db):
    raw_names = json.loads(db.execute("SELECT value FROM pack_meta WHERE key='scheme_labels_json'").fetchone()[0])
    names = {
        **ALL_SCHEME_LABELS,
        **{uri: label for uri, label in raw_names.items() if isinstance(label, str) and label.strip()},
    }
    rows = []
    missing = []
    for (uri,) in db.execute("SELECT uri FROM schemes ORDER BY uri"):
        label = names.get(uri)
        if not isinstance(label, str) or not label.strip():
            missing.append(uri)
        rows.append({"scheme": uri, "name": label})
    if missing:
        raise ValueError(f"atlas-schemes missing label(s) for: {missing}")
    return rows


def sanitize_fiscal_code_table(table: pa.Table, table_name: str) -> pa.Table:
    """Rewrite legacy fixture-path row_locator values and fail closed on any non-public leak."""
    if "row_locator" not in table.column_names:
        raise ValueError(f"{table_name} is missing row_locator column")
    idx = table.schema.get_field_index("row_locator")
    field = table.schema.field(idx)
    sanitized = [sanitize_fiscal_row_locator(value) for value in table["row_locator"].to_pylist()]
    assert_no_test_fixture_row_locators(
        [{"row_locator": value} for value in sanitized],
        table_name=table_name,
    )
    return table.set_column(idx, field, pa.array(sanitized, type=field.type))


# Atlas 3.1 keeps the publisher's directions. DDK also serves the reverse
# traversal (SKOS S23), with the original statement ID recoverable verbatim.
RELATED_INVERSE = "urn:refspec:ddk:skos-related-inverse:"


def complete_related(table):
    related = table.filter(pc.equal(table["predicate"], SKOS_RELATED))
    pairs = {}
    for row in related.to_pylist():
        pairs.setdefault((row["subject"], row["object"]), row)
    inverses = [
        row
        | {
            "subject": target,
            "object": source,
            "statement_id": RELATED_INVERSE + row["statement_id"],
            "assertion_kind": "DerivedRelation",
            "derivation_rule": "https://www.w3.org/TR/skos-reference/#S23",
        }
        for (source, target), row in pairs.items()
        if (target, source) not in pairs
    ]
    return pa.concat_tables([table, pa.Table.from_pylist(inverses, schema=table.schema)]) if inverses else table


def validate_related(table):
    related = table.filter(pc.equal(table["predicate"], SKOS_RELATED))
    edges = set(zip(related["subject"].to_pylist(), related["object"].to_pylist(), strict=True))
    for a, b in edges:
        if a == b:
            raise ValueError(f"skos:related self-loop for {a!r}")
        if not a or not b or (b, a) not in edges:
            raise ValueError(f"Missing skos:related inverse for {a!r} -> {b!r}")


def vocabulary(pack):
    with closing(sqlite3.connect(pack.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        yield (
            "atlas-schemes",
            pa.Table.from_pylist(_scheme_rows(db)),
        )
        for name, (source, sql) in QUERIES.items():
            cursor = db.execute(sql)
            columns = [column[0] for column in cursor.description]
            rows = cursor.fetchall()
            if len(rows) != db.execute(f"SELECT count(*) FROM {source}").fetchone()[0]:
                raise ValueError(f"Unresolved dictionary keys in {source}")
            if name == "atlas-relations":
                columns, rows = backfill_atlas_relation_effective_periods(columns, rows)
            table = pa.table(
                {
                    field: pa.array(values, type=pa.string())
                    for field, values in zip(columns, zip(*rows, strict=True), strict=True)
                }
            )
            yield name, complete_related(table) if name == "atlas-relations" else table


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


def prepare_published_usc_table(name: str, table: pa.Table) -> pa.Table:
    """Apply USC data-hygiene fixes when publishing DDK tables from pinned Git evidence."""
    if name == "usc-oracle-subsections":
        cleaned, _ = filter_subsection_oracle_table(table)
        return cleaned
    if name == "usc-act-sections":
        cleaned, _ = clean_act_sections_table(table)
        return cleaned
    if name == "usc-popular-names":
        cleaned, _ = clean_popular_names_table(table)
        return cleaned
    return table


def fr_resources(organizations, bridges):
    """Direct Federal Register IDs and unique reviewed identities only (REF-089)."""
    listed = set(organizations["resource_iri"].to_pylist())
    matches = defaultdict(set)
    for row in bridges.select(["subject", "object", "relation"]).to_pylist():
        if row["relation"] == ATLAS_SAME_ENTITY_AS and row["subject"] in listed:
            matches[row["object"]].add(row["subject"])
    unique = {org: next(iter(ids)) for org, ids in matches.items() if len(ids) == 1}
    return unique | {org: org for org in listed}


# The civic pack retains these exact endpoints. Agency Registry View 1.9
# explicitly declined, withdrew or held their Federal Register bridges.
PACK_ONLY = {
    "CISA": "urn:ref:federal-hierarchy-org:500044551",
    "EIB": "urn:ref:ecfr-agency:export-import-bank",
    "MEXICO": "urn:ref:ecfr-agency:international-boundary-and-water-commission-united-states-and-mexico",
    "MKU": "urn:ref:federal-hierarchy-org:300000070",
}
# No verified match in the reviewed OPM roster (unmatched-audit.tsv).
FULL_ATLAS_ONLY = {
    "urn:ref:opm-ehri-agency-subelement:HW00",
    "urn:ref:opm-ehri-agency-subelement:ZP00",
}


def with_fr_resource(projection, identities):
    fr, concepts = [], []
    for row in projection.select(["source_value", "org"]).to_pylist():
        code, org = row["source_value"], row["org"]
        # Registry 1.9 confused National Security Agency with National Shipping Authority (issue 44).
        conflict = (code, org) == CONFLICTING_CODE
        agency = None if conflict else identities.get(org)
        fr.append(agency)
        concepts.append(agency or (org if PACK_ONLY.get(code) == org else None))
        if not conflict and not concepts[-1]:
            raise ValueError(f"No reviewed agency-projection target for {code}: {org}")
    return projection.append_column("fr_resource", pa.array(fr, pa.string())).append_column(
        "concept_resource", pa.array(concepts, pa.string())
    )


def with_spine_targets(spine, identities):
    """Keep REF-112 target_resource and eligibility intact, including external targets."""
    targets = []
    for row in spine.select(["target_scheme", "target_resource"]).to_pylist():
        scheme, target = row["target_scheme"], row["target_resource"]
        if scheme == "agency":
            if target not in identities and target not in FULL_ATLAS_ONLY:
                raise ValueError(f"No reviewed civic-hub-policy-spine agency target for {target}")
            targets.append(identities.get(target))
        else:
            targets.append(None if scheme == "lcsh" else target)
    return spine.append_column("concept_resource", pa.array(targets, pa.string()))


def registry_tables(tables, identities):
    """Only derived DDK copies receive public locators and wording."""
    for name, table in tables.items():
        if name == "agency-projection":
            table = with_fr_resource(table, identities)
        elif name == "agency-registry-events":
            rows = table.to_pylist()
            validate_agency_registry_events(rows)
            table = pa.Table.from_pylist([public_event(row) for row in rows], schema=table.schema)
        elif name in {"agency-registry-fiscal-codes", "agency-registry-fiscal-code-residue"}:
            table = sanitize_fiscal_code_table(table, name)
        yield name, table
    orgs = tables["agency-registry-organizations"].select(["resource_iri", "fr_id"])
    yield (
        "agency-anchors",
        orgs.append_column("anchor", pa.array([f"fr_agency:{i}" for i in orgs["fr_id"].to_pylist()])),
    )


def public_tables(cache, civic_sources_dir):
    files = registry(cache)
    pack = files.pop("vocabulary-pack")
    tables = {name: pq.read_table(path) for name, path in files.items()}
    identities = fr_resources(tables["agency-registry-organizations"], tables["agency-registry-bridges"])
    yield from registry_tables(tables, identities)
    # Only reviewed distributions. Quarantine rows and native inputs stay out.
    for folder, pattern in (
        ("research/evidence/usc-section-oracle-2026-08-24", "usc-oracle-*.parquet"),
        ("portfolio/distributions/usc-act-index-2026-08-22", "usc-*.parquet"),
    ):
        for path in sorted((ROOT / folder).glob(pattern)):
            yield path.stem, prepare_published_usc_table(path.stem, pq.read_table(path))
    yield "identifier-definitions", pa.Table.from_pylist(list(identifiers()))
    yield from vocabulary(pack)
    for name, table in read_tables().items():
        yield name, with_spine_targets(table, identities) if name == "civic-hub-policy-spine" else table
    yield from civic_tables(civic_sources_dir).items()
    yield from county_roster_tables().items()
    yield from courts_nos_tables(sources_dir=civic_sources_dir).items()
    yield from rulemaking_posture_tables(
        organizations=tables["agency-registry-organizations"].to_pylist(),
        components=tables["agency-registry-components"].to_pylist(),
    ).items()


def inputs(cache, out, *, civic_sources_dir=None):
    for name, table in public_tables(cache, civic_sources_dir):
        path = write_parquet_table(table, out / f"{name}.parquet")
        yield name, path, f"ddk-catalogs/refspec/data/{digest(path)}/{path.name}"
