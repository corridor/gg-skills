import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import anyio
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.config import Settings
from ggskills.db.models import GatewayToken
from ggskills.gateway.tokens import TokenRejected, add_upstream_error, add_usage, check_token
from ggskills.gateway.usage import AnthropicMeter, OpenAIMeter, _Meter

log = logging.getLogger("ggskills.gateway")

UPSTREAMS = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com"}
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
    "openai": (
        ("POST", re.compile(r"v1/responses")),
        ("GET", re.compile(r"v1/models")),
        ("GET", re.compile(r"v1/models/[^/]+")),
    ),
}
# Could redirect the real key's spend to another account.
DROP_REQUEST |= {"openai-organization", "openai-project"}
MAX_JSON_BODY = 16 * 1024 * 1024


def extract_token(provider: str, headers: Mapping[str, str]) -> str:
    if provider == "anthropic":
        return headers.get("x-api-key", "")
    auth = headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else ""


def upstream_auth_headers(provider: str, token_row: GatewayToken, settings: Settings) -> dict[str, str]:
    """The one place that decides which real credential a battle's upstream call uses."""
    if provider == "anthropic":
        return {"x-api-key": settings.anthropic_api_key}
    return {"authorization": f"Bearer {settings.openai_api_key}"}


def create_gateway_app(
    settings: Settings,
    sessionmaker: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    client = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(10.0, read=900.0), follow_redirects=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        await client.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    async def record(token_hash: str, usage: tuple[int, int, int] | None, error: bool) -> None:
        try:
            async with sessionmaker() as session:
                if usage is not None:
                    await add_usage(session, token_hash, *usage)
                if error:
                    await add_upstream_error(session, token_hash)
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
                headers_extra = upstream_auth_headers(provider, row, settings)
        except TokenRejected as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)

        headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST}
        headers.update(headers_extra)
        headers["accept-encoding"] = "identity"
        body = await request.body()
        upstream_req = client.build_request(
            request.method,
            f"{UPSTREAMS[provider]}/{path}",
            params=request.query_params,
            headers=headers,
            content=body,
        )
        try:
            upstream = await client.send(upstream_req, stream=True)
        except httpx.HTTPError:
            await record(token_hash, None, True)
            return JSONResponse({"error": "upstream unreachable"}, status_code=502)
        if upstream.status_code >= 500:
            await upstream.aclose()
            await record(token_hash, None, True)
            return JSONResponse({"error": "upstream error"}, status_code=502)

        meter: _Meter = AnthropicMeter() if provider == "anthropic" else OpenAIMeter()
        is_sse = "text/event-stream" in upstream.headers.get("content-type", "")

        async def body_iter() -> AsyncIterator[bytes]:
            json_buf = bytearray()
            failed = False
            try:
                async for chunk in upstream.aiter_raw():
                    if is_sse:
                        meter.feed(chunk)
                    elif len(json_buf) < MAX_JSON_BODY:
                        json_buf += chunk
                    yield chunk
            except httpx.HTTPError:
                failed = True
            finally:
                # A client disconnect cancels this task; shield so billed usage is still written.
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()
                    if not is_sse and json_buf:
                        meter.feed_json(bytes(json_buf))
                    await record(token_hash, (meter.input_tokens, meter.output_tokens, meter.cache_read_tokens), failed)

        out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in DROP_RESPONSE}
        return StreamingResponse(body_iter(), status_code=upstream.status_code, headers=out_headers)

    return app
