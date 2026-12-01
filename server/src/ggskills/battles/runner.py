"""Runs a battle's first turn: the same CLI in two sandboxes, the skill installed on one side only."""

import asyncio
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import null, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.battles.files import FileStore, file_key
from ggskills.battles.rules import Side, SideOutcome, classify_outcome, name_leaked
from ggskills.config import Settings
from ggskills.db.models import Battle, BattleEvent, BattleFile, Skill, SkillFile, SkillVersion
from ggskills.gateway.tokens import Usage, battle_usage, issue_token, revoke_tokens
from ggskills.harness.base import Harness
from ggskills.harness.events import Event
from ggskills.sandbox.base import Sandbox, SandboxError, SandboxProvider, SandboxTimeout

log = logging.getLogger(__name__)

WORKSPACE = "/workspace"
SIDES: tuple[Side, Side] = ("a", "b")
FIRST_TURN = 1
STDERR_LOG_CHARS = 1000

FailureReason = Literal["timeout", "token_cap", "crashed", "infra"]


@dataclass
class RunnerDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    provider: SandboxProvider
    harnesses: Mapping[str, Harness]
    files: FileStore
    settings: Settings


@dataclass(frozen=True)
class _Plan:
    harness: Harness
    model_id: str
    task: str
    skill_side: Side
    skill_name: str
    skill_files: dict[str, bytes]


@dataclass
class _SideRun:
    error: Literal["sandbox", "timeout"] | None = None
    exit_code: int | None = None
    done: bool = False
    skill_loaded: bool = False
    session_id: str | None = None
    version: str | None = None

    def note(self, event: Event) -> None:
        if event.kind == "init":
            if self.session_id is None and event.payload.get("session_id"):
                self.session_id = str(event.payload["session_id"])
            if self.version is None and event.payload.get("version"):
                self.version = str(event.payload["version"])
        elif event.kind == "done":
            self.done = True
        elif event.kind == "skill_loaded":
            self.skill_loaded = True


async def run_first_turn(battle_id: uuid.UUID, deps: RunnerDeps) -> None:
    sandboxes: dict[Side, Sandbox] = {}
    fields: dict[str, Any] | None = None
    try:
        fields = await _first_turn(battle_id, deps, sandboxes)
    except Exception:
        log.exception("battle %s: first turn crashed; voiding it", battle_id)
    finally:
        # also runs on cancellation, which leaves fields unset and voids the battle
        await asyncio.shield(_finish(battle_id, deps, sandboxes, fields or _void("both", "infra")))


