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
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills import billing
from ggskills.config import Settings
from ggskills.db.models import User
from ggskills.game.store import join_player
from ggskills.siwc.store import is_connected

log = logging.getLogger(__name__)

Sessionmaker = Callable[[], AbstractAsyncContextManager[AsyncSession]]

SESSION_USER = "uid"
SESSION_STATE = "oauth_state"
# the browser's player in the daily game, until it signs in
SESSION_PLAYER = "player"
# the first name Google gave, to start from when choosing a name
SESSION_SUGGESTED_NAME = "suggested_name"
DEV_ACCOUNT_AGE = timedelta(days=400)
LOCAL_TESTER = "local-tester"


def error_response(status: int, code: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": code, **extra}, status_code=status)


@dataclass(frozen=True)
class GitHubUser:
    id: int
    login: str
    created_at: datetime
    # the account's verified email addresses
    emails: tuple[str, ...] = ()


class GitHubOAuth(Protocol):
    def authorize_url(self, state: str) -> str: ...

    async def exchange_code(self, code: str) -> str: ...

    async def get_user(self, token: str) -> GitHubUser: ...


class GitHubOAuthError(ValueError):
    pass


class GitHubOAuthClient:
    """GitHub's web OAuth flow. It asks only for `user:email`, to read the verified emails that pick admins."""

    AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
    TOKEN_URL = "https://github.com/login/oauth/access_token"
    USER_URL = "https://api.github.com/user"
    EMAILS_URL = "https://api.github.com/user/emails"
    SCOPE = "user:email"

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
        query = {"client_id": self.client_id, "redirect_uri": self.redirect_uri, "state": state, "scope": self.SCOPE}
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
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with self._client() as client:
            r = await client.get(self.USER_URL, headers=headers)
            r.raise_for_status()
            body = r.json()
            # Without the scope (an older grant) this is a 404 or 403: no emails, so no admin.
            er = await client.get(self.EMAILS_URL, headers=headers)
        listed = er.json() if er.status_code == 200 else []
        emails = tuple(
            str(e["email"])
            for e in (listed if isinstance(listed, list) else [])
            if isinstance(e, dict) and e.get("verified") is True and isinstance(e.get("email"), str)
        )
        return GitHubUser(
            id=int(body["id"]), login=str(body["login"]), created_at=_utc(body["created_at"]), emails=emails
        )


def admin_email(emails: tuple[str, ...], domain: str) -> str | None:
    """The first of a person's verified emails on the admin domain, if any."""
    suffix = "@" + domain.casefold()
    return next((e for e in emails if domain and e.casefold().endswith(suffix)), None)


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
        "name": user.name or user.login,
        "github_login": user.login,
        "is_admin": user.is_admin,
        "consented": user.consented_at is not None,
        "chatgpt_connected": connected,
        "chatgpt_welcome_pending": connected and not user.chatgpt_welcome_seen,
    }


async def _upsert_user(
    session: AsyncSession,
    github_id: int,
    login: str,
    github_created_at: datetime,
    email: str | None = None,
    *,
    admin_login: bool = False,
) -> User:
    """Inserts or updates by GitHub id in one statement, so two sign-ins at once can't collide.

    Admin follows the email and the admin list on every sign-in: someone who loses their Corridor address, or
    leaves the list, stops being an admin."""
    fields = {
        "login": login,
        "github_created_at": github_created_at,
        "email": email,
        "is_admin": email is not None or admin_login,
    }
    stmt = (
        insert(User)
        .values(github_id=github_id, **fields)
        .on_conflict_do_update(index_elements=[User.github_id], set_=fields)
        .returning(User.id)
    )
    user_id = (await session.execute(stmt)).scalar_one()
    return await session.get_one(User, user_id, populate_existing=True)


async def _add_github(session: AsyncSession, user: User | None, github_id: int) -> None:
    """Someone signed in another way who now signs in with GitHub keeps their account, unless that GitHub account
    already has its own."""
    if user is None or user.github_id is not None:
        return
    if await session.scalar(select(User.id).where(User.github_id == github_id)) is None:
        user.github_id = github_id
        await session.flush()


def _spend_json(spend: billing.Spend) -> dict[str, Any]:
    return {
        "input_tokens": spend.input_tokens,
        "cache_read_tokens": spend.cache_read_tokens,
        "output_tokens": spend.output_tokens,
        "cost_usd": round(spend.cost_usd, 4),
    }


async def join_browsers_player(request: Request, session: AsyncSession, user: User) -> None:
    """Gives the user what this browser played in the daily game before signing in. Runs before sign_in."""
    raw = request.session.get(SESSION_PLAYER)
    try:
        player_id = uuid.UUID(raw) if isinstance(raw, str) else None
    except ValueError:
        player_id = None
    if player_id is not None:
        await join_player(session, player_id, user.id)
        await session.refresh(user)


def sign_in(request: Request, user: User) -> None:
    request.session.clear()  # a fresh session on sign-in
    request.session[SESSION_USER] = str(user.id)


def _dev_github_id(login: str) -> int:
    # negative, so it can never be a real GitHub account's id
    return -(int.from_bytes(hashlib.sha256(login.casefold().encode()).digest()[:6]) + 1)


class DevLogin(BaseModel):
    login: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
    # treated as verified, since dev login only exists on a local stack
    email: str | None = None


