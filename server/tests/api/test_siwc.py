from urllib.parse import parse_qs, urlsplit

import pytest

from ggskills.db.models import ChatGPTConnection
from ggskills.siwc.oauth import SIWCClient
from tests.api.helpers import api_settings, battle_body, make_skill, user_by_login
from tests.siwc.helpers import CLIENT_ID, TokenEndpoint, id_token, siwc_settings, token_response

pytestmark = pytest.mark.docker

MODEL = "test-codex"


def enabled():
    return siwc_settings(public_url="http://web.test", dev_login=True, codex_models=[MODEL])


async def start(client):
    login = await client.get("/auth/chatgpt/login")
    assert login.status_code == 302
    query = parse_qs(urlsplit(login.headers["location"]).query)
    return query["state"][0], query["nonce"][0]


async def connect(client, endpoint):
    state, nonce = await start(client)
    endpoint.responses.append(token_response(id_token=id_token(nonce=nonce)))
    return await client.get("/auth/chatgpt/callback", params={"state": state, "code": "test-code"})


async def test_disabled_returns_404(make_api):
    async with make_api().signed_in("alice") as client:
        assert (await client.get("/auth/chatgpt/login")).status_code == 404
        assert (await client.get("/auth/chatgpt/callback")).status_code == 404
        assert (await client.delete("/api/me/chatgpt")).status_code == 404
        assert (await client.get("/api/me")).json()["chatgpt_connected"] is False
        assert (await client.get("/api/options")).json()["siwc_enabled"] is False


async def test_login_callback_connects_and_disconnects(make_api, db_session):
    settings = enabled()
    endpoint = TokenEndpoint()
    api = make_api(settings=settings, siwc=SIWCClient(settings, transport=endpoint.transport))
    async with api.client() as anon:
        assert (await anon.get("/auth/chatgpt/login")).status_code == 401
        assert (await anon.delete("/api/me/chatgpt")).status_code == 401

    async with api.signed_in("alice") as client:
        assert (await client.get("/api/options")).json()["siwc_enabled"] is True
        state, _ = await start(client)
        for invalid_state in ("mismatch", state):
            assert (
                await client.get("/auth/chatgpt/callback", params={"state": invalid_state, "code": "test-code"})
            ).status_code == 400
        state, _ = await start(client)
        assert (
            await client.get(
                "/auth/chatgpt/callback", params={"state": state, "code": "test-code", "client_id": "different"}
            )
        ).status_code == 400
        assert endpoint.forms == []
        callback = await connect(client, endpoint)
        assert (callback.status_code, callback.headers["location"]) == (302, settings.public_url)
        me = (await client.get("/api/me")).json()
        assert me["chatgpt_connected"] is True and me["chatgpt_welcome_pending"] is True
        assert "at-1" not in str(client.cookies) and "rt-1" not in str(client.cookies)

        user = await user_by_login(db_session, "alice")
        row = await db_session.get_one(ChatGPTConnection, user.id)
        assert row.client_id == CLIENT_ID and b"at-1" not in row.access_token_enc
        assert (await client.post("/api/me/chatgpt/welcome")).status_code == 204
        assert (await client.delete("/api/me/chatgpt")).status_code == 204
        assert await db_session.get(ChatGPTConnection, user.id) is None
        assert (await client.get("/api/me")).json()["chatgpt_connected"] is False
        assert (await connect(client, endpoint)).status_code == 302
        assert (await client.get("/api/me")).json()["chatgpt_welcome_pending"] is False


async def test_create_chatgpt_battle_rules(make_api, db_session):
    skill, _ = await make_skill(db_session)
    codex = battle_body(skill.id, harness="codex", model=MODEL, billing="chatgpt")
    settings = enabled()
    endpoint = TokenEndpoint()
    api = make_api(settings=settings, siwc=SIWCClient(settings, transport=endpoint.transport))
    async with api.signed_in("alice") as client:
        denied = await client.post("/api/battles", json=codex)
        assert (denied.status_code, denied.json()) == (400, {"error": "billing"})

        assert (await connect(client, endpoint)).status_code == 302
        denied = await client.post("/api/battles", json=battle_body(skill.id, billing="chatgpt"))
        assert (denied.status_code, denied.json()) == (400, {"error": "billing"})
        created = await client.post("/api/battles", json=codex)
        assert created.status_code == 201
        assert created.json()["billing"] == "chatgpt"
        detail = await client.get(f"/api/battles/{created.json()['id']}")
        assert detail.json()["billing"] == "chatgpt"
        default = await client.post("/api/battles", json=battle_body(skill.id))
        assert default.json()["billing"] == "corridor"

    async with make_api(settings=api_settings(codex_models=[MODEL])).signed_in("alice") as client:
        denied = await client.post("/api/battles", json=codex)
        assert (denied.status_code, denied.json()) == (400, {"error": "billing"})