async def _first_turn(battle_id: uuid.UUID, deps: RunnerDeps, sandboxes: dict[Side, Sandbox]) -> dict[str, Any]:
    settings = deps.settings
    plan = await _load(battle_id, deps)

    created = await asyncio.gather(deps.provider.create(), deps.provider.create(), return_exceptions=True)
    for side, box in zip(SIDES, created, strict=True):
        if not isinstance(box, BaseException):
            sandboxes[side] = box
    errors = [e for e in created if isinstance(e, BaseException)]
    for e in errors:
        if not isinstance(e, SandboxError):
            raise e
    if errors:
        log.warning("battle %s: creating sandboxes failed: %s", battle_id, "; ".join(map(str, errors)))
        return _void("both", "infra")

    skill_dir = plan.harness.skill_dir(plan.skill_name)
    try:
        await sandboxes[plan.skill_side].write_files(
            {f"{skill_dir}/{path}": content for path, content in plan.skill_files.items()}
        )
    except SandboxError as e:
        log.warning("battle %s: installing the skill failed: %s", battle_id, e)
        return _void(plan.skill_side, "infra")

    async with deps.sessionmaker() as session:
        token = await issue_token(
            session, battle_id, ttl_s=settings.battle_max_s, token_cap=settings.per_battle_token_cap
        )
        await session.commit()
    env = plan.harness.env(settings.gateway_internal_url, token)

    async with asyncio.TaskGroup() as tg:
        tasks = {
            side: tg.create_task(_run_side(battle_id, side, sandboxes[side], plan, env, token, deps)) for side in SIDES
        }
    runs = {side: task.result() for side, task in tasks.items()}

    async with deps.sessionmaker() as session:
        usage = await battle_usage(session, battle_id)
    outcomes = {side: _side_outcome(runs[side], usage) for side in SIDES}

    async with asyncio.TaskGroup() as tg:
        collected = {side: tg.create_task(_collect_side(battle_id, side, sandboxes[side], deps)) for side in SIDES}
    for side, task in collected.items():
        if not task.result():
            outcomes[side] = "infra_failed"

    async with deps.sessionmaker() as session:
        rows = (
            await session.scalars(
                select(BattleEvent).where(BattleEvent.battle_id == battle_id).order_by(BattleEvent.id)
            )
        ).all()

    outcome = classify_outcome(outcomes["a"], outcomes["b"], plan.skill_side)
    skill_loaded = runs[plan.skill_side].skill_loaded
    return {
        "status": outcome.status,
        "result": outcome.result,
        "result_source": "auto" if outcome.status == "auto" else None,
        "counted": outcome.status == "auto" and skill_loaded,
        "skill_loaded": skill_loaded,
        "name_leaked": name_leaked(rows, plan.skill_name),
        "sessions": {side: run.session_id for side, run in runs.items() if run.session_id is not None},
        "harness_versions": {side: run.version for side, run in runs.items() if run.version is not None},
        "failure": _failure(outcomes, runs, usage, settings.per_battle_token_cap, plan.skill_side),
    }


async def _load(battle_id: uuid.UUID, deps: RunnerDeps) -> _Plan:
    async with deps.sessionmaker() as session:
        battle = await session.get(Battle, battle_id)
        if battle is None:
            raise LookupError(f"battle {battle_id} not found")
        version = await session.get_one(SkillVersion, battle.skill_version_id)
        skill = await session.get_one(Skill, version.skill_id)
        files = (await session.scalars(select(SkillFile).where(SkillFile.version_id == version.id))).all()
    if battle.skill_side not in SIDES:
        raise ValueError(f"battle {battle_id} has skill_side {battle.skill_side!r}")
    return _Plan(
        harness=deps.harnesses[battle.harness],
        model_id=battle.model_id,
        task=battle.task,
        skill_side=battle.skill_side,
        skill_name=skill.name,
        skill_files={f.path: f.content for f in files},
    )


async def _run_side(
    battle_id: uuid.UUID,
    side: Side,
    sandbox: Sandbox,
    plan: _Plan,
    env: Mapping[str, str],
    token: str,
    deps: RunnerDeps,
) -> _SideRun:
    skill_name = plan.skill_name if side == plan.skill_side else None
    argv = plan.harness.first_turn_argv(plan.task, skill_name, plan.model_id)
    run = _SideRun()
    # one session per side: the two sides run concurrently and must not share one
    async with deps.sessionmaker() as session:
        try:
            lines = sandbox.exec_lines(argv, env=env, cwd=WORKSPACE, timeout_s=deps.settings.turn_timeout_s)
            async for line in lines:
                events = plan.harness.parse_line(line, skill_name)
                if not events:
                    continue
                for event in events:
                    run.note(event)
                session.add_all(
                    BattleEvent(
                        battle_id=battle_id,
                        side=side,
                        turn=FIRST_TURN,
                        kind=event.kind,
                        payload=event.payload,
                        hidden_before_vote=event.hidden_before_vote,
                    )
                    for event in events
                )
                await session.execute(
                    update(Battle).where(Battle.id == battle_id).values(last_activity_at=datetime.now(UTC))
                )
                # commit as we go so the API can stream events live
                await session.commit()
        except SandboxTimeout as e:
            log.info("battle %s side %s: %s", battle_id, side, e)
            run.error = "timeout"
        except SandboxError as e:
            log.warning("battle %s side %s: sandbox failed: %s", battle_id, side, e)
            run.error = "sandbox"
        else:
            run.exit_code = sandbox.last_exit_code
            if run.exit_code != 0 or not run.done:
                stderr = sandbox.last_stderr[-STDERR_LOG_CHARS:].replace(token, "[token]")
                log.warning(
                    "battle %s side %s: CLI exited %s (done event: %s); stderr tail: %s",
                    battle_id,
                    side,
                    run.exit_code,
                    run.done,
                    stderr,
                )
    return run


