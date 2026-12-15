"""The chat worker: claims queued chats and follow-ups, runs a bounded number at once, pauses at the daily
spend ceiling, and looks after the sandboxes kept between turns (close requests, the idle reaper, shutdown).

v1 assumes a single worker process: the sandboxes it keeps live in its memory, and on startup it takes over
whatever a previous worker left behind.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.billing import spend_today_usd
from ggskills.chats import local as local_runs
from ggskills.chats.runner import RunnerDeps, run_first_turn, run_followup
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatClosure, ChatFollowup

log = logging.getLogger(__name__)

Runner = Callable[[uuid.UUID, RunnerDeps], Awaitable[None]]
FollowupRunner = Callable[[uuid.UUID, str, RunnerDeps], Awaitable[None]]


async def claim_next(session: AsyncSession) -> uuid.UUID | None:
    """Takes the oldest queued chat that no other worker holds, marks it running. The caller commits."""
    chat = await session.scalar(
        select(Chat).where(Chat.status == "queued").order_by(Chat.created_at).with_for_update(skip_locked=True).limit(1)
    )
    if chat is None:
        return None
    chat.status = "running"
    chat.started_at = datetime.now(UTC)
    await session.flush()
    return chat.id


async def claim_next_followup(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    """Takes the oldest queued follow-up no other worker holds, marks it running; returns (id, chat id, text).
    The caller commits."""
    followup = await session.scalar(
        select(ChatFollowup)
        .where(ChatFollowup.status == "queued")
        .order_by(ChatFollowup.created_at, ChatFollowup.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if followup is None:
        return None
    followup.status = "running"
    await session.flush()
    return followup.id, followup.chat_id, followup.text


async def recover_orphans(session: AsyncSession) -> None:
    """Takes over what a previous worker left behind; its sandboxes are gone. The caller commits.

    `ready` chats can no longer take follow-ups (they stay votable); a first turn cut off mid-run is void; a
    follow-up cut off mid-run returns the chat to `ready`. Chats run on visitors' own computers (billing `local`)
    were never this worker's: their browsers run them, and `local_runs.sweep` ends the ones they abandon.
    """
    now = datetime.now(UTC)
    ours = Chat.billing != "local"
    await session.execute(
        update(Chat)
        .where(ours, Chat.status == "ready", Chat.sandboxes_closed_at.is_(None))
        .values(sandboxes_closed_at=now)
    )
    await session.execute(
        update(Chat)
        .where(ours, Chat.status == "running", Chat.turn == 1)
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
        update(Chat)
        .where(ours, Chat.status == "running", Chat.turn > 1)
        .values(status="ready", finished_at=now, sandboxes_closed_at=now)
    )
    await session.execute(update(ChatFollowup).where(ChatFollowup.status == "running").values(status="done"))


async def queue_position(session: AsyncSession, chat_id: uuid.UUID) -> int:
    """1-based place among queued chats, oldest first; 0 if the chat is not queued."""
    created_at = await session.scalar(select(Chat.created_at).where(Chat.id == chat_id, Chat.status == "queued"))
    if created_at is None:
        return 0
    ahead = await session.scalar(
        select(func.count())
        .select_from(Chat)
        .where(
            Chat.status == "queued",
            (Chat.created_at < created_at) | ((Chat.created_at == created_at) & (Chat.id < chat_id)),
        )
    )
    return int(ahead or 0) + 1


async def paused(session: AsyncSession, settings: Settings) -> bool:
    return await spend_today_usd(session, settings) >= settings.daily_spend_ceiling_usd


async def _run(chat_id: uuid.UUID, deps: RunnerDeps, runner: Runner) -> None:
    try:
        await runner(chat_id, deps)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("chat %s: runner failed", chat_id)


async def _run_followup(
    followup_id: uuid.UUID, chat_id: uuid.UUID, text: str, deps: RunnerDeps, runner: FollowupRunner
) -> None:
    try:
        await runner(chat_id, text, deps)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("chat %s: follow-up runner failed", chat_id)
    finally:
        await asyncio.shield(_mark_followup_done(followup_id, deps))


async def _mark_followup_done(followup_id: uuid.UUID, deps: RunnerDeps) -> None:
    try:
        async with deps.sessionmaker() as session:
            await session.execute(update(ChatFollowup).where(ChatFollowup.id == followup_id).values(status="done"))
            await session.commit()
    except Exception:
        log.exception("follow-up %s: marking it done failed", followup_id)


async def _claim(deps: RunnerDeps) -> uuid.UUID | None:
    async with deps.sessionmaker() as session:
        if await paused(session, deps.settings):
            log.info("daily spend ceiling reached; not starting new chats")
            return None
        chat_id = await claim_next(session)
        await session.commit()
        return chat_id


async def _claim_followup(deps: RunnerDeps) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    # Not held back by the spend ceiling: the API stops accepting follow-ups once paused, and one already accepted
    # has its chat `running`, waiting on it.
    async with deps.sessionmaker() as session:
        claimed = await claim_next_followup(session)
        await session.commit()
        return claimed


async def _cancel_stopped(deps: RunnerDeps, turns: Mapping[asyncio.Task[None], uuid.UUID]) -> None:
    """Cancels the turns whose chat has ended meanwhile (its owner stopped it). Cancelling a turn shuts its
    sandboxes down and revokes its tokens; the chat's outcome, already saved by the API, is left as it is."""
    if not turns:
        return
    async with deps.sessionmaker() as session:
        ended = set(
            (
                await session.scalars(select(Chat.id).where(Chat.id.in_(set(turns.values())), Chat.status == "void"))
            ).all()
        )
    for task, chat_id in turns.items():
        if chat_id in ended and not task.done():
            log.info("chat %s: stopped by its owner; cancelling its turn", chat_id)
            task.cancel()


