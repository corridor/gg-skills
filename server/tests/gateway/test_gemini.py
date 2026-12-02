import json

import httpx
import pytest

from ggskills.config import Settings
from ggskills.db.models import Battle
from ggskills.gateway.app import create_gateway_app
from ggskills.gateway.tokens import battle_usage, issue_token
from tests.gateway.helpers import make_battle, shared_sessionmaker

pytestmark = pytest.mark.docker


@pytest.mark.parametrize("model", ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"])
async def test_gemini_uses_only_the_providers_key_and_records_stream_usage(db_session, model):
    path = f"/gemini/v1beta/models/{model}:streamGenerateContent"
    battle_id = await make_battle(db_session)
    battle = await db_session.get_one(Battle, battle_id)
    battle.harness = "gemini"
    battle.model_id = model
    token = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=2000)

    usage = {
        "promptTokenCount": 100,
        "cachedContentTokenCount": 25,
        "toolUsePromptTokenCount": 7,
        "candidatesTokenCount": 10,
        "thoughtsTokenCount": 14,
    }
    streamed = b"data: " + json.dumps({"usageMetadata": usage}).encode() + b"\n\n"

    def handler(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert dict(request.url.params) == {"alt": "sse"}
        assert request.headers["x-goog-api-key"] == "provider-test-key"
        assert "authorization" not in request.headers and "x-goog-user-project" not in request.headers
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(streamed))

    app = create_gateway_app(
        Settings(database_url="x", secret_key="s", gemini_api_key="provider-test-key"),
        shared_sessionmaker(db_session),
        transport=httpx.MockTransport(handler),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
        headers = {"x-goog-api-key": token, "authorization": "Bearer extra", "x-goog-user-project": "untrusted"}
        result = await client.post(f"{path}?alt=sse&key=untrusted", headers=headers, json={})
        assert result.status_code == 200 and result.content == streamed
        assert (await client.post(path.replace(model, "other"), headers=headers, json={})).status_code == 403
        assert (await client.post("/anthropic/v1/messages", headers={"x-api-key": token}, json={})).status_code == 403
        assert (await client.get("/gemini/v1beta/files", headers=headers)).status_code == 404

    stored = await battle_usage(db_session, battle_id)
    assert (stored.input_tokens, stored.cache_read_tokens, stored.output_tokens) == (82, 25, 24)
