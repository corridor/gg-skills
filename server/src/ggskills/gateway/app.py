import json
import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import anyio
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.billing import over_budget
from ggskills.config import Settings
from ggskills.db.models import Battle, Skill, SkillVersion, User
from ggskills.gateway.skill_context import SKILL_MARKERS, has_skill_context
from ggskills.gateway.tokens import (
    TokenRejected,
    add_upstream_error,
    add_usage,
    check_token,
    mark_budget_limited,
    mark_plan_limited,
    mark_skill_loaded,
)
from ggskills.gateway.usage import AnthropicMeter, GeminiMeter, OpenAIMeter, _Meter
from ggskills.siwc.oauth import SIWCClient, SIWCError
from ggskills.siwc.store import ChatGPTDisconnected, get_fresh_access_token

log = logging.getLogger("ggskills.gateway")

UPSTREAMS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
    "gemini": "https://generativelanguage.googleapis.com",
}
METERS: dict[str, type[_Meter]] = {"anthropic": AnthropicMeter, "openai": OpenAIMeter, "gemini": GeminiMeter}
GEMINI_MODEL_PATH = r"v1(?:beta)?/models/(?P<model>[a-zA-Z0-9][a-zA-Z0-9._-]*)"
GEMINI_MODEL_LIST = re.compile(r"v1(?:beta)?/models")
GEMINI_MODEL_INFO = re.compile(GEMINI_MODEL_PATH)
GEMINI_INFERENCE = re.compile(GEMINI_MODEL_PATH + r":(?:streamGenerateContent|generateContent|countTokens)")
# Request headers never forwarded: host/length are recomputed; the battle credential is replaced.
DROP_REQUEST = {"host", "content-length", "x-api-key", "authorization", "accept-encoding", "connection"}
DROP_RESPONSE = {"content-length", "transfer-encoding", "connection", "content-encoding"}
# R18: only these (method, path) pairs are proxied with the real key; everything else is a 404.
ALLOWED_ROUTES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "anthropic": (
        ("POST", re.compile(r"v1/messages")),
        ("POST", re.compile(r"v1/messages/count_tokens")),
        ("GET", re.compile(r"v1/models")),
        ("GET", re.compile(r"v1/models/[^/]+")),
    ),
    "gemini": (("POST", GEMINI_INFERENCE), ("GET", GEMINI_MODEL_LIST), ("GET", GEMINI_MODEL_INFO)),
    "openai": (
        ("POST", re.compile(r"v1/responses")),
        ("GET", re.compile(r"v1/models")),
        ("GET", re.compile(r"v1/models/[^/]+")),
    ),
}
# Could redirect the real key's spend to another account.
DROP_REQUEST |= {"openai-organization", "openai-project", "x-goog-api-key", "x-goog-user-project"}
MAX_JSON_BODY = 16 * 1024 * 1024
PLAN_LIMIT_CODE = "subscription_sharing_usage_limit_exceeded"


def extract_token(provider: str, headers: Mapping[str, str]) -> str:
    if provider == "anthropic":
        return headers.get("x-api-key", "")
    if provider == "gemini":
        return headers.get("x-goog-api-key", "")
    auth = headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else ""


def corridor_auth_headers(provider: str, settings: Settings) -> dict[str, str]:
    """Returns Corridor credentials for an application-billed battle."""
    if provider == "anthropic":
        return {"x-api-key": settings.anthropic_api_key}
    if provider == "gemini":
        return {"x-goog-api-key": settings.gemini_api_key}
    return {"authorization": f"Bearer {settings.openai_api_key}"}


