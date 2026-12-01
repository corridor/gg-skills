import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from ggskills.db.models import Battle, Skill, SkillVersion, User

pytestmark = pytest.mark.docker


def _skill(repo: str = "acme/skills", name: str = "tdd") -> Skill:
    return Skill(
        repo=repo,
        name=name,
        path="skills/tdd",
        license="MIT",
        description="Test-driven development",
        installs=0,
        status="candidate",
    )


async def test_battle_round_trip(db_session):
    user = User(github_id=1, login="octocat", github_created_at=datetime(2015, 1, 1, tzinfo=UTC))
    skill = _skill()
    db_session.add_all([user, skill])
    await db_session.flush()
    version = SkillVersion(skill_id=skill.id, commit_sha="a" * 40, status="live")
    db_session.add(version)
    await db_session.flush()
    battle = Battle(
        user_id=user.id,
        skill_version_id=version.id,
        harness="claude-code",
        model="Sonnet",
        model_id="claude-sonnet-4-5",
        task="Write a function",
        skill_side="a",
        status="queued",
    )
    db_session.add(battle)
    await db_session.flush()
    battle_id = battle.id
    db_session.expire_all()

    loaded = await db_session.get(Battle, battle_id)
    assert isinstance(battle_id, uuid.UUID)
    assert loaded.status == "queued"
    assert loaded.turn == 1
    assert loaded.counted is False
    assert loaded.sessions == {}


async def test_skill_unique_repo_name(db_session):
    db_session.add(_skill())
    await db_session.flush()
    db_session.add(_skill())
    with pytest.raises(IntegrityError):
        await db_session.flush()
