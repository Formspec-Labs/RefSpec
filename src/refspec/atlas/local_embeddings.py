"""Loopback OpenAI-compatible embedding client for offline compilation and eval."""

from __future__ import annotations

import json
import math
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
from urllib.parse import urlsplit

from refspec import __version__

EG2_MODEL = "google/embeddinggemma-2"
EG2_QUERY_PREFIX = "task: search result | query: "
_MAX_BODY = 24 * 1024 * 1024


class LocalEmbeddingError(RuntimeError):
    """The local endpoint failed or returned an unusable vector."""


class LocalEmbeddingEncoder:
    """Match SpicyEngine's exact query payload and leading-coordinate rule."""

    def __init__(self, url: str, model_id: str, dimensions: int = 768, *, timeout: float = 60) -> None:
        endpoint = urlsplit(url)
        try:
            loopback = endpoint.hostname is not None and ip_address(endpoint.hostname).is_loopback
        except ValueError:
            loopback = endpoint.hostname == "localhost"
        if (
            endpoint.scheme != "http" or not loopback or endpoint.username is not None
            or endpoint.fragment or endpoint.query or endpoint.path != "/v1/embeddings"
        ):
            raise ValueError("embedding URL must be a loopback HTTP /v1/embeddings endpoint")
        if not model_id.strip() or not 1 <= dimensions <= 8192 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("model ID, positive dimensions, and finite positive timeout are required")
        self.model_id = model_id
        self.dimensions = dimensions
        self._width = 768 if model_id == EG2_MODEL and dimensions in (128, 256, 512) else dimensions
        self._http = HTTPConnection(endpoint.hostname, endpoint.port, timeout=timeout)
        self._path = endpoint.path

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> LocalEmbeddingEncoder:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _encode(self, inputs: str | list[str], count: int) -> list[list[float]]:
        payload = json.dumps({"model": self.model_id, "input": inputs, "dimensions": self._width})
        try:
            self._http.request("POST", self._path, body=payload, headers={
                "Content-Type": "application/json", "User-Agent": f"RefSpec/{__version__}",
            })
            response = self._http.getresponse()
            if response.status != 200:
                raise LocalEmbeddingError(f"embedding endpoint returned HTTP {response.status}")
            raw = response.read(_MAX_BODY + 1)
            if len(raw) > _MAX_BODY:
                raise LocalEmbeddingError("embedding response exceeds byte bound")
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("model") != self.model_id:
                raise LocalEmbeddingError("embedding response model differs from the configured model")
        except (HTTPException, OSError, ValueError) as exc:
            self.close()
            raise LocalEmbeddingError("could not read local embedding response") from exc
        except LocalEmbeddingError:
            self.close()
            raise

        items = data.get("data")
        if not isinstance(items, list) or len(items) != count:
            raise LocalEmbeddingError("embedding response count differs")
        vectors: dict[int, list[float]] = {}
        for item in items:
            index = item.get("index") if isinstance(item, dict) else None
            if type(index) is not int or not 0 <= index < count or index in vectors:
                raise LocalEmbeddingError("embedding response has a missing or duplicate index")
            raw_vector = item.get("embedding")
            if not isinstance(raw_vector, list) or len(raw_vector) != self._width:
                raise LocalEmbeddingError("embedding response has the wrong vector width")
            values = raw_vector[:self.dimensions]
            if not any(values) or any(type(x) not in (float, int) or not -3.4e38 <= x <= 3.4e38 for x in values):
                raise LocalEmbeddingError("embedding response has a zero or non-finite vector")
            vectors[index] = [float(value) for value in values]
        return [vectors[index] for index in range(count)]

    def encode_query(self, text: str) -> list[float]:
        prefix = EG2_QUERY_PREFIX if "embeddinggemma" in self.model_id.casefold() else ""
        return self._encode(prefix + text, 1)[0]

    def encode_documents(self, prompts: list[str]) -> list[list[float]]:
        if not 1 <= len(prompts) <= 128:
            raise ValueError("embedding batch must have 1–128 prompts")
        return self._encode(prompts, len(prompts))


def document_prompt(model_id: str, title: str, text: str) -> str:
    if "embeddinggemma" in model_id.casefold():
        return f"title: {title} | text: {text}"
    return f"{title}\n{text}"
