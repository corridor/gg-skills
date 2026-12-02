import json

import httpx
import pytest

from ggskills.db.models import Battle
from ggskills.gateway.app import create_gateway_app
from ggskills.gateway.tokens import check_token, issue_token
from ggskills.siwc.store import save_connection
from tests.gateway.helpers import make_battle, shared_sessionmaker
from tests.siwc.helpers import CLIENT_ID, KEY, siwc_settings
from tests.siwc.test_store import tokens

pytestmark = pytest.mark.docker
LIMIT_CODE = "subscription_sharing_usage_limit_exceeded"


async def gateway_case(db_session, handler, *, billing="chatgpt", connected=True, enabled=True):
    battle_id = await make_battle(db_session)
    battle = await db_session.get_one(Battle, battle_id)
    battle.harness, battle.billing = "codex", billing
    if connected:
        await save_connection(db_session, battle.user_id, tokens(access="visitor-token"), client_id=CLIENT_ID, key=KEY)
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=1000)
    app = create_gateway_app(
        siwc_settings(siwc_enabled=enabled, openai_api_key="corridor-key"),
        shared_sessionmaker(db_session),
        transport=httpx.MockTransport(handler),
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw")
    return client, token


def reply(status, *, body, media="application/json"):
    return httpx.Response(status, headers={"content-type": media}, stream=httpx.ByteStream(body))


async def test_gateway_uses_visitor_token_and_forces_store_false(db_session):
    def upstream(request):
        assert request.headers["authorization"] == "Bearer visitor-token"
        assert "corridor-key" not in str(request.headers)
        assert json.loads(request.content) == {"input": "hello", "store": False, "stream": True}
        return reply(200, body=b"{}")

    client, token = await gateway_case(db_session, upstream)
    async with client:
        result = await client.post(
            "/openai/v1/responses",
            headers={"authorization": f"Bearer {token}"},
            json={"input": "hello", "store": True, "stream": False},
        )
    assert result.status_code == 200


@pytest.mark.parametrize(
    ("status", "body", "media"),
    [
        (429, json.dumps({"error": {"code": LIMIT_CODE}}).encode(), "application/json"),
        (
            200,
            b"data: "
            + json.dumps({"type": "response.failed", "response": {"error": {"code": LIMIT_CODE}}}).encode()
            + b"\n\n",
            "text/event-stream",
        ),
    ],
)
async def test_usage_limit_sets_plan_limited(db_session, status, body, media):
    client, token = await gateway_case(db_session, lambda r: reply(status, body=body, media=media))
    async with client:
        result = await client.post("/openai/v1/responses", headers={"authorization": f"Bearer {token}"}, json={})
    assert (result.status_code, result.content) == (status, body)
    assert (await check_token(db_session, token)).plan_limited is True


async def test_corridor_battle_unchanged(db_session):
    def upstream(request):
        assert request.headers["authorization"] == "Bearer corridor-key"
        assert json.loads(request.content) == {"store": True}
        return reply(429, body=json.dumps({"error": {"code": LIMIT_CODE}}).encode())

    client, token = await gateway_case(db_session, upstream, billing="corridor")
    async with client:
        result = await client.post(
            "/openai/v1/responses", headers={"authorization": f"Bearer {token}"}, json={"store": True}
        )
    assert result.status_code == 429
    assert (await check_token(db_session, token)).plan_limited is False


@pytest.mark.parametrize(("connected", "enabled"), [(False, True), (True, False)])
async def test_chatgpt_battle_does_not_fall_back_to_corridor_key(db_session, connected, enabled):
    def upstream(request):
        pytest.fail("no upstream call should be made")

    client, token = await gateway_case(db_session, upstream, connected=connected, enabled=enabled)
    async with client:
        result = await client.post("/openai/v1/responses", headers={"authorization": f"Bearer {token}"}, json={})
        assert result.status_code == 401
        result = await client.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})
        assert result.status_code == 403
