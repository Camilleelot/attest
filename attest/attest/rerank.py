"""Cross-encoder reranking as a second stage over any first-stage retriever.

The distinction that matters: `embed.py` encodes the query and the chunk
*separately* and compares two finished vectors, so nothing in the chunk's
representation knows what was asked. A reranker reads the query and the chunk
*together* and scores the pair. It is far more accurate and far too slow to run
over a whole corpus — hence two stages, cheap-and-wide then expensive-and-narrow.

`candidate_depth` is the knob joining them. Set it to the corpus size and you
are not really testing a pipeline, you are testing a reranker with a free pass;
set it too low and the reranker can only reorder what the first stage already
lost. It is a parameter here rather than a constant so the eval can show that
tradeoff instead of hiding it.

Wrapping *any* first stage (not just dense) is deliberate: reranking BM25
candidates versus dense candidates is the ablation that tells you how much the
first stage actually contributes.
"""

from __future__ import annotations

import os
import random
import sys
import time

from .corpus import Chunk
from .retrieve import Hit, Retriever

# Cohere trial keys allow 10 calls/minute. Pacing to stay under a documented
# limit is cheaper and politer than sprinting into a 429 and backing off, so we
# do both: a steady-state throttle, plus retries for everything the throttle
# cannot predict (shared keys, burst limits, transient 5xx).
TRIAL_CALLS_PER_MINUTE = 10


class _Throttle:
    """Minimum spacing between calls, measured from the last call's start."""

    def __init__(self, calls_per_minute: int) -> None:
        self.min_interval = 60.0 / calls_per_minute if calls_per_minute else 0.0
        self._last = 0.0

    def wait(self) -> None:
        if not self.min_interval:
            return
        elapsed = time.monotonic() - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()


def _with_retries(call, *, attempts: int = 5, throttle: _Throttle | None = None):
    """Retry on rate limiting with exponential backoff and jitter.

    Jitter matters even single-threaded: without it, a retry storm re-synchronizes
    on the same instant every cycle and you get the same 429 back forever.
    """
    from cohere.errors import TooManyRequestsError

    for attempt in range(attempts):
        if throttle:
            throttle.wait()
        try:
            return call()
        except TooManyRequestsError:
            if attempt == attempts - 1:
                raise
            delay = (2**attempt) + random.uniform(0, 1)
            print(
                f"  rate limited, retrying in {delay:.1f}s "
                f"(attempt {attempt + 2}/{attempts})",
                file=sys.stderr,
            )
            time.sleep(delay)
    raise RuntimeError("unreachable")


class RerankRetriever:
    """Two-stage retrieval: first_stage retrieves wide, Cohere Rerank reorders."""

    def __init__(
        self,
        first_stage: Retriever,
        *,
        model: str = "rerank-v3.5",
        candidate_depth: int = 20,
        api_key: str | None = None,
        calls_per_minute: int = TRIAL_CALLS_PER_MINUTE,
    ) -> None:
        if candidate_depth < 1:
            raise ValueError("candidate_depth must be at least 1")

        self.first_stage = first_stage
        self.model = model
        self.candidate_depth = candidate_depth
        self.name = f"rerank({first_stage.name},d={candidate_depth})"
        self._throttle = _Throttle(calls_per_minute)

        key = api_key or os.environ.get("COHERE_API_KEY")
        if not key:
            raise RuntimeError("COHERE_API_KEY is not set; see .env.example")

        import cohere

        self._client = cohere.ClientV2(key)

    def search(self, query: str, *, k: int = 10) -> list[Hit]:
        candidates = self.first_stage.search(query, k=self.candidate_depth)
        if not candidates:
            return []

        chunks: list[Chunk] = [hit.chunk for hit in candidates]
        # Same title-prefixing as the dense stage, so the reranker sees the same
        # text the embedder did. Differing here would make the comparison a lie.
        documents = [f"{c.doc_title}\n\n{c.text}" for c in chunks]

        response = _with_retries(
            lambda: self._client.rerank(
                model=self.model,
                query=query,
                documents=documents,
                top_n=min(k, len(documents)),
            ),
            throttle=self._throttle,
        )

        return [
            Hit(chunk=chunks[result.index], score=result.relevance_score, rank=rank)
            for rank, result in enumerate(response.results, start=1)
        ]
