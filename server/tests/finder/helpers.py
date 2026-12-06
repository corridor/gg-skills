"""A stand-in embedding model: word overlap as vectors, so tests need no model download."""

import hashlib
import re
from collections.abc import Sequence

DIMS = 64


def _vector(text: str) -> list[float]:
    v = [0.0] * DIMS
    for word in re.findall(r"[a-z]+", text.lower()):
        v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % DIMS] += 1.0
    return v


class FakeEmbedder:
    model = "fake-words"

    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [_vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return _vector(text)
