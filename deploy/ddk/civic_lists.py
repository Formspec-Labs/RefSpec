"""Materialize the catalog's civic code lists and reviewed links."""

import argparse
import csv
import json
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import pyarrow as pa

from refspec.civic.naics_hierarchy import derive_naics_hierarchy
from refspec.parquet_layout import write_parquet_table
from refspec.registry import fec_committee_codes as fec
from refspec.registry import naics_psc_codes as industry

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES = ROOT / "output/registry-real-data-sources"
PSC_WORKBOOK = "PSC-April-2025-wayback.xlsx"
FEC_FIXTURES = ROOT / "tests/fixtures/fec_committee_codes"
EVIDENCE = ROOT / "research/evidence"
USC_TITLES = ROOT / "deploy/explorer/data/usc-titles.json"
FR_TOPIC_PREFIX = "urn:ref:source-concept:v2:federal-register-api:"

CIVIC_INPUT_DIGESTS = {
    "sam-org-matches.tsv": "185e564f661f7a9496cedae5928cdc94f6bc02933d04806d31c25263b29f21c8",
    "opm-agency-matches.tsv": "29b6b5ad7c9af4431b9b48621ebc83aceddc81d0a58c8a3ed010b3c8e8c5648d",
    "agency-matches.tsv": "6658ab91a5c84f16db516ca0e2628258d938f356ca02bf439b86dc8d7c3aee54",
    "place-matches.tsv": "c6d4e7ca19f93fcaaf4de3622d5b76cf876ac78cf6c73ce962d54891625d417e",
    "usc-titles.json": "f908c40208737ce7a687d4411823da29d44c61f84ad976de96e2531fc385aa08",
}
CROSSWALK_COLUMNS = ("source_key", "source_name", "agency_key", "agency_name", "basis", "evidence_note")
TOPIC_COLUMNS = ("topic", "topic_name", "relation", "target_iri", "target_name", "provenance")
# The same reviewed bases and entity relations used by Explorer's crosswalk and subject readers.
CROSSWALK_BASES = {
    "exact_official_name",
    "parent_disambiguated_name",
    "reviewed_publisher_variant",
    "unique_fiscal_code_and_name",
    "unique_fiscal_code_and_parent_context",
    "unique_fiscal_code_and_reviewed_variant",
    "unique_fiscal_code_and_verified_alias",
    "verified_alias",
    "verified_alias_with_parent",
}
ENTITY_RELATIONS = {"exactMatch", "closeMatch"}


def _strings(*names: str) -> list[pa.Field]:
    return [pa.field(name, pa.string(), nullable=False) for name in names]


CIVIC_SCHEMAS = {
    "naics": pa.schema(_strings("code", "label", "level", "edition", "source_url", "source_sha256")),
    "naics-hierarchy": pa.schema([
        *_strings("code", "label", "level"),
        pa.field("parent_code", pa.string()),
        *_strings("sector_code"),
        pa.field("depth", pa.int64(), nullable=False),
        *_strings("edition", "derivation_rule", "source_sha256"),
    ]),
    "psc": pa.schema(_strings("code", "label", "category", "edition", "source_url", "source_sha256")),
    "fec-codes": pa.schema([
        *_strings("kind", "code", "label"),
        pa.field("description", pa.string()),
        *_strings("source_url", "source_sha256"),
    ]),
    "usc-titles": pa.schema([pa.field("title", pa.int32(), nullable=False), *_strings("label")]),
    "agency-crosswalks": pa.schema(_strings(
        "source_key", "source_name", "agency_name", "basis", "evidence_note", "agency_slug",
    )),
    "fr-topic-entity-links": pa.schema(_strings(*TOPIC_COLUMNS, "topic_resource")),
}


def source_directory(override: Path | None = None) -> Path:
    return override if override is not None else Path(os.environ.get("REFSPEC_REGISTRY_SOURCES") or DEFAULT_SOURCES)