def _side_outcome(run: _SideRun, usage: Usage) -> SideOutcome:
    if run.error == "sandbox":
        return "infra_failed"
    if run.error == "timeout":
        return "agent_failed"
    if run.exit_code == 0 and run.done:
        return "ok"
    # the CLI failed; if the provider or gateway errored meanwhile, blame the infrastructure
    return "infra_failed" if usage.upstream_errors > 0 else "agent_failed"


def _failure_reason(outcome: SideOutcome, run: _SideRun, usage: Usage, token_cap: int) -> FailureReason:
    if outcome == "infra_failed":
        return "infra"
    if run.error == "timeout":
        return "timeout"
    if usage.input_tokens + usage.output_tokens >= token_cap:
        return "token_cap"
    return "crashed"


def _failure(
    outcomes: Mapping[Side, SideOutcome],
    runs: Mapping[Side, _SideRun],
    usage: Usage,
    token_cap: int,
    skill_side: Side,
) -> dict[str, str] | None:
    reasons = {
        side: _failure_reason(outcomes[side], runs[side], usage, token_cap) for side in SIDES if outcomes[side] != "ok"
    }
    if not reasons:
        return None
    if len(reasons) == 2:
        return {"side": "both", "reason": reasons[skill_side]}
    ((side, reason),) = reasons.items()
    return {"side": side, "reason": reason}


async def _collect_side(battle_id: uuid.UUID, side: Side, sandbox: Sandbox, deps: RunnerDeps) -> bool:
    """Copies the side's workspace files to the FileStore; False when the sandbox failed."""
    try:
        found = await sandbox.collect_files(WORKSPACE)
    except SandboxError as e:
        log.warning("battle %s side %s: collecting files failed: %s", battle_id, side, e)
        return False
    rows: list[BattleFile] = []
    for path, data in found.items():
        try:
            key = file_key(battle_id, side, path)
            await deps.files.put(key, data)
        except (ValueError, OSError) as e:
            log.warning("battle %s side %s: skipped file %r: %s", battle_id, side, path, e)
            continue
        rows.append(BattleFile(battle_id=battle_id, side=side, path=path, size=len(data), storage_key=key))
    if rows:
        async with deps.sessionmaker() as session:
            session.add_all(rows)
            await session.commit()
    return True


def _void(side: Side | Literal["both"], reason: FailureReason) -> dict[str, Any]:
    return {
        "status": "void",
        "result": None,
        "result_source": None,
        "counted": False,
        "failure": {"side": side, "reason": reason},
    }


async def _finish(
    battle_id: uuid.UUID, deps: RunnerDeps, sandboxes: Mapping[Side, Sandbox], fields: dict[str, Any]
) -> None:
    """Revokes the token, closes the sandboxes and saves the outcome; each step runs even if another fails."""
    try:
        async with deps.sessionmaker() as session:
            await revoke_tokens(session, battle_id)
            await session.commit()
    except Exception:
        log.exception("battle %s: revoking the gateway token failed", battle_id)

    closed = await asyncio.gather(*(box.close() for box in sandboxes.values()), return_exceptions=True)
    for side, result in zip(sandboxes, closed, strict=True):
        if isinstance(result, BaseException):
            log.error("battle %s side %s: closing the sandbox failed", battle_id, side, exc_info=result)

    values = {**fields, "finished_at": datetime.now(UTC)}
    if values["failure"] is None:
        values["failure"] = null()  # SQL NULL, not a JSON null
    try:
        async with deps.sessionmaker() as session:
            await session.execute(update(Battle).where(Battle.id == battle_id).values(**values))
            await session.commit()
    except Exception:
        log.exception("battle %s: saving the outcome failed", battle_id)
