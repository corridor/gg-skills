"""The battle worker: claims queued battles and follow-ups, runs a bounded number at once, pauses at the daily
spend ceiling, and looks after the sandboxes kept between turns (close requests, the idle reaper, shutdown).

v1 assumes a single worker process: the sandboxes it keeps live in its memory, and on startup it takes over
whatever a previous worker left behind.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.battles.runner import RunnerDeps, run_first_turn, run_followup
from ggskills.config import Settings
from ggskills.db.models import Battle, BattleClosure, BattleFollowup, GatewayToken

log = logging.getLogger(__name__)

# USD per million (input, output) tokens
PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
    # Use the standard rate for the spend ceiling, including during introductory discounts.
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}
CACHE_READ_FACTOR = 0.1
CACHE_READ_FACTORS = dict.fromkeys(("gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"), 0.05)

_WARNED: set[str] = set()

Runner = Callable[[uuid.UUID, RunnerDeps], Awaitable[None]]
FollowupRunner = Callable[[uuid.UUID, str, RunnerDeps], Awaitable[None]]


def _prices(settings: Settings | None) -> dict[str, tuple[float, float]]:
    return {**PRICES_USD_PER_MTOK, **(settings.codex_prices | settings.gemini_prices if settings else {})}


def _price(model_id: str, prices: dict[str, tuple[float, float]]) -> tuple[float, float]:
    if model_id in prices:
        return prices[model_id]
    if model_id not in _WARNED:
        _WARNED.add(model_id)
        log.warning("no price for model %r; counting its spend at the highest known rate", model_id)
    return max(p[0] for p in prices.values()), max(p[1] for p in prices.values())


async def claim_next(session: AsyncSession) -> uuid.UUID | None:
    """Takes the oldest queued battle that no other worker holds, marks it running. The caller commits."""
    battle = await session.scalar(
        select(Battle)
        .where(Battle.status == "queued")
        .order_by(Battle.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if battle is None:
        return None
    battle.status = "running"
    battle.started_at = datetime.now(UTC)
    await session.flush()
    return battle.id


async def claim_next_followup(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    """Takes the oldest queued follow-up no other worker holds, marks it running; returns (id, battle id, text).
    The caller commits."""
    followup = await session.scalar(
        select(BattleFollowup)
        .where(BattleFollowup.status == "queued")
        .order_by(BattleFollowup.created_at, BattleFollowup.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if followup is None:
        return None
    followup.status = "running"
    await session.flush()
    return followup.id, followup.battle_id, followup.text


async def recover_orphans(session: AsyncSession) -> None:
    """Takes over what a previous worker left behind; its sandboxes are gone. The caller commits.

    `ready` battles can no longer take follow-ups (they stay votable); a first turn cut off mid-run is void; a
    follow-up cut off mid-run returns the battle to `ready`.
    """
    now = datetime.now(UTC)
    await session.execute(
        update(Battle)
        .where(Battle.status == "ready", Battle.sandboxes_closed_at.is_(None))
        .values(sandboxes_closed_at=now)
    )
    await session.execute(
        update(Battle)
        .where(Battle.status == "running", Battle.turn == 1)
        .values(
            status="void",
            result=None,
            result_source=None,
            counted=False,
            failure={"side": "both", "reason": "infra"},
            finished_at=now,
            sandboxes_closed_at=now,
        )
    )
    await session.execute(
        update(Battle)
        .where(Battle.status == "running", Battle.turn > 1)
        .values(status="ready", finished_at=now, sandboxes_closed_at=now)
    )
    await session.execute(update(BattleFollowup).where(BattleFollowup.status == "running").values(status="done"))


async def queue_position(session: AsyncSession, battle_id: uuid.UUID) -> int:
    """1-based place among queued battles, oldest first; 0 if the battle is not queued."""
    created_at = await session.scalar(
        select(Battle.created_at).where(Battle.id == battle_id, Battle.status == "queued")
    )
    if created_at is None:
        return 0
    ahead = await session.scalar(
        select(func.count())
        .select_from(Battle)
        .where(
            Battle.status == "queued",
            (Battle.created_at < created_at) | ((Battle.created_at == created_at) & (Battle.id < battle_id)),
        )
    )
    return int(ahead or 0) + 1


async def spend_today_usd(session: AsyncSession, settings: Settings | None = None) -> float:
    """Model spend of battles created since midnight UTC, from the gateway's metered tokens."""
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (
        await session.execute(
            select(
                Battle.model_id,
                func.coalesce(func.sum(GatewayToken.input_tokens), 0),
                func.coalesce(func.sum(GatewayToken.cache_read_tokens), 0),
                func.coalesce(func.sum(GatewayToken.output_tokens), 0),
            )
            .join(GatewayToken, GatewayToken.battle_id == Battle.id)
            .where(Battle.created_at >= midnight, Battle.billing == "corridor")
            .group_by(Battle.model_id)
        )
    ).all()
    prices = _prices(settings)
    total = 0.0
    for model_id, tokens_in, cache_read, tokens_out in rows:
        tokens_in, cache_read, tokens_out = int(tokens_in), int(cache_read), int(tokens_out)  # sums come back Decimal
        in_price, out_price = _price(model_id, prices)
        cache_price = in_price * CACHE_READ_FACTORS.get(model_id, CACHE_READ_FACTOR)
        total += (tokens_in * in_price + cache_read * cache_price + tokens_out * out_price) / 1e6
    return total


