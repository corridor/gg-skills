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
from ggskills.gateway.tokens import Usage, issue_token, revoke_tokens, side_usage
from ggskills.harness.base import Harness
from ggskills.harness.events import Event
from ggskills.sandbox.base import Sandbox, SandboxError, SandboxProvider, SandboxTimeout

log = logging.getLogger(__name__)

WORKSPACE = "/workspace"
SIDES: tuple[Side, Side] = ("a", "b")
FIRST_TURN = 1
STDERR_LOG_CHARS = 1000
CLOSE_TIMEOUT_S = 30.0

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

    # one token per side, each with its own cap, so one side's spending can't starve or blame the other
    async with deps.sessionmaker() as session:
        tokens = {
            side: await issue_token(
                session, battle_id, side, ttl_s=settings.battle_max_s, token_cap=settings.per_side_token_cap
            )
            for side in SIDES
        }
        await session.commit()

    async with asyncio.TaskGroup() as tg:
        tasks = {
            side: tg.create_task(_run_side(battle_id, side, sandboxes[side], plan, tokens[side], deps))
            for side in SIDES
        }
    runs = {side: task.result() for side, task in tasks.items()}

    async with asyncio.TaskGroup() as tg:
        collecting = {side: tg.create_task(_collect_side(battle_id, side, sandboxes[side], deps)) for side in SIDES}
    collected = {side: task.result() for side, task in collecting.items()}

    # Usage is read only now: the gateway commits a request's usage when its stream ends, which can trail the CLI.
    async with deps.sessionmaker() as session:
        usages = {side: await side_usage(session, battle_id, side) for side in SIDES}
        rows = (
            await session.scalars(
                select(BattleEvent).where(BattleEvent.battle_id == battle_id).order_by(BattleEvent.id)
            )
        ).all()

    outcomes: dict[Side, SideOutcome] = {}
    for side in SIDES:
        # the visitor can't fairly judge a side whose files were lost
        outcomes[side] = "infra_failed" if collected[side] is None else _side_outcome(runs[side], usages[side])

    outcome = classify_outcome(outcomes["a"], outcomes["b"], plan.skill_side)
    skill_loaded = runs[plan.skill_side].skill_loaded
    leaked = name_leaked(rows, plan.skill_name) or any(
        name_leaked((), plan.skill_name, files) for files in collected.values() if files is not None
    )
    return {
        "status": outcome.status,
        "result": outcome.result,
        "result_source": "auto" if outcome.status == "auto" else None,
        "counted": outcome.status == "auto" and skill_loaded,
        "skill_loaded": skill_loaded,
        "name_leaked": leaked,
        "sessions": {side: run.session_id for side, run in runs.items() if run.session_id is not None},
        "harness_versions": {side: run.version for side, run in runs.items() if run.version is not None},
        "failure": _failure(outcomes, runs, usages, settings.per_side_token_cap, plan.skill_side),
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
    token: str,
    deps: RunnerDeps,
) -> _SideRun:
    skill_name = plan.skill_name if side == plan.skill_side else None
    argv = plan.harness.first_turn_argv(plan.task, skill_name, plan.model_id)
    env = plan.harness.env(deps.settings.gateway_internal_url, token)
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
                # Lock the battle row BEFORE inserting: the other side then can't draw event ids until this
                # commits, so ids become visible in order and the API's stream cursor never skips one.
                await session.execute(
                    update(Battle).where(Battle.id == battle_id).values(last_activity_at=datetime.now(UTC))
                )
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
    """Classifies one side from its own run and its own token's usage."""
    if run.error == "sandbox":
        return "infra_failed"
    if run.error is None and run.exit_code == 0 and run.done:
        return "ok"
    # The CLI failed or timed out. If the provider or gateway errored for this side meanwhile, the provider
    # being down is the likely cause, and that voids the battle rather than costing the side a loss.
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
    usages: Mapping[Side, Usage],
    token_cap: int,
    skill_side: Side,
) -> dict[str, str] | None:
    reasons = {
        side: _failure_reason(outcomes[side], runs[side], usages[side], token_cap)
        for side in SIDES
        if outcomes[side] != "ok"
    }
    if not reasons:
        return None
    if len(reasons) == 2:
        return {"side": "both", "reason": reasons[skill_side]}
    ((side, reason),) = reasons.items()
    return {"side": side, "reason": reason}


async def _collect_side(
    battle_id: uuid.UUID, side: Side, sandbox: Sandbox, deps: RunnerDeps
) -> dict[str, bytes] | None:
    """Copies the side's workspace files to the FileStore and returns the ones stored; None if the sandbox failed."""
    try:
        found = await sandbox.collect_files(WORKSPACE)
    except SandboxError as e:
        log.warning("battle %s side %s: collecting files failed: %s", battle_id, side, e)
        return None
    stored: dict[str, bytes] = {}
    rows: list[BattleFile] = []
    for path, data in found.items():
        try:
            key = file_key(battle_id, side, path)
            await deps.files.put(key, data)
        except (ValueError, OSError) as e:
            log.warning("battle %s side %s: skipped file %r: %s", battle_id, side, path, e)
            continue
        stored[path] = data
        rows.append(BattleFile(battle_id=battle_id, side=side, path=path, size=len(data), storage_key=key))
    if rows:
        async with deps.sessionmaker() as session:
            session.add_all(rows)
            await session.commit()
    return stored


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
    """Revokes the tokens, saves the outcome, then closes the sandboxes; each step runs even if another fails.

    The outcome is saved before closing so that a hung close can't leave the battle running.
    """
    try:
        async with deps.sessionmaker() as session:
            await revoke_tokens(session, battle_id)
            await session.commit()
    except Exception:
        log.exception("battle %s: revoking the gateway tokens failed", battle_id)

    values = {**fields, "finished_at": datetime.now(UTC)}
    if values["failure"] is None:
        values["failure"] = null()  # SQL NULL, not a JSON null
    try:
        async with deps.sessionmaker() as session:
            await session.execute(update(Battle).where(Battle.id == battle_id).values(**values))
            await session.commit()
    except Exception:
        log.exception("battle %s: saving the outcome failed", battle_id)

    await asyncio.gather(*(_close(battle_id, side, box) for side, box in sandboxes.items()))


async def _close(battle_id: uuid.UUID, side: Side, box: Sandbox) -> None:
    try:
        async with asyncio.timeout(CLOSE_TIMEOUT_S):
            await box.close()
    except TimeoutError:
        log.error("battle %s side %s: closing sandbox %s timed out after %ss", battle_id, side, box.id, CLOSE_TIMEOUT_S)
    except Exception:
        log.exception("battle %s side %s: closing sandbox %s failed", battle_id, side, box.id)
