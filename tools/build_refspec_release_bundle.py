#!/usr/bin/env python3
"""Build a local, content-addressed release directory and its R2 latest.json."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path
from typing import Any

from refspec.atlas.parquet_view import MANIFEST_FILE, read_pinned_agency_registry_manifest
from refspec.atlas.us_civic_pack import US_CIVIC_AGENCY_VIEW_VERSION
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
from refspec.atlas.vocabulary_pack_build import US_CIVIC_CORE_PROFILE, _normalize_digest, _reject_symlink_path
from refspec.input_pin import snapshot_regular_file
from refspec.registry.infrastructure.artifact_serialization import canonical_json_bytes, sha256_digest
from refspec.release_model import reject_duplicate_keys, reject_nonfinite_constant

ROOT = Path(__file__).resolve().parents[1]
SIGNERS = ROOT / "docs/seal-allowed-signers"
SIGNERS_SHA256 = "sha256:86f66ef5dc1d2c0d2b34898bc82086e155e2311a543a41d2c0d8a9a2bc807725"
# Stop at prose delimiters, except for brackets around an IPv6 host.
_LOCAL_PATH = re.compile(
    r"""https?://(?:\[[a-f0-9:.]+\][^\s<>"'()\[\]]*|[^\s<>"'()\[\]]+)"""
    r"""|urn:(?:\[[a-f0-9:.]+\]|[^\s<>"'()\[\]{},;])+"""
    r"""|(?P<local>file://|(?<![\w./\\~%+-])(?:\.{3,})?(?:[A-Z]:[\\/]|\\\\|/))""",
    re.IGNORECASE,
)
_PACK_JSON_TYPES = {
    "schemes_json": list, "languages_json": list, "supplemental_sha256_json": dict, "scheme_labels_json": dict,
}


class ReleaseBundleError(ValueError):
    """An artifact did not satisfy the release's pins or portability checks."""


def assert_portable_metadata(value: Any) -> None:
    """Refuse host paths in keys and values, including strings nested in JSON metadata."""

    if isinstance(value, dict):
        for key, child in value.items():
            assert_portable_metadata(key)
            assert_portable_metadata(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            assert_portable_metadata(child)
    elif isinstance(value, str):
        if value.lstrip().startswith(('"', "{", "[")):
            try:
                decoded = json.loads(value, object_pairs_hook=list)
            except ValueError:
                pass  # Ordinary text may start with a JSON delimiter.
            else:
                assert_portable_metadata(decoded)
                return
        if any(match.lastgroup == "local" for match in _LOCAL_PATH.finditer(value.replace(r"\/", "/"))):
            raise ReleaseBundleError("release metadata contains an absolute local path")


def _decode_pack_metadata(rows: dict[str, str]) -> dict[str, Any]:
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in rows.items()):
        raise ReleaseBundleError("pack metadata keys and values must be text")
    metadata: dict[str, Any] = dict(rows)
    for key, expected_type in _PACK_JSON_TYPES.items():
        if key not in rows:
            continue
        try:
            value = json.loads(
                rows[key], object_pairs_hook=reject_duplicate_keys, parse_constant=reject_nonfinite_constant,
            )
        except (TypeError, ValueError, RecursionError) as error:
            raise ReleaseBundleError(f"pack metadata {key} is not valid JSON") from error
        if not isinstance(value, expected_type):
            raise ReleaseBundleError(f"pack metadata {key} must be a JSON {expected_type.__name__}")
        metadata[key] = value
    assert_portable_metadata(metadata)
    return metadata


def _pinned_member(source: Path, digest: str, target: Path | None = None) -> int:
    """Read a regular file without following links; optionally copy those exact bytes."""

    _reject_symlink_path(source, error_code="invalid_release", label="release member")
    digest = _normalize_digest(digest)
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
    try:
        _, size, _ = snapshot_regular_file(source, target, expected_sha256=digest, logical_path="release member")
    except (OSError, ValueError) as error:
        raise ReleaseBundleError(str(error)) from error
    return size


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_nonfinite_constant,
        )
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ReleaseBundleError("sidecar evaluation receipt must be a valid JSON object") from error
    if not isinstance(value, dict):
        raise ReleaseBundleError("sidecar evaluation receipt must be a valid JSON object")
    return value


def _verify_sidecar_eval(path: Path, pack_digest: str, sidecar_digest: str) -> None:
    receipt = _read_json_object(path)
    assert_portable_metadata(receipt)
    paired = receipt.get("paired")
    if not isinstance(paired, dict) or paired.get("verdict") != "KEEP" or receipt.get("gates_passed") is not True:
        raise ReleaseBundleError("sidecar evaluation receipt must show KEEP and passing gates")
    if receipt.get("pack_sha256") != pack_digest or receipt.get("sidecar_sha256") != sidecar_digest:
        raise ReleaseBundleError("sidecar evaluation receipt does not bind this pack and sidecar")


