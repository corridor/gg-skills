"""Skill file storage: each file's bytes live once in skill_blobs, keyed by sha256."""

import hashlib
import uuid
from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import SkillBlob, SkillFile


def folder_digest(files: Mapping[str, bytes]) -> str:
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(files[path]).digest())
    return h.hexdigest()


async def save_files(session: AsyncSession, version_id: uuid.UUID, files: Mapping[str, bytes]) -> None:
    hashes = {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}
    if hashes:
        blobs = {h: files[p] for p, h in hashes.items()}
        await session.execute(
            insert(SkillBlob)
            .values([{"sha256": h, "content": c} for h, c in blobs.items()])
            .on_conflict_do_nothing(index_elements=["sha256"])
        )
    session.add_all(SkillFile(version_id=version_id, path=p, blob_sha256=h) for p, h in hashes.items())
    await session.flush()


async def load_files(session: AsyncSession, version_id: uuid.UUID, path: str | None = None) -> dict[str, bytes]:
    query = (
        select(SkillFile.path, SkillBlob.content)
        .join(SkillBlob, SkillBlob.sha256 == SkillFile.blob_sha256)
        .where(SkillFile.version_id == version_id)
    )
    if path is not None:
        query = query.where(SkillFile.path == path)
    return {p: c for p, c in (await session.execute(query)).all()}
