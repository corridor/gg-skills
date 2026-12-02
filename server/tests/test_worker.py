import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ggskills import worker
from ggskills.battles.runner import RunnerDeps
from ggskills.config import Settings
from ggskills.db.models import Battle, Skill, SkillVersion, User
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from ggskills.worker import claim_next, paused, queue_position, spend_today_usd, worker_loop
from tests.gateway.helpers import make_battle

pytestmark = pytest.mark.docker

M = 1_000_000


def settings(**overrides) -> Settings:
    return Settings(database_url="postgresql+asyncpg://x/x", secret_key="k", **overrides)


async def queued(session: AsyncSession, *, age_s: int = 0, model_id: str = "claude-sonnet-5-5") -> uuid.UUID:
    battle_id = await make_battle(session)
    await session.execute(
        update(Battle)
        .where(Battle.id == battle_id)
        .values(status="queued", model_id=model_id, created_at=datetime.now(UTC) - timedelta(seconds=age_s))
    )
    return battle_id


@pytest_asyncio.fixture
async def maker(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def committed(maker: async_sessionmaker[AsyncSession]):
    """Commits queued battles (the worker uses its own sessions) and deletes everything they made afterwards."""
    made: list[uuid.UUID] = []

    async def _make(n: int, **kw) -> list[uuid.UUID]:
        async with maker() as s:
            ids = [await queued(s, age_s=n - i, **kw) for i in range(n)]
            await s.commit()
        made.extend(ids)
        return ids

    yield _make

    async with maker() as s:
        for battle_id in made:
            battle = await s.get(Battle, battle_id)
            if battle is None:
                continue
            version = await s.get(SkillVersion, battle.skill_version_id)
            user_id = battle.user_id
            await s.execute(delete(Battle).where(Battle.id == battle_id))
            if version is not None:
                await s.execute(delete(SkillVersion).where(SkillVersion.id == version.id))
                await s.execute(delete(Skill).where(Skill.id == version.skill_id))
            await s.execute(delete(User).where(User.id == user_id))
        await s.commit()


async def test_claim_next_skips_locked(maker, committed):
    ids = await committed(2)
    async with maker() as s1, maker() as s2, maker() as s3:
        first = await claim_next(s1)
        second = await claim_next(s2)  # s1 still holds its row lock
        third = await claim_next(s3)
        assert first is not None and second is not None
        assert {first, second} == set(ids) and first != second
        assert first == ids[0]  # oldest first
        assert third is None
        await s1.commit()
        await s2.commit()
    async with maker() as s:
        rows = (await s.scalars(select(Battle).where(Battle.id.in_(ids)))).all()
        assert all(b.status == "running" and b.started_at is not None for b in rows)


async def test_queue_position(db_session):
    first = await queued(db_session, age_s=30)
    second = await queued(db_session, age_s=20)
    third = await queued(db_session, age_s=10)
    running = await make_battle(db_session)
    assert [await queue_position(db_session, b) for b in (first, second, third)] == [1, 2, 3]
    assert await queue_position(db_session, running) == 0
    assert await queue_position(db_session, uuid.uuid4()) == 0
    await db_session.execute(update(Battle).where(Battle.id == first).values(status="running"))
    assert await queue_position(db_session, second) == 1


async def add_battle_usage(session, battle_id, i, o, cache=0):
    plain = await issue_token(session, battle_id, "a", ttl_s=60, token_cap=10**12)
    await add_usage(session, hash_token(plain), i, o, cache)


async def test_spend_today_usd(db_session):
    before = await spend_today_usd(db_session)
    battle_id = await queued(db_session)
    await add_battle_usage(db_session, battle_id, M, M)
    assert await spend_today_usd(db_session) == pytest.approx(before + 12.0)


async def test_spend_prices_cache_reads_at_ten_percent(db_session):
    before = await spend_today_usd(db_session)
    battle_id = await queued(db_session, model_id="claude-opus-5-5")
    await add_battle_usage(db_session, battle_id, 0, 0, M)
    assert await spend_today_usd(db_session) == pytest.approx(before + 0.4)


async def test_spend_ignores_battles_before_today(db_session):
    before = await spend_today_usd(db_session)
    battle_id = await queued(db_session)
    await db_session.execute(
        update(Battle).where(Battle.id == battle_id).values(created_at=datetime.now(UTC) - timedelta(days=2))
    )
    await add_battle_usage(db_session, battle_id, M, M)
    assert await spend_today_usd(db_session) == pytest.approx(before)


async def test_unknown_model_priced_at_highest_rate_and_warned_once(db_session, caplog):
    worker._WARNED.clear()
    before = await spend_today_usd(db_session)
    battle_id = await queued(db_session, model_id="mystery-1")
    await add_battle_usage(db_session, battle_id, M, M)
    with caplog.at_level(logging.WARNING, logger="ggskills.worker"):
        assert await spend_today_usd(db_session) == pytest.approx(before + 24.0)
        await spend_today_usd(db_session)
    assert sum("mystery-1" in r.getMessage() for r in caplog.records) == 1


async def test_codex_prices_from_settings(db_session):
    before = await spend_today_usd(db_session, settings(codex_prices={"gpt-x": (1.0, 3.0)}))
    battle_id = await queued(db_session, model_id="gpt-x")
    await add_battle_usage(db_session, battle_id, M, M)
    assert await spend_today_usd(db_session, settings(codex_prices={"gpt-x": (1.0, 3.0)})) == pytest.approx(
        before + 4.0
    )


async def test_paused_at_ceiling(db_session):
    spend = await spend_today_usd(db_session)
    assert not await paused(db_session, settings(daily_spend_ceiling_usd=spend + 1))
    assert await paused(db_session, settings(daily_spend_ceiling_usd=spend))


def deps_for(maker, **overrides) -> RunnerDeps:
    return RunnerDeps(
        sessionmaker=maker,
        provider=cast(Any, None),
        harnesses={},
        files=cast(Any, None),
        settings=settings(**overrides),
    )


async def until(cond: Callable[[], Awaitable[bool]], timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not await cond():
            await asyncio.sleep(0.02)


async def count_status(maker, ids, status) -> int:
    async with maker() as s:
        rows = await s.scalars(select(Battle.status).where(Battle.id.in_(ids)))
        return sum(r == status for r in rows)


async def test_loop_respects_concurrency(maker, committed):
    ids = await committed(5)
    gate = asyncio.Event()
    started: list[uuid.UUID] = []

    async def fake_runner(battle_id, deps):
        started.append(battle_id)
        await gate.wait()

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker, max_concurrent_battles=2), poll_s=0.02, stop=stop, runner=fake_runner)
    )
    try:
        await until(lambda: _async(len(started) >= 2))
        await asyncio.sleep(0.3)  # time to (wrongly) claim more
        assert len(started) == 2
        assert await count_status(maker, ids, "running") == 2
        assert await count_status(maker, ids, "queued") == 3
        gate.set()
        await until(lambda: _async(len(started) == 5))
    finally:
        gate.set()
        stop.set()
        await task


