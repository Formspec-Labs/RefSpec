"""Loopback server tests use the live OpenAI wire shape without a model download."""

from __future__ import annotations

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import numpy as np
import pytest
from test_atlas_vocabulary_pack import S_EURO, S_FR, _write_compact_fixture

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
            requests.append(payload)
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
            body = json.dumps(transform({"data": list(reversed(vectors))})).encode()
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
        assert requests.pop() == {"input": "task: search result | query:   Énergy Policy  ", "model": EG2_MODEL, "dimensions": 768}
        sidecar = build_vectors(
            pack, output, pack_digest=manifest.pack_sha256, encoder_url=url, dimensions=128, batch_size=2,
        )

    assert sidecar.model_id == EG2_MODEL and sidecar.pack_sha256 == manifest.pack_sha256
    assert len(requests) > 1
    assert all(r["model"] == EG2_MODEL and r["dimensions"] == 768 and 1 <= len(r["input"]) <= 2 for r in requests)
    first = requests[0]["input"][0]
    assert first.startswith("title: ") and " | text: " in first
    with AtlasSemanticSidecar.open(output, trusted_sidecar_digest=sidecar.sidecar_sha256) as index:
        v = index.vector_for_rid(1)
        assert np.argmax(v) == sum(first.encode()) % 100
        assert np.linalg.norm(v) == 1


@pytest.mark.parametrize("transform", [
    lambda result: {"data": result["data"] * 2},
    lambda result: {"data": [{"index": 0, "embedding": [0] * 768}]},
    lambda result: {"data": [{"index": 4, "embedding": result["data"][0]["embedding"]}]},
    lambda result: {"data": [{"index": 0, "embedding": [float("nan")] * 768}]},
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
