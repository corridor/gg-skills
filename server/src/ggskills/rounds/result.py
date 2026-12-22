"""How a visitor's round went: each part's submissions and time, and what helped them."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import RoundAttempt, RoundProblem, RoundRun


def seconds_since(start: datetime, when: datetime) -> int:
    """Whole seconds from the start, cut down like the round's clock."""
    return max(0, int((when - start).total_seconds()))


def solved_with(assist: Mapping[str, Any] | None) -> dict[str, Any]:
    """Who helped with a submission: whether an agent did, and the skills it had."""
    agents = (assist or {}).get("agents") or []
    return {"agent": bool(agents), "skills": list(dict.fromkeys(a["skill"] for a in agents if a.get("skill")))}


def parts_of(problem: RoundProblem, submits: Sequence[RoundRun], started_at: datetime) -> list[dict[str, Any]]:
    """Each part's submissions in order (True passed), and the time from the part before it to passing it."""
    out = []
    since = 0
    for n, stage in enumerate(problem.stages, start=1):
        tries: list[bool] = []
        seconds = None
        for run in submits:
            if run.stages_graded != n or seconds is not None:
                continue
            tries.append(bool(run.passed))
            if run.passed:
                done = seconds_since(started_at, run.finished_at or run.created_at)
                seconds, since = done - since, done
        out.append({"title": stage["title"], "tries": tries, "seconds": seconds})
    return out


async def result(session: AsyncSession, attempt: RoundAttempt, problem: RoundProblem) -> dict[str, Any]:
    """The attempt from its start to its solve, or to now."""
    found = await session.scalars(
        select(RoundRun)
        .where(RoundRun.attempt_id == attempt.id, RoundRun.kind == "submit", RoundRun.status == "done")
        .order_by(RoundRun.created_at, RoundRun.id)
    )
    submits = [
        r
        for r in found.all()
        if r.created_at >= attempt.started_at and (attempt.solved_at is None or r.created_at <= attempt.solved_at)
    ]
    return {
        "seconds": seconds_since(attempt.started_at, attempt.solved_at) if attempt.solved_at is not None else None,
        "parts": parts_of(problem, submits, attempt.started_at),
        **solved_with(submits[-1].assist if submits else None),
    }
