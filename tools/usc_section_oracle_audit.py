"""Check the U.S. Code oracle's recorded production inputs and current reader."""

from __future__ import annotations

import csv
import hashlib
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from refspec.registry.usc_section_oracle import (
    _ORACLE_PINS,
    USC_SECTION_ORACLE_ARTIFACT,
    UscSectionOracle,
)

MODULE = "usc_section_oracle.py"
COLLECTION = "uscSectionOracleArchives20260824"
ARTIFACT = Path(USC_SECTION_ORACLE_ARTIFACT)
ARCHIVES = Path("output/usc-annual-2026-08-24")
MANIFEST = ARTIFACT / "MANIFEST.tsv"
MANIFEST_DIGEST = "sha256:1a3ca6a91287aba469654a6e1beba62f1828822abbe33af96fb20c732bc67152"
RELEASE = "xml_uscAll_119-102.zip"
PUBLISHER = "https://uscode.house.gov/download"
ARCHIVE_URLS = {
    **{f"{year}.zip": f"{PUBLISHER}/annualhistoricalarchives/XHTML/{year}.zip" for year in range(1994, 2025)},
    RELEASE: f"{PUBLISHER}/releasepoints/us/pl/119/102/xml_uscAll@119-102.zip",
}
PRODUCERS = (
    "scripts/fetch_all.sh",
    "scripts/extract_annual.py",
    "scripts/extract_chapters.py",
    "scripts/extract_sections.py",
    "scripts/extract_subsections.py",
    "scripts/reproduce.sh",
)
EXPECTED_COUNTS = {
    "annualSectionRows": 1_572_225,
    "annualRangeRows": 49_960,
    "releasePointSectionRows": 59_364,
    "releasePointRangeRows": 1_751,
    "subsectionRows": 160_209,
    "chapterRows": 2_905,
}
EXPECTED_SAMPLE = {
    "40 USC 322 in 2012": {"verdict": "exists", "status": ["repealed"], "attestedAtEdition": False},
    "5 USC 552(a)": "exists",
    "10 USC chapter 55": True,
}


def _verify_file(repository_root: Path, relative: Path, expected: Mapping) -> dict:
    """Stream one exact file without loading an entire annual ZIP into memory."""

    path = repository_root / relative
    if not path.resolve().is_relative_to(repository_root) or not path.is_file():
        raise ValueError(f"missing RefSpec-owned U.S. Code oracle evidence: {relative}")
    with path.open("rb") as content:
        size = os.fstat(content.fileno()).st_size
        if size != expected["byteLength"]:
            raise ValueError(f"U.S. Code oracle evidence length drift: {relative}")
        observed = {
            "sha256": "sha256:" + hashlib.file_digest(content, "sha256").hexdigest(),
            "byteLength": size,
        }
    if observed != expected:
        raise ValueError(f"U.S. Code oracle evidence digest drift: {relative}")
    return observed


def declarations(repository_root: Path) -> tuple[dict, dict]:
    """Read the fixed generation-2 inventory for both archives and outputs."""

    manifest = (repository_root / MANIFEST).read_bytes()
    if "sha256:" + hashlib.sha256(manifest).hexdigest() != MANIFEST_DIGEST:
        raise ValueError("U.S. Code oracle generation-2 inventory digest drift")
    rows = list(csv.DictReader(manifest.decode("utf-8").splitlines(), delimiter="\t"))
    pins = {
        row["path"]: {"byteLength": int(row["bytes"]), "sha256": f"sha256:{row['sha256']}"}
        for row in rows
    }
    raw = {row["path"] for row in rows if row["kind"] == "source-zip (not committed)"}
    derived = {row["path"] for row in rows if row["kind"] == "derived"}
    if len(pins) != len(rows) or raw != ARCHIVE_URLS.keys() or derived != _ORACLE_PINS.keys():
        raise ValueError("U.S. Code oracle inventory differs from the declared 32 archives and six outputs")
    if any(pins[name]["sha256"] != digest for name, digest in _ORACLE_PINS.items()):
        raise ValueError("U.S. Code oracle reader pins differ from the historical generation")
    members = [
        {
            "name": name,
            "localPath": (ARCHIVES / name).as_posix(),
            "publisherUrl": url,
            "acquisition": "localArchive",
            "provenance": "publisherDownload",
            **pins[name],
        }
        for name, url in ARCHIVE_URLS.items()
    ]
    collection = {
        "name": COLLECTION,
        "kind": "sourceCollection",
        "localPath": ARCHIVES.as_posix(),
        "memberCount": len(members),
        "members": members,
        "provenance": "publisherCaptureCollection",
    }
    historical = {
        "method": "historicalRowEquivalence",
        "inventory": {"localPath": MANIFEST.as_posix(), "sha256": MANIFEST_DIGEST, "byteLength": len(manifest)},
        "record": {"localPath": (ARTIFACT / "README.md").as_posix(), **pins["README.md"]},
        "producers": {(ARTIFACT / name).as_posix(): pins[name] for name in PRODUCERS},
        "outputs": {(ARTIFACT / name).as_posix(): pins[name] for name in _ORACLE_PINS},
    }
    return collection, historical


