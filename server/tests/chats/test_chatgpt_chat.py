from dataclasses import replace

import pytest
from sqlalchemy import update

from ggskills.chats.runner import run_first_turn
from ggskills.db.models import Chat, GatewayToken
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from ggskills.siwc.store import save_connection
from ggskills.worker import spend_today_usd
from tests.chats.test_runner import FakeHarness, FakeProvider, Script, deps_for, load, side_lines
from tests.siwc.helpers import CLIENT_ID, KEY, siwc_settings
from tests.siwc.test_store import tokens

pytestmark = pytest.mark.docker
VISITOR_TOKEN = "test-visitor-token-never-in-sandbox"


async def chatgpt_chat(maker, seed, *, connected=True):
    chat_id = await seed(skill_side="a")
    async with maker() as session:
        chat = await session.get_one(Chat, chat_id)
        chat.billing, chat.harness = "chatgpt", "codex"
        if connected:
            await save_connection(session, chat.user_id, tokens(access=VISITOR_TOKEN), client_id=CLIENT_ID, key=KEY)
        await session.commit()
    return chat_id


def chatgpt_deps(maker, provider, tmp_path):
    return replace(
        deps_for(maker, provider, tmp_path),
        settings=siwc_settings(),
        harnesses={"codex": FakeHarness()},
    )


async def test_visitor_token_never_reaches_sandbox(maker, seed, tmp_path):
    chat_id = await chatgpt_chat(maker, seed)
    provider = FakeProvider([Script(side_lines("a", skill=True)), Script(side_lines("b"))])
    await run_first_turn(chat_id, chatgpt_deps(maker, provider, tmp_path))
    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert len(provider.created) == 2
    for box in provider.created:
        assert VISITOR_TOKEN not in repr(box.exec_calls)
        assert VISITOR_TOKEN not in repr(box.written)
        assert box.exec_calls[0][1]["FAKE_API_KEY"].startswith("ggb_")


async def test_disconnected_voids_chat_before_creating_sandboxes(maker, seed, tmp_path):
    chat_id = await chatgpt_chat(maker, seed, connected=False)
    provider = FakeProvider([])
    await run_first_turn(chat_id, chatgpt_deps(maker, provider, tmp_path))
    chat, _, gateway_tokens = await load(maker, chat_id)
    assert chat.status == "void" and chat.failure == {"side": "both", "reason": "chatgpt_disconnected"}
    assert provider.created == [] and gateway_tokens == []


async def test_plan_limit_voids_chat_even_if_cli_reports_success(maker, seed, tmp_path):
    chat_id = await chatgpt_chat(maker, seed)

    async def plan_limit(env):
        async with maker() as session:
            await session.execute(
                update(GatewayToken)
                .where(GatewayToken.token_hash == hash_token(env["FAKE_API_KEY"]))
                .values(plan_limited=True)
            )
            await session.commit()

    provider = FakeProvider([Script(side_lines("a", skill=True), on_exec=plan_limit), Script(side_lines("b"))])
    await run_first_turn(chat_id, chatgpt_deps(maker, provider, tmp_path))
    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void" and chat.failure == {"side": "a", "reason": "plan_limit"}
    assert not chat.counted


async def test_spend_excludes_chatgpt_billing(maker, seed):
    chatgpt = await chatgpt_chat(maker, seed)
    corridor = await seed(skill_side="a")
    settings = siwc_settings(codex_prices={"fake-1": (2.0, 3.0)})
    async with maker() as session:
        before = await spend_today_usd(session, settings)
        for chat_id in (corridor, chatgpt):
            token = await issue_token(session, chat_id, "a", ttl_s=60, token_cap=1000)
            await add_usage(session, hash_token(token), 100_000, 100_000)
        assert await spend_today_usd(session, settings) - before == pytest.approx(0.5)
