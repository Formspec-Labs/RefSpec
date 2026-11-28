#!/usr/bin/env python3
"""Compile an Atlas .vpack using an OpenAI-compatible loopback embedding server."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from refspec.atlas.local_embeddings import EG2_MODEL, LocalEmbeddingEncoder, document_prompt
from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
from refspec.atlas.vocabulary_vectors import SemanticSidecarManifest, build_semantic_sidecar_from_arrays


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
    import numpy as np

    if not 1 <= batch_size <= 128:
        raise ValueError("batch size must be 1–128")
    with AtlasVocabularyPack.open(pack_path, trusted_pack_digest=pack_digest) as pack:
        pack_path = pack.pack_path
        stats = pack.stats()
    # Group identical prompts across source schemes, never unrelated labels.
    groups: dict[str, list[int]] = {}
    with closing(sqlite3.connect(pack_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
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
            prompt = document_prompt(model_id, label[:400], content[:1600])
            groups.setdefault(prompt, []).append(rid)
    prompts = list(groups)
    vectors = np.empty((len(prompts), dimensions), dtype=np.float16)
    with LocalEmbeddingEncoder(encoder_url, model_id, dimensions, timeout=timeout) as encoder:
        for start in range(0, len(prompts), batch_size):
            batch = prompts[start:start + batch_size]
            rows = np.asarray(encoder.encode_documents(batch), dtype=np.float32)
            norms = np.linalg.norm(rows, axis=1, keepdims=True)
            if not np.all(np.isfinite(norms) & (norms > 1e-12)):
                raise ValueError("local embedding vector norm cannot be represented")
            vectors[start:start + len(batch)] = rows / norms
    # Do not bind vectors for an input that changed while the endpoint did work.
    with AtlasVocabularyPack.open(pack_path, trusted_pack_digest=pack_digest) as current:
        if current.pack_id != stats["packId"]:
            raise ValueError("source pack identity changed while building vectors")
    return build_semantic_sidecar_from_arrays(
        pack_path, output, vectors_f16=vectors, rids_per_vector=list(groups.values()),
        model_id=model_id, mode="flat_f16", calibration_mode="centered_covariance",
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