def _industry_rows(resource: industry.ParsedNaicsPscResource, facet: str) -> list[dict]:
    return [
        {
            "code": code,
            "label": row.publisher_label,
            facet: row.facet,
            "edition": resource.edition,
            "source_url": row.source_url,
            "source_sha256": resource.source_sha256,
        }
        for code, row in sorted(resource.by_code().items())
    ]


def _fec_rows(store: Path) -> list[dict]:
    master_pin = fec.FEC_COMMITTEE_MASTER_FILE_2026_08_03
    type_pin = fec.FEC_COMMITTEE_TYPE_CODES_2026_08_03
    party_pin = fec.FEC_PARTY_CODES_2026_08_03

    def acquire(pin, name):
        return fec.acquire_fec_doc(pin, store, source_path=FEC_FIXTURES / f"fec-{name}-2026-08-03.html")

    master = acquire(master_pin, "committee-master-file-description")
    resources = (
        fec.parse_committee_designation_codes(master),
        fec.parse_committee_type_codes(acquire(type_pin, "committee-type-code-descriptions")),
        fec.parse_filing_frequency_codes(master),
        fec.parse_organization_type_codes(master),
        fec.parse_party_codes(acquire(party_pin, "party-code-descriptions")),
    )
    return [
        {
            "kind": resource.resource_name,
            "code": code,
            "label": row.publisher_label,
            "description": row.description if row.description.strip() else None,
            "source_url": row.source_url,
            "source_sha256": resource.source_sha256,
        }
        for resource in resources
        for code, row in sorted(resource.by_code().items())
    ]


def _pinned_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    expected = CIVIC_INPUT_DIGESTS[path.name]
    actual = sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name} digest mismatch: expected {expected}, got {actual}")
    return raw


def _review_rows(path: Path, columns: tuple[str, ...]) -> Iterator[dict[str, str]]:
    reader = csv.DictReader(StringIO(_pinned_bytes(path).decode("utf-8"), newline=""), delimiter="\t", strict=True)
    if tuple(reader.fieldnames or ()) != columns:
        raise ValueError(f"{path.name} does not have the expected TSV header")
    has_rows = False
    for row in reader:
        has_rows = True
        where = f"{path.name}:{reader.line_num}"
        if None in row:
            raise ValueError(f"{where} has surplus columns")
        if None in row.values():
            raise ValueError(f"{where} has truncated columns")
        for column, value in row.items():
            if not value.strip() or any(char in value for char in "\r\n"):
                raise ValueError(f"{where} has an empty or multiline {column}")
        yield row
    if not has_rows:
        raise ValueError(f"{path.name} has no reviewed rows")


def _agency_crosswalks() -> Iterator[dict]:
    seen = set()
    directory = EVIDENCE / "agency-crosswalks-2026-12-28"
    for roster, code_pattern in (("sam-org", r"[0-9]+"), ("opm-agency", r"[A-Z0-9]+")):
        for row in _review_rows(directory / f"{roster}-matches.tsv", CROSSWALK_COLUMNS):
            source_key = row["source_key"]
            if not re.fullmatch(f"{roster}/{code_pattern}", source_key):
                raise ValueError(f"Invalid {roster} source key: {source_key!r}")
            if source_key in seen:
                raise ValueError(f"Duplicate source key: {source_key!r}")
            if row["basis"] not in CROSSWALK_BASES:
                raise ValueError(f"Unknown crosswalk basis for {source_key}: {row['basis']!r}")
            agency_key = row.pop("agency_key")
            if not re.fullmatch(r"agency/[a-z0-9]+(?:-[a-z0-9]+)*", agency_key):
                raise ValueError(f"Expected a Federal Register agency key: {agency_key!r}")
            seen.add(source_key)
            yield {**row, "agency_slug": agency_key.removeprefix("agency/")}


