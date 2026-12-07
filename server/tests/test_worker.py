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

from ggskills import billing
from ggskills.chats.runner import RunnerDeps, SandboxRegistry
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatClosure, ChatFollowup, Skill, SkillVersion, User
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from ggskills.worker import (
    claim_next,
    claim_next_followup,
    paused,
    queue_position,
    recover_orphans,
    spend_today_usd,
    worker_loop,
)
from tests.gateway.helpers import make_chat

pytestmark = pytest.mark.docker

M = 1_000_000


def settings(**overrides) -> Settings:
    return Settings(database_url="postgresql+asyncpg://x/x", secret_key="k", **overrides)


async def queued(session: AsyncSession, *, age_s: int = 0, model_id: str = "claude-sonnet-5-5") -> uuid.UUID:
    chat_id = await make_chat(session)
    await session.execute(
        update(Chat)
        .where(Chat.id == chat_id)
        .values(status="queued", model_id=model_id, created_at=datetime.now(UTC) - timedelta(seconds=age_s))
    )
    return chat_id


@pytest_asyncio.fixture
async def maker(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def committed(maker: async_sessionmaker[AsyncSession]):
    """Commits queued chats (the worker uses its own sessions) and deletes everything they made afterwards."""
    made: list[uuid.UUID] = []

    async def _make(n: int, **kw) -> list[uuid.UUID]:
        async with maker() as s:
            ids = [await queued(s, age_s=n - i, **kw) for i in range(n)]
            await s.commit()
        made.extend(ids)
        return ids

    yield _make

    async with maker() as s:
        for chat_id in made:
            chat = await s.get(Chat, chat_id)
            if chat is None:
                continue
            version = await s.get(SkillVersion, chat.skill_version_id)
            user_id = chat.user_id
            await s.execute(delete(Chat).where(Chat.id == chat_id))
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
        rows = (await s.scalars(select(Chat).where(Chat.id.in_(ids)))).all()
        assert all(b.status == "running" and b.started_at is not None for b in rows)


async def test_queue_position(db_session):
    first = await queued(db_session, age_s=30)
    second = await queued(db_session, age_s=20)
    third = await queued(db_session, age_s=10)
    running = await make_chat(db_session)
    assert [await queue_position(db_session, b) for b in (first, second, third)] == [1, 2, 3]
    assert await queue_position(db_session, running) == 0
    assert await queue_position(db_session, uuid.uuid4()) == 0
    await db_session.execute(update(Chat).where(Chat.id == first).values(status="running"))
    assert await queue_position(db_session, second) == 1


async def add_chat_usage(session, chat_id, i, o, cache=0):
    plain = await issue_token(session, chat_id, "a", ttl_s=60, token_cap=10**12)
    await add_usage(session, hash_token(plain), i, o, cache)


async def test_spend_today_usd(db_session):
    before = await spend_today_usd(db_session)
    chat_id = await queued(db_session)
    await add_chat_usage(db_session, chat_id, M, M)
    assert await spend_today_usd(db_session) == pytest.approx(before + 12.0)


async def test_spend_prices_cache_reads_at_ten_percent(db_session):
    before = await spend_today_usd(db_session)
    chat_id = await queued(db_session, model_id="claude-opus-5-5")
    await add_chat_usage(db_session, chat_id, 0, 0, M)
    assert await spend_today_usd(db_session) == pytest.approx(before + 0.4)


@pytest.mark.parametrize(
    ("model_id", "expected"),
    [("gemini-4-hydrogen", 9.075), ("gemini-4-neon", 18.15), ("gemini-4-carbon", 24.2)],
)
async def test_spend_uses_gemini_4_standard_and_cache_rates(db_session, model_id, expected):
    before = await spend_today_usd(db_session)
    chat_id = await queued(db_session, model_id=model_id)
    await add_chat_usage(db_session, chat_id, M, M, M)
    assert await spend_today_usd(db_session) == pytest.approx(before + expected)


async def test_spend_ignores_chats_before_today(db_session):
    before = await spend_today_usd(db_session)
    chat_id = await queued(db_session)
    await db_session.execute(
        update(Chat).where(Chat.id == chat_id).values(created_at=datetime.now(UTC) - timedelta(days=2))
    )
    await add_chat_usage(db_session, chat_id, M, M)
    assert await spend_today_usd(db_session) == pytest.approx(before)


async def test_unknown_model_priced_at_highest_rate_and_warned_once(db_session, caplog):
    billing._WARNED.clear()
    before = await spend_today_usd(db_session)
    chat_id = await queued(db_session, model_id="mystery-1")
    await add_chat_usage(db_session, chat_id, M, M)
    with caplog.at_level(logging.WARNING, logger="ggskills.billing"):
        assert await spend_today_usd(db_session) == pytest.approx(before + 24.0)
        await spend_today_usd(db_session)
    assert sum("mystery-1" in r.getMessage() for r in caplog.records) == 1


async def test_codex_prices_from_settings(db_session):
    before = await spend_today_usd(db_session, settings(codex_prices={"gpt-x": (1.0, 3.0)}))
    chat_id = await queued(db_session, model_id="gpt-x")
    await add_chat_usage(db_session, chat_id, M, M)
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
        rows = await s.scalars(select(Chat.status).where(Chat.id.in_(ids)))
        return sum(r == status for r in rows)


async def test_loop_respects_concurrency(maker, committed):
    ids = await committed(5)
    gate = asyncio.Event()
    started: list[uuid.UUID] = []

    async def fake_runner(chat_id, deps):
        started.append(chat_id)
        await gate.wait()

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker, max_concurrent_chats=2), poll_s=0.02, stop=stop, runner=fake_runner)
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
    spent, *_ = await committed(1)  # a chat with $2 of usage today, committed so the worker's sessions see it
    async with maker() as s:
        await add_chat_usage(s, spent, M, 0)
        await s.execute(update(Chat).where(Chat.id == spent).values(status="ready"))
        await s.commit()
    ids = await committed(2)
    started: list[uuid.UUID] = []

    async def fake_runner(chat_id, deps):
        started.append(chat_id)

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

    async def boom(chat_id, deps):
        seen.append(chat_id)
        raise RuntimeError("boom")

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker, max_concurrent_chats=1), poll_s=0.02, stop=stop, runner=boom)
    )
    try:
        await until(lambda: _async(len(seen) == 3))
        assert not task.done()
    finally:
        stop.set()
        await task
    assert set(seen) == set(ids)


