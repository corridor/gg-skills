"""Repo rounds: the problem list, a visitor's working copy, test runs and submissions, and the agent that works on the
same files."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.catalog.github import source_url
from ggskills.db.models import (
    Chat,
    ChatFollowup,
    RoundAttempt,
    RoundProblem,
    RoundRun,
    Skill,
    SkillVersion,
    User,
)
from ggskills.harness.base import Harness
from ggskills.rounds import store
from ggskills.rounds.result import result, seconds_since, solved_with
from ggskills.rounds.store import files_problem
from ggskills.rounds.turns import start_follow_up

MAX_MESSAGE_CHARS = 4000
SUBMISSIONS_LIMIT = 50
FASTEST_LIMIT = 5
BUSY = ("queued", "running")
NO_STORE = {"Cache-Control": "private, no-store"}


class FilesBody(BaseModel):
    files: dict[str, str]


class RunBody(BaseModel):
    kind: Literal["run", "submit"]
    # the editor's files, saved first so the run tests exactly what the visitor sees
    files: dict[str, str] | None = None


class ModelBody(BaseModel):
    """A model as the visitor's own CLI lists it: what it takes as --model, and its name for people."""

    id: str = Field(pattern=r"^[A-Za-z0-9][\w.:@-]{0,127}$")
    label: str = Field(min_length=1, max_length=100)


class AgentBody(BaseModel):
    text: str
    harness: str
    model: ModelBody
    skill_id: uuid.UUID | None = None
    files: dict[str, str] | None = None


def stages_json(problem: RoundProblem, unlocked: int, solved: bool) -> list[dict[str, Any]]:
    """Every part's title; the text only of the parts open to the visitor, and what the interviewer asks about a part
    once it has passed."""
    out = []
    for n, s in enumerate(problem.stages, start=1):
        passed = solved or n < unlocked
        out.append(
            {
                "title": s["title"],
                "body": s["body"] if n <= unlocked else None,
                "question": s.get("question") if passed else None,
                "answer": s.get("answer") if passed else None,
            }
        )
    return out


def source_json(problem: RoundProblem, solved: bool) -> dict[str, Any] | None:
    """The project the code is from. How it fixed the bug is the answer, so that waits for the solve."""
    if problem.source is None:
        return None
    return {key: value for key, value in problem.source.items() if solved or key != "fix"}


