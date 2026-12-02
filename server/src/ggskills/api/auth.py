"""Sign-in (GitHub OAuth, plus a dev login for local use), consent, and the signed-in user."""

import hashlib
import hmac
import logging
import secrets
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.config import Settings
from ggskills.db.models import User
from ggskills.siwc.store import is_connected

log = logging.getLogger(__name__)

Sessionmaker = Callable[[], AbstractAsyncContextManager[AsyncSession]]

SESSION_USER = "uid"
SESSION_STATE = "oauth_state"
DEV_ACCOUNT_AGE = timedelta(days=400)


def error_response(status: int, code: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": code, **extra}, status_code=status)


@dataclass(frozen=True)
class GitHubUser:
    id: int
    login: str
    created_at: datetime


class GitHubOAuth(Protocol):
    def authorize_url(self, state: str) -> str: ...

    async def exchange_code(self, code: str) -> str: ...

    async def get_user(self, token: str) -> GitHubUser: ...


class GitHubOAuthError(ValueError):
    pass


class GitHubOAuthClient:
    """GitHub's web OAuth flow. No scopes are asked for: GET /user returns the public profile without any."""

    AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
    TOKEN_URL = "https://github.com/login/oauth/access_token"
    USER_URL = "https://api.github.com/user"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport, timeout=10.0)

    def authorize_url(self, state: str) -> str:
        query = {"client_id": self.client_id, "redirect_uri": self.redirect_uri, "state": state}
        return f"{self.AUTHORIZE_URL}?{urlencode(query)}"

    async def exchange_code(self, code: str) -> str:
        async with self._client() as client:
            r = await client.post(
                self.TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                },
                headers={"Accept": "application/json"},
            )
        r.raise_for_status()
        body = r.json()
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            error = body.get("error") if isinstance(body, dict) else None
            raise GitHubOAuthError(f"no access token from GitHub: {error}")
        return token

    async def get_user(self, token: str) -> GitHubUser:
        async with self._client() as client:
            r = await client.get(
                self.USER_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
        r.raise_for_status()
        body = r.json()
        return GitHubUser(id=int(body["id"]), login=str(body["login"]), created_at=_utc(body["created_at"]))


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def current_user(request: Request, session: AsyncSession) -> User | None:
    raw = request.session.get(SESSION_USER)
    if not isinstance(raw, str):
        return None
    try:
        user_id = uuid.UUID(raw)
    except ValueError:
        return None
    return await session.get(User, user_id, populate_existing=True)


async def me_json(settings: Settings, session: AsyncSession, user: User) -> dict[str, Any]:
    connected = settings.siwc_enabled and await is_connected(session, user.id, client_id=settings.siwc_client_id)
    return {
        "login": user.login,
        "consented": user.consented_at is not None,
        "chatgpt_connected": connected,
        "chatgpt_welcome_pending": connected and not user.chatgpt_welcome_seen,
    }


async def _upsert_user(session: AsyncSession, github_id: int, login: str, github_created_at: datetime) -> User:
    """Inserts or updates by GitHub id in one statement, so two sign-ins at once can't collide."""
    stmt = (
        insert(User)
        .values(github_id=github_id, login=login, github_created_at=github_created_at)
        .on_conflict_do_update(
            index_elements=[User.github_id], set_={"login": login, "github_created_at": github_created_at}
        )
        .returning(User.id)
    )
    user_id = (await session.execute(stmt)).scalar_one()
    return await session.get_one(User, user_id, populate_existing=True)


def _sign_in(request: Request, user: User) -> None:
    request.session.clear()  # a fresh session on sign-in
    request.session[SESSION_USER] = str(user.id)


def _dev_github_id(login: str) -> int:
    # negative, so it can never be a real GitHub account's id
    return -(int.from_bytes(hashlib.sha256(login.casefold().encode()).digest()[:6]) + 1)


class DevLogin(BaseModel):
    login: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")


def router(settings: Settings, sessionmaker: Sessionmaker, github: GitHubOAuth) -> APIRouter:
    r = APIRouter()

    @r.get("/auth/github/login")
    async def github_login(request: Request) -> Response:
        state = secrets.token_urlsafe(32)
        request.session[SESSION_STATE] = state
        return RedirectResponse(github.authorize_url(state), status_code=302)

    @r.get("/auth/github/callback")
    async def github_callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        expected = request.session.pop(SESSION_STATE, None)
        if error:  # e.g. the visitor declined on GitHub
            return RedirectResponse(settings.public_url, status_code=302)
        if not code or not isinstance(expected, str) or not hmac.compare_digest(state.encode(), expected.encode()):
            return error_response(400, "bad_oauth_state")
        try:
            gh = await github.get_user(await github.exchange_code(code))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.warning("GitHub sign-in failed: %s", type(exc).__name__)
            return error_response(502, "github_unavailable")
        async with sessionmaker() as session:
            user = await _upsert_user(session, gh.id, gh.login, gh.created_at)
            await session.commit()
        _sign_in(request, user)
        return RedirectResponse(settings.public_url, status_code=302)

    @r.post("/auth/logout")
    async def logout(request: Request) -> Response:
        request.session.clear()
        return Response(status_code=204)

    if settings.dev_login:

        @r.post("/auth/dev-login")
        async def dev_login(request: Request, body: DevLogin) -> Response:
            async with sessionmaker() as session:
                user = await _upsert_user(
                    session, _dev_github_id(body.login), body.login, datetime.now(UTC) - DEV_ACCOUNT_AGE
                )
                await session.commit()
                me = await me_json(settings, session, user)
            _sign_in(request, user)
            return JSONResponse(me, headers={"Cache-Control": "private, no-store"})

    @r.get("/api/me")
    async def me(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            return JSONResponse(await me_json(settings, session, user), headers={"Cache-Control": "private, no-store"})

    @r.post("/api/me/consent")
    async def consent(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if user.consented_at is None:
                user.consented_at = datetime.now(UTC)
                await session.commit()
        return Response(status_code=204)

    return r