# --- follow-ups, closures, the reaper and restart recovery -------------------------------------------------------


async def followup_row(maker, chat_id: uuid.UUID, text: str = "Add a footer", *, status: str = "queued") -> uuid.UUID:
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == chat_id).values(status="running", turn=2))
        row = ChatFollowup(chat_id=chat_id, turn=2, text=text, status=status)
        s.add(row)
        await s.commit()
        return row.id


async def followup_status(maker, followup_id: uuid.UUID) -> str:
    async with maker() as s:
        return (await s.get_one(ChatFollowup, followup_id, populate_existing=True)).status


class Box:
    def __init__(self) -> None:
        self.id = "box-" + uuid.uuid4().hex[:6]
        self.closed = False

    async def close(self) -> None:
        self.closed = True


async def test_claim_next_followup_skips_locked(maker, committed):
    a, b = await committed(2)
    fa = await followup_row(maker, a, "first")
    fb = await followup_row(maker, b, "second")
    async with maker() as s1, maker() as s2:
        first = await claim_next_followup(s1)  # holds its row lock until commit
        second = await claim_next_followup(s2)
        third = await claim_next_followup(s2)
        await s1.commit()
        await s2.commit()
    assert first == (fa, a, "first")
    assert second == (fb, b, "second")
    assert third is None
    assert await followup_status(maker, fa) == "running"


async def test_loop_runs_followups_and_marks_them_done(maker, committed):
    (chat_id,) = await committed(1)
    async with maker() as s:  # the chat itself isn't queued, only its follow-up
        await s.execute(update(Chat).where(Chat.id == chat_id).values(status="ready"))
        await s.commit()
    followup_id = await followup_row(maker, chat_id, "Add a footer")
    calls: list[tuple[uuid.UUID, str]] = []

    async def fake_followup(bid, text, deps):
        calls.append((bid, text))

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(deps_for(maker), poll_s=0.02, stop=stop, runner=no_chats, followup_runner=fake_followup)
    )
    try:
        await until(lambda: _async(calls == [(chat_id, "Add a footer")]))
        await until(lambda: followup_is(maker, followup_id, "done"))
    finally:
        stop.set()
        await task


async def no_chats(chat_id, deps):
    raise AssertionError("no first turn expected")


async def followup_is(maker, followup_id, status) -> bool:
    return await followup_status(maker, followup_id) == status


