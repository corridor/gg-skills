from dataclasses import replace

import pytest
from sqlalchemy import update

from ggskills.battles.runner import run_first_turn
from ggskills.db.models import Battle, GatewayToken
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from ggskills.siwc.store import save_connection
from ggskills.worker import spend_today_usd
from tests.battles.test_runner import FakeHarness, FakeProvider, Script, deps_for, load, side_lines
from tests.siwc.helpers import CLIENT_ID, KEY, siwc_settings
from tests.siwc.test_store import tokens

pytestmark = pytest.mark.docker
VISITOR_TOKEN = "test-visitor-token-never-in-sandbox"


async def chatgpt_battle(maker, seed, *, connected=True):
    battle_id = await seed(skill_side="a")
    async with maker() as session:
        battle = await session.get_one(Battle, battle_id)
        battle.billing, battle.harness = "chatgpt", "codex"
        if connected:
            await save_connection(session, battle.user_id, tokens(access=VISITOR_TOKEN), client_id=CLIENT_ID, key=KEY)
        await session.commit()
    return battle_id


def chatgpt_deps(maker, provider, tmp_path):
    return replace(
        deps_for(maker, provider, tmp_path),
        settings=siwc_settings(),
        harnesses={"codex": FakeHarness()},
    )


async def test_visitor_token_never_reaches_sandbox(maker, seed, tmp_path):
    battle_id = await chatgpt_battle(maker, seed)
    provider = FakeProvider([Script(side_lines("a", skill=True)), Script(side_lines("b"))])
    await run_first_turn(battle_id, chatgpt_deps(maker, provider, tmp_path))
    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "ready"
    assert len(provider.created) == 2
    for box in provider.created:
        assert VISITOR_TOKEN not in repr(box.exec_calls)
        assert VISITOR_TOKEN not in repr(box.written)
        assert box.exec_calls[0][1]["FAKE_API_KEY"].startswith("ggb_")


async def test_disconnected_voids_battle_before_creating_sandboxes(maker, seed, tmp_path):
    battle_id = await chatgpt_battle(maker, seed, connected=False)
    provider = FakeProvider([])
    await run_first_turn(battle_id, chatgpt_deps(maker, provider, tmp_path))
    battle, _, gateway_tokens = await load(maker, battle_id)
    assert battle.status == "void" and battle.failure == {"side": "both", "reason": "chatgpt_disconnected"}
    assert provider.created == [] and gateway_tokens == []


async def test_plan_limit_voids_battle_even_if_cli_reports_success(maker, seed, tmp_path):
    battle_id = await chatgpt_battle(maker, seed)

    async def plan_limit(env):
        async with maker() as session:
            await session.execute(
                update(GatewayToken)
                .where(GatewayToken.token_hash == hash_token(env["FAKE_API_KEY"]))
                .values(plan_limited=True)
            )
            await session.commit()

    provider = FakeProvider([Script(side_lines("a", skill=True), on_exec=plan_limit), Script(side_lines("b"))])
    await run_first_turn(battle_id, chatgpt_deps(maker, provider, tmp_path))
    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "void" and battle.failure == {"side": "a", "reason": "plan_limit"}
    assert not battle.counted


async def test_spend_excludes_chatgpt_billing(maker, seed):
    chatgpt = await chatgpt_battle(maker, seed)
    corridor = await seed(skill_side="a")
    settings = siwc_settings(codex_prices={"fake-1": (2.0, 3.0)})
    async with maker() as session:
        before = await spend_today_usd(session, settings)
        for battle_id in (corridor, chatgpt):
            token = await issue_token(session, battle_id, "a", ttl_s=60, token_cap=1000)
            await add_usage(session, hash_token(token), 100_000, 100_000)
        assert await spend_today_usd(session, settings) - before == pytest.approx(0.5)
