"""Loopback server tests use the live OpenAI wire shape without a model download."""

from __future__ import annotations

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import numpy as np
import pytest
from test_atlas_vocabulary_pack import S_EURO, S_FR, _write_compact_fixture

from refspec import __version__
from refspec.atlas.local_embeddings import EG2_MODEL, LocalEmbeddingEncoder, LocalEmbeddingError
from refspec.atlas.vocabulary_pack_build import build_vocabulary_pack
from refspec.atlas.vocabulary_vectors import AtlasSemanticSidecar
from tools.build_vocabulary_vectors import build_vectors


@contextmanager
def mock_embedding_server(transform=lambda result: result):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["content-length"])))
            requests.append((self.headers["User-Agent"], payload))
            inputs = payload["input"] if isinstance(payload["input"], list) else [payload["input"]]
            width = payload["dimensions"]
            vectors = []
            for index, prompt in enumerate(inputs):
                vector = [0.0] * width
                if prompt.startswith("task:"):
                    vector[0], vector[1] = 3.0, 4.0
                else:
                    vector[sum(prompt.encode()) % min(width, 100)] = 3.0
                vectors.append({"index": index, "embedding": vector})
            body = json.dumps(transform({"data": list(reversed(vectors)), "model": payload["model"]})).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1/embeddings", requests
        finally:
            server.shutdown()
            thread.join()


def test_loopback_remaps_batch_indexes_and_preserves_spicyengine_query_input(tmp_path):
    source, pin = _write_compact_fixture(tmp_path / "view")
    pack = tmp_path / "pack.sqlite"
    manifest = build_vocabulary_pack(source, pack, trusted_manifest_digest=pin, schemes=(S_EURO, S_FR))
    output = tmp_path / "pack.vpack"

    with mock_embedding_server() as (url, requests):
        with LocalEmbeddingEncoder(url, EG2_MODEL, 128) as encoder:
            raw = encoder.encode_query("  Énergy Policy  ")
        assert raw == [3.0, 4.0, *([0.0] * 126)]
        agent, request = requests.pop()
        assert agent == f"RefSpec/{__version__}"
        assert request == {"input": "task: search result | query:   Énergy Policy  ", "model": EG2_MODEL, "dimensions": 768}
        sidecar = build_vectors(
            pack, output, pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128, batch_size=2,
        )

    assert sidecar.model_id == EG2_MODEL and sidecar.pack_sha256 == manifest.pack_sha256
    assert len(requests) > 1
    assert all(agent == f"RefSpec/{__version__}" for agent, _ in requests)
    requests = [payload for _, payload in requests]
    assert all(r["model"] == EG2_MODEL and r["dimensions"] == 768 and 1 <= len(r["input"]) <= 2 for r in requests)
    first = requests[0]["input"][0]
    assert first.startswith("title: ") and " | text: " in first
    with AtlasSemanticSidecar.open(output, trusted_sidecar_digest=sidecar.sidecar_sha256) as index:
        v = index.vector_for_rid(1)
        assert np.argmax(v) == sum(first.encode()) % 100
        assert np.linalg.norm(v) == 1


@pytest.mark.parametrize("transform", [
    lambda result: {**result, "data": result["data"] * 2},
    lambda result: {**result, "data": [{"index": 0, "embedding": [0] * 768}]},
    lambda result: {**result, "data": [{"index": 4, "embedding": result["data"][0]["embedding"]}]},
    lambda result: {**result, "data": [{"index": 0, "embedding": [float("nan")] * 768}]},
])
def test_bad_embedder_response_fails_closed(transform):
    with (
        mock_embedding_server(transform) as (url, _),
        LocalEmbeddingEncoder(url, EG2_MODEL) as encoder,
        pytest.raises(LocalEmbeddingError),
    ):
        encoder.encode_query("energy policy")
    with pytest.raises(ValueError, match="loopback"):
        LocalEmbeddingEncoder("http://example.com/v1/embeddings", EG2_MODEL)


@pytest.mark.parametrize("transform", [
    lambda result: {"data": result["data"]},
    lambda result: {**result, "model": "wrong-model"},
])
def test_missing_or_wrong_response_model_is_refused(transform):
    with (
        mock_embedding_server(transform) as (url, _),
        LocalEmbeddingEncoder(url, EG2_MODEL) as encoder,
        pytest.raises(LocalEmbeddingError, match="response model differs"),
    ):
        encoder.encode_query("energy policy")