async def test_followups_share_the_concurrency_cap(maker, committed):
    queued_chat, followup_chat = await committed(2)
    followup_id = await followup_row(maker, followup_chat)
    gate = asyncio.Event()
    started: list[str] = []

    async def fake_runner(chat_id, deps):
        started.append("chat")
        await gate.wait()

    async def fake_followup(chat_id, text, deps):
        started.append("followup")
        await gate.wait()

    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_loop(
            deps_for(maker, max_concurrent_chats=1),
            poll_s=0.02,
            stop=stop,
            runner=fake_runner,
            followup_runner=fake_followup,
        )
    )
    try:
        await until(lambda: _async(len(started) == 1))
        await asyncio.sleep(0.3)  # time to (wrongly) start the other
        assert started == ["followup"]  # a visitor mid-chat goes first
        gate.set()
        await until(lambda: _async(sorted(started) == ["chat", "followup"]))
    finally:
        gate.set()
        stop.set()
        await task
    assert await followup_status(maker, followup_id) == "done"
    assert queued_chat  # claimed after the follow-up


async def test_loop_closes_sandboxes_on_request(maker, committed):
    (chat_id,) = await committed(1)
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == chat_id).values(status="voted"))
        s.add(ChatClosure(chat_id=chat_id))
        await s.commit()
    deps = deps_for(maker)
    deps.registry = SandboxRegistry(maker)
    boxes = (Box(), Box())
    deps.registry.put(chat_id, *cast(Any, boxes))

    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(deps, poll_s=0.02, stop=stop, runner=no_chats))
    try:
        await until(lambda: _async(all(b.closed for b in boxes)))
        await until(lambda: no_closure(maker, chat_id))
    finally:
        stop.set()
        await task
    assert deps.registry.get(chat_id) is None


async def no_closure(maker, chat_id) -> bool:
    async with maker() as s:
        return await s.get(ChatClosure, chat_id) is None


async def test_loop_reaps_idle_sandboxes(maker, committed):
    (chat_id,) = await committed(1)
    async with maker() as s:
        await s.execute(
            update(Chat)
            .where(Chat.id == chat_id)
            .values(status="ready", last_activity_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await s.commit()
    deps = deps_for(maker)
    deps.registry = SandboxRegistry(maker)
    boxes = (Box(), Box())
    deps.registry.put(chat_id, *cast(Any, boxes))

    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(deps, poll_s=0.02, stop=stop, runner=no_chats))
    try:
        await until(lambda: _async(all(b.closed for b in boxes)))
    finally:
        stop.set()
        await task
    assert await count_status(maker, [chat_id], "ready") == 1  # still votable


async def test_stopping_closes_kept_sandboxes(maker, committed):
    (chat_id,) = await committed(1)
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == chat_id).values(status="ready"))
        await s.commit()
    deps = deps_for(maker)
    deps.registry = SandboxRegistry(maker)
    boxes = (Box(), Box())
    deps.registry.put(chat_id, *cast(Any, boxes))
    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(deps, poll_s=0.02, stop=stop, runner=no_chats))
    await asyncio.sleep(0.1)
    stop.set()
    await task
    assert all(b.closed for b in boxes)


async def test_recover_orphans(maker, committed):
    open_ready, first_turn, followup_turn, finished = await committed(4)
    stuck = await followup_row(maker, followup_turn, status="running")  # sets status running, turn 2
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == open_ready).values(status="ready"))
        await s.execute(update(Chat).where(Chat.id == first_turn).values(status="running", turn=1))
        await s.execute(update(Chat).where(Chat.id == finished).values(status="voted"))
        await s.commit()

    async with maker() as s:
        await recover_orphans(s)
        await s.commit()

    async with maker() as s:
        rows = {
            b.id: b
            for b in (
                await s.scalars(
                    select(Chat)
                    .where(Chat.id.in_([open_ready, first_turn, followup_turn, finished]))
                    .execution_options(populate_existing=True)
                )
            ).all()
        }
    assert rows[open_ready].status == "ready" and rows[open_ready].sandboxes_closed_at is not None
    assert rows[first_turn].status == "void"
    assert rows[first_turn].failure == {"side": "both", "reason": "infra"}
    assert rows[followup_turn].status == "ready" and rows[followup_turn].sandboxes_closed_at is not None
    assert rows[finished].status == "voted" and rows[finished].sandboxes_closed_at is None
    assert await followup_status(maker, stuck) == "done"


async def test_loop_cancels_a_turn_whose_chat_was_stopped(maker, committed):
    (chat_id,) = await committed(1)
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow(bid, deps):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(deps_for(maker), poll_s=0.02, stop=stop, runner=slow))
    try:
        await asyncio.wait_for(started.wait(), 5)
        async with maker() as s:  # what the stop endpoint does
            await s.execute(update(Chat).where(Chat.id == chat_id).values(status="void"))
            await s.commit()
        await asyncio.wait_for(cancelled.wait(), 5)
    finally:
        stop.set()
        await task
