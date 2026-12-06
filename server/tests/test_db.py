import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ggskills.db.models import Chat, ChatClosure, ChatFollowup, ChatGPTConnection, Skill, SkillVersion, User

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


async def test_chat_round_trip(db_session):
    user = User(github_id=1, login="octocat", github_created_at=datetime(2015, 1, 1, tzinfo=UTC))
    skill = _skill()
    db_session.add_all([user, skill])
    await db_session.flush()
    version = SkillVersion(skill_id=skill.id, commit_sha="a" * 40, status="live")
    db_session.add(version)
    await db_session.flush()
    chat = Chat(
        user_id=user.id,
        skill_version_id=version.id,
        harness="claude-code",
        model="Sonnet",
        model_id="claude-sonnet-4-5",
        task="Write a function",
        skill_side="a",
        status="queued",
    )
    db_session.add(chat)
    await db_session.flush()
    chat_id = chat.id
    db_session.expire_all()

    loaded = await db_session.get(Chat, chat_id)
    assert isinstance(chat_id, uuid.UUID)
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


async def _chat(db_session) -> Chat:
    user = User(github_id=2, login="hubot", github_created_at=datetime(2015, 1, 1, tzinfo=UTC))
    skill = _skill(name="followups")
    db_session.add_all([user, skill])
    await db_session.flush()
    version = SkillVersion(skill_id=skill.id, commit_sha="b" * 40, status="live")
    db_session.add(version)
    await db_session.flush()
    chat = Chat(
        user_id=user.id,
        skill_version_id=version.id,
        harness="claude-code",
        model="Sonnet 5.5",
        model_id="claude-sonnet-5-5",
        task="Write a function",
        skill_side="b",
        status="ready",
    )
    db_session.add(chat)
    await db_session.flush()
    return chat


async def test_followup_closure_and_sandboxes_closed_at(db_session):
    chat = await _chat(db_session)
    assert chat.sandboxes_closed_at is None
    db_session.add(ChatFollowup(chat_id=chat.id, turn=2, text="Add a footer"))
    db_session.add(ChatClosure(chat_id=chat.id))
    chat.sandboxes_closed_at = datetime.now(UTC)
    await db_session.flush()
    chat_id = chat.id
    db_session.expire_all()

    followup = (await db_session.scalars(select(ChatFollowup).where(ChatFollowup.chat_id == chat_id))).one()
    assert (followup.turn, followup.text, followup.status) == (2, "Add a footer", "queued")
    assert (await db_session.get(ChatClosure, chat_id)) is not None
    loaded = await db_session.get(Chat, chat_id, populate_existing=True)
    assert loaded is not None and loaded.sandboxes_closed_at is not None


async def test_followup_status_is_checked(db_session):
    chat = await _chat(db_session)
    db_session.add(ChatFollowup(chat_id=chat.id, turn=2, text="x", status="lost"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_chatgpt_connection_and_billing_columns(db_session):
    chat = await _chat(db_session)
    assert chat.billing == "corridor"
    db_session.add(
        ChatGPTConnection(
            user_id=chat.user_id,
            client_id="oaiapp_x",
            account_id="sub-1",
            access_token_enc=b"a",
            refresh_token_enc=b"r",
            id_token_enc=b"i",
            scopes=["openid", "chatgpt.tokens.use.direct"],
            expires_at=datetime.now(UTC),
        )
    )
    await db_session.flush()
    chat.billing = "nobody"
    with pytest.raises(IntegrityError):
        await db_session.flush()