def test_vector_build_refuses_pack_as_output_before_encoding(tmp_path):
    pack = tmp_path / "pack.sqlite"
    pack.write_bytes(b"must survive")
    alias = tmp_path / "alias"
    alias.symlink_to(pack)
    hardlink = tmp_path / "hardlink.vpack"
    hardlink.hardlink_to(pack)
    for output in (pack, tmp_path / ".." / tmp_path.name / pack.name, alias, hardlink):
        with pytest.raises(ValueError, match="must not overwrite the vocabulary pack"):
            build_vectors(pack, output, pack_digest="unused", encoder_url="unused")
        assert pack.read_bytes() == b"must survive"


def test_vector_build_rechecks_original_inode_before_publishing(tmp_path, monkeypatch):
    from tools import build_vocabulary_vectors as tool

    source, pin = _write_compact_fixture(tmp_path / "source")
    pack = tmp_path / "pack.sqlite"
    manifest = build_vocabulary_pack(source, pack, trusted_manifest_digest=pin, schemes=(S_FR,))
    original = pack.read_bytes()
    output = tmp_path / "pack.vpack"
    serialize = tool.build_semantic_sidecar_from_arrays

    def move_pack_after_serializing(*args, **kwargs):
        sidecar = serialize(*args, **kwargs)
        pack.replace(output)
        return sidecar

    monkeypatch.setattr(tool, "build_semantic_sidecar_from_arrays", move_pack_after_serializing)
    with mock_embedding_server() as (url, _), pytest.raises(ValueError, match="must not overwrite the vocabulary pack"):
        build_vectors(pack, output, pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128)
    assert output.read_bytes() == original


@pytest.mark.parametrize("move_during_encoding", [False, True])
def test_vector_build_protects_the_inode_opened_for_snapshot(tmp_path, monkeypatch, move_during_encoding):
    from tools import build_vocabulary_vectors as tool

    source, pin = _write_compact_fixture(tmp_path / "source")
    replacement = tmp_path / "replacement.sqlite"
    manifest = build_vocabulary_pack(source, replacement, trusted_manifest_digest=pin, schemes=(S_FR,))
    verified = replacement.read_bytes()
    pack = tmp_path / "pack.sqlite"
    pack.write_bytes(b"original pack inode")
    held = tmp_path / "original.sqlite"
    output = tmp_path / "pack.vpack"
    open_fd = tool.os.open
    encode = tool._encode_snapshot

    def swap_at_open(path, *args, **kwargs):
        if path != pack:
            return open_fd(path, *args, **kwargs)
        pack.replace(held)
        replacement.replace(pack)
        fd = open_fd(path, *args, **kwargs)
        pack.replace(replacement if move_during_encoding else output)
        held.replace(pack)
        return fd

    def move_after_encoding(*args):
        sidecar = encode(*args)
        if move_during_encoding:
            replacement.replace(output)
        return sidecar

    monkeypatch.setattr(tool.os, "open", swap_at_open)
    monkeypatch.setattr(tool, "_encode_snapshot", move_after_encoding)
    with mock_embedding_server() as (url, requests):
        with pytest.raises(ValueError, match="must not overwrite the vocabulary pack"):
            build_vectors(pack, output, pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128)
        assert bool(requests) == move_during_encoding
    assert output.read_bytes() == verified
    assert pack.read_bytes() == b"original pack inode"


def test_vector_build_uses_verified_snapshot_for_prompts_and_serializer(tmp_path, monkeypatch):
    from tools import build_vocabulary_vectors as tool

    original_view, pin = _write_compact_fixture(tmp_path / "source")
    pack = tmp_path / "pack.sqlite"
    manifest = build_vocabulary_pack(original_view, pack, trusted_manifest_digest=pin, schemes=(S_EURO, S_FR))
    encode = tool._encode_snapshot

    def swap_source(snapshot, *args):
        assert snapshot != pack and snapshot.read_bytes() == pack.read_bytes()
        pack.unlink()
        pack.write_bytes(b"not the pinned SQLite file")
        return encode(snapshot, *args)

    monkeypatch.setattr(tool, "_encode_snapshot", swap_source)
    output = tmp_path / "pack.vpack"
    with mock_embedding_server() as (url, requests):
        built = build_vectors(pack, output, pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128)
        assert built.pack_sha256 == manifest.pack_sha256
        assert any("Medicare" in prompt for _, body in requests for prompt in body["input"])
        with pytest.raises(ValueError, match="pin differs"):
            build_vectors(pack, tmp_path / "refused.vpack", pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128)
        assert not (tmp_path / "refused.vpack").exists()
