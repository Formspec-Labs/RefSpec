#!/usr/bin/env python3
"""Build a local, content-addressed release directory and its R2 latest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path
from typing import Any

from refspec.atlas.parquet_view import MANIFEST_FILE, read_pinned_agency_registry_manifest
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
from refspec.atlas.vocabulary_pack_build import US_CIVIC_CORE_PROFILE, _normalize_digest, _reject_symlink_path
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from refspec.seal import (
    PAYLOAD_KEYS_V3_BASE,
    PAYLOAD_KEYS_V3_WITH_SIDECAR,
    SEAL_FORMAT_V3,
    SEAL_KEYS,
    SEAL_TYPE,
    _canonical_bytes,
    _read_json_object,
    _verify_payload_signature,
)

ROOT = Path(__file__).resolve().parents[1]
SIGNERS = ROOT / "docs/seal-allowed-signers"
SIGNERS_SHA256 = "sha256:86f66ef5dc1d2c0d2b34898bc82086e155e2311a543a41d2c0d8a9a2bc807725"
_LOCAL_PATH = re.compile(
    r"""file://|/(?:Users|tmp|private)/|(?:^|[\s"'=:(])(?:[A-Z]:[\\/]|\\\\|/(?!/))""", re.IGNORECASE
)


class ReleaseBundleError(ValueError):
    """An artifact did not satisfy the release's pins or portability checks."""


def assert_portable_metadata(value: Any) -> None:
    """Refuse host paths in keys and values, including strings nested in JSON metadata."""

    if isinstance(value, dict):
        for key, child in value.items():
            assert_portable_metadata(key)
            assert_portable_metadata(child)
    elif isinstance(value, list):
        for child in value:
            assert_portable_metadata(child)
    elif isinstance(value, str) and _LOCAL_PATH.search(value):
        raise ReleaseBundleError("release metadata contains an absolute local path")


def _pinned_member(source: Path, digest: str, target: Path | None = None) -> int:
    """Read a regular file without following links; optionally copy those exact bytes."""

    _reject_symlink_path(source, error_code="invalid_release", label="release member")
    digest = _normalize_digest(digest)
    hasher = hashlib.sha256()
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ReleaseBundleError("release member is not a regular file")
        sink = None
        try:
            if target is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                sink = target.open("xb")
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
                if sink:
                    sink.write(chunk)
        finally:
            if sink:
                sink.close()
        after = os.fstat(stream.fileno())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ReleaseBundleError("release member changed while being read")
    if "sha256:" + hasher.hexdigest() != digest:
        raise ReleaseBundleError("release member SHA-256 differs from the pin")
    return before.st_size


def _verify_seal(seal_file: Path, signers: Path, pack: str, sidecar: str | None, source: str) -> None:
    """A distribution seal is optional, but if present it must actually bind this pack."""

    seal = _read_json_object(seal_file, "distribution seal")
    assert_portable_metadata(seal)
    payload = seal.get("payload")
    if (
        set(seal) != SEAL_KEYS or seal["type"] != SEAL_TYPE or not isinstance(payload, dict)
        or set(payload) != (PAYLOAD_KEYS_V3_WITH_SIDECAR if sidecar else PAYLOAD_KEYS_V3_BASE)
        or payload.get("sealFormat") != SEAL_FORMAT_V3 or payload.get("vocabularyPackSha256") != pack
        or payload.get("semanticSidecarSha256") != sidecar or payload.get("parquetViewManifestSha256") != source
        or not all(isinstance(seal[key], str) and seal[key] for key in ("signature", "signerIdentity"))
    ):
        raise ReleaseBundleError("distribution seal does not bind these release artifacts")
    _verify_payload_signature(_canonical_bytes(payload, "seal payload"), seal["signature"], seal["signerIdentity"], signers)


