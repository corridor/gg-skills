"""Signing in without GitHub: with Google, or with a code sent by email."""

import hashlib
import hmac
import logging
import re
import secrets
import smtplib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api.auth import (
    SESSION_STATE,
    SESSION_SUGGESTED_NAME,
    Sessionmaker,
    current_user,
    error_response,
    join_browsers_player,
    me_json,
    sign_in,
)
from ggskills.config import Settings
from ggskills.db.models import EmailCode, User
from ggskills.mail import Mailer

log = logging.getLogger(__name__)

SESSION_CODE = "email_code"
CODE_LIFETIME = timedelta(minutes=10)
CODE_TRIES = 5
CODES_PER_ADDRESS_PER_HOUR = 5
MAX_NAME_CHARS = 24
NO_STORE = {"Cache-Control": "private, no-store"}
_ADDRESS = re.compile(r"[^\s@<>()\[\],;:\\\"]+@[^\s@<>()\[\],;:\\\"]+\.[^\s@<>()\[\],;:\\\".]{2,}")


@dataclass(frozen=True)
class GoogleUser:
    id: str
    # only when Google has verified it
    email: str | None
    first_name: str


class GoogleOAuth(Protocol):
    def authorize_url(self, state: str) -> str: ...

    async def get_user(self, code: str) -> GoogleUser: ...


class GoogleOAuthClient:
    """Google's web OAuth flow, for who someone is and nothing else of theirs."""

    AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    USER_URL = "https://openidconnect.googleapis.com/v1/userinfo"

    def __init__(
        self, client_id: str, client_secret: str, redirect_uri: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.transport = transport

    def authorize_url(self, state: str) -> str:
        query = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
        }
        return f"{self.AUTHORIZE_URL}?{urlencode(query)}"

    async def get_user(self, code: str) -> GoogleUser:
        async with httpx.AsyncClient(transport=self.transport, timeout=10.0) as client:
            r = await client.post(
                self.TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": self.redirect_uri,
                },
            )
            r.raise_for_status()
            r = await client.get(self.USER_URL, headers={"Authorization": f"Bearer {r.json()['access_token']}"})
            r.raise_for_status()
            body = r.json()
        email = address(str(body.get("email") or "")) if body.get("email_verified") is True else None
        return GoogleUser(id=str(body["sub"]), email=email, first_name=str(body.get("given_name") or ""))


def address(raw: str) -> str | None:
    """An email address in the form it is kept in, or None if it isn't one."""
    cleaned = raw.strip().lower()
    return cleaned if len(cleaned) <= 254 and _ADDRESS.fullmatch(cleaned) else None


def display_name(raw: str) -> str | None:
    """A name for the leaderboard, or None if it can't be one."""
    name = " ".join(raw.split())
    ok = 0 < len(name) <= MAX_NAME_CHARS and name.isprintable() and any(c.isalnum() for c in name)
    return name if ok else None


async def google_account(session: AsyncSession, google: GoogleUser) -> User:
    """The Google account's user: the one it signed in before, else the one with its address, else a new one."""
    user = await session.scalar(select(User).where(User.google_id == google.id))
    if user is None and google.email:
        user = await session.scalar(select(User).where(User.sign_in_email == google.email))
        if user is not None and user.google_id is None:
            user.google_id = google.id
    if user is not None:
        return user
    await session.execute(
        insert(User)
        .values(id=uuid.uuid4(), google_id=google.id, sign_in_email=google.email)
        .on_conflict_do_nothing(index_elements=[User.google_id])
    )
    return (await session.scalars(select(User).where(User.google_id == google.id))).one()


async def email_account(session: AsyncSession, email: str) -> User:
    await session.execute(
        insert(User)
        .values(id=uuid.uuid4(), sign_in_email=email)
        .on_conflict_do_nothing(index_elements=[User.sign_in_email])
    )
    return (await session.scalars(select(User).where(User.sign_in_email == email))).one()


class SendCode(BaseModel):
    email: str = Field(max_length=320)


class EnterCode(BaseModel):
    code: str = Field(max_length=20)


class Name(BaseModel):
    name: str = Field(max_length=200)