def create_gateway_app(
    settings: Settings,
    sessionmaker: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    siwc = SIWCClient(settings)
    client = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(10.0, read=900.0), follow_redirects=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        await client.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    async def record(
        token_hash: str, usage: tuple[int, int, int] | None, error: bool = False, *, plan_limited: bool = False
    ) -> None:
        try:
            async with sessionmaker() as session:
                if usage is not None:
                    await add_usage(session, token_hash, *usage)
                if error:
                    await add_upstream_error(session, token_hash)
                if plan_limited:
                    await mark_plan_limited(session, token_hash)
                await session.commit()
        except Exception:
            log.exception("failed to record gateway usage")

    @app.api_route("/{provider}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
    async def proxy(provider: str, path: str, request: Request) -> Response:
        if provider not in UPSTREAMS or not any(
            request.method == m and rx.fullmatch(path) for m, rx in ALLOWED_ROUTES[provider]
        ):
            return JSONResponse({"error": "not found"}, status_code=404)
        plaintext = extract_token(provider, request.headers)
        try:
            async with sessionmaker() as session:
                row = await check_token(session, plaintext)
                token_hash = row.token_hash
                battle = await session.get_one(Battle, row.battle_id)
                chatgpt = battle.billing == "chatgpt"
                user_id = battle.user_id
                limited = row.plan_limited
                # Corridor pays for this battle: stop once the visitor has used up today's budget. A 403, not a
                # 429, so the CLI gives up instead of retrying until the turn times out.
                if not chatgpt and await over_budget(session, settings, await session.get_one(User, user_id)):
                    await mark_budget_limited(session, token_hash)
                    await session.commit()
                    return JSONResponse({"error": "daily usage limit reached"}, status_code=403)
                marker = (
                    SKILL_MARKERS.get((battle.harness, provider, path))
                    if battle.turn == 1 and row.side == battle.skill_side and not row.skill_loaded
                    else None
                )
        except TokenRejected as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)

        if (provider == "gemini") != (battle.harness == "gemini"):
            return JSONResponse({"error": "invalid billing provider"}, status_code=403)
        if provider == "gemini":
            model_route = GEMINI_INFERENCE.fullmatch(path) or GEMINI_MODEL_INFO.fullmatch(path)
            if model_route is not None and model_route["model"] != battle.model_id:
                return JSONResponse({"error": "invalid battle model"}, status_code=403)
            if not settings.gemini_api_key:
                await record(token_hash, None, True)
                return JSONResponse({"error": "Gemini API key is not configured"}, status_code=503)

        if chatgpt and provider != "openai":
            return JSONResponse({"error": "invalid billing provider"}, status_code=403)
        if chatgpt and limited:
            return JSONResponse({"error": {"code": PLAN_LIMIT_CODE}}, status_code=429)

        body = await request.body()
        if chatgpt and path == "v1/responses":
            try:
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError
            except ValueError:
                return JSONResponse({"error": "expected a JSON object"}, status_code=400)
            payload.update(store=False, stream=True)
            body = json.dumps(payload).encode()

        if marker and marker in body:
            try:
                skill_payload = json.loads(body)
            except ValueError:
                skill_payload = None
            if isinstance(skill_payload, dict):
                async with sessionmaker() as session:
                    skill = await session.scalar(
                        select(Skill.name)
                        .join(SkillVersion, SkillVersion.skill_id == Skill.id)
                        .where(SkillVersion.id == battle.skill_version_id)
                    )
                    if skill and has_skill_context(battle.harness, skill_payload, skill):
                        await mark_skill_loaded(session, token_hash)
                        await session.commit()

        if chatgpt:
            try:
                if not settings.siwc_enabled:
                    raise ChatGPTDisconnected()
                async with sessionmaker() as session:
                    visitor_token = await get_fresh_access_token(
                        session,
                        user_id,
                        siwc,
                        settings.token_encryption_key,
                        min_valid_s=60,
                        client_id=settings.siwc_client_id,
                    )
            except ChatGPTDisconnected:
                await record(token_hash, None, True)
                return JSONResponse({"error": "chatgpt_disconnected"}, status_code=401)
            except SIWCError:
                await record(token_hash, None, True)
                return JSONResponse({"error": "ChatGPT token refresh unavailable"}, status_code=502)
            headers_extra = {"authorization": f"Bearer {visitor_token}"}
        else:
            headers_extra = corridor_auth_headers(provider, settings)

        headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST}
        if chatgpt and path == "v1/responses":
            headers["content-type"] = "application/json"
            headers.pop("content-encoding", None)
        headers.update(headers_extra)
        headers["accept-encoding"] = "identity"
        upstream_req = client.build_request(
            request.method,
            f"{UPSTREAMS[provider]}/{path}",
            params=[
                (key, value)
                for key, value in request.query_params.multi_items()
                if provider != "gemini" or key.lower() != "key"
            ],
            headers=headers,
            content=body,
        )
        try:
            upstream = await client.send(upstream_req, stream=True)
        except httpx.HTTPError:
            await record(token_hash, None, True)
            return JSONResponse({"error": "upstream unreachable"}, status_code=502)
        if upstream.status_code >= 500 and not chatgpt:
            await upstream.aclose()
            await record(token_hash, None, True)
            return JSONResponse({"error": "upstream error"}, status_code=502)

        meter = METERS[provider]()
        is_sse = "text/event-stream" in upstream.headers.get("content-type", "")

        async def body_iter() -> AsyncIterator[bytes]:
            json_buf = bytearray()
            reported_limit = False
            reported_failure = False
            failed = (chatgpt and upstream.status_code >= 400) or (
                provider == "gemini" and upstream.status_code in (400, 401, 403, 429)
            )
            try:
                async for chunk in upstream.aiter_raw():
                    if is_sse:
                        meter.feed(chunk)
                        if chatgpt and isinstance(meter, OpenAIMeter) and meter.error_code:
                            if meter.error_code == PLAN_LIMIT_CODE and not reported_limit:
                                await record(token_hash, None, plan_limited=True)
                                reported_limit = True
                            elif not reported_failure and not reported_limit:
                                await record(token_hash, None, True)
                                reported_failure = True
                    elif len(json_buf) < MAX_JSON_BODY:
                        json_buf += chunk[: MAX_JSON_BODY - len(json_buf)]
                    yield chunk
            except httpx.HTTPError:
                failed = True
            finally:
                # A client disconnect cancels this task; shield so billed usage is still written.
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()
                    if not is_sse and json_buf:
                        meter.feed_json(bytes(json_buf))
                    limited_now = (
                        chatgpt
                        and upstream.status_code == 429
                        and isinstance(meter, OpenAIMeter)
                        and meter.error_code == PLAN_LIMIT_CODE
                    )
                    await record(
                        token_hash,
                        (meter.input_tokens, meter.output_tokens, meter.cache_read_tokens),
                        failed and not reported_failure,
                        plan_limited=limited_now and not reported_limit,
                    )

        out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in DROP_RESPONSE}
        return StreamingResponse(body_iter(), status_code=upstream.status_code, headers=out_headers)

    return app
