"""Publisher capture and replay pins for the Executive Order registry audit."""

from __future__ import annotations

import csv
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlencode

from refspec.registry.eo_roster import EO_ROSTER_ARTIFACT, NARA_EO_1939_CAPTURE

MODULE = "eo_roster.py"
COLLECTION = "eoRosterArchive"
ROSTER_ROWS = 6_147
ARTIFACT = Path(EO_ROSTER_ARTIFACT)
ROSTER = ARTIFACT / "derived/roster.csv"
OUTPUTS = (
    "fr-api-numbers.csv",
    "gap-numbers.csv",
    "nara-codification-index-numbers.csv",
    "nara-disposition-1939.csv",
    "nara-order-probe.csv",
    ROSTER.name,
)

INVESTIGATIONS = ARTIFACT.parent / "investigations-2026-08-24"
INV_EO = INVESTIGATIONS / "inv-eo"
INV_EO_GAP = INVESTIGATIONS / "inv-eo-gap"
MANIFEST = "MANIFEST-sha256.csv"
_NARA = "https://www.archives.gov/federal-register"
_PROBE = re.compile(r"eo-([0-9]{5})\.html")
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_LIVE_GAP_PAGES = ("1989-bush", "1990", "1991", "1992")
# Final HTTPS capture locations before the 200 responses in the retained
# wayback-1993-*.headers.txt transcripts. Each page still names NARA as publisher.
_ARCHIVED_GAP_PAGES = {
    "1993-bush": "20170523183719",
    "1993-clinton": "20170102022723",
}


def _manifest_pins(path: Path) -> dict[Path, dict[str, Any]]:
    """Read one archived inventory and refuse ambiguous paths or invalid pins."""

    pins = {}
    with path.open(encoding="utf-8", newline="") as handle:
        rows = csv.DictReader(handle)
        if rows.fieldnames != ["relative_path", "bytes", "sha256"]:
            raise ValueError(f"{path}: invalid EO archive manifest fields")
        for row in rows:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}: malformed EO archive manifest row")
            relative = Path(row["relative_path"])
            if relative.is_absolute() or ".." in relative.parts or str(relative) != row["relative_path"]:
                raise ValueError(f"{path}: unsafe EO archive path {row['relative_path']!r}")
            if relative in pins:
                raise ValueError(f"{path}: duplicate EO archive path {relative}")
            byte_length, digest = int(row["bytes"]), row["sha256"]
            if byte_length < 0 or not _HEX_SHA256.fullmatch(digest):
                raise ValueError(f"{path}: invalid EO archive pin for {relative}")
            pins[relative] = {"sha256": f"sha256:{digest}", "byteLength": byte_length}
    return pins


def _federal_register_url(page: int) -> str:
    """Reproduce the retained responses' previous- and next-page URLs."""

    fields = ("executive_order_number", "signing_date", "title", "president", "citation",
              "document_number", "publication_date", "html_url")
    params = [
        ("conditions[presidential_document_type]", "executive_order"),
        ("conditions[type]", "PRESDOCU"),
        *(("fields[]", field) for field in fields),
        ("format", "json"),
        ("order", "oldest"),
        ("page", str(page)),
        ("per_page", "1000"),
    ]
    if page == 2:
        params.append(("search_after_cursor", "WzE1NTQxNjMyMDAwMDAsIjIwMTktMDY1NDgiXQ"))
    return "https://www.federalregister.gov/api/v1/documents?" + urlencode(params)


