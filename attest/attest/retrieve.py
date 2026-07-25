"""Retrievers. v0 ships BM25 only — the baseline everything else is judged against.

Implemented rather than imported: BM25 is ~60 lines, and a baseline you cannot
inspect is a baseline you cannot defend when someone asks whether you tuned it
fairly.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .corpus import Chunk

# Deliberately small. A long stopword list starts silently removing terms that
# carry meaning in compliance text ("shall", "must", "documented").
_STOPWORDS = frozenset(
    """
    a an the and or of to in for on at by with as is are was were be been being
    this that these those it its from into such any all
    """.split()
)

_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    rank: int


class Retriever(Protocol):
    """Anything that can turn a query into ranked chunks."""

    name: str

    def search(self, query: str, *, k: int = 10) -> list[Hit]: ...


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens, stopwords dropped.

    No stemming. That is a real choice and it mildly favours dense retrieval in
    the v1 comparison, since 'documented' and 'documentation' stay distinct here.
    Noted rather than hidden; if the v1 delta is small, revisit this first.
    """
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


class BM25Retriever:
    """Okapi BM25 over chunk text.

    k1 controls term-frequency saturation, b controls length normalization.
    The defaults are the standard ones and are not tuned to this corpus, which
    keeps the baseline honest.
    """

    name = "bm25"

    def __init__(self, chunks: list[Chunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        if not chunks:
            raise ValueError("cannot build a retriever over an empty chunk set")

        self.chunks = chunks
        self.k1 = k1
        self.b = b

        self._tokenized = [tokenize(c.text) for c in chunks]
        self._lengths = [len(t) for t in self._tokenized]
        self._avg_length = sum(self._lengths) / len(self._lengths)
        self._term_frequencies = [Counter(t) for t in self._tokenized]

        document_frequency: Counter[str] = Counter()
        for tokens in self._tokenized:
            document_frequency.update(set(tokens))

        n = len(chunks)
        # Robertson/Sparck Jones IDF with the +0.5 smoothing, floored at a small
        # positive value so terms appearing in almost every chunk cannot go
        # negative and actively penalize a match.
        self._idf = {
            term: max(
                math.log((n - df + 0.5) / (df + 0.5) + 1.0),
                1e-9,
            )
            for term, df in document_frequency.items()
        }

    def search(self, query: str, *, k: int = 10) -> list[Hit]:
        query_terms = tokenize(query)
        if not query_terms:
            return []

        scores: list[float] = []
        for index, frequencies in enumerate(self._term_frequencies):
            length = self._lengths[index]
            norm = self.k1 * (1 - self.b + self.b * length / self._avg_length)
            score = 0.0
            for term in query_terms:
                tf = frequencies.get(term, 0)
                if not tf:
                    continue
                score += self._idf.get(term, 0.0) * (tf * (self.k1 + 1)) / (tf + norm)
            scores.append(score)

        ordered = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        hits: list[Hit] = []
        for rank, index in enumerate(ordered[:k], start=1):
            if scores[index] <= 0:
                break
            hits.append(Hit(chunk=self.chunks[index], score=scores[index], rank=rank))
        return hits
