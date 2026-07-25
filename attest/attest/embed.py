"""Embedding with an on-disk cache.

The cache is not an optimization, it is a correctness and cost control. Without
it, every eval sweep re-embeds the whole corpus, which on a trial key means you
hit a rate limit halfway through a run and get a partial result that looks like
a retrieval regression.

Cache key includes the model and the input_type, because embedding the same
string as a document and as a query legitimately produces different vectors and
conflating them silently destroys retrieval quality.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np

DOCUMENT = "search_document"
QUERY = "search_query"


class CohereEmbedder:
    """Cohere embeddings, batched and cached.

    Asymmetric by design: `embed_documents` and `embed_query` pass different
    input_type values. Cohere's retrieval models are trained for that asymmetry
    and using one type for both is the single most common way to quietly lose
    several points of recall.
    """

    def __init__(
        self,
        *,
        model: str = "embed-v4.0",
        cache_path: Path | None = None,
        batch_size: int = 96,
        api_key: str | None = None,
    ) -> None:
        self.model = model
        self.batch_size = batch_size
        self.cache_path = cache_path
        self._cache: dict[str, np.ndarray] = {}
        self._dirty = False

        key = api_key or os.environ.get("COHERE_API_KEY")
        if not key:
            raise RuntimeError(
                "COHERE_API_KEY is not set. Copy .env.example to .env and add a key "
                "from dashboard.cohere.com — v0 (bm25) runs without one."
            )

        import cohere  # imported lazily so v0 has no hard dependency on it

        self._client = cohere.ClientV2(key)

        if cache_path and cache_path.exists():
            with np.load(cache_path) as archive:
                self._cache = {k: archive[k] for k in archive.files}

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts, DOCUMENT)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text], QUERY)[0]

    def _embed(self, texts: list[str], input_type: str) -> np.ndarray:
        keys = [self._key(t, input_type) for t in texts]
        missing = [
            (key, text) for key, text in zip(keys, texts) if key not in self._cache
        ]

        for start in range(0, len(missing), self.batch_size):
            batch = missing[start : start + self.batch_size]
            response = self._client.embed(
                texts=[text for _, text in batch],
                model=self.model,
                input_type=input_type,
                embedding_types=["float"],
            )
            for (key, _), vector in zip(batch, response.embeddings.float):
                self._cache[key] = _unit(np.asarray(vector, dtype=np.float32))
            self._dirty = True

        return np.vstack([self._cache[k] for k in keys])

    def save(self) -> None:
        if self.cache_path and self._dirty:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(self.cache_path, **self._cache)
            self._dirty = False

    def _key(self, text: str, input_type: str) -> str:
        digest = hashlib.sha256(
            f"{self.model}\x00{input_type}\x00{text}".encode()
        ).hexdigest()
        return f"v_{digest}"


def _unit(vector: np.ndarray) -> np.ndarray:
    """L2-normalize so cosine similarity reduces to a dot product."""
    norm = np.linalg.norm(vector)
    return vector if norm == 0 else vector / norm
