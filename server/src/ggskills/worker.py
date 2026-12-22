"""The worker: runs the tests of repo rounds in sandboxes, and ends AI turns whose browser went away.

v1 assumes a single worker process: on startup it takes over whatever a previous worker left running.
"""

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.config import Settings
from ggskills.rounds import turns
from ggskills.rounds import worker as rounds
from ggskills.sandbox.base import SandboxProvider

log = logging.getLogger(__name__)


async def worker_loop(
    sessionmaker: async_sessionmaker[AsyncSession],
    provider: SandboxProvider,
    settings: Settings,
    *,
    poll_s: float = 1.0,
    stop: asyncio.Event,
) -> None:
    """Runs until `stop` is set, grading at most max_concurrent_round_runs test runs at once. On stop, the ones still
    running are cancelled; the next worker reports them as interrupted."""
    try:
        async with sessionmaker() as session:
            await rounds.recover_runs(session)
            await session.commit()
    except Exception:
        log.exception("recovering runs left by a previous worker failed")

    grading: set[asyncio.Task[None]] = set()
    try:
        while not stop.is_set():
            try:
                await turns.sweep(sessionmaker, settings.local_idle_s, datetime.now(UTC))
            except Exception:
                log.exception("ending abandoned AI turns failed")
            try:
                while len(grading) < settings.max_concurrent_round_runs:
                    async with sessionmaker() as session:
                        run_id = await rounds.claim_next_run(session)
                        await session.commit()
                    if run_id is None:
                        break
                    task = asyncio.create_task(rounds.run_quietly(run_id, sessionmaker, provider))
                    grading.add(task)
                    task.add_done_callback(grading.discard)
            except Exception:
                log.exception("claiming a round run failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_s)
            except TimeoutError:
                pass
    finally:
        for task in grading:
            task.cancel()
        await asyncio.gather(*grading, return_exceptions=True)
