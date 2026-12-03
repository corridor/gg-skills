import asyncio
import time

import httpx
import pytest

from ggskills.config import Settings
from ggskills.db.models import Battle, Skill, SkillVersion, User
from ggskills.gateway.app import create_gateway_app
from ggskills.gateway.tokens import add_usage, battle_usage, check_token, hash_token, issue_token, revoke_tokens
from tests.gateway.helpers import make_battle, shared_sessionmaker

pytestmark = pytest.mark.docker

SETTINGS = Settings(database_url="x", secret_key="s", anthropic_api_key="sk-real-a", openai_api_key="sk-real-o")


def client_for(db_session, handler):
    app = create_gateway_app(SETTINGS, shared_sessionmaker(db_session), transport=httpx.MockTransport(handler))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw")


async def test_revoked_token_rejected(db_session):
    calls = []
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    await revoke_tokens(db_session, battle_id)
    async with client_for(db_session, lambda r: calls.append(r) or httpx.Response(200)) as c:
        r = await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
    assert r.status_code == 401
    assert calls == []


async def test_over_cap_rejected(db_session):
    calls = []
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=100)
    row = await check_token(db_session, token)
    await add_usage(db_session, row.token_hash, 60, 40)
    async with client_for(db_session, lambda r: calls.append(r) or httpx.Response(200)) as c:
        r = await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
    assert r.status_code == 429
    assert calls == []


async def test_unknown_route_404_and_healthz(db_session):
    async with client_for(db_session, lambda r: httpx.Response(200)) as c:
        assert (await c.get("/healthz")).status_code == 200
        assert (await c.get("/other/x")).status_code == 404


async def test_key_swapped(db_session):
    seen = []
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)

    def handler(request):
        seen.append(request)
        # a real transport hands back an unread streaming response, so mimic that
        body = b'{"usage": {"input_tokens": 3, "output_tokens": 4}}'
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(body))

    async with client_for(db_session, handler) as c:
        r = await c.post(
            "/anthropic/v1/messages?beta=true", headers={"x-api-key": token, "anthropic-version": "1"}, json={"a": 1}
        )
        assert r.status_code == 200
        o = await c.post("/openai/v1/responses", headers={"authorization": f"Bearer {token}"}, json={})
        assert o.status_code == 200
    a, o = seen
    assert str(a.url) == "https://api.anthropic.com/v1/messages?beta=true"
    assert a.headers["x-api-key"] == "sk-real-a"
    assert a.headers["anthropic-version"] == "1"
    assert token not in str(a.headers) and token not in str(o.headers)
    assert str(o.url) == "https://api.openai.com/v1/responses"
    assert o.headers["authorization"] == "Bearer sk-real-o"
    assert (await battle_usage(db_session, battle_id)).input_tokens == 6


async def test_streams_without_buffering(db_session):
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    chunks = [
        b'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":10}}}\n\n',
        b'event: message_delta\ndata: {"type":"message_delta","usage":{"output_tokens":5}}\n\n',
        b'event: message_stop\ndata: {"type":"message_stop"}\n\n',
    ]

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            for ch in chunks:
                yield ch
                await asyncio.sleep(0.3)

    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Slow())

    app = create_gateway_app(SETTINGS, shared_sessionmaker(db_session), transport=httpx.MockTransport(handler))
    body = b"{}"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/anthropic/v1/messages",
        "raw_path": b"/anthropic/v1/messages",
        "query_string": b"",
        "headers": [(b"x-api-key", token.encode()), (b"content-type", b"application/json")],
        "client": ("test", 1),
        "server": ("gw", 80),
        "root_path": "",
    }
    sent_request = False
    messages: list[tuple[float, dict]] = []
    closed = asyncio.Event()

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": body, "more_body": False}
        await closed.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append((time.monotonic(), message))

    # httpx.ASGITransport buffers whole responses, so drive the ASGI app directly to see chunk timing.
    start = time.monotonic()
    async with app.router.lifespan_context(app):
        await app(scope, receive, send)
    closed.set()
    bodies = [(t, m["body"]) for t, m in messages if m["type"] == "http.response.body" and m.get("body")]
    assert bodies[0][1] == chunks[0]
    assert bodies[0][0] - start < 0.25
    assert b"".join(b for _, b in bodies) == b"".join(chunks)
    usage = await battle_usage(db_session, battle_id)
    assert (usage.input_tokens, usage.output_tokens) == (10, 5)


async def test_upstream_5xx_counts_error(db_session):
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    async with client_for(db_session, lambda r: httpx.Response(503)) as c:
        r = await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
    assert r.status_code == 502
    assert (await battle_usage(db_session, battle_id)).upstream_errors == 1


async def test_connection_error_counts_error(db_session):
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)

    def handler(request):
        raise httpx.ConnectError("boom")

    async with client_for(db_session, handler) as c:
        r = await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
    assert r.status_code == 502
    assert (await battle_usage(db_session, battle_id)).upstream_errors == 1


