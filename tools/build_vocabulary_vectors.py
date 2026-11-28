#!/usr/bin/env python3
"""Compile an Atlas .vpack using an OpenAI-compatible loopback embedding server."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from refspec.atlas.local_embeddings import EG2_MODEL, LocalEmbeddingEncoder, document_prompt
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
from refspec.atlas.vocabulary_pack_build import _normalize_digest, _reject_symlink_path
from refspec.atlas.vocabulary_vectors import SemanticSidecarManifest, build_semantic_sidecar_from_arrays
from refspec.input_pin import snapshot_regular_file


def _guard_output(pack_path: Path, output: Path, *source_identities: tuple[int, int]) -> Path:
    destination = output.resolve()
    overlaps = destination == pack_path.resolve()
    if not overlaps:
        try:
            metadata = destination.lstat()
            overlaps = (
                (metadata.st_dev, metadata.st_ino) in source_identities or os.path.samefile(pack_path, destination)
            )
        except FileNotFoundError:
            pass  # An input or output may have moved; the captured identities still apply.
    if overlaps:
        raise ValueError("vector output must not overwrite the vocabulary pack")
    _reject_symlink_path(output, error_code="invalid_sidecar", label="semantic sidecar output")
    return destination


def build_vectors(
    pack_path: Path,
    output: Path,
    *,
    pack_digest: str,
    encoder_url: str,
    model_id: str = EG2_MODEL,
    dimensions: int = 768,
    batch_size: int = 16,
    timeout: float = 60,
) -> SemanticSidecarManifest:
    if not 1 <= batch_size <= 128:
        raise ValueError("batch size must be 1–128")
    _reject_symlink_path(pack_path, error_code="invalid_pack", label="vocabulary pack path")
    try:
        original = pack_path.stat(follow_symlinks=False)
    except OSError as error:
        raise ValueError("pinned input is missing or unsafe: vocabulary pack") from error
    original_identity = original.st_dev, original.st_ino
    _guard_output(pack_path, output, original_identity)
    with tempfile.TemporaryDirectory(prefix="refspec-vectors-") as temp:
        snapshot = Path(temp).resolve() / "pack.sqlite"
        digest, _, verified_identity = snapshot_regular_file(
            pack_path, snapshot, expected_sha256=_normalize_digest(pack_digest), logical_path="vocabulary pack",
        )
        destination = _guard_output(pack_path, output, original_identity, verified_identity)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".refspec-vectors-", dir=destination.parent) as staging:
            encoder = LocalEmbeddingEncoder(encoder_url, model_id, dimensions, timeout=timeout)
            manifest = _encode_snapshot(snapshot, Path(staging) / destination.name, digest, encoder, batch_size)
            destination = _guard_output(pack_path, output, original_identity, verified_identity)
            os.replace(manifest.sidecar_path, destination)
        return replace(manifest, sidecar_path=destination)


def _encode_snapshot(
    pack_path: Path, output: Path, digest: str, encoder: LocalEmbeddingEncoder, batch_size: int,
) -> SemanticSidecarManifest:
    import numpy as np

    # Group identical prompts across source schemes, never unrelated labels.
    groups: dict[str, list[int]] = {}
    with AtlasVocabularyPack.open(pack_path), closing(
        sqlite3.connect(pack_path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        alternatives = db.execute("""
            SELECT rid, group_concat(value, '; ') FROM (
                SELECT rid, value FROM labels WHERE role_rank = 1 ORDER BY rid, value_lower, value
            ) GROUP BY rid
        """).fetchall()
        aliases = dict(alternatives)
        for rid, label, definition in db.execute(
            "SELECT rid, pref_label, definition FROM resources WHERE pref_label IS NOT NULL ORDER BY rid"
        ):
            content = "; ".join(part for part in (definition, aliases.get(rid)) if part) or label
            prompt = document_prompt(encoder.model_id, label[:400], content[:1600])
            groups.setdefault(prompt, []).append(rid)
    prompts = list(groups)
    vectors = np.empty((len(prompts), encoder.dimensions), dtype=np.float16)
    with encoder:
        for start in range(0, len(prompts), batch_size):
            batch = prompts[start:start + batch_size]
            rows = np.asarray(encoder.encode_documents(batch), dtype=np.float32)
            norms = np.linalg.norm(rows, axis=1, keepdims=True)
            if not np.all(np.isfinite(norms) & (norms > 1e-12)):
                raise ValueError("local embedding vector norm cannot be represented")
            vectors[start:start + len(batch)] = rows / norms
    return build_semantic_sidecar_from_arrays(
        pack_path, output, vectors_f16=vectors, rids_per_vector=list(groups.values()),
        model_id=encoder.model_id, mode="flat_f16", calibration_mode="centered_covariance",
        trusted_pack_digest=digest,
        vectors_pre_normalized=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--pack-digest", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--embedder-url", required=True)
    parser.add_argument("--model-id", default=EG2_MODEL)
    parser.add_argument("--dimensions", type=int, default=768)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    manifest = build_vectors(
        args.pack, args.output, pack_digest=args.pack_digest, encoder_url=args.embedder_url,
        model_id=args.model_id, dimensions=args.dimensions, batch_size=args.batch_size, timeout=args.timeout,
    )
    print(json.dumps(manifest.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