def source_collection(repository_root: Path) -> dict[str, Any]:
    """List exactly the publisher bodies the maintained archival derivation parses."""

    members = []

    def add(
        root: Path,
        pins: dict[Path, dict[str, Any]],
        relative: Path,
        publisher_url: str,
        *,
        provenance: str = "publisherPageResponse",
        archive_url: str | None = None,
    ) -> None:
        pin = pins.get(relative)
        if pin is None or pin["byteLength"] == 0:
            raise ValueError(f"unmapped EO publisher input pin: {root / relative}")
        member = {
            "name": relative.name,
            "localPath": (root / relative).as_posix(),
            "publisherUrl": publisher_url,
            "acquisition": "localArchive",
            "provenance": provenance,
            **pin,
        }
        if archive_url is not None:
            member["archiveUrl"] = archive_url
        members.append(member)

    pins = _manifest_pins(repository_root / INV_EO / "derived" / MANIFEST)
    for page in range(1, 19):
        add(INV_EO, pins, Path(f"nara/eo-{page:02d}.html"), f"{_NARA}/codification/executive-orders-{page:02d}.html")
    probes = sorted(path for path in pins if path.parts[:2] == ("nara", "orders"))
    if len(probes) != 109:
        raise ValueError(f"EO archive expected 109 order detail probes, found {len(probes)}")
    for path in probes:
        if (match := _PROBE.fullmatch(path.name)) is None or path.parent != Path("nara/orders"):
            raise ValueError(f"unmapped EO order detail probe: {path}")
        add(INV_EO, pins, path, f"{_NARA}/codification/executive-order/{match[1]}.html")
    for page in (1, 2):
        add(
            INV_EO,
            pins,
            Path(f"fr-api/fr-executive-orders-page{page}.json"),
            _federal_register_url(page),
            provenance="publisherApiResponse",
        )

    gap_pins = _manifest_pins(repository_root / INV_EO_GAP / MANIFEST)
    for page in _LIVE_GAP_PAGES:
        add(INV_EO_GAP, gap_pins, Path(f"nara/eo-{page}.html"), f"{_NARA}/executive-orders/{page}.html")
    for page, snapshot in _ARCHIVED_GAP_PAGES.items():
        publisher_url = f"{_NARA}/executive-orders/{page}.html"
        add(
            INV_EO_GAP,
            gap_pins,
            Path(f"nara/wayback-{page}.html"),
            publisher_url,
            provenance="archivedPublisherPageResponse",
            archive_url=f"https://web.archive.org/web/{snapshot}id_/{publisher_url}",
        )

    pins = _manifest_pins(repository_root / ARTIFACT / MANIFEST)
    add(ARTIFACT, pins, Path("raw/nara-eo-1939.html"), NARA_EO_1939_CAPTURE.source_url)
    if len({member["name"] for member in members}) != len(members):
        raise ValueError("duplicate EO publisher collection member name")
    return {
        "name": COLLECTION,
        "kind": "sourceCollection",
        "localPath": ARTIFACT.parent.as_posix(),
        "memberCount": len(members),
        "members": sorted(members, key=lambda member: member["localPath"]),
        "provenance": "publisherCaptureCollection",
    }


def replay_outputs(repository_root: Path) -> dict[str, dict[str, Any]]:
    """Return the six expected derived file pins, separate from publisher inputs."""

    pins = _manifest_pins(repository_root / ARTIFACT / MANIFEST)
    outputs = {path.name: pin for path, pin in pins.items() if path.parent == Path("derived")}
    if outputs.keys() != set(OUTPUTS) or any(pin["byteLength"] == 0 for pin in outputs.values()):
        raise ValueError("EO archive must pin all six named replay outputs")
    return {name: outputs[name] for name in OUTPUTS}


def fingerprint(payload: bytes) -> dict[str, int | str]:
    """Measure the bytes returned to the parser."""
    return {"sha256": f"sha256:{hashlib.sha256(payload).hexdigest()}", "byteLength": len(payload)}