def router(settings: Settings, sessionmaker: Sessionmaker, github: GitHubOAuth) -> APIRouter:
    r = APIRouter()

    @r.get("/auth/github/login")
    async def github_login(request: Request) -> Response:
        if settings.dev_login and not settings.github_client_id:
            # A local stack with no GitHub app: sign in as the local tester instead of sending the visitor to a
            # GitHub page that can't exist. The tester is the developer, so an admin: no daily limits, admin views.
            async with sessionmaker() as session:
                await _add_github(session, await current_user(request, session), _dev_github_id(LOCAL_TESTER))
                user = await _upsert_user(
                    session,
                    _dev_github_id(LOCAL_TESTER),
                    LOCAL_TESTER,
                    datetime.now(UTC) - DEV_ACCOUNT_AGE,
                    admin_login=True,
                )
                await join_browsers_player(request, session, user)
                await session.commit()
            sign_in(request, user)
            return RedirectResponse(settings.public_url, status_code=302)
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
            email = admin_email(gh.emails, settings.admin_email_domain)
            listed = gh.login.casefold() in {a.casefold() for a in settings.admin_github_logins}
            await _add_github(session, await current_user(request, session), gh.id)
            user = await _upsert_user(session, gh.id, gh.login, gh.created_at, email, admin_login=listed)
            await join_browsers_player(request, session, user)
            await session.commit()
        sign_in(request, user)
        return RedirectResponse(settings.public_url, status_code=302)

    @r.post("/auth/logout")
    async def logout(request: Request) -> Response:
        request.session.clear()
        return Response(status_code=204)

    if settings.dev_login:

        @r.post("/auth/dev-login")
        async def dev_login(request: Request, body: DevLogin) -> Response:
            async with sessionmaker() as session:
                email = admin_email((body.email,) if body.email else (), settings.admin_email_domain)
                user = await _upsert_user(
                    session, _dev_github_id(body.login), body.login, datetime.now(UTC) - DEV_ACCOUNT_AGE, email
                )
                await join_browsers_player(request, session, user)
                await session.commit()
                me = await me_json(settings, session, user)
            sign_in(request, user)
            return JSONResponse(me, headers={"Cache-Control": "private, no-store"})

    @r.get("/api/me")
    async def me(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            body = await me_json(settings, session, user)
            if body["name"] is None:
                body["suggested_name"] = request.session.get(SESSION_SUGGESTED_NAME, "")
            return JSONResponse(body, headers={"Cache-Control": "private, no-store"})

    @r.get("/api/me/usage")
    async def usage(request: Request) -> Response:
        """Visitors see only how much of today's limit they've used; admins have no limit and see tokens and cost."""
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            resets = billing.resets_at().isoformat()
            if not billing.unlimited(user):
                used = await billing.usage_fraction(session, settings, user)
                body: dict[str, Any] = {"limited": True, "used": round(used, 4), "resets_at": resets}
            else:
                today = await billing.spend_by_model(session, settings, since=billing.midnight_utc(), user_id=user.id)
                month = await billing.spend_by_model(
                    session, settings, since=billing.month_start_utc(), user_id=user.id
                )
                ever = await billing.spend_by_model(session, settings, user_id=user.id)
                body = {
                    "limited": False,
                    "resets_at": resets,
                    "today": _spend_json(billing.total(today)),
                    "this_month": _spend_json(billing.total(month)),
                    "all_time": _spend_json(billing.total(ever)),
                    "by_model": [
                        {"model": model, **_spend_json(spend)}
                        for model, spend in sorted(ever.items(), key=lambda kv: -kv[1].cost_usd)
                    ],
                }
            return JSONResponse(body, headers={"Cache-Control": "private, no-store"})

    @r.get("/api/admin/spend")
    async def site_spend(request: Request) -> Response:
        """What the whole site has cost Corridor, by window, model, and visitor; for admins only."""
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if not user.is_admin:
                return error_response(403, "admin_only")
            today = await billing.spend_by_model(session, settings, since=billing.midnight_utc())
            month = await billing.spend_by_model(session, settings, since=billing.month_start_utc())
            ever = await billing.spend_by_model(session, settings)
            top = await billing.spend_by_user(session, settings, since=billing.month_start_utc())
            body = {
                "ceiling_usd": settings.daily_spend_ceiling_usd,
                "resets_at": billing.resets_at().isoformat(),
                "today": _spend_json(billing.total(today)),
                "this_month": _spend_json(billing.total(month)),
                "all_time": _spend_json(billing.total(ever)),
                "by_model": [
                    {"model": model, **_spend_json(spend)}
                    for model, spend in sorted(ever.items(), key=lambda kv: -kv[1].cost_usd)
                ],
                "top_users": [{"name": u.name, "chats": u.chats, **_spend_json(u.spend)} for u in top],
                "finder": {
                    "today": _spend_json(await billing.finder_spend(session, settings, since=billing.midnight_utc())),
                    "this_month": _spend_json(
                        await billing.finder_spend(session, settings, since=billing.month_start_utc())
                    ),
                    "all_time": _spend_json(await billing.finder_spend(session, settings)),
                },
            }
            return JSONResponse(body, headers={"Cache-Control": "private, no-store"})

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
