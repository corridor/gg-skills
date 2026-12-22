"""Grades queued repo round runs, and moves an attempt on when a submission passes."""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.db.models import RoundAttempt, RoundProblem, RoundRun
from ggskills.rounds.grading import grade
from ggskills.sandbox.base import SandboxError, SandboxProvider

log = logging.getLogger(__name__)

INTERRUPTED = "The run was interrupted. Run it again."
SANDBOX_FAILED = "The tests couldn't start. Try again in a moment."


async def claim_next_run(session: AsyncSession) -> uuid.UUID | None:
    """Takes the oldest queued run no other worker holds and marks it running. The caller commits."""
    run = await session.scalar(
        select(RoundRun)
        .where(RoundRun.status == "queued")
        .order_by(RoundRun.created_at, RoundRun.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if run is None:
        return None
    run.status = "running"
    run.started_at = datetime.now(UTC)
    await session.flush()
    return run.id


async def recover_runs(session: AsyncSession) -> None:
    """Runs a previous worker left running are lost with its sandboxes. The caller commits."""
    await session.execute(
        update(RoundRun)
        .where(RoundRun.status == "running")
        .values(status="error", results={"error": INTERRUPTED}, finished_at=datetime.now(UTC))
    )


def next_unlocked(unlocked: int, graded: int, stages: int) -> int:
    """The parts open after a passing submission that graded `graded` of them."""
    return max(unlocked, min(graded + 1, stages))


async def run_round(
    run_id: uuid.UUID, sessionmaker: async_sessionmaker[AsyncSession], provider: SandboxProvider
) -> None:
    async with sessionmaker() as session:
        run = await session.get_one(RoundRun, run_id)
        problem = await session.get_one(RoundProblem, run.problem_id)
        files, kind, graded = dict(run.files), run.kind, run.stages_graded
        language = problem.language
        titles = [s["title"] for s in problem.stages]
        tests = problem.stage_tests[:graded] if kind == "submit" else []
        stages = len(problem.stages)
    try:
        result = await grade(provider, language=language, files=files, stage_tests=tests, stage_titles=titles)
    except (SandboxError, OSError) as e:
        log.warning("round run %s: sandbox failed: %s", run_id, e)
        async with sessionmaker() as session:
            await session.execute(
                update(RoundRun)
                .where(RoundRun.id == run_id)
                .values(status="error", results={"error": SANDBOX_FAILED}, finished_at=datetime.now(UTC))
            )
            await session.commit()
        return

    now = datetime.now(UTC)
    async with sessionmaker() as session:
        run = await session.get_one(RoundRun, run_id, with_for_update=True)
        run.status = "done"
        run.results = result.results
        run.output = result.output
        run.passed = result.passed if kind == "submit" else None
        run.finished_at = now
        if kind == "submit" and result.passed:
            attempt = await session.get_one(RoundAttempt, run.attempt_id, with_for_update=True)
            attempt.unlocked = next_unlocked(attempt.unlocked, graded, stages)
            if graded >= stages and attempt.solved_at is None:
                attempt.solved_at = now
        await session.commit()


async def run_quietly(
    run_id: uuid.UUID, sessionmaker: async_sessionmaker[AsyncSession], provider: SandboxProvider
) -> None:
    try:
        await run_round(run_id, sessionmaker, provider)
    except Exception:
        log.exception("round run %s failed", run_id)
        try:
            async with sessionmaker() as session:
                await session.execute(
                    update(RoundRun)
                    .where(RoundRun.id == run_id, RoundRun.status == "running")
                    .values(status="error", results={"error": SANDBOX_FAILED}, finished_at=datetime.now(UTC))
                )
                await session.commit()
        except Exception:
            log.exception("round run %s: recording the failure failed", run_id)
