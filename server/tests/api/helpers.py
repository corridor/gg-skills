import secrets
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.api.app import create_app
from ggskills.api.auth import GitHubUser
from ggskills.api.signin import GoogleOAuth
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatEvent, Skill, SkillVersion, User
from ggskills.finder.agent import SkillFinder
from ggskills.mail import Mailer
from ggskills.moderation import ModerationResult
from ggskills.siwc.oauth import SIWCClient

SECRET = "test-secret-key-" + "x" * 32
PUBLIC_URL = "http://web.test"


def api_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://unused/unused",
        "secret_key": SECRET,
        "public_url": PUBLIC_URL,
        "dev_login": True,
        "github_client_id": "test-client",
        "anthropic_api_key": "",
        "openai_api_key": "",
        "codex_models": [],
        "chats_per_user_per_day": 20,
        "daily_spend_ceiling_usd": 50.0,
        "max_turns": 5,
    }
    values.update(overrides)
    return Settings(**values)


class FakeModerator:
    def __init__(self, result: ModerationResult | None = None, error: Exception | None = None) -> None:
        self.result = result or ModerationResult(allowed=True, reason="")
        self.error = error
        self.seen: list[str] = []

    async def check(self, text: str) -> ModerationResult:
        self.seen.append(text)
        if self.error is not None:
            raise self.error
        return self.result


class MemoryFileStore:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes) -> None:
        self.data[key] = data

    async def get(self, key: str) -> bytes:
        try:
            return self.data[key]
        except KeyError:
            raise FileNotFoundError(key) from None


class FakeGitHub:
    def __init__(self, user: GitHubUser | None = None) -> None:
        self.user = user or GitHubUser(id=583231, login="octocat", created_at=datetime(2011, 1, 25, tzinfo=UTC))
        self.codes: list[str] = []

    def authorize_url(self, state: str) -> str:
        return f"https://github.test/login/oauth/authorize?state={state}"

    async def exchange_code(self, code: str) -> str:
        self.codes.append(code)
        return "gho_fake"

    async def get_user(self, token: str) -> GitHubUser:
        assert token == "gho_fake"
        return self.user


