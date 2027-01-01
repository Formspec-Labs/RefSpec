"""Packaged property definitions shared by downstream catalogs."""

from __future__ import annotations

import json
import os
import re
import stat
from atexit import register
from collections.abc import Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from errno import ELOOP, ENOTDIR
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any
from uuid import uuid4

_DEFINITION_STEM_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# Keep materialized resources alive as long as the exported Paths can be used.
_resources = ExitStack()
register(_resources.close)
SPICYENTITIES_ROOT: Path = _resources.enter_context(
    as_file(files("refspec").joinpath("resources", "spicyentities"))
)
DEFINITIONS_DIR: Path = SPICYENTITIES_ROOT / "definitions"

EXPECTED_DEFINITION_NAMES: tuple[str, ...] = (
    "ballotpedia-title",
    "bill-id",
    "bioguide-id",
    "bioguide-previous-id",
    "bonica-rid",
    "cd-118",
    "cd-119",
    "cd-120",
    "census-cog-id",
    "cfr-reference",
    "cgac",
    "cms-ccn",
    "cms-pac-id",
    "congressional-institution-id",
    "county-fips-2020",
    "county-fips-2022",
    "courtlistener-cluster-id",
    "courtlistener-court-id",
    "courtlistener-docket-id",
    "courtlistener-person-id",
    "cspan-id",
    "ct-town-fips",
    "ct-witness-appearance-key",
    "dotgov-domain",
    "ein",
    "epa-fifra-reg-no",
    "epa-frs-id",
    "epa-frs-registry-id",
    "epa-ghgrp-id",
    "epa-npdes-id",
    "epa-orispl",
    "epa-pwsid",
    "epa-sems-site-id",
    "epa-tri-facility-id",
    "fara-reg-id",
    "fcc-frn",
    "fdic-cert",
    "fec-candidate-id",
    "fec-committee-id",
    "federal-hierarchy-org-id",
    "federal-register-document-number",
    "fjc-court-id",
    "fjc-nid",
    "fpds-agency-code",
    "frec",
    "fsis-est-number",
    "gleif-ra-entity-id",
    "google-entity-id",
    "gov-unit-id",
    "govinfo-package-id",
    "govtrack-id",
    "house-committee-code",
    "house-event-id",
    "house-history-id",
    "icpsr-id",
    "ipeds-unitid",
    "iso-bic",
    "iso-mic",
    "lcnaf-id",
    "lda-client-id",
    "lda-lobbyist-id",
    "lda-registrant-id",
    "lei",
    "lis-id",
    "maplight-id",
    "nass-ak-ag-area",
    "nass-pr-ag-region",
    "nlrb-case-number",
    "npi",
    "ocd-division-id",
    "ocd-organization-id",
    "ocd-person-id",
    "ofac-uid",
    "oflc-case-number",
    "olms-file-number",
    "omb-agency-bureau-code",
    "omb-agency-code",
    "opeid",
    "opensecrets-id",
    "org-id",
    "osha-activity-nr",
    "pacer-pcl-court-id",
    "person-id",
    "pictorial-id",
    "publisher-date-text",
    "regulations-gov-agency-code",
    "regulations-gov-comment-id",
    "regulations-gov-docket-id",
    "regulations-gov-document-id",
    "rin",
    "roll-call-id",
    "ror-id",
    "rulemaking-id",
    "sam-exclusion-id",
    "scdb-justice-id",
    "sec-adv-file-number",
    "sec-cik",
    "sec-crd-number",
    "sec-series-id",
    "senate-nomination-id",
    "sldl",
    "sldu",
    "state-abbr",
    "state-charter-id",
    "state-fips",
    "thomas-committee-id",
    "thomas-id",
    "treasury-agency-code",
    "uei",
    "usda-ams-lmr-slug",
    "usda-fas-commodity-code",
    "usda-fsa-program-code",
    "usda-nrcs-practice-code",
    "usda-rma-plan-code",
    "votesmart-id",
    "whd-case-id",
    "wikidata-qid",
    "wikipedia-title",
    "zcta5",
)


