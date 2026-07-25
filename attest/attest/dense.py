"""Dense retrieval over a flat vector index.

On the choice of index: this is exhaustive cosine similarity over a numpy
matrix, not an ANN library. At 25 chunks — or 25,000 — that is the correct
engineering decision. A brute-force search over 25k x 1536 float32 is a single
~150MB matrix multiply in a few milliseconds, and it returns *exact* nearest
neighbours, which means retrieval quality measurements are not confounded by
recall loss in the index itself.

Reaching for a vector database at this scale would make the eval harder to
trust, not easier. `VectorIndex` is the seam where a Qdrant or pgvector backend
drops in; the swap becomes worth making somewhere north of a few hundred
thousand vectors, or as soon as the index needs to outlive the process, be
written concurrently, or filter on metadata at query time.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .corpus import Chunk
from .embed import CohereEmbedder
from .retrieve import Hit


class VectorIndex:
    """Exhaustive cosine search over unit-normalized vectors."""

    def __init__(self, vectors: np.ndarray) -> None:
        if vectors.ndim != 2:
            raise ValueError(f"expected a 2-D matrix, got shape {vectors.shape}")
        self.vectors = vectors

    def search(self, query: np.ndarray, *, k: int) -> list[tuple[int, float]]:
        scores = self.vectors @ query
        k = min(k, len(scores))
        # argpartition finds the top-k without fully sorting, then we sort just
        # those. Irrelevant at this size; correct habit at any size.
        candidates = np.argpartition(-scores, k - 1)[:k]
        ordered = candidates[np.argsort(-scores[candidates])]
        return [(int(i), float(scores[i])) for i in ordered]


class DenseRetriever:
    """Cohere embeddings + flat index. Same interface as BM25Retriever."""

    name = "dense"

    def __init__(
        self,
        chunks: list[Chunk],
        *,
        embedder: CohereEmbedder | None = None,
        cache_path: Path | None = None,
    ) -> None:
        if not chunks:
            raise ValueError("cannot build a retriever over an empty chunk set")

        self.chunks = chunks
        self.embedder = embedder or CohereEmbedder(cache_path=cache_path)

        # Prepend the document title to each chunk before embedding. Chunks in
        # the middle of a document otherwise carry no signal about what document
        # they came from, and in this corpus the title ("Volunteer Program
        # Guide") is often the strongest disambiguator available.
        texts = [f"{c.doc_title}\n\n{c.text}" for c in chunks]
        self.index = VectorIndex(self.embedder.embed_documents(texts))
        self.embedder.save()

    def search(self, query: str, *, k: int = 10) -> list[Hit]:
        vector = self.embedder.embed_query(query)
        self.embedder.save()
        return [
            Hit(chunk=self.chunks[i], score=score, rank=rank)
            for rank, (i, score) in enumerate(self.index.search(vector, k=k), start=1)
        ]