def replay_archive(repository_root: Path, scratch: Path) -> tuple[dict, bytes]:
    """Run the archived six-output derivation on the exact admitted raw files."""
    if scratch.resolve().is_relative_to((repository_root / ARTIFACT.parent).resolve()):
        raise ValueError("EO replay outputs must stay outside the evidence archive")
    expected = {
        member["localPath"]: {key: member[key] for key in ("sha256", "byteLength")}
        for member in source_collection(repository_root)["members"]
    }
    script_path = repository_root / ARTIFACT / "derive_roster.py"
    script_pin = _manifest_pins(repository_root / ARTIFACT / MANIFEST).get(Path(script_path.name))
    if script_path.resolve() != script_path:
        raise ValueError("EO replay script must be the retained archive file")
    script = script_path.read_bytes()
    if fingerprint(script) != script_pin:
        raise ValueError("EO replay script drifted from its archive pin")
    # Execute the verified buffer directly, without a path re-open or an archive cache write.
    replay = ModuleType("_refspec_eo_derivation")
    replay.__file__ = str(script_path)
    exec(compile(script, script_path, "exec"), vars(replay))
    observed: dict[str, dict] = {}
    read_archived = replay.verified_bytes
    read_capture = replay.verified_capture

    def observed_read(path: Path, read, *args) -> bytes:
        relative = path.relative_to(repository_root).as_posix()
        if relative not in expected or path.resolve() != path:
            raise ValueError(f"unmapped EO replay input: {relative}")
        if relative in observed:
            raise ValueError(f"EO replay read the same source twice: {relative}")
        payload = read(*args)
        measured = fingerprint(payload)
        if measured != expected[relative]:
            raise ValueError(f"EO replay input drifted: {relative}")
        observed[relative] = measured
        return payload

    replay.verified_bytes = lambda root, relative: observed_read(root / relative, read_archived, root, relative)
    replay.verified_capture = lambda name: observed_read(replay.RAW_DIR / name, read_capture, name)
    derived = replay.derive()
    if missing := sorted(expected.keys() - observed.keys()):
        raise ValueError(f"EO replay did not read every admitted source: {missing}")

    scratch.mkdir()
    replay.OUT_DIR = scratch
    replay.write_outputs(derived, replay.merge_roster(derived))
    expected_outputs = replay_outputs(repository_root)
    if {path.name for path in scratch.iterdir()} != expected_outputs.keys():
        raise ValueError("EO replay output inventory differs from the six archived outputs")
    outputs = {}
    for name, pin in expected_outputs.items():
        payload = (scratch / name).read_bytes()
        outputs[name] = fingerprint(payload)
        if outputs[name] != pin:
            raise ValueError(f"EO replay output drifted: {name}")
        if name == ROSTER.name:
            roster = payload
        elif payload != (repository_root / ARTIFACT / "derived" / name).read_bytes():
            raise ValueError(f"EO replay output differs from the retained archive: {name}")
    return {"sourceReads": observed, "outputs": outputs}, roster


def verify_source_row(repository_root: Path, row: Mapping) -> None:
    """Match the audit declaration to the retained archive before resolving inputs."""
    if row.get("testInputs") != [source_collection(repository_root)]:
        raise ValueError("EO source declaration differs from the retained publisher inventory")
    if row.get("derivedReplay") != replay_outputs(repository_root):
        raise ValueError("EO replay declaration differs from the retained output pins")


def receipt_failures(source_row: Mapping, receipt: Mapping) -> tuple[str, ...]:
    """Require one replay with the full raw inventory and the canonical reader load."""
    prefix = f"{MODULE}: "
    if source_row["auditRole"] != "dataReader" or source_row["sourceStatus"] != "publisherBytes":
        return (prefix + "real-data admission requires the archived publisher inputs and derived replay",)
    proof = receipt.get("eoRosterReplay")
    if not isinstance(proof, Mapping):
        return (prefix + "current execution has no raw replay and reader-load proof",)
    collections = source_row.get("testInputs", ())
    if (
        not isinstance(collections, list)
        or len(collections) != 1
        or not isinstance(collections[0], Mapping)
        or collections[0].get("kind") != "sourceCollection"
        or collections[0].get("name") != COLLECTION
    ):
        return (prefix + "source manifest does not declare the EO archive collection",)
    members = collections[0].get("members")
    if not isinstance(members, list) or any(
        not isinstance(member, Mapping)
        or not isinstance(member.get("localPath"), str)
        or not isinstance(member.get("sha256"), str)
        or type(member.get("byteLength")) is not int
        for member in members
    ):
        return (prefix + "source manifest has invalid EO archive members",)
    expected = {
        member["localPath"]: {key: member[key] for key in ("sha256", "byteLength")}
        for member in members
    }
    if len(expected) != len(members) or len(expected) != collections[0].get("memberCount"):
        return (prefix + "source manifest has an ambiguous EO archive inventory",)
    if proof.get("sourceReads") != expected:
        return (prefix + "replay raw reads differ from the declared source paths and pins",)
    outputs = source_row.get("derivedReplay")
    if (
        not isinstance(outputs, Mapping) or set(outputs) != set(OUTPUTS)
        or not all(isinstance(pin, Mapping) for pin in outputs.values())
        or proof.get("outputs") != outputs
    ):
        return (prefix + "replay bytes differ from the six pinned derived outputs",)
    loaded = {"localPath": ROSTER.as_posix(), **outputs[ROSTER.name]}
    if proof.get("readerRead") != loaded:
        return (prefix + "runtime did not load the replay-matched canonical roster",)
    if (
        type(proof.get("verdictRows")) is not int or proof["verdictRows"] != ROSTER_ROWS
        or not any(call.get("function") == "EoRosterOracle.verdict" for call in receipt["executions"])
    ):
        return (prefix + "replay proof has no measured runtime roster verdicts",)
    return ()
