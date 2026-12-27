"""Okapi BM25 over an inverted index.

Why BM25 and not TF-IDF: term frequency saturates (k1), so the tenth mention of a
word adds far less than the second, and scores are normalised by chunk length (b),
so long chunks don't win just by containing more words.

Each term's score in each chunk is computed once, at index time. A query is then
only a sum over the postings of its own terms.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence

import numpy as np


class BM25:
    def __init__(self, docs: Sequence[Sequence[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.size = len(docs)
        lengths = [len(d) for d in docs]
        average = (sum(lengths) / self.size if self.size else 0.0) or 1.0

        raw: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, doc in enumerate(docs):
            for term, count in Counter(doc).items():
                raw[term].append((i, count))

        self.postings: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for term, entries in raw.items():
            idf = self._idf(len(entries))
            ids = np.array([i for i, _ in entries], dtype=np.int64)
            weights = np.array(
                [
                    idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * lengths[i] / average))
                    for i, tf in entries
                ],
                dtype=np.float64,
            )
            self.postings[term] = (ids, weights)

    def _idf(self, matches: int) -> float:
        # The +1 inside the log keeps idf positive for terms in over half the chunks.
        return math.log(1 + (self.size - matches + 0.5) / (matches + 0.5))

    def coverage(self, query: Sequence[str], doc: int) -> float:
        """How much of the query's distinctive vocabulary a chunk contains, from 0 to 1.

        Terms are weighted by idf. A term found nowhere counts as maximally distinctive,
        so a question worded differently from the documents gets a low value.
        """
        total = found = 0.0
        for term in set(query):
            ids = self.postings[term][0] if term in self.postings else ()
            idf = self._idf(len(ids))
            total += idf
            if doc in ids:
                found += idf
        return found / total if total else 0.0

    def scores(self, query: Sequence[str]) -> np.ndarray:
        out = np.zeros(self.size)
        for term in set(query):
            if term in self.postings:
                ids, weights = self.postings[term]
                out[ids] += weights
        return out

    def top(self, query: Sequence[str], n: int) -> list[tuple[int, float]]:
        """Best (index, score) pairs. Chunks sharing no term with the query are left out."""
        scores = self.scores(query)
        order = np.argsort(-scores, kind="stable")[:n]
        return [(int(i), float(scores[i])) for i in order if scores[i] > 0]