async def test_disallowed_routes_404_without_upstream(db_session):
    calls = []
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    async with client_for(db_session, lambda r: calls.append(r) or httpx.Response(200)) as c:
        auth = {"authorization": f"Bearer {token}"}
        assert (await c.get("/openai/v1/files", headers=auth)).status_code == 404
        assert (await c.post("/openai/v1/chat/completions", headers=auth, json={})).status_code == 404
        assert (await c.get("/openai/v1/responses/abc", headers=auth)).status_code == 404
        assert (await c.delete("/openai/v1/models/x", headers=auth)).status_code == 404
        assert (
            await c.post("/anthropic/v1/messages/batches", headers={"x-api-key": token}, json={})
        ).status_code == 404
    assert calls == []


async def test_query_kept_and_org_headers_dropped(db_session):
    seen = []
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)

    def handler(request):
        seen.append(request)
        return httpx.Response(200, stream=httpx.ByteStream(b"{}"))

    async with client_for(db_session, handler) as c:
        h = {"authorization": f"Bearer {token}", "OpenAI-Organization": "org-x", "openai-project": "p"}
        assert (await c.get("/openai/v1/models/gpt-5?x=1", headers=h)).status_code == 200
        assert (
            await c.post("/anthropic/v1/messages?beta=true", headers={"x-api-key": token, "anthropic-beta": "b"})
        ).status_code == 200
    o, a = seen
    assert o.url.query == b"x=1"
    assert "openai-organization" not in o.headers and "openai-project" not in o.headers
    assert a.url.query == b"beta=true" and a.headers["anthropic-beta"] == "b"


async def test_usage_recorded_after_client_disconnect(db_session):
    battle_id = await make_battle(db_session)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    first = b'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":10}}}\n\n'

    class Hang(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield first
            await asyncio.sleep(30)

    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Hang())

    app = create_gateway_app(SETTINGS, shared_sessionmaker(db_session), transport=httpx.MockTransport(handler))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/anthropic/v1/messages",
        "raw_path": b"/anthropic/v1/messages",
        "query_string": b"",
        "headers": [(b"x-api-key", token.encode())],
        "client": ("t", 1),
        "server": ("gw", 80),
        "root_path": "",
    }
    state = {"sent": False}

    async def receive():
        if not state["sent"]:
            state["sent"] = True
            return {"type": "http.request", "body": b"{}", "more_body": False}
        await asyncio.sleep(0.2)
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    async with app.router.lifespan_context(app):
        await asyncio.wait_for(app(scope, receive, send), 5)
    usage = await battle_usage(db_session, battle_id)
    assert usage.input_tokens == 10


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
async def test_gateway_marks_only_the_skill_side_when_cli_loads_skill(db_session, provider):
    battle_id = await make_battle(db_session)
    battle = await db_session.get_one(Battle, battle_id)
    skill = await db_session.get_one(Skill, (await db_session.get_one(SkillVersion, battle.skill_version_id)).skill_id)
    skill.name = "frontend-design"
    battle.harness = "claude-code" if provider == "anthropic" else "codex"
    if provider == "anthropic":
        path = "/anthropic/v1/messages"
        auth = lambda t: {"x-api-key": t}  # noqa: E731
        body = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "<command-name>/frontend-design</command-name>"},
                        {
                            "type": "text",
                            "text": (
                                "Base directory for this skill: /home/agent/.claude/skills/frontend-design"
                                "\n\nMake it bold."
                            ),
                        },
                    ],
                }
            ],
        }
    else:
        path = "/openai/v1/responses"
        auth = lambda t: {"authorization": f"Bearer {t}"}  # noqa: E731
        body = {
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": (
                                "<skill>\n<name>frontend-design</name>\n"
                                "<path>/home/agent/.agents/skills/frontend-design/SKILL.md</path>\n"
                                "Make it bold.\n</skill>"
                            ),
                        },
                    ],
                }
            ],
        }
    a = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    b = await issue_token(db_session, battle_id, "b", ttl_s=60, token_cap=1000)
    async with client_for(db_session, lambda _: httpx.Response(200, stream=httpx.ByteStream(b"{}"))) as c:
        assert (await c.post(path, headers=auth(b), json=body)).status_code == 200
        assert (await c.post(path, headers=auth(a), json=body)).status_code == 200
    assert (await check_token(db_session, a)).skill_loaded is True
    assert (await check_token(db_session, b)).skill_loaded is False


async def test_stops_a_visitor_over_their_daily_budget_but_not_an_admin(db_session):
    battle_id = await make_battle(db_session)
    spent = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=10**9)
    await add_usage(db_session, hash_token(spent), 1_000_000, 0)  # an unpriced model: $4 at the highest rate
    token = await issue_token(db_session, battle_id, "b", ttl_s=60, token_cap=10**9)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(b"{}"))

    async with client_for(db_session, handler) as c:
        r = await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
        assert (r.status_code, calls) == (403, [])
        assert (await battle_usage(db_session, battle_id)).budget_limited is True

        battle = await db_session.get_one(Battle, battle_id)
        (await db_session.get_one(User, battle.user_id)).is_admin = True
        await db_session.flush()
        assert (await c.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})).status_code == 200