def build_release_bundle(
    output: Path,
    *,
    pack: Path,
    pack_digest: str,
    agency_view: Path,
    agency_digest: str,
    sidecar: Path | None = None,
    sidecar_digest: str | None = None,
    sidecar_eval_receipt: Path | None = None,
    sidecar_eval_receipt_digest: str | None = None,
    allowed_signers: Path = SIGNERS,
    signers_digest: str = SIGNERS_SHA256,
) -> dict[str, Any]:
    if bool(sidecar) != bool(sidecar_digest):
        raise ReleaseBundleError("each optional artifact requires its SHA-256 pin")
    if bool(sidecar) != bool(sidecar_eval_receipt) or bool(sidecar) != bool(sidecar_eval_receipt_digest):
        raise ReleaseBundleError("a sidecar requires a pinned evaluation receipt; omit both for a lexical-only release")
    output = output.absolute()
    _reject_symlink_path(output, error_code="invalid_release", label="bundle output")
    _reject_symlink_path(agency_view, error_code="invalid_release", label="agency view")
    normalized_agency_digest = _normalize_digest(agency_digest)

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

        # Authenticate and copy agency-registry-view in a single pass.
        staged_agency_view = stage / "agency-registry-view"
        view, _ = read_pinned_agency_registry_manifest(
            agency_view,
            expected_manifest_digest=normalized_agency_digest,
            copy_to=staged_agency_view,
        )
        if view["schemaVersion"] != US_CIVIC_AGENCY_VIEW_VERSION:
            raise ReleaseBundleError(f"release requires Agency Registry View {US_CIVIC_AGENCY_VIEW_VERSION}")
        assert_portable_metadata(view)
        view_file = f"agency-registry-view/{MANIFEST_FILE}"
        agency_member = {
            "path": view_file,
            "sha256": normalized_agency_digest,
            "byteLength": (staged_agency_view / MANIFEST_FILE).stat().st_size,
        }
        files[view_file] = agency_member
        for member in view["members"]:
            relative = f"agency-registry-view/{member['path']}"
            files[relative] = {
                "path": relative,
                "sha256": member["sha256"],
                "byteLength": member["byteLength"],
            }
        pack_member = add("vocabulary-pack.sqlite", pack, pack_digest)
        signers_member = add("seal-allowed-signers", allowed_signers, signers_digest)
        assert_portable_metadata((stage / signers_member["path"]).read_text())
        staged_pack = stage / pack_member["path"]
        with closing(sqlite3.connect(staged_pack.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
            meta = _decode_pack_metadata(dict(con.execute("SELECT key, value FROM pack_meta")))
        if (
            meta.get("pack_profile") != US_CIVIC_CORE_PROFILE
            or meta.get("supplemental_sha256_json", {}).get("agencyRegistryView") != agency_member["sha256"]
        ):
            raise ReleaseBundleError("pack was not compiled as us-civic-core with this agency registry view")
        with AtlasVocabularyPack.open(staged_pack):
            pass
        if sidecar is not None and sidecar_digest is not None and sidecar_eval_receipt is not None and sidecar_eval_receipt_digest:
            from refspec.atlas.vocabulary_vectors import AtlasSemanticSidecar

            eval_member = add("vpack-eval-receipt.json", sidecar_eval_receipt, sidecar_eval_receipt_digest)
            _verify_sidecar_eval(stage / eval_member["path"], pack_member["sha256"], _normalize_digest(sidecar_digest))
            member = add("vocabulary-pack.vpack", sidecar, sidecar_digest)
            # `add()` already copied and verified the exact SHA-256 of the staged
            # `.vpack` in this private staging directory; open without re-hashing.
            with (AtlasSemanticSidecar.open(stage / member["path"]) as index,
                  AtlasVocabularyPack.open(staged_pack, semantic_index=index)):
                assert_portable_metadata(index._header)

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
    parser.add_argument("--vpack-eval-receipt", type=Path)
    parser.add_argument("--vpack-eval-receipt-digest")
    parser.add_argument("--allowed-signers", type=Path, default=SIGNERS)
    parser.add_argument("--allowed-signers-digest", default=SIGNERS_SHA256)
    args = parser.parse_args()
    pointer = build_release_bundle(
        args.output, pack=args.pack, pack_digest=args.pack_digest, agency_view=args.agency_registry_view,
        agency_digest=args.agency_registry_manifest_digest, sidecar=args.vpack, sidecar_digest=args.vpack_digest,
        sidecar_eval_receipt=args.vpack_eval_receipt, sidecar_eval_receipt_digest=args.vpack_eval_receipt_digest,
        allowed_signers=args.allowed_signers, signers_digest=args.allowed_signers_digest,
    )
    print(json.dumps(pointer, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