def normalize_definition_name(name: str) -> str:
    """Normalize `<name>` or `<name>.json` into a validated definition stem."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Definition name must be a non-empty string")
    stem = name.strip().removesuffix(".json")
    if not _DEFINITION_STEM_RE.fullmatch(stem):
        raise ValueError(f"Expected a lowercase definition name, got {name!r}")
    return stem


def definition_path(name: str, *, definitions_dir: Path | str = DEFINITIONS_DIR) -> Path:
    """Return the resolved path to `<name>.json` inside `DEFINITIONS_DIR`."""
    stem = normalize_definition_name(name)
    root = Path(definitions_dir).resolve()
    candidate = (root / f"{stem}.json").resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise FileNotFoundError(f"Unknown shared definition {stem!r} under {root}")
    return candidate


def list_definitions(*, definitions_dir: Path | str = DEFINITIONS_DIR) -> tuple[str, ...]:
    """Return sorted stems of all shared `.json` definitions in `DEFINITIONS_DIR`."""
    root = Path(definitions_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Definitions directory does not exist: {root}")
    return tuple(sorted(path.stem for path in root.glob("*.json") if path.is_file()))


def load_definition(name: str, *, definitions_dir: Path | str = DEFINITIONS_DIR) -> dict[str, Any]:
    """Load one canonical shared ODCS property definition by stem or filename."""
    path = definition_path(name, definitions_dir=definitions_dir)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Definition {path} must be a JSON object")
    return payload


def load_all_definitions(*, definitions_dir: Path | str = DEFINITIONS_DIR) -> dict[str, dict[str, Any]]:
    """Load all canonical shared definitions keyed by sorted definition stem."""
    return {
        name: load_definition(name, definitions_dir=definitions_dir)
        for name in list_definitions(definitions_dir=definitions_dir)
    }


def definition_concept_urn(definition: dict[str, Any]) -> str | None:
    """Extract the `urn:ddk:...` concept URN declared on a shared definition."""
    for entry in definition.get("customProperties", ()):
        if isinstance(entry, dict) and entry.get("vendor") == "ddk" and entry.get("property") == "concept":
            val = entry.get("value")
            if isinstance(val, str):
                return val
    return None


@contextmanager
def _open_sync_directory(dest: Path, *, create: bool) -> Iterator[int | None]:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root, *parts = dest.parts
    fd = os.open(root, flags)
    try:
        for part in parts:
            try:
                try:
                    child = os.open(part, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        yield None
                        return
                    with suppress(FileExistsError):
                        os.mkdir(part, dir_fd=fd)
                    child = os.open(part, flags, dir_fd=fd)
            except OSError as exc:
                if exc.errno in {ELOOP, ENOTDIR}:
                    raise ValueError(f"Destination crosses a symlink or non-directory: {dest}") from exc
                raise
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _check_regular_destination(directory: int, name: str) -> None:
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Destination is a symlink or non-regular file: {name}")


def _replace_file(directory: int, name: str, body: bytes) -> None:
    _check_regular_destination(directory, name)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        pass
    else:
        with os.fdopen(fd, "rb") as existing:
            if not stat.S_ISREG(os.fstat(existing.fileno()).st_mode):
                raise ValueError(f"Destination is a non-regular file: {name}")
            if existing.read(len(body) + 1) == body:
                return
    temp = f".refspec-{uuid4().hex}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=directory)


def _write_tree(root: Path, outputs: Mapping[str, bytes], *, prune_json: bool) -> None:
    """Check the complete destination tree before making any changes."""
    if ".." in root.parts:
        raise ValueError(f"Destination must use a path without parent traversal: {root}")
    # Keep the same directory descriptor for preflight, replacement, and pruning.
    with ExitStack() as stack:
        directory = stack.enter_context(_open_sync_directory(root, create=False))
        if directory is None:
            directory = stack.enter_context(_open_sync_directory(root, create=True))
        assert directory is not None
        stale = sorted(
            name for name in os.listdir(directory) if name.endswith(".json") and name not in outputs
        ) if prune_json else []
        for name in (*outputs, *stale):
            _check_regular_destination(directory, name)
        for name, body in outputs.items():
            _replace_file(directory, name, body)
        for name in stale:
            _check_regular_destination(directory, name)
            with suppress(FileNotFoundError):
                os.unlink(name, dir_fd=directory)


def sync_definitions_to(
    target_dir: Path | str,
    *,
    names: Iterable[str] | None = None,
    prune_extra: bool = False,
    definitions_dir: Path | str = DEFINITIONS_DIR,
) -> tuple[Path, ...]:
    """Copy the selected definitions atomically per file and optionally prune other JSON files."""
    dest = Path(target_dir).absolute()
    selected = (
        sorted({normalize_definition_name(name) for name in names})
        if names is not None
        else list_definitions(definitions_dir=definitions_dir)
    )
    outputs = {
        f"{stem}.json": definition_path(stem, definitions_dir=definitions_dir).read_bytes()
        for stem in selected
    }
    _write_tree(dest, outputs, prune_json=prune_extra)
    return tuple(dest / name for name in outputs)
