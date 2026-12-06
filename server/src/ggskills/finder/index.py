"""Meaning search over the catalog: every playable skill's vector in one in-memory matrix, searched by cosine.

About 1,700 skills × 384 numbers is a few MB, so a query is one matrix product, well under a millisecond.
"""

import asyncio
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.catalog.github import source_url
from ggskills.db.models import Skill, SkillEmbedding, SkillVersion
from ggskills.finder.embed import Embedder

Sessionmaker = Callable[[], AbstractAsyncContextManager[AsyncSession]]

# New embeddings (after an import) show up within this long.
RELOAD_S = 300.0


@dataclass(frozen=True)
class Candidate:
    id: uuid.UUID
    name: str
    repo: str
    license: str
    category: str | None
    description: str
    stars: int
    source_url: str
    score: float


def _unit(rows: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(rows, axis=-1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


class SkillIndex:
    def __init__(self, sessionmaker: Sessionmaker, embedder: Embedder, reload_s: float = RELOAD_S) -> None:
        self.sessionmaker = sessionmaker
        self.embedder = embedder
        self.reload_s = reload_s
        self._skills: list[Candidate] = []
        self._rows: dict[uuid.UUID, int] = {}
        self._matrix = np.zeros((0, 0), dtype=np.float32)
        self._loaded_at: float | None = None
        self._lock = asyncio.Lock()

    async def _load(self) -> None:
        query = (
            select(Skill, SkillVersion.commit_sha, SkillEmbedding.vector)
            .join(SkillVersion, (SkillVersion.skill_id == Skill.id) & (SkillVersion.status == "live"))
            .join(SkillEmbedding, SkillEmbedding.skill_id == Skill.id)
            .where(Skill.status == "listed", SkillEmbedding.model == self.embedder.model)
        )
        async with self.sessionmaker() as session:
            rows = (await session.execute(query)).all()
        self._skills = [
            Candidate(
                id=s.id,
                name=s.name,
                repo=s.repo,
                license=s.license,
                category=s.category,
                description=s.description,
                stars=s.stars,
                source_url=source_url(s.repo, s.path, sha),
                score=0.0,
            )
            for s, sha, _ in rows
        ]
        self._rows = {c.id: i for i, c in enumerate(self._skills)}
        self._matrix = _unit(np.asarray([v for *_, v in rows], dtype=np.float32)) if rows else self._matrix
        self._loaded_at = time.monotonic()

    async def _fresh(self) -> None:
        async with self._lock:
            if self._loaded_at is None or time.monotonic() - self._loaded_at > self.reload_s:
                await self._load()

    async def search(self, query: str, k: int = 8) -> list[Candidate]:
        """The `k` playable skills closest in meaning to `query`, closest first."""
        await self._fresh()
        if not self._skills:
            return []
        vector = await asyncio.to_thread(self.embedder.embed_query, query)
        scores = self._matrix @ _unit(np.asarray(vector, dtype=np.float32))
        top = np.argsort(-scores, kind="stable")[:k]
        return [replace(self._skills[i], score=float(scores[i])) for i in top]

    async def closeness(self, query: str, ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
        """How close in meaning each of these skills is to `query` (cosine); skills not in the index are left out."""
        await self._fresh()
        rows = [(i, self._rows[i]) for i in ids if i in self._rows]
        if not rows:
            return {}
        vector = _unit(np.asarray(await asyncio.to_thread(self.embedder.embed_query, query), dtype=np.float32))
        return {i: float(self._matrix[r] @ vector) for i, r in rows}
