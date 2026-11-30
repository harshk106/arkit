"""Semantic cache with guards.

Similarity alone is unsafe: "10 seats on the pro plan" and "12 seats on the pro plan"
are ~identical to an embedding but need different answers. A hit therefore requires
(a) cosine >= threshold AND (b) identical guard tokens (numbers + known entities).

The embedding is a hashed bag of unigrams/bigrams so the repo has zero dependencies.
Swap `_vec` for a real embedding model and an ANN index in production.
"""
from __future__ import annotations

import math
import re
import zlib

_WORD = re.compile(r"[a-z0-9]+")
_NUM = re.compile(r"\d+(?:\.\d+)?")


class SemanticCache:
    def __init__(self, threshold: float = 0.9, dim: int = 512, entities: tuple = ()):
        self.threshold = threshold
        self.dim = dim
        self.entities = set(entities)
        self.items: list[tuple[str, dict, frozenset, str]] = []
        self.hits = 0
        self.misses = 0
        self.guard_blocks = 0

    def _tokens(self, text: str) -> list[str]:
        return _WORD.findall(text.lower())

    def _vec(self, toks: list[str]) -> dict[int, float]:
        v: dict[int, float] = {}
        for f in toks + [a + "_" + b for a, b in zip(toks, toks[1:])]:
            i = zlib.crc32(f.encode()) % self.dim
            v[i] = v.get(i, 0.0) + 1.0
        n = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {i: x / n for i, x in v.items()}

    @staticmethod
    def _dot(a: dict, b: dict) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(x * b.get(i, 0.0) for i, x in a.items())

    def _guard(self, text: str, toks: list[str]) -> frozenset:
        return frozenset(_NUM.findall(text)) | frozenset(t for t in toks if t in self.entities)

    def get(self, role: str, text: str):
        toks = self._tokens(text)
        vec, guard = self._vec(toks), self._guard(text, toks)
        best, blocked = None, False
        for r, v, g, value in self.items:
            if r != role:
                continue
            sim = self._dot(vec, v)
            if sim < self.threshold:
                continue
            if g != guard:
                blocked = True
                continue
            if best is None or sim > best[1]:
                best = (value, sim)
        if best:
            self.hits += 1
            return best
        if blocked:
            self.guard_blocks += 1
        self.misses += 1
        return None

    def put(self, role: str, text: str, value: str) -> None:
        toks = self._tokens(text)
        vec, guard = self._vec(toks), self._guard(text, toks)
        for r, v, g, _ in self.items:
            if r == role and g == guard and self._dot(vec, v) > 0.999:
                return
        self.items.append((role, vec, guard, value))