async def _async(v):
    return v


async def test_loop_pauses_at_ceiling(maker, committed):
    spent, *_ = await committed(1)  # a battle with $2 of usage today, committed so the worker's sessions see it
    async with maker() as s:
        await add_battle_usage(s, spent, M, 0)
        await s.execute(update(Battle).where(Battle.id == spent).values(status="ready"))
        await s.commit()
    ids = await committed(2)
    started: list[uuid.UUID] = []

    async def fake_runner(battle_id, deps):
        started.append(battle_id)

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker, daily_spend_ceiling_usd=1.0), poll_s=0.02, stop=stop, runner=fake_runner)
    )
    try:
        await asyncio.sleep(0.4)
        assert started == []
        assert await count_status(maker, ids, "queued") == 2
    finally:
        stop.set()
        await task


async def test_loop_survives_runner_exceptions(maker, committed):
    ids = await committed(3)
    seen: list[uuid.UUID] = []

    async def boom(battle_id, deps):
        seen.append(battle_id)
        raise RuntimeError("boom")

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker, max_concurrent_battles=1), poll_s=0.02, stop=stop, runner=boom)
    )
    try:
        await until(lambda: _async(len(seen) == 3))
        assert not task.done()
    finally:
        stop.set()
        await task
    assert set(seen) == set(ids)
