#!/usr/bin/env python3
"""Score fixed US civic cases and optionally run lexical/hybrid ABBA."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

from refspec.atlas.vocabulary_pack import AtlasVocabularyPack
from refspec.atlas.vocabulary_pack_build import _reject_symlink_path
from refspec.atlas.vocabulary_protocols import LookupPolicy
from refspec.input_pin import snapshot_regular_file

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/us_civic_eval_25.json"


def _key(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _score(case: dict, result: dict, fixture: dict) -> dict:
    hits = result["concepts"]
    forbidden = {_key(label) for label in fixture["disallowed_labels"]}
    expected = {_key(label) for label in case.get("expected_labels", ())}
    nonsense = [
        hit["id"]
        for hit in hits
        if any(part in hit["scheme"].casefold() for part in fixture["disallowed_scheme_fragments"])
        or _key(hit["label"]) in forbidden
    ]
    matched = any(
        hit["id"] not in nonsense
        and any(_key(label) in expected for label in [hit["label"], *(item["text"] for item in hit["labels"])])
        for hit in hits
    )
    return {
        "query": case["query"],
        "paraphrase": case.get("is_paraphrase", False),
        "abstention_probe": case.get("abstain", False),
        "matched": matched,
        "nonsense": nonsense,
        "corrected_query": result["correctedQuery"],
        "tier": result["tier"],
        "hits": [{key: hit[key] for key in ("id", "scheme", "label")} for hit in hits],
    }


def _run(pack_path: Path, fixture: dict, index: Any = None, encoder: Any = None) -> dict:
    started = perf_counter()
    with AtlasVocabularyPack.open(
        pack_path, semantic_index=index, query_encoder=encoder, lookup_policy=LookupPolicy(fallback_on_encoder_error=False),
    ) as pack:
        opened = perf_counter()
        cases = fixture["queries"]
        rows = pack.lookup_batch_with_meta_sync([case["query"] for case in cases], limit=3)
        results = [_score(case, row, fixture) for case, row in zip(cases, rows, strict=True)]
    return {
        "arm": "lexical" if index is None else "hybrid",
        "top3": sum(item["matched"] for item in results),
        "paraphrase_top3": sum(item["matched"] and item["paraphrase"] for item in results),
        "cross_domain_nonsense": sum(len(item["nonsense"]) for item in results),
        "ood_false_positives": sum(item["abstention_probe"] and bool(item["hits"]) for item in results),
        "open_ms": round((opened - started) * 1000, 3),
        "lookup_total_ms": round((perf_counter() - opened) * 1000, 3),
        "results": results,
    }


def _paired(passes: list[dict], n_paraphrases: int) -> dict:
    a, b, b2, a2 = passes
    gain = sum(x["paraphrase_top3"] for x in (b, b2)) - sum(x["paraphrase_top3"] for x in (a, a2))
    total = 2 * n_paraphrases
    added = 0
    for control, treatment in ((a, b), (a2, b2)):
        for before, after in zip(control["results"], treatment["results"], strict=True):
            added += len(set(after["nonsense"]) - set(before["nonsense"]))
            added += int(after["abstention_probe"] and bool(after["hits"]) and not before["hits"])
    return {
        "paraphrase_recall_gain_percentage_points": 100 * gain / total,
        "added_nonsense_false_positives": added,
        "verdict": "KEEP" if 100 * gain >= 15 * total and added == 0 else "KILL",
    }


def _open_index(path: Path, digest: str, backend: str):
    if backend == "fast-silicon":
        from fast_shared.refspec_bridge import CompactRetrievalSemanticIndex

        return CompactRetrievalSemanticIndex.from_vpack(path, trusted_sidecar_digest=digest, use_metal=False)
    from refspec.atlas.vocabulary_vectors import AtlasSemanticSidecar

    return AtlasSemanticSidecar.open(path)


def _evaluate(args: argparse.Namespace, scratch: Path) -> dict[str, Any]:
    def snapshot(source: Path, name: str) -> tuple[Path, str]:
        _reject_symlink_path(source, error_code="invalid_eval_input", label=name)
        target = scratch / name
        digest, _, _ = snapshot_regular_file(source, target, logical_path=name)
        return target, digest

    pack_path, pack_digest = snapshot(args.pack, "vocabulary-pack.sqlite")
    frozen_bytes = FIXTURE.read_bytes()
    fixture = json.loads(frozen_bytes)
    passes = [_run(pack_path, fixture)]
    report: dict[str, Any] = {
        "fixture_sha256": "sha256:" + hashlib.sha256(frozen_bytes).hexdigest(),
        "pack_sha256": pack_digest,
        "passes": passes,
    }
    if args.vpack:
        from refspec.atlas.local_embeddings import LocalEmbeddingEncoder

        sidecar, report["sidecar_sha256"] = snapshot(args.vpack, "vocabulary-pack.vpack")
        report["vpack_backend"] = args.vpack_backend
        for _ in range(2):
            with (
                _open_index(sidecar, report["sidecar_sha256"], args.vpack_backend) as index,
                LocalEmbeddingEncoder(args.embedder_url, args.model_id, index.dimensions) as encoder,
            ):
                passes.append(_run(pack_path, fixture, index, encoder))
        report["model_id"] = args.model_id
        passes.append(_run(pack_path, fixture))
        report["paired"] = _paired(passes, sum(q.get("is_paraphrase", False) for q in fixture["queries"]))
    report["gates_passed"] = (
        (not args.vpack or report["paired"]["verdict"] == "KEEP")
        and all(p["top3"] >= 22 and not p["cross_domain_nonsense"] and not p["ood_false_positives"] for p in passes)
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--check-gates", action="store_true")
    parser.add_argument("--vpack", type=Path)
    parser.add_argument(
        "--vpack-backend", choices=("atlas", "fast-silicon"), default="atlas",
        help="Select fast-silicon for CPU batch search on a self-contained compact vpack",
    )
    parser.add_argument("--embedder-url")
    parser.add_argument("--model-id", default="google/embeddinggemma-2")
    args = parser.parse_args(argv)
    if args.vpack_backend != "atlas" and not args.vpack:
        parser.error("--vpack-backend fast-silicon requires --vpack")
    if bool(args.vpack) != bool(args.embedder_url):
        parser.error("--vpack and --embedder-url must be supplied together")

    with tempfile.TemporaryDirectory(prefix="refspec-eval-") as temp:
        report = _evaluate(args, Path(temp).resolve())
    if args.json_out:
        args.json_out.write_text(json.dumps(report, indent=2) + "\n")
    summary = {**report, "passes": [{k: v for k, v in p.items() if k != "results"} for p in report["passes"]]}
    print(json.dumps(summary, indent=2))
    return int(args.check_gates and not report["gates_passed"])


if __name__ == "__main__":
    raise SystemExit(main())
