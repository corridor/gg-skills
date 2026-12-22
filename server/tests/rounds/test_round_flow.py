"""A round's grading, run by the worker's own code against a real database and fake sandboxes."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ggskills.config import Settings
from ggskills.db.models import RoundAttempt, RoundProblem, RoundRun, User
from ggskills.rounds.worker import run_round
from ggskills.sandbox.base import SandboxTimeout
from ggskills.worker import worker_loop
from tests.rounds.fakes import FakeProvider, Script

pytestmark = pytest.mark.docker

STAGES = [{"title": "Fix the refund", "body": "Refunds count twice."}, {"title": "Split refunds", "body": "Split."}]
REPORT = b"""<testsuites><testsuite>
<testcase classname="t" name="test_own" file="tests/test_own.py" time="0.001"/>
<testcase classname="t" name="test_refund_once" file="_grader/stage1/test_s1.py" time="0.001"/>
</testsuite></testsuites>"""


@pytest_asyncio.fixture
async def maker(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def world(maker):
    """A committed user, problem and attempt; everything made from them is deleted afterwards."""
    async with maker() as s:
        user = User(github_id=uuid.uuid4().int % 10**12, login="u" + uuid.uuid4().hex[:8])
        problem = RoundProblem(
            slug="r-" + uuid.uuid4().hex[:8],
            number=1,
            title="Ledger refunds",
            difficulty="medium",
            language="python",
            summary="Fix refunds.",
            statement="A small payments ledger.",
            stages=STAGES,
            stage_tests=[{"test_s1.py": "def test_refund_once(): pass\n"}, {"test_s2.py": "def test_x(): pass\n"}],
            files={"ledger/core.py": "X = 1\n"},
        )
        s.add_all([user, problem])
        await s.flush()
        attempt = RoundAttempt(user_id=user.id, slug=problem.slug, files={"ledger/core.py": "X = 2\n"})
        s.add(attempt)
        await s.commit()
    yield user, problem, attempt
    async with maker() as s:
        await s.execute(delete(RoundRun).where(RoundRun.user_id == user.id))
        await s.execute(delete(RoundAttempt).where(RoundAttempt.id == attempt.id))
        await s.execute(delete(RoundProblem).where(RoundProblem.id == problem.id))
        await s.execute(delete(User).where(User.id == user.id))
        await s.commit()


async def test_a_passing_submission_opens_the_next_part(maker, world):
    user, problem, attempt = world
    async with maker() as s:
        run = RoundRun(
            attempt_id=attempt.id,
            problem_id=problem.id,
            user_id=user.id,
            kind="submit",
            status="running",
            files={"ledger/core.py": "X = 2\n"},
            stages_graded=1,
        )
        s.add(run)
        await s.commit()
    provider = FakeProvider([Script(["2 passed"], files={"report.xml": REPORT})])

    await run_round(run.id, maker, provider)

    (box,) = provider.created
    assert box.written == {
        "/workspace/ledger/core.py": b"X = 2\n",
        "/workspace/_grader/stage1/test_s1.py": b"def test_refund_once(): pass\n",
    }
    assert box.commands[0][-2:] == ["tests", "_grader"]
    assert box.closed
    async with maker() as s:
        graded = await s.get_one(RoundRun, run.id, populate_existing=True)
        moved = await s.get_one(RoundAttempt, attempt.id, populate_existing=True)
    assert graded.status == "done" and graded.passed is True
    assert graded.results is not None
    assert [(st["stage"], st["passed"], st["total"]) for st in graded.results["stages"]] == [(0, 1, 1), (1, 1, 1)]
    assert graded.output == "2 passed"
    assert moved.unlocked == 2 and moved.solved_at is None


async def test_tests_that_run_too_long_are_reported_not_hung(maker, world):
    user, problem, attempt = world
    async with maker() as s:
        run = RoundRun(
            attempt_id=attempt.id,
            problem_id=problem.id,
            user_id=user.id,
            kind="run",
            status="running",
            files={"ledger/core.py": "while True: pass\n"},
        )
        s.add(run)
        await s.commit()
    provider = FakeProvider([Script(["collecting ..."], raises=SandboxTimeout("slow"))])

    await run_round(run.id, maker, provider)

    async with maker() as s:
        graded = await s.get_one(RoundRun, run.id, populate_existing=True)
    assert graded.status == "done" and graded.passed is None
    assert graded.results is not None and "longer than" in graded.results["error"]
    assert provider.created[0].closed


async def test_the_worker_grades_queued_runs_and_reports_the_ones_a_restart_cut_off(maker, world):
    user, problem, attempt = world
    fields = {"attempt_id": attempt.id, "problem_id": problem.id, "user_id": user.id, "kind": "run", "files": {}}
    async with maker() as s:
        runs = [RoundRun(status=status, **fields) for status in ("running", "queued", "queued")]
        s.add_all(runs)
        await s.commit()
    provider = FakeProvider([Script(["2 passed"], files={"report.xml": REPORT}) for _ in range(2)])
    settings = Settings(database_url="x", secret_key="s", max_concurrent_round_runs=1)
    stop = asyncio.Event()
    worker = asyncio.create_task(worker_loop(maker, provider, settings, poll_s=0.01, stop=stop))
    try:
        async with asyncio.timeout(10):
            while True:
                async with maker() as s:
                    rows = [await s.get_one(RoundRun, run.id) for run in runs]
                if all(row.status in ("done", "error") for row in rows):
                    break
                await asyncio.sleep(0.02)
    finally:
        stop.set()
        await worker
    assert [row.status for row in rows] == ["error", "done", "done"]
    assert "interrupted" in rows[0].results["error"]