Sessionmaker = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class Api:
    """The API app under test plus its fakes; each client() has its own cookie jar."""

    def __init__(
        self,
        sessionmaker: Sessionmaker,
        *,
        settings: Settings | None = None,
        moderator: FakeModerator | None = None,
        files: MemoryFileStore | None = None,
        github: FakeGitHub | None = None,
        google: GoogleOAuth | None = None,
        mailer: Mailer | None = None,
        siwc: SIWCClient | None = None,
        finder: SkillFinder | None = None,
    ) -> None:
        self.settings = settings or api_settings()
        self.moderator = moderator or FakeModerator()
        self.files = files or MemoryFileStore()
        self.github = github or FakeGitHub()
        self.finder = finder
        self.app = create_app(
            self.settings,
            sessionmaker,
            self.moderator,
            self.files,
            self.github,
            google_oauth=google,
            mailer=mailer,
            siwc_client=siwc,
            skill_finder=finder,
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://testserver")

    @asynccontextmanager
    async def signed_in(self, login: str, *, consent: bool = True) -> AsyncGenerator[httpx.AsyncClient]:
        async with self.client() as c:
            r = await c.post("/auth/dev-login", json={"login": login})
            assert r.status_code == 200, r.text
            if consent:
                assert (await c.post("/api/me/consent")).status_code == 204
            yield c


def chat_body(skill_id: uuid.UUID | str, **overrides: Any) -> dict[str, Any]:
    return {
        "skill_id": str(skill_id),
        "harness": "claude-code",
        "model": "Sonnet 5.5",
        "task": "Build a landing page for a bakery",
        **overrides,
    }


async def make_user(session: AsyncSession, login: str | None = None, *, age_days: int = 400) -> User:
    user = User(
        github_id=secrets.randbelow(10**9) + 1,
        login=login or "u" + uuid.uuid4().hex[:8],
        github_created_at=datetime.now(UTC) - timedelta(days=age_days),
    )
    session.add(user)
    await session.flush()
    return user


async def user_by_login(session: AsyncSession, login: str) -> User:
    return (await session.scalars(select(User).where(User.login == login))).one()


async def make_skill(
    session: AsyncSession,
    *,
    name: str | None = None,
    repo: str | None = None,
    status: str = "listed",
    version_status: str = "live",
    installs: int = 0,
) -> tuple[Skill, SkillVersion]:
    tag = uuid.uuid4().hex[:6]
    skill = Skill(
        repo=repo or f"acme-{tag}/skills",
        name=name or f"skill-{tag}",
        path="skills/x",
        license="MIT",
        description="Does a thing",
        category="Frontend",
        example_tasks=["Build a landing page for a coffee shop"],
        installs=installs,
        status=status,
    )
    session.add(skill)
    await session.flush()
    version = SkillVersion(skill_id=skill.id, commit_sha=uuid.uuid4().hex + "abcdefgh", status=version_status)
    session.add(version)
    await session.flush()
    return skill, version


async def make_chat(
    session: AsyncSession,
    *,
    user: User,
    version: SkillVersion,
    status: str = "ready",
    skill_side: str = "a",
    **fields: Any,
) -> Chat:
    values: dict[str, Any] = {
        "harness": "claude-code",
        "model": "Sonnet 5.5",
        "model_id": "claude-sonnet-5-5",
        "task": "Build a landing page for a bakery",
        "skill_loaded": True,
        **fields,
    }
    chat = Chat(user_id=user.id, skill_version_id=version.id, status=status, skill_side=skill_side, **values)
    session.add(chat)
    await session.flush()
    return chat


async def add_event(
    session: AsyncSession,
    chat_id: uuid.UUID,
    side: str,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    hidden: bool = False,
    turn: int = 1,
) -> ChatEvent:
    row = ChatEvent(chat_id=chat_id, side=side, turn=turn, kind=kind, payload=payload or {}, hidden_before_vote=hidden)
    session.add(row)
    await session.flush()
    return row


def shown(rows: list[ChatEvent]) -> list[dict[str, Any]]:
    """What the API should show for these visible rows: ids are 1-based positions, never ChatEvent.id."""
    return [
        {"id": n, "side": row.side, "turn": row.turn, "kind": row.kind, "payload": row.payload}
        for n, row in enumerate(rows, start=1)
    ]


def parse_sse(text: str) -> list[dict[str, str]]:
    messages = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            name, _, value = line.partition(":")
            fields[name] = value.removeprefix(" ")
        if fields:
            messages.append(fields)
    return messages


class Committed:
    """Rows that are really committed (for code that opens its own connections), deleted afterwards."""

    def __init__(self, maker: async_sessionmaker[AsyncSession], url: str) -> None:
        self.maker = maker
        self.url = url
        self.logins: list[str] = []
        self.skill_ids: list[uuid.UUID] = []

    def login(self) -> str:
        login = "c" + uuid.uuid4().hex[:10]
        self.logins.append(login)
        return login

    async def skill(self, session: AsyncSession) -> tuple[Skill, SkillVersion]:
        skill, version = await make_skill(session)
        self.skill_ids.append(skill.id)
        return skill, version

    async def cleanup(self) -> None:
        async with self.maker() as s:
            user_ids = select(User.id).where(User.login.in_(self.logins))
            version_ids = select(SkillVersion.id).where(SkillVersion.skill_id.in_(self.skill_ids))
            await s.execute(delete(Chat).where(Chat.user_id.in_(user_ids) | Chat.skill_version_id.in_(version_ids)))
            await s.execute(delete(Skill).where(Skill.id.in_(self.skill_ids)))
            await s.execute(delete(User).where(User.login.in_(self.logins)))
            await s.commit()
