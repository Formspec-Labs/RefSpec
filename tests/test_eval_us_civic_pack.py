"""The paired decision uses repeat-level results and does not net false positives."""

import hashlib
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from tools import eval_us_civic_pack as evaluator
from tools.eval_us_civic_pack import FIXTURE, _paired

FIXTURE_SHA256 = "47d0a72c2740f81ea80ea4848207fe8b6bb488471b2bac53c193dee2c64d1d66"


def test_eval_cases_have_not_moved():
    raw = FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA256
    queries = json.loads(raw)["queries"]
    assert sum(query.get("is_paraphrase") is True for query in queries) == 10
    assert sum(query.get("abstain") is True for query in queries) == 10
    assert len(queries) == 35


def test_abba_admits_exact_threshold_and_refuses_a_new_false_positive():
    empty = {"nonsense": [], "abstention_probe": True, "hits": []}
    false_positive = {**empty, "hits": [{"id": "urn:unexpected"}]}
    a = {"paraphrase_top3": 2, "results": [empty]}
    b = {"paraphrase_top3": 3, "results": [empty]}
    b2 = {"paraphrase_top3": 4, "results": [empty]}
    assert _paired([a, b, b2, a], 10) == {
        "paraphrase_recall_gain_percentage_points": 15.0, "added_nonsense_false_positives": 0, "verdict": "KEEP",
    }
    assert _paired([a, b, b, a], 10)["verdict"] == "KILL"
    assert _paired([a, b, {**b2, "results": [false_positive]}, a], 10) == {
        "paraphrase_recall_gain_percentage_points": 15.0, "added_nonsense_false_positives": 1, "verdict": "KILL",
    }


@pytest.mark.parametrize(("hybrid_recall", "verdict", "status"), [(7, "KILL", 1), (9, "KEEP", 0)])
def test_hybrid_check_gates_requires_keep(tmp_path, monkeypatch, hybrid_recall, verdict, status):
    from refspec.atlas import local_embeddings, vocabulary_vectors

    pack, sidecar, report = [tmp_path / name for name in ("pack", "sidecar", "eval.json")]
    pack.write_bytes(b"pack bytes")
    sidecar.write_bytes(b"sidecar bytes")
    monkeypatch.setattr(vocabulary_vectors.AtlasSemanticSidecar, "open", lambda _: nullcontext(SimpleNamespace(dimensions=2)))
    monkeypatch.setattr(local_embeddings, "LocalEmbeddingEncoder", lambda *_: nullcontext())
    arms = []

    def run(path, fixture, index=None, encoder=None):
        assert path != pack and path.read_bytes() == b"pack bytes"
        arms.append("A" if index is None else "B")
        return {
            "top3": 22, "cross_domain_nonsense": 0, "ood_false_positives": 0,
            "paraphrase_top3": 7 if index is None else hybrid_recall, "results": [],
        }

    monkeypatch.setattr(evaluator, "_run", run)
    assert evaluator.main([
        str(pack), "--vpack", str(sidecar), "--embedder-url", "http://127.0.0.1/v1/embeddings",
        "--json-out", str(report), "--check-gates",
    ]) == status
    receipt = json.loads(report.read_bytes())
    assert arms == list("ABBA")
    assert receipt["paired"]["verdict"] == verdict
    assert receipt["gates_passed"] is (status == 0)
    for key, file in (("pack_sha256", pack), ("sidecar_sha256", sidecar)):
        assert receipt[key] == "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()


def test_compact_backend_binds_the_snapshot_digest(tmp_path, monkeypatch):
    import sys
    from types import ModuleType

    source = tmp_path / "sidecar.vpack"
    source.write_bytes(b"compact")
    digest = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    package = ModuleType("fast_shared")
    bridge = ModuleType("fast_shared.refspec_bridge")
    calls = []

    def open_compact(path, **kwargs):
        calls.append((path, kwargs))
        return nullcontext("compact")

    bridge.CompactRetrievalSemanticIndex = SimpleNamespace(from_vpack=open_compact)
    monkeypatch.setitem(sys.modules, "fast_shared", package)
    monkeypatch.setitem(sys.modules, "fast_shared.refspec_bridge", bridge)
    with evaluator._open_index(source, digest, "fast-silicon") as index:
        assert index == "compact"
    assert calls == [(source, {"trusted_sidecar_digest": digest, "use_metal": False})]
    with pytest.raises(SystemExit):
        evaluator.main(["pack", "--vpack-backend", "fast-silicon"])
