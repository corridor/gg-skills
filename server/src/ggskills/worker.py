"""The battle worker: claims queued battles, runs a bounded number at once, pauses at the daily spend ceiling."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.battles.runner import RunnerDeps, run_first_turn
from ggskills.config import Settings
from ggskills.db.models import Battle, GatewayToken

log = logging.getLogger(__name__)

# USD per million (input, output) tokens
PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
CACHE_READ_FACTOR = 0.1  # cache reads cost a tenth of the input rate

_WARNED: set[str] = set()

Runner = Callable[[uuid.UUID, RunnerDeps], Awaitable[None]]


def _prices(settings: Settings | None) -> dict[str, tuple[float, float]]:
    return {**PRICES_USD_PER_MTOK, **(settings.codex_prices if settings else {})}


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
            .where(Battle.created_at >= midnight)
            .group_by(Battle.model_id)
        )
    ).all()
    prices = _prices(settings)
    total = 0.0
    for model_id, tokens_in, cache_read, tokens_out in rows:
        tokens_in, cache_read, tokens_out = int(tokens_in), int(cache_read), int(tokens_out)  # sums come back Decimal
        in_price, out_price = _price(model_id, prices)
        total += (tokens_in * in_price + cache_read * in_price * CACHE_READ_FACTOR + tokens_out * out_price) / 1e6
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


async def _claim(deps: RunnerDeps) -> uuid.UUID | None:
    async with deps.sessionmaker() as session:
        if await paused(session, deps.settings):
            log.info("daily spend ceiling reached; not starting new battles")
            return None
        battle_id = await claim_next(session)
        await session.commit()
        return battle_id


async def worker_loop(
    deps: RunnerDeps, *, poll_s: float = 1.0, stop: asyncio.Event, runner: Runner = run_first_turn
) -> None:
    """Runs until `stop` is set, with at most max_concurrent_battles battles in flight.

    On stop, battles still running are cancelled; the runner voids them on its way out.
    """
    running: set[asyncio.Task[None]] = set()
    try:
        while not stop.is_set():
            try:
                while len(running) < deps.settings.max_concurrent_battles:
                    battle_id = await _claim(deps)
                    if battle_id is None:
                        break
                    task = asyncio.create_task(_run(battle_id, deps, runner))
                    running.add(task)
                    task.add_done_callback(running.discard)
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
