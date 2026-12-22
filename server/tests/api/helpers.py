import secrets
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api.app import create_app
from ggskills.api.auth import GitHubUser
from ggskills.api.signin import GoogleOAuth
from ggskills.config import Settings
from ggskills.db.models import Skill, SkillVersion, User
from ggskills.mail import Mailer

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
        "daily_spend_ceiling_usd": 50.0,
    }
    values.update(overrides)
    return Settings(**values)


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


def shared_sessionmaker(session: AsyncSession) -> Sessionmaker:
    """A sessionmaker stand-in that hands out the test's rolled-back session without closing it."""

    @asynccontextmanager
    async def ctx() -> AsyncGenerator[AsyncSession]:
        yield session

    return ctx


class Api:
    """The API app under test plus its fakes; each client() has its own cookie jar."""

    def __init__(
        self,
        sessionmaker: Sessionmaker,
        *,
        settings: Settings | None = None,
        github: FakeGitHub | None = None,
        google: GoogleOAuth | None = None,
        mailer: Mailer | None = None,
    ) -> None:
        self.settings = settings or api_settings()
        self.github = github or FakeGitHub()
        self.app = create_app(
            self.settings,
            sessionmaker,
            self.github,
            google_oauth=google,
            mailer=mailer,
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