def _archive_pins(collection: Mapping) -> dict:
    return {
        member["localPath"]: {key: member[key] for key in ("byteLength", "sha256")}
        for member in collection["members"]
    }


def verify_source_row(repository_root: Path, row: Mapping) -> dict:
    """Authenticate the retained inputs and the historical derivation evidence."""

    collection, historical = declarations(repository_root)
    if row.get("testInputs") != [collection] or row.get("historicalDerivation") != historical:
        raise ValueError("U.S. Code oracle source row differs from the verified generation-2 declarations")
    record = historical["record"]
    inventory = historical["inventory"]
    for item in (record, inventory):
        _verify_file(repository_root, Path(item["localPath"]), {k: item[k] for k in ("sha256", "byteLength")})
    for path, pin in historical["producers"].items():
        _verify_file(repository_root, Path(path), pin)
    return {
        location: _verify_file(repository_root, Path(location), pin)
        for location, pin in _archive_pins(collection).items()
    }


def qualify_reader(repository_root: Path, historical: Mapping) -> dict:
    """Load each pinned table through the production oracle and measure its output."""

    outputs = {path: _verify_file(repository_root, Path(path), pin) for path, pin in historical["outputs"].items()}
    oracle = UscSectionOracle.from_repository(repository_root)
    counts = {
        "annualSectionRows": sum(map(len, oracle.annual_sections.values())),
        "annualRangeRows": sum(map(len, oracle.annual_ranges.values())),
        "releasePointSectionRows": sum(map(len, oracle.release_point_sections.values())),
        "releasePointRangeRows": sum(map(len, oracle.release_point_ranges.values())),
        "subsectionRows": sum(map(len, oracle.subsections.values())),
        "chapterRows": len(oracle.chapters),
    }
    section = oracle.section_verdict(40, "322", 2012)
    sample = {
        "40 USC 322 in 2012": {
            "verdict": section.verdict, "status": list(section.status), "attestedAtEdition": section.attested_at_edition,
        },
        "5 USC 552(a)": oracle.subsection_verdict(5, "552", "a").verdict,
        "10 USC chapter 55": oracle.c7_chapter_as_section(10, "55"),
    }
    return {"outputs": outputs, "counts": counts, "sample": sample}


def receipt_failures(source_row: Mapping[str, Any], receipt: Mapping[str, Any]) -> tuple[str, ...]:
    """Require both current byte checks and an actual consumer of the pinned derivation."""

    prefix = f"{MODULE}: "
    if (source_row.get("auditRole"), source_row.get("sourceStatus")) != ("dataReader", "publisherBytes"):
        return (prefix + "publisher archive admission is incomplete",)
    proof = receipt.get("oracleHistoricalDerivation")
    history = source_row.get("historicalDerivation")
    collections = source_row.get("testInputs")
    if (
        not isinstance(proof, Mapping) or not isinstance(history, Mapping)
        or history.get("method") != "historicalRowEquivalence"
        or history.get("inventory", {}).get("sha256") != MANIFEST_DIGEST
        or not isinstance(collections, list) or len(collections) != 1
        or collections[0].get("name") != COLLECTION
    ):
        return (prefix + "missing generation-2 historical derivation evidence",)
    if proof.get("historicalRecord") != history["record"]:
        return (prefix + "historical row-equivalence evidence differs",)
    archives = _archive_pins(collections[0])
    if set(archives) != {(ARCHIVES / name).as_posix() for name in ARCHIVE_URLS} or proof.get("archives") != archives:
        return (prefix + "verified archive pins differ from the complete 32-file inventory",)
    expected_outputs = {(ARTIFACT / name).as_posix(): digest for name, digest in _ORACLE_PINS.items()}
    if {path: pin["sha256"] for path, pin in history["outputs"].items()} != expected_outputs:
        return (prefix + "historical output digests differ from the six runtime pins",)
    if proof.get("consumer") != {"outputs": history["outputs"], "counts": EXPECTED_COUNTS, "sample": EXPECTED_SAMPLE}:
        return (prefix + "current production oracle output differs from the six pinned tables",)
    return ()
