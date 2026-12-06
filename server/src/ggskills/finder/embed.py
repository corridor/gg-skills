"""Skill text as vectors, from a small local sentence-embedding model: no API calls and no tokens."""

import hashlib
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import Skill, SkillEmbedding

MODEL = "BAAI/bge-small-en-v1.5"
BATCH = 64


class Embedder(Protocol):
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedder:
    """bge-small through fastembed (ONNX on the CPU). Downloads the model (~130 MB) on first use."""

    def __init__(self, model: str = MODEL, cache_dir: str | None = None) -> None:
        # not installed on Intel macOS; Docker and Linux have it
        from fastembed import TextEmbedding  # ty: ignore[import-not-found]

        self.model = model
        self._model = TextEmbedding(model_name=model, cache_dir=cache_dir or None)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        # bge wants searches phrased as queries; fastembed adds its query instruction
        return next(iter(self._model.query_embed(text))).tolist()


def skill_text(name: str, category: str | None, description: str) -> str:
    """What a skill is embedded as: its name in words, its category, and its description."""
    return ". ".join(part for part in (name.replace("-", " ").replace("_", " "), category or "", description) if part)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def embed_catalog(session: AsyncSession, embedder: Embedder) -> int:
    """Embeds every listed skill that has no vector, or whose text or model changed. Returns how many it embedded."""
    rows = (
        await session.execute(
            select(
                Skill.id, Skill.name, Skill.category, Skill.description, SkillEmbedding.text_hash, SkillEmbedding.model
            )
            .outerjoin(SkillEmbedding, SkillEmbedding.skill_id == Skill.id)
            .where(Skill.status == "listed")
        )
    ).all()
    todo = []
    for skill_id, name, category, description, old_hash, old_model in rows:
        text = skill_text(name, category, description)
        digest = text_hash(text)
        if old_hash != digest or old_model != embedder.model:
            todo.append((skill_id, text, digest))
    for start in range(0, len(todo), BATCH):
        batch = todo[start : start + BATCH]
        vectors = embedder.embed([text for _, text, _ in batch])
        for (skill_id, _, digest), vector in zip(batch, vectors, strict=True):
            values = {"model": embedder.model, "text_hash": digest, "vector": vector}
            await session.execute(
                insert(SkillEmbedding)
                .values(skill_id=skill_id, **values)
                .on_conflict_do_update(index_elements=[SkillEmbedding.skill_id], set_=values)
            )
        await session.flush()
    return len(todo)