async def _look_after_sandboxes(deps: RunnerDeps) -> None:
    """Closes the sandboxes the API asked to close (on a vote), then reaps idle and old ones."""
    if deps.registry is None:
        return
    async with deps.sessionmaker() as session:
        requested = list((await session.scalars(select(ChatClosure.chat_id))).all())
    for chat_id in requested:
        await deps.registry.close(chat_id)
        async with deps.sessionmaker() as session:
            await session.execute(delete(ChatClosure).where(ChatClosure.chat_id == chat_id))
            await session.commit()
    settings = deps.settings
    await deps.registry.reap(datetime.now(UTC), idle_s=settings.idle_shutdown_s, max_s=settings.chat_max_s)


async def worker_loop(
    deps: RunnerDeps,
    *,
    poll_s: float = 1.0,
    stop: asyncio.Event,
    runner: Runner = run_first_turn,
    followup_runner: FollowupRunner = run_followup,
) -> None:
    """Runs until `stop` is set, with at most max_concurrent_chats turns (first turns and follow-ups) in flight.
    Follow-ups are claimed first: their visitor is already waiting mid-chat.

    On stop, turns still running are cancelled (the runner voids them on its way out) and kept sandboxes closed.
    """
    try:
        async with deps.sessionmaker() as session:
            await recover_orphans(session)
            await session.commit()
    except Exception:
        log.exception("recovering chats left by a previous worker failed")

    running: set[asyncio.Task[None]] = set()
    turns: dict[asyncio.Task[None], uuid.UUID] = {}

    def start(chat_id: uuid.UUID, coro) -> None:
        task = asyncio.create_task(coro)
        running.add(task)
        turns[task] = chat_id
        task.add_done_callback(running.discard)
        task.add_done_callback(lambda t: turns.pop(t, None))

    try:
        while not stop.is_set():
            try:
                await _cancel_stopped(deps, turns)
            except Exception:
                log.exception("checking for stopped chats failed")
            try:
                await _look_after_sandboxes(deps)
            except Exception:
                log.exception("looking after kept sandboxes failed")
            try:
                await local_runs.sweep(deps.sessionmaker, deps.settings.local_idle_s, datetime.now(UTC))
            except Exception:
                log.exception("ending abandoned local chats failed")
            try:
                while len(running) < deps.settings.max_concurrent_chats:
                    claimed = await _claim_followup(deps)
                    if claimed is None:
                        break
                    start(claimed[1], _run_followup(*claimed, deps, followup_runner))
                while len(running) < deps.settings.max_concurrent_chats:
                    chat_id = await _claim(deps)
                    if chat_id is None:
                        break
                    start(chat_id, _run(chat_id, deps, runner))
            except Exception:
                log.exception("claiming a chat failed")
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
