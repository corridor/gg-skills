"""Connects or disconnects ChatGPT plan usage for a signed-in visitor."""

import hmac
import time

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.config import Settings
from ggskills.siwc.oauth import SIWCClient, SIWCError
from ggskills.siwc.store import delete_connection, is_connected, save_connection

SESSION_ATTEMPT = "siwc_attempt"
ATTEMPT_LIFETIME_S = 600
CALLBACK_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def router(settings: Settings, sessionmaker: Sessionmaker, client: SIWCClient) -> APIRouter:
    r = APIRouter()
    if not settings.siwc_enabled:
        return r

    @r.get("/auth/chatgpt/login")
    async def login(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
        if user is None:
            return error_response(401, "login_required")
        start = client.start()
        request.session[SESSION_ATTEMPT] = {
            "user": str(user.id),
            "state": start.state,
            "verifier": start.code_verifier,
            "nonce": start.nonce,
            "expires": time.time() + ATTEMPT_LIFETIME_S,
        }
        return RedirectResponse(start.url, status_code=302, headers=CALLBACK_HEADERS)

    @r.get("/auth/chatgpt/callback")
    async def callback(
        request: Request, state: str = "", code: str = "", error: str = "", client_id: str = ""
    ) -> Response:
        pending = request.session.pop(SESSION_ATTEMPT, None)
        async with sessionmaker() as session:
            user = await current_user(request, session)
        if user is None:
            return error_response(401, "login_required")
        if (
            pending is None
            or pending["user"] != str(user.id)
            or time.time() >= pending["expires"]
            or not hmac.compare_digest(state.encode(), pending["state"].encode())
            or (client_id and client_id != settings.siwc_client_id)
            or (not code and not error)
        ):
            response = error_response(400, "bad_oauth_state")
            response.headers.update(CALLBACK_HEADERS)
            return response

        destination = settings.public_url
        if not error:
            try:
                tokens = await client.exchange_code(code, pending["verifier"], nonce=pending["nonce"])
            except SIWCError:
                destination += "?chatgpt=unavailable"
            else:
                async with sessionmaker() as session:
                    await save_connection(
                        session, user.id, tokens, client_id=settings.siwc_client_id, key=settings.token_encryption_key
                    )
                    await session.commit()
        elif error != "access_denied":
            destination += "?chatgpt=unavailable"
        return RedirectResponse(destination, status_code=302, headers=CALLBACK_HEADERS)

    @r.delete("/api/me/chatgpt", status_code=204)
    async def disconnect(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            await delete_connection(session, user.id)
            await session.commit()
        return Response(status_code=204)

    @r.post("/api/me/chatgpt/welcome", status_code=204)
    async def welcome(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if await is_connected(session, user.id, client_id=settings.siwc_client_id):
                user.chatgpt_welcome_seen = True
                await session.commit()
        return Response(status_code=204)

    return r