def router(
    settings: Settings, sessionmaker: Sessionmaker, google: GoogleOAuth | None, mailer: Mailer | None
) -> APIRouter:
    r = APIRouter()

    def digest(code_id: uuid.UUID, code: str) -> str:
        return hmac.new(settings.secret_key.encode(), f"{code_id}:{code}".encode(), hashlib.sha256).hexdigest()

    async def finish(request: Request, session: AsyncSession, user: User, suggested_name: str = "") -> None:
        await join_browsers_player(request, session, user)
        await session.commit()
        sign_in(request, user)
        if user.name is None and suggested_name:
            request.session[SESSION_SUGGESTED_NAME] = suggested_name[:MAX_NAME_CHARS]

    def back_from_google(user: User) -> Response:
        """Home, by way of the sign-in page if they have no name yet: it asks for one, then goes on."""
        home = settings.public_url
        return RedirectResponse(home if user.name or user.login else f"{home.rstrip('/')}/signin", status_code=302)

    @r.get("/auth/methods")
    async def methods() -> dict[str, bool]:
        """The ways to sign in that are set up here. A local stack has them all."""
        return {
            "google": google is not None or settings.dev_login,
            "github": bool(settings.github_client_id) or settings.dev_login,
            "email": mailer is not None or settings.dev_login,
        }

    @r.get("/auth/google/login")
    async def google_login(request: Request) -> Response:
        if google is None:
            if not settings.dev_login:
                return error_response(404, "not_set_up")
            # a local stack with no Google client signs in a stand-in, as it does for GitHub
            async with sessionmaker() as session:
                user = await google_account(session, GoogleUser("local", None, "Local"))
                await finish(request, session, user, "Local")
            return back_from_google(user)
        state = secrets.token_urlsafe(32)
        request.session[SESSION_STATE] = state
        return RedirectResponse(google.authorize_url(state), status_code=302)

    @r.get("/auth/google/callback")
    async def google_callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        expected = request.session.pop(SESSION_STATE, None)
        if google is None:
            return error_response(404, "not_set_up")
        if error:  # e.g. the visitor declined on Google
            return RedirectResponse(settings.public_url, status_code=302)
        if not code or not isinstance(expected, str) or not hmac.compare_digest(state.encode(), expected.encode()):
            return error_response(400, "bad_oauth_state")
        try:
            person = await google.get_user(code)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.warning("Google sign-in failed: %s", type(exc).__name__)
            return error_response(502, "google_unavailable")
        async with sessionmaker() as session:
            user = await google_account(session, person)
            await finish(request, session, user, person.first_name)
        return back_from_google(user)

    @r.post("/auth/email/send")
    async def send_code(request: Request, body: SendCode) -> Response:
        if mailer is None and not settings.dev_login:
            return error_response(404, "not_set_up")
        email = address(body.email)
        if email is None:
            return error_response(400, "invalid_email")
        now = datetime.now(UTC)
        code = f"{secrets.randbelow(10**6):06}"
        row = EmailCode(id=uuid.uuid4(), email=email, expires_at=now + CODE_LIFETIME, created_at=now)
        row.digest = digest(row.id, code)
        async with sessionmaker() as session:
            await session.execute(delete(EmailCode).where(EmailCode.created_at < now - timedelta(days=1)))
            today, lately = (
                await session.execute(
                    select(
                        func.count(),
                        func.count().filter(EmailCode.email == email, EmailCode.created_at > now - timedelta(hours=1)),
                    )
                )
            ).one()
            if lately >= CODES_PER_ADDRESS_PER_HOUR or today >= settings.email_codes_per_day:
                return error_response(429, "too_many_codes")
            session.add(row)
            await session.commit()
        request.session[SESSION_CODE] = str(row.id)
        if mailer is None:
            # only a local stack gets here: there is no inbox to look in, so the page shows the code
            return JSONResponse({"local_code": code}, headers=NO_STORE)
        try:
            await mailer.send_code(email, code)
        except (OSError, smtplib.SMTPException) as exc:
            log.warning("sending a sign-in code failed: %s", type(exc).__name__)
            return error_response(502, "email_unavailable")
        return JSONResponse({}, headers=NO_STORE)

    @r.post("/auth/email/verify")
    async def enter_code(request: Request, body: EnterCode) -> Response:
        """Only the browser that asked for a code can enter it, a few times."""
        raw = request.session.get(SESSION_CODE)
        if not isinstance(raw, str):
            return error_response(400, "code_expired")
        async with sessionmaker() as session:
            row = await session.get(EmailCode, uuid.UUID(raw), with_for_update=True, populate_existing=True)
            if row is None or row.expires_at <= datetime.now(UTC) or row.tries >= CODE_TRIES:
                return error_response(400, "code_expired")
            row.tries += 1
            if not hmac.compare_digest(row.digest, digest(row.id, re.sub(r"\D", "", body.code))):
                await session.commit()
                return error_response(400, "wrong_code")
            user = await email_account(session, row.email)
            # kept for the hourly count, but it can't be used again
            row.tries = CODE_TRIES
            await finish(request, session, user)
            me: dict[str, Any] = await me_json(settings, session, user)
        return JSONResponse(me, headers=NO_STORE)

    @r.post("/api/me/name")
    async def set_name(request: Request, body: Name) -> Response:
        name = display_name(body.name)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if name is None:
                return error_response(400, "invalid_name")
            user.name = name
            await session.commit()
            me = await me_json(settings, session, user)
        request.session.pop(SESSION_SUGGESTED_NAME, None)
        return JSONResponse(me, headers=NO_STORE)

    return r
