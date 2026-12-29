"""Materialize the catalog's civic code lists and reviewed links."""

import argparse
import csv
import json
import os
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from refspec.civic.naics_hierarchy import derive_naics_hierarchy
from refspec.registry import fec_committee_codes as fec
from refspec.registry import naics_psc_codes as industry

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES = ROOT / "output/registry-real-data-sources"
PSC_WORKBOOK = "PSC-April-2025-wayback.xlsx"
FEC_FIXTURES = ROOT / "tests/fixtures/fec_committee_codes"
EVIDENCE = ROOT / "research/evidence"
USC_TITLES = ROOT / "deploy/explorer/data/usc-titles.json"
FR_TOPIC_PREFIX = "urn:ref:source-concept:v2:federal-register-api:"


def source_directory(override: Path | None = None) -> Path:
    return override if override is not None else Path(os.environ.get("REFSPEC_REGISTRY_SOURCES", DEFAULT_SOURCES))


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
            "description": row.description,
            "source_url": row.source_url,
            "source_sha256": resource.source_sha256,
        }
        for resource in resources
        for code, row in sorted(resource.by_code().items())
    ]


def _tsv(directory: str, filename: str) -> Iterator[dict[str, str]]:
    with (EVIDENCE / directory / filename).open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream, delimiter="\t")


def _agency_crosswalks() -> Iterator[dict]:
    for roster in ("sam-org", "opm-agency"):
        for row in _tsv("agency-crosswalks-2026-12-28", f"{roster}-matches.tsv"):
            agency_key = row.pop("agency_key")
            agency_slug = agency_key.removeprefix("agency/")
            if agency_slug == agency_key or not agency_slug or "/" in agency_slug:
                raise ValueError(f"Expected a Federal Register agency key: {agency_key!r}")
            yield {**row, "agency_slug": agency_slug}


def _topic_links() -> Iterator[dict]:
    for kind in ("agency", "place"):
        for row in _tsv("fr-topic-entity-links-2026-12-28", f"{kind}-matches.tsv"):
            yield {**row, "topic_resource": FR_TOPIC_PREFIX + row["topic"]}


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
        fec_rows = _fec_rows(store)

    naics_rows = _industry_rows(naics, "level")
    hierarchy = derive_naics_hierarchy(
        [(row["code"], row["label"]) for row in naics_rows],
        edition=naics.edition,
        source_sha256=naics.source_sha256,
    )
    titles = sorted((int(title), label) for title, label in json.loads(USC_TITLES.read_bytes()).items())
    return {
        "naics": pa.Table.from_pylist(naics_rows),
        "naics-hierarchy": pa.Table.from_pylist([asdict(row) for row in hierarchy]),
        "psc": pa.Table.from_pylist(_industry_rows(psc, "category")),
        "fec-codes": pa.Table.from_pylist(fec_rows),
        "usc-titles": pa.table({"title": pa.array([title for title, _ in titles], type=pa.int32()),
                                "label": [label for _, label in titles]}),
        "agency-crosswalks": pa.Table.from_pylist(list(_agency_crosswalks())),
        "fr-topic-entity-links": pa.Table.from_pylist(list(_topic_links())),
    }


def write_civic_tables(out: Path, civic_sources_dir: Path | None = None) -> Iterator[tuple[str, Path]]:
    tables = civic_tables(civic_sources_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        path = out / f"{name}.parquet"
        pq.write_table(table, path, compression="snappy")
        yield name, path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--civic-sources-dir", type=Path, help="Directory containing the two pinned workbooks.")
    args = parser.parse_args()
    for _, path in write_civic_tables(args.output, args.civic_sources_dir):
        print(path)