def build_release_bundle(
    output: Path,
    *,
    pack: Path,
    pack_digest: str,
    agency_view: Path,
    agency_digest: str,
    sidecar: Path | None = None,
    sidecar_digest: str | None = None,
    seal: Path | None = None,
    seal_digest: str | None = None,
    allowed_signers: Path = SIGNERS,
    signers_digest: str = SIGNERS_SHA256,
) -> dict[str, Any]:
    if bool(sidecar) != bool(sidecar_digest) or bool(seal) != bool(seal_digest):
        raise ReleaseBundleError("each optional artifact requires its SHA-256 pin")
    _reject_symlink_path(output, error_code="invalid_release", label="bundle output")
    _reject_symlink_path(agency_view, error_code="invalid_release", label="agency view")
    view, _ = read_pinned_agency_registry_manifest(agency_view, expected_manifest_digest=agency_digest)
    if view["schemaVersion"] != "1.5":
        raise ReleaseBundleError("release requires Agency Registry View 1.5")
    assert_portable_metadata(view)

    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    release_root = output / "releases"
    _reject_symlink_path(release_root, error_code="invalid_release", label="bundle releases directory")
    release_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=output) as temp:
        stage = Path(temp)
        files: dict[str, dict] = {}

        def add(relative: str, source: Path, digest: str) -> dict:
            digest = _normalize_digest(digest)
            size = _pinned_member(source, digest, stage / relative)
            descriptor = {"path": relative, "sha256": digest, "byteLength": size}
            files[relative] = descriptor
            return descriptor

        view_file = f"agency-registry-view/{MANIFEST_FILE}"
        agency_member = add(view_file, agency_view / MANIFEST_FILE, agency_digest)
        for member in view["members"]:
            path = member["path"]
            add(f"agency-registry-view/{path}", agency_view / path, member["sha256"])
        pack_member = add("vocabulary-pack.sqlite", pack, pack_digest)
        signers_member = add("seal-allowed-signers", allowed_signers, signers_digest)
        assert_portable_metadata((stage / signers_member["path"]).read_text())
        staged_pack = stage / pack_member["path"]
        with closing(sqlite3.connect(staged_pack.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
            meta = dict(con.execute("SELECT key, value FROM pack_meta"))
        assert_portable_metadata(meta)
        if (
            meta.get("pack_profile") != US_CIVIC_CORE_PROFILE
            or json.loads(meta.get("supplemental_sha256_json", "{}")).get("agencyRegistryView") != agency_member["sha256"]
        ):
            raise ReleaseBundleError("pack was not compiled as us-civic-core with this agency registry view")
        with AtlasVocabularyPack.open(staged_pack) as reader:
            source_digest = reader.manifest_digest
        sidecar_pin = None
        if sidecar is not None and sidecar_digest is not None:
            from refspec.atlas.vocabulary_vectors import AtlasSemanticSidecar

            member = add("vocabulary-pack.vpack", sidecar, sidecar_digest)
            sidecar_pin = member["sha256"]
            with (AtlasSemanticSidecar.open(stage / member["path"], trusted_sidecar_digest=sidecar_pin) as index,
                  AtlasVocabularyPack.open(staged_pack, semantic_index=index)):
                assert_portable_metadata(index._header)
        if seal is not None and seal_digest is not None:
            member = add("distribution-seal.json", seal, seal_digest)
            _verify_seal(stage / member["path"], stage / signers_member["path"], pack_member["sha256"], sidecar_pin, source_digest)

        release = {
            "recordType": "RefSpecReleaseBundle",
            "releaseVersion": version,
            "packProfile": US_CIVIC_CORE_PROFILE,
            "agencyRegistrySchemaVersion": view["schemaVersion"],
            "members": [files[key] for key in sorted(files)],
        }
        assert_portable_metadata(release)
        payload = canonical_json_bytes(release)
        digest = sha256_digest(payload)
        object_path = "releases/" + digest.removeprefix("sha256:")
        pointer = {**release, "releasePath": object_path, "releaseManifestSha256": digest}
        assert_portable_metadata(pointer)
        release_file = stage / "release.json"
        release_file.write_bytes(payload)
        final = output / object_path
        if final.exists() or final.is_symlink():
            _reject_symlink_path(final, error_code="invalid_release", label="existing release")
            if {path.relative_to(final).as_posix() for path in final.rglob("*") if not path.is_dir() or path.is_symlink()} != {
                *files, "release.json",
            }:
                raise ReleaseBundleError("existing content-addressed release membership differs")
            for relative, descriptor in files.items():
                _pinned_member(final / relative, descriptor["sha256"])
            _pinned_member(final / "release.json", digest)
        else:
            stage.rename(final)

    with tempfile.NamedTemporaryFile(prefix=".latest-", dir=output, delete=False) as stream:
        staged_latest = Path(stream.name)
        try:
            stream.write(canonical_json_bytes(pointer))
            stream.close()
            staged_latest.replace(output / "latest.json")
        finally:
            staged_latest.unlink(missing_ok=True)
    return pointer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--pack-digest", required=True)
    parser.add_argument("--agency-registry-view", type=Path, required=True)
    parser.add_argument("--agency-registry-manifest-digest", required=True)
    parser.add_argument("--vpack", type=Path)
    parser.add_argument("--vpack-digest")
    parser.add_argument("--distribution-seal", type=Path)
    parser.add_argument("--distribution-seal-digest")
    parser.add_argument("--allowed-signers", type=Path, default=SIGNERS)
    parser.add_argument("--allowed-signers-digest", default=SIGNERS_SHA256)
    args = parser.parse_args()
    pointer = build_release_bundle(
        args.output, pack=args.pack, pack_digest=args.pack_digest, agency_view=args.agency_registry_view,
        agency_digest=args.agency_registry_manifest_digest, sidecar=args.vpack, sidecar_digest=args.vpack_digest,
        seal=args.distribution_seal, seal_digest=args.distribution_seal_digest,
        allowed_signers=args.allowed_signers, signers_digest=args.allowed_signers_digest,
    )
    print(json.dumps(pointer, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
