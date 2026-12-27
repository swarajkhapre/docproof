"""Hybrid retrieval: BM25 and exact vector search, merged by weighted score fusion.

Reciprocal Rank Fusion was the first version and lost to vector search alone in the evals.
It keeps only ranks, so a passage that is weak in both lists beats one that is excellent
in a single list. This version keeps the scores:

    score = scaled cosine + KEYWORD_SHARE * coverage * (BM25 / best BM25)

Coverage is how much of the question's distinctive vocabulary the best BM25 hit contains.
Exact codes and names score high. A question worded differently from the documents scores
low, and the vector ranking then decides almost alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .bm25 import BM25
from .text import tokenize

KEYWORD_SHARE = 0.5
MODES = ("bm25", "dense", "hybrid")


@dataclass(frozen=True)
class Chunk:
    id: int
    doc_id: int
    doc: str
    heading: str
    page: int | None
    text: str

    @property
    def label(self) -> str:
        return f"{self.doc} › {self.heading}" if self.heading else self.doc

    @property
    def indexed_text(self) -> str:
        """The title and heading carry context that the chunk body often leaves out."""
        return f"{self.doc.rsplit('.', 1)[0]} {self.heading}\n{self.text}"


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    rank: int
    score: float
    bm25_rank: int | None
    dense_rank: int | None
    bm25_score: float | None
    similarity: float | None

    def public(self) -> dict:
        c = self.chunk
        return {
            "chunk_id": c.id, "doc": c.doc, "heading": c.heading, "page": c.page, "text": c.text,
            "rank": self.rank, "score": round(self.score, 5),
            "bm25_rank": self.bm25_rank, "dense_rank": self.dense_rank,
            "bm25_score": None if self.bm25_score is None else round(self.bm25_score, 3),
            "similarity": None if self.similarity is None else round(self.similarity, 4),
        }


def fuse(lexical: dict[int, float], dense: dict[int, float], keyword_weight: float) -> list[tuple[int, float]]:
    """Merge two {chunk: score} maps, best first. A chunk missing from one side gets 0 for it."""
    low, high = min(dense.values()), max(dense.values())
    best = max(lexical.values(), default=1.0)
    scores = {
        i: (dense.get(i, low) - low) / ((high - low) or 1)
        + KEYWORD_SHARE * keyword_weight * lexical.get(i, 0.0) / best
        for i in dense | lexical
    }
    return sorted(scores.items(), key=lambda pair: -pair[1])


def normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class Index:
    """Immutable snapshot. Changing the library builds a new one and swaps it in."""

    def __init__(self, chunks: Sequence[Chunk], vectors: np.ndarray) -> None:
        self.chunks = list(chunks)
        self.vectors = vectors
        self.bm25 = BM25([tokenize(c.indexed_text) for c in self.chunks])

    def keyword_weight(self, query: str) -> float:
        terms = tokenize(query)
        top = self.bm25.top(terms, 1)
        return self.bm25.coverage(terms, top[0][0]) if top else 0.0

    def search(
        self, query: str, vector: np.ndarray, *, mode: str = "hybrid", k: int = 4, candidates: int = 20
    ) -> list[Hit]:
        if not self.chunks:
            return []
        lexical = self.bm25.top(tokenize(query), candidates) if mode != "dense" else []
        dense: list[tuple[int, float]] = []
        if mode != "bm25":
            sims = self.vectors @ vector
            dense = [(int(i), float(sims[i])) for i in np.argsort(-sims, kind="stable")[:candidates]]

        lex = {i: (r, s) for r, (i, s) in enumerate(lexical, start=1)}
        den = {i: (r, s) for r, (i, s) in enumerate(dense, start=1)}
        if mode == "hybrid":
            ranked = fuse(dict(lexical), dict(dense), self.keyword_weight(query))
        else:
            ranked = lexical if mode == "bm25" else dense

        return [
            Hit(
                chunk=self.chunks[i], rank=rank, score=score,
                bm25_rank=lex[i][0] if i in lex else None, bm25_score=lex[i][1] if i in lex else None,
                dense_rank=den[i][0] if i in den else None, similarity=den[i][1] if i in den else None,
            )
            for rank, (i, score) in enumerate(ranked[:k], start=1)
        ]
