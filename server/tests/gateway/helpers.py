import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from ggskills.db.models import Battle, Skill, SkillVersion, User


async def make_battle(session) -> uuid.UUID:
    user = User(
        github_id=abs(hash(uuid.uuid4())) % 10**9,
        login="u" + uuid.uuid4().hex[:8],
        github_created_at=datetime(2015, 1, 1, tzinfo=UTC),
    )
    skill = Skill(
        repo="acme/" + uuid.uuid4().hex[:6],
        name="tdd",
        path="p",
        license="MIT",
        description="d",
        installs=0,
        status="candidate",
    )
    session.add_all([user, skill])
    await session.flush()
    version = SkillVersion(skill_id=skill.id, commit_sha="a" * 40, status="live")
    session.add(version)
    await session.flush()
    battle = Battle(
        user_id=user.id,
        skill_version_id=version.id,
        harness="claude-code",
        model="Sonnet",
        model_id="m",
        task="t",
        skill_side="a",
        status="running",
    )
    session.add(battle)
    await session.flush()
    return battle.id


def shared_sessionmaker(session):
    """A sessionmaker stand-in that hands out the test's rolled-back session without closing it."""

    @asynccontextmanager
    async def ctx():
        yield session

    return ctx
