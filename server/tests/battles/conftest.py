"""Fixtures shared by the battle runner tests."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ggskills.db.models import Battle, Skill, SkillFile, SkillVersion, User

SKILL = "frontend-design"
TASK = "Build a landing page"
SKILL_FILES = {"SKILL.md": b"---\nname: frontend-design\n---\nMake it bold.", "scripts/check.sh": b"echo ok\n"}


@pytest_asyncio.fixture
async def maker(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def seed(maker: async_sessionmaker[AsyncSession]):
    """Commits a battle (the runner uses its own sessions) and deletes everything it made afterwards."""
    made: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []

    async def _seed(*, skill_side: str) -> uuid.UUID:
        async with maker() as s:
            user = User(
                github_id=uuid.uuid4().int % 10**12,
                login="u" + uuid.uuid4().hex[:8],
                github_created_at=datetime(2015, 1, 1, tzinfo=UTC),
            )
            skill = Skill(
                repo="acme/" + uuid.uuid4().hex[:8],
                name=SKILL,
                path="skills/frontend-design",
                license="MIT",
                description="d",
                status="listed",
            )
            s.add_all([user, skill])
            await s.flush()
            version = SkillVersion(skill_id=skill.id, commit_sha="a" * 40, status="live")
            s.add(version)
            await s.flush()
            s.add_all(SkillFile(version_id=version.id, path=p, content=c) for p, c in SKILL_FILES.items())
            battle = Battle(
                user_id=user.id,
                skill_version_id=version.id,
                harness="fake",
                model="Fake 1",
                model_id="fake-1",
                task=TASK,
                skill_side=skill_side,
                status="running",
                started_at=datetime.now(UTC),
            )
            s.add(battle)
            await s.commit()
            made.append((battle.id, skill.id, user.id))
            return battle.id

    yield _seed

    async with maker() as s:
        for battle_id, skill_id, user_id in made:
            await s.execute(delete(Battle).where(Battle.id == battle_id))
            await s.execute(delete(Skill).where(Skill.id == skill_id))
            await s.execute(delete(User).where(User.id == user_id))
        await s.commit()