def run_json(run: RoundRun, problem: RoundProblem | None = None) -> dict[str, Any]:
    results = run.results or {}
    return {
        "id": str(run.id),
        "kind": run.kind,
        "status": run.status,
        "passed": run.passed,
        "stages_graded": run.stages_graded,
        "stages_total": len(problem.stages) if problem is not None else None,
        "tests": results.get("tests", []),
        "stages": results.get("stages", []),
        "error": results.get("error"),
        "duration_ms": results.get("duration_ms"),
        "output": run.output or "",
        "assist": run.assist or {},
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def _display_name(user: User) -> str:
    return user.name or user.login or "Someone"


def router(sessionmaker: Sessionmaker, harnesses: Mapping[str, Harness]) -> APIRouter:
    r = APIRouter()

    async def attempt_for(session: AsyncSession, user: User, problem: RoundProblem) -> RoundAttempt:
        attempt = await session.scalar(
            select(RoundAttempt)
            .where(RoundAttempt.user_id == user.id, RoundAttempt.slug == problem.slug)
            .with_for_update()
        )
        if attempt is None:
            now = datetime.now(UTC)
            attempt = RoundAttempt(
                user_id=user.id, slug=problem.slug, files=dict(problem.files), started_at=now, updated_at=now
            )
            session.add(attempt)
            await session.flush()
        return attempt

    async def agent_chats(session: AsyncSession, attempt_id: uuid.UUID) -> Sequence[Chat]:
        rows = await session.scalars(
            select(Chat).where(Chat.round_attempt_id == attempt_id).order_by(Chat.created_at, Chat.id)
        )
        return rows.all()

    async def busy(session: AsyncSession, attempt_id: uuid.UUID) -> bool:
        found = await session.scalar(
            select(Chat.id).where(Chat.round_attempt_id == attempt_id, Chat.status.in_(BUSY)).limit(1)
        )
        return found is not None

    async def assist_of(session: AsyncSession, attempt_id: uuid.UUID) -> dict[str, Any]:
        """The agents (and their skills) that have worked on an attempt, each once."""
        rows = (
            await session.execute(
                select(Chat.harness, Chat.model, Skill.name)
                .select_from(Chat)
                .outerjoin(SkillVersion, SkillVersion.id == Chat.skill_version_id)
                .outerjoin(Skill, Skill.id == SkillVersion.skill_id)
                .where(Chat.round_attempt_id == attempt_id)
                .order_by(Chat.created_at)
            )
        ).all()
        seen: list[dict[str, Any]] = []
        for harness, model, skill in rows:
            entry = {"harness": harness, "model": model, "skill": skill}
            if entry not in seen:
                seen.append(entry)
        return {"agents": seen}

    def attempt_json(attempt: RoundAttempt, is_busy: bool) -> dict[str, Any]:
        return {
            "files": attempt.files,
            "unlocked": attempt.unlocked,
            "started_at": attempt.started_at.isoformat(),
            "updated_at": attempt.updated_at.isoformat(),
            "solved_at": attempt.solved_at.isoformat() if attempt.solved_at else None,
            "agent_busy": is_busy,
        }

    async def suggested_skills(session: AsyncSession, problem: RoundProblem, part: int) -> list[dict[str, Any]]:
        """The skills picked for a part, in their order; one that has left the catalog is left out."""
        names = problem.stages[part - 1].get("skills") or []
        rows = (
            await session.execute(
                select(Skill, SkillVersion)
                .join(SkillVersion, SkillVersion.skill_id == Skill.id)
                .where(Skill.name.in_(names), Skill.status == "listed", SkillVersion.status == "live")
                # the best known of the skills that share a name
                .order_by(Skill.stars.desc().nulls_last(), Skill.repo)
            )
        ).all()
        found: dict[str, dict[str, Any]] = {}
        for skill, version in rows:
            found.setdefault(
                skill.name,
                {
                    "id": str(skill.id),
                    "name": skill.name,
                    "description": skill.description,
                    "source_url": source_url(skill.repo, skill.path, version.commit_sha),
                },
            )
        return [found[name] for name in names if name in found]

    async def fastest(session: AsyncSession, problem: RoundProblem) -> list[dict[str, Any]]:
        """The quickest solves, each with what helped: the agent and skills behind their first full pass."""
        took = RoundAttempt.solved_at - RoundAttempt.started_at
        solvers = (
            await session.execute(
                select(RoundAttempt, User)
                .join(User, User.id == RoundAttempt.user_id)
                .where(RoundAttempt.slug == problem.slug, RoundAttempt.solved_at.is_not(None))
                .order_by(took, RoundAttempt.solved_at)
                .limit(FASTEST_LIMIT)
            )
        ).all()
        passes = (
            await session.execute(
                select(RoundRun.attempt_id, RoundRun.assist)
                .join(RoundProblem, RoundProblem.id == RoundRun.problem_id)
                .where(
                    RoundRun.attempt_id.in_([attempt.id for attempt, _ in solvers]),
                    RoundRun.passed.is_(True),
                    RoundRun.stages_graded >= func.jsonb_array_length(RoundProblem.stages),
                )
                .order_by(RoundRun.created_at.desc())
            )
        ).all()
        # newest first, so each attempt ends on its first full pass
        assists = {attempt_id: assist for attempt_id, assist in passes}
        return [
            {
                "name": _display_name(user),
                "seconds": seconds_since(attempt.started_at, attempt.solved_at or attempt.started_at),
                **solved_with(assists.get(attempt.id)),
            }
            for attempt, user in solvers
        ]

    @r.get("/api/rounds")
    async def list_rounds(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            problems = await store.listed(session)
            mine: dict[str, RoundAttempt] = {}
            if user is not None:
                attempts = await session.scalars(
                    select(RoundAttempt).options(defer(RoundAttempt.files)).where(RoundAttempt.user_id == user.id)
                )
                mine = {a.slug: a for a in attempts.all()}

        def seconds(slug: str) -> int | None:
            a = mine.get(slug)
            return seconds_since(a.started_at, a.solved_at) if a is not None and a.solved_at is not None else None

        return JSONResponse(
            {
                "problems": [
                    {
                        "slug": p.slug,
                        "number": p.number,
                        "title": p.title,
                        "difficulty": p.difficulty,
                        "language": p.language,
                        "summary": p.summary,
                        "interview": p.interview,
                        "source": source_json(p, solved=False),
                        # whether the visitor has started it, and how long their solve took
                        "started": p.slug in mine,
                        "seconds": seconds(p.slug),
                    }
                    for p in problems
                ]
            },
            headers=NO_STORE,
        )

    @r.get("/api/rounds/runs/{run_id}")
    async def get_run(request: Request, run_id: str) -> Response:
        try:
            parsed = uuid.UUID(run_id)
        except ValueError:
            return error_response(404, "not_found")
        async with sessionmaker() as session:
            user = await current_user(request, session)
            run = await session.get(RoundRun, parsed, populate_existing=True)
            if run is None or user is None or run.user_id != user.id:
                return error_response(404, "not_found")
            problem = await session.get(RoundProblem, run.problem_id)
            return JSONResponse(run_json(run, problem), headers=NO_STORE)

    @r.get("/api/rounds/{slug}")
    async def get_round(request: Request, slug: str) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            attempt = None
            if user is not None:
                attempt = await session.scalar(
                    select(RoundAttempt).where(RoundAttempt.user_id == user.id, RoundAttempt.slug == slug)
                )
            chats = await agent_chats(session, attempt.id) if attempt is not None else []
            last_run = None
            if attempt is not None:
                last = await session.scalar(
                    select(RoundRun)
                    .where(RoundRun.attempt_id == attempt.id)
                    .order_by(RoundRun.created_at.desc())
                    .limit(1)
                )
                last_run = run_json(last, problem) if last is not None else None
            unlocked = min(attempt.unlocked, len(problem.stages)) if attempt is not None else 1
            solved = attempt is not None and attempt.solved_at is not None
            body = {
                "problem": {
                    "slug": problem.slug,
                    "number": problem.number,
                    "title": problem.title,
                    "difficulty": problem.difficulty,
                    "language": problem.language,
                    "summary": problem.summary,
                    "statement": problem.statement,
                    "interview": problem.interview,
                    "source": source_json(problem, solved),
                    "stages": stages_json(problem, unlocked, solved),
                    "files": problem.files,
                },
                "attempt": (
                    attempt_json(attempt, any(c.status in BUSY for c in chats)) if attempt is not None else None
                ),
                "chats": [{"id": str(c.id), "status": c.status, "harness": c.harness, "model": c.model} for c in chats],
                "last_run": last_run,
                "fastest": await fastest(session, problem),
                "skills": await suggested_skills(session, problem, unlocked),
            }
            return JSONResponse(body, headers=NO_STORE)

    async def signed_in(request: Request, session: AsyncSession) -> User | Response:
        user = await current_user(request, session)
        if user is None:
            return error_response(401, "login_required")
        return user

    @r.put("/api/rounds/{slug}/files")
    async def save_files(request: Request, slug: str, body: FilesBody) -> Response:
        if (problem_code := files_problem(body.files)) is not None:
            return error_response(400 if problem_code == "bad_path" else 413, problem_code)
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            attempt = await attempt_for(session, user, problem)
            if await busy(session, attempt.id):
                await session.commit()
                return error_response(409, "agent_busy")
            attempt.files = body.files
            attempt.updated_at = datetime.now(UTC)
            await session.commit()
            # the first save makes the working copy and starts its clock; the editor already has the files
            saved = {k: v for k, v in attempt_json(attempt, False).items() if k != "files"}
            return JSONResponse(saved, headers=NO_STORE)

    @r.post("/api/rounds/{slug}/reset")
    async def reset(request: Request, slug: str) -> Response:
        """Starts the round over: the starting files and the first part. Past runs stay, and so does the time of a
        solved round: a new clock would make its solve look as fast as the gap between the old start and the solve."""
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            attempt = await attempt_for(session, user, problem)
            if await busy(session, attempt.id):
                await session.commit()
                return error_response(409, "agent_busy")
            now = datetime.now(UTC)
            attempt.files = dict(problem.files)
            attempt.unlocked = 1
            if attempt.solved_at is None:
                attempt.started_at = now
            attempt.updated_at = now
            await session.commit()
            return JSONResponse(attempt_json(attempt, False), headers=NO_STORE)

    @r.post("/api/rounds/{slug}/start")
    async def start(request: Request, slug: str) -> Response:
        """Makes the visitor's working copy, starting the clock, if they don't have one yet."""
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            attempt = await attempt_for(session, user, problem)
            is_busy = await busy(session, attempt.id)
            await session.commit()
            return JSONResponse(attempt_json(attempt, is_busy), headers=NO_STORE)

    @r.post("/api/rounds/{slug}/runs")
    async def start_run(request: Request, slug: str, body: RunBody) -> Response:
        if body.files is not None and (problem_code := files_problem(body.files)) is not None:
            return error_response(400 if problem_code == "bad_path" else 413, problem_code)
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            attempt = await attempt_for(session, user, problem)
            running = await session.scalar(
                select(RoundRun.id).where(RoundRun.attempt_id == attempt.id, RoundRun.status.in_(BUSY)).limit(1)
            )
            if running is not None:
                await session.commit()
                return error_response(409, "run_in_progress")
            if body.files is not None and not await busy(session, attempt.id):
                attempt.files = body.files
                attempt.updated_at = datetime.now(UTC)
            run = RoundRun(
                attempt_id=attempt.id,
                problem_id=problem.id,
                user_id=user.id,
                kind=body.kind,
                files=dict(attempt.files),
                stages_graded=min(attempt.unlocked, len(problem.stages)) if body.kind == "submit" else 0,
                assist=await assist_of(session, attempt.id),
            )
            session.add(run)
            await session.commit()
            return JSONResponse(run_json(run, problem), status_code=201, headers=NO_STORE)

    @r.get("/api/rounds/{slug}/submissions")
    async def submissions(request: Request, slug: str) -> Response:
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            rows = (
                await session.execute(
                    select(RoundRun, RoundProblem)
                    .join(RoundProblem, RoundProblem.id == RoundRun.problem_id)
                    .where(RoundRun.user_id == user.id, RoundProblem.slug == slug, RoundRun.kind == "submit")
                    .order_by(RoundRun.created_at.desc())
                    .limit(SUBMISSIONS_LIMIT)
                )
            ).all()
        out = []
        for run, version in rows:
            data = run_json(run, version)
            # the list shows the outcome; a submission's tests and output are fetched when it's opened
            data.pop("tests")
            data.pop("output")
            out.append(data)
        return JSONResponse({"submissions": out}, headers=NO_STORE)

    @r.get("/api/rounds/{slug}/result")
    async def get_result(request: Request, slug: str) -> Response:
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            problem = await store.current(session, slug)
            attempt = await session.scalar(
                select(RoundAttempt).where(RoundAttempt.user_id == user.id, RoundAttempt.slug == slug)
            )
            if problem is None or attempt is None:
                return error_response(404, "not_found")
            return JSONResponse(await result(session, attempt, problem), headers=NO_STORE)

    @r.post("/api/rounds/{slug}/agent")
    async def ask_agent(request: Request, slug: str, body: AgentBody) -> Response:
        """Sends a message to the round's agent: to the open chat when it runs the same agent, model and skill, else
        to a new chat. The visitor's browser then claims the turn (api/turns.py) and runs it on gg-login."""
        text = body.text.strip()
        if not text or len(text) > MAX_MESSAGE_CHARS:
            return error_response(400, "invalid_message")
        if body.files is not None and (problem_code := files_problem(body.files)) is not None:
            return error_response(400 if problem_code == "bad_path" else 413, problem_code)
        harness = harnesses.get(body.harness)
        if harness is None:
            return error_response(400, "unknown_harness")
        async with sessionmaker() as session:
            user = await signed_in(request, session)
            if isinstance(user, Response):
                return user
            if user.consented_at is None:
                return error_response(403, "consent_required")
            problem = await store.current(session, slug)
            if problem is None:
                return error_response(404, "not_found")
            version_id: uuid.UUID | None = None
            if body.skill_id is not None:
                version_id = await session.scalar(
                    select(SkillVersion.id)
                    .join(Skill, Skill.id == SkillVersion.skill_id)
                    .where(
                        Skill.id == body.skill_id,
                        Skill.status == "listed",
                        SkillVersion.status == "live",
                    )
                )
                if version_id is None:
                    return error_response(400, "unknown_skill")
            attempt = await attempt_for(session, user, problem)
            chats = await agent_chats(session, attempt.id)
            if any(c.status in BUSY for c in chats):
                await session.commit()
                return error_response(409, "agent_busy")
            now = datetime.now(UTC)
            if body.files is not None:
                attempt.files = body.files
                attempt.updated_at = now
            latest = chats[-1] if chats else None
            reusable = (
                latest is not None
                and latest.status == "ready"
                and latest.harness == harness.id
                and (latest.model_id, latest.model) == (body.model.id, body.model.label)
                and latest.skill_version_id == version_id
            )
            if reusable and latest is not None:
                chat = await session.get_one(Chat, latest.id, with_for_update=True, populate_existing=True)
                start_follow_up(chat, text)
                session.add(ChatFollowup(chat_id=chat.id, turn=chat.turn, text=text, status="done"))
                await session.commit()
                return JSONResponse({"chat_id": str(chat.id), "turn": chat.turn}, status_code=202)
            chat = Chat(
                user_id=user.id,
                skill_version_id=version_id,
                harness=harness.id,
                model=body.model.label,
                model_id=body.model.id,
                task=text,
                billing="local",
                mode="round",
                round_attempt_id=attempt.id,
                skill_side="a",
                status="running",
                started_at=now,
                last_activity_at=now,
            )
            session.add(chat)
            await session.commit()
            return JSONResponse({"chat_id": str(chat.id), "turn": chat.turn}, status_code=201)

    return r