async def paused(session: AsyncSession, settings: Settings) -> bool:
    return await spend_today_usd(session, settings) >= settings.daily_spend_ceiling_usd


async def _run(battle_id: uuid.UUID, deps: RunnerDeps, runner: Runner) -> None:
    try:
        await runner(battle_id, deps)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("battle %s: runner failed", battle_id)


async def _run_followup(
    followup_id: uuid.UUID, battle_id: uuid.UUID, text: str, deps: RunnerDeps, runner: FollowupRunner
) -> None:
    try:
        await runner(battle_id, text, deps)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("battle %s: follow-up runner failed", battle_id)
    finally:
        await asyncio.shield(_mark_followup_done(followup_id, deps))


async def _mark_followup_done(followup_id: uuid.UUID, deps: RunnerDeps) -> None:
    try:
        async with deps.sessionmaker() as session:
            await session.execute(update(BattleFollowup).where(BattleFollowup.id == followup_id).values(status="done"))
            await session.commit()
    except Exception:
        log.exception("follow-up %s: marking it done failed", followup_id)


async def _claim(deps: RunnerDeps) -> uuid.UUID | None:
    async with deps.sessionmaker() as session:
        if await paused(session, deps.settings):
            log.info("daily spend ceiling reached; not starting new battles")
            return None
        battle_id = await claim_next(session)
        await session.commit()
        return battle_id


async def _claim_followup(deps: RunnerDeps) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    # Not held back by the spend ceiling: the API stops accepting follow-ups once paused, and one already accepted
    # has its battle `running`, waiting on it.
    async with deps.sessionmaker() as session:
        claimed = await claim_next_followup(session)
        await session.commit()
        return claimed


async def _look_after_sandboxes(deps: RunnerDeps) -> None:
    """Closes the sandboxes the API asked to close (on a vote), then reaps idle and old ones."""
    if deps.registry is None:
        return
    async with deps.sessionmaker() as session:
        requested = list((await session.scalars(select(BattleClosure.battle_id))).all())
    for battle_id in requested:
        await deps.registry.close(battle_id)
        async with deps.sessionmaker() as session:
            await session.execute(delete(BattleClosure).where(BattleClosure.battle_id == battle_id))
            await session.commit()
    settings = deps.settings
    await deps.registry.reap(datetime.now(UTC), idle_s=settings.idle_shutdown_s, max_s=settings.battle_max_s)


async def worker_loop(
    deps: RunnerDeps,
    *,
    poll_s: float = 1.0,
    stop: asyncio.Event,
    runner: Runner = run_first_turn,
    followup_runner: FollowupRunner = run_followup,
) -> None:
    """Runs until `stop` is set, with at most max_concurrent_battles turns (first turns and follow-ups) in flight.
    Follow-ups are claimed first: their visitor is already waiting mid-battle.

    On stop, turns still running are cancelled (the runner voids them on its way out) and kept sandboxes closed.
    """
    try:
        async with deps.sessionmaker() as session:
            await recover_orphans(session)
            await session.commit()
    except Exception:
        log.exception("recovering battles left by a previous worker failed")

    running: set[asyncio.Task[None]] = set()

    def start(coro) -> None:
        task = asyncio.create_task(coro)
        running.add(task)
        task.add_done_callback(running.discard)

    try:
        while not stop.is_set():
            try:
                await _look_after_sandboxes(deps)
            except Exception:
                log.exception("looking after kept sandboxes failed")
            try:
                while len(running) < deps.settings.max_concurrent_battles:
                    claimed = await _claim_followup(deps)
                    if claimed is None:
                        break
                    start(_run_followup(*claimed, deps, followup_runner))
                while len(running) < deps.settings.max_concurrent_battles:
                    battle_id = await _claim(deps)
                    if battle_id is None:
                        break
                    start(_run(battle_id, deps, runner))
            except Exception:
                log.exception("claiming a battle failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_s)
            except TimeoutError:
                pass
    finally:
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        if deps.registry is not None:
            await deps.registry.close_all()