def _topic_links() -> Iterator[dict]:
    seen = set()
    directory = EVIDENCE / "fr-topic-entity-links-2026-12-28"
    targets = (
        ("agency", r"urn:ref:federal-register-agency:[0-9]+"),
        ("place", r"(?:http://eurovoc\.europa\.eu/[0-9]+|https://id\.nlm\.nih\.gov/mesh/D[0-9]+)"),
    )
    for kind, target_pattern in targets:
        for row in _review_rows(directory / f"{kind}-matches.tsv", TOPIC_COLUMNS):
            topic = row["topic"]
            if str(UUID(topic)) != topic:
                raise ValueError(f"Invalid Federal Register topic: {topic!r}")
            if topic in seen:
                raise ValueError(f"Duplicate Federal Register topic: {topic!r}")
            if row["relation"] not in ENTITY_RELATIONS:
                raise ValueError(f"Invalid relation for {topic}: {row['relation']!r}")
            if not re.fullmatch(target_pattern, row["target_iri"]):
                raise ValueError(f"Invalid {kind} target for {topic}: {row['target_iri']!r}")
            seen.add(topic)
            yield {**row, "topic_resource": FR_TOPIC_PREFIX + topic}


def _title_rows() -> list[dict]:
    def unique_keys(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Duplicate key in usc-titles.json")
        return values

    titles = json.loads(_pinned_bytes(USC_TITLES), object_pairs_hook=unique_keys)
    numbers = (*range(1, 53), 54)
    if not isinstance(titles, dict) or set(titles) != {str(number) for number in numbers}:
        raise ValueError("usc-titles.json must contain exactly titles 1 through 52 and 54")
    if any(not isinstance(label, str) or not label.strip() for label in titles.values()):
        raise ValueError("usc-titles.json must give every title a non-empty label")
    return [{"title": number, "label": titles[str(number)]} for number in numbers]


def _table(name: str, rows: Iterable[dict]) -> pa.Table:
    return pa.Table.from_pylist(list(rows), schema=CIVIC_SCHEMAS[name])


def committed_civic_tables() -> dict[str, pa.Table]:
    """Build the civic tables whose inputs are all tracked in Git."""
    titles = _table("usc-titles", _title_rows())
    crosswalks = _table("agency-crosswalks", _agency_crosswalks())
    links = _table("fr-topic-entity-links", _topic_links())
    with TemporaryDirectory() as temporary:
        fec = _table("fec-codes", _fec_rows(Path(temporary)))
    return {"fec-codes": fec, "usc-titles": titles, "agency-crosswalks": crosswalks, "fr-topic-entity-links": links}


def civic_tables(civic_sources_dir: Path | None = None) -> dict[str, pa.Table]:
    """Read the exact inputs before writing any of the tables."""
    directory = source_directory(civic_sources_dir)
    naics_pin = industry.NAICS_CODES_2022_XLSX
    psc_pin = industry.PSC_CODES_APRIL_2025_XLSX
    # A fresh store checks the supplied bytes even if a valid capture was used on a prior build.
    with TemporaryDirectory() as temporary:
        store = Path(temporary)
        naics = industry.parse_naics_codes(
            industry.acquire_naics_psc_source(naics_pin, store, source_path=directory / naics_pin.source.filename)
        )
        psc = industry.parse_psc_codes(
            industry.acquire_naics_psc_source(psc_pin, store, source_path=directory / PSC_WORKBOOK)
        )

    naics_rows = _industry_rows(naics, "level")
    hierarchy = derive_naics_hierarchy(
        [(row["code"], row["label"]) for row in naics_rows],
        edition=naics.edition,
        source_sha256=naics.source_sha256,
    )
    return {
        "naics": _table("naics", naics_rows),
        "naics-hierarchy": _table("naics-hierarchy", (asdict(row) for row in hierarchy)),
        "psc": _table("psc", _industry_rows(psc, "category")),
        **committed_civic_tables(),
    }


def write_civic_tables(out: Path, civic_sources_dir: Path | None = None) -> Iterator[tuple[str, Path]]:
    tables = civic_tables(civic_sources_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        path = out / f"{name}.parquet"
        write_parquet_table(table, path)
        yield name, path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--civic-sources-dir", type=Path, help="Directory containing the two pinned workbooks.")
    args = parser.parse_args()
    for _, path in write_civic_tables(args.output, args.civic_sources_dir):
        print(path)
