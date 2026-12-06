"""Runs a battle's turns: the same CLI in two sandboxes, the skill installed on one side only.

After a first turn that ends `ready`, the sandboxes stay in a SandboxRegistry so follow-up messages can resume both
sessions; the registry's reaper shuts idle or old ones down.
"""

import asyncio
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import null, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.battles.files import FileStore, file_key
from ggskills.battles.rules import Side, SideOutcome, classify_outcome, name_leaked
from ggskills.battles.stream import SideStream
from ggskills.catalog.store import load_files
from ggskills.config import Settings
from ggskills.db.models import Battle, BattleEvent, BattleFile, Skill, SkillVersion
from ggskills.gateway.tokens import Usage, issue_token, revoke_tokens, side_usage
from ggskills.harness.base import Harness
from ggskills.harness.events import Event
from ggskills.sandbox.base import Sandbox, SandboxError, SandboxProvider, SandboxTimeout
from ggskills.siwc.oauth import SIWCClient
from ggskills.siwc.store import ChatGPTDisconnected, get_fresh_access_token

log = logging.getLogger(__name__)

WORKSPACE = "/workspace"
# What an answer may leave behind for the file canvas: room for PDFs, decks, spreadsheets, audio and short video.
MAX_FILES = 100
MAX_FILE_BYTES = 25_000_000
MAX_TOTAL_BYTES = 100_000_000
SIDES: tuple[Side, Side] = ("a", "b")
FIRST_TURN = 1
STDERR_LOG_CHARS = 1000
CLOSE_TIMEOUT_S = 30.0

FailureReason = Literal["timeout", "token_cap", "crashed", "infra", "plan_limit", "daily_limit", "chatgpt_disconnected"]


class SandboxRegistry:
    """The sandboxes of `ready` battles, kept between turns. Lives in the worker process that ran the first turn."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker
        self._boxes: dict[uuid.UUID, tuple[Sandbox, Sandbox]] = {}

    def put(self, battle_id: uuid.UUID, a: Sandbox, b: Sandbox) -> None:
        self._boxes[battle_id] = (a, b)

    def get(self, battle_id: uuid.UUID) -> tuple[Sandbox, Sandbox] | None:
        return self._boxes.get(battle_id)

    def battle_ids(self) -> list[uuid.UUID]:
        return list(self._boxes)

    async def close(self, battle_id: uuid.UUID) -> None:
        """Shuts the battle's sandboxes down and records it; follow-ups then stop. Idempotent."""
        boxes = self._boxes.pop(battle_id, None)
        try:
            async with self._sessionmaker() as session:
                await session.execute(
                    update(Battle)
                    .where(Battle.id == battle_id, Battle.sandboxes_closed_at.is_(None))
                    .values(sandboxes_closed_at=datetime.now(UTC))
                )
                await session.commit()
        except Exception:
            log.exception("battle %s: recording the sandboxes as closed failed", battle_id)
        if boxes is not None:
            await asyncio.gather(*(_close(battle_id, side, box) for side, box in zip(SIDES, boxes, strict=True)))

    async def close_all(self) -> None:
        for battle_id in self.battle_ids():
            await self.close(battle_id)

    async def reap(self, now: datetime, idle_s: float, max_s: float) -> list[uuid.UUID]:
        """Closes the sandboxes of battles idle for `idle_s` or started more than `max_s` ago, and of battles that are
        no longer waiting for a follow-up. A battle mid-turn is left alone (the turn timeout bounds it). The battle
        itself is never voided: it stays votable."""
        if not self._boxes:
            return []
        async with self._sessionmaker() as session:
            battles = {
                b.id: b for b in (await session.scalars(select(Battle).where(Battle.id.in_(self.battle_ids())))).all()
            }
        idle, too_old = timedelta(seconds=idle_s), timedelta(seconds=max_s)
        doomed: list[uuid.UUID] = []
        for battle_id in self.battle_ids():
            battle = battles.get(battle_id)
            if battle is not None and battle.status == "running":
                continue
            if battle is None or battle.status != "ready" or battle.vote is not None:
                doomed.append(battle_id)
                continue
            last = battle.last_activity_at or battle.finished_at or battle.started_at
            if (last is not None and now - last >= idle) or (
                battle.started_at is not None and now - battle.started_at >= too_old
            ):
                doomed.append(battle_id)
        for battle_id in doomed:
            await self.close(battle_id)
        return doomed


@dataclass
class RunnerDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    provider: SandboxProvider
    harnesses: Mapping[str, Harness]
    files: FileStore
    settings: Settings
    # where `ready` battles keep their sandboxes for follow-ups; without one they are closed after each turn
    registry: SandboxRegistry | None = None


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
    except ChatGPTDisconnected:
        fields = _void("both", "chatgpt_disconnected")
    except Exception:
        log.exception("battle %s: first turn crashed; voiding it", battle_id)
    finally:
        # also runs on cancellation, which leaves fields unset and voids the battle
        await asyncio.shield(_finish(battle_id, deps, sandboxes, fields or _void("both", "infra")))


async def run_followup(battle_id: uuid.UUID, message: str, deps: RunnerDeps) -> None:
    """Sends `message` to both sides by resuming their sessions; the API has already set the battle `running` and
    advanced its turn. The same failure rules as the first turn apply."""
    held = deps.registry.get(battle_id) if deps.registry is not None else None
    sandboxes: dict[Side, Sandbox] = dict(zip(SIDES, held, strict=True)) if held is not None else {}
    fields: dict[str, Any] | None = None
    try:
        fields = await _followup(battle_id, message, deps, sandboxes)
    except ChatGPTDisconnected:
        fields = _void("both", "chatgpt_disconnected")
    except Exception:
        log.exception("battle %s: follow-up crashed; voiding it", battle_id)
    finally:
        await asyncio.shield(_finish(battle_id, deps, sandboxes, fields or _void("both", "infra")))


async def _first_turn(battle_id: uuid.UUID, deps: RunnerDeps, sandboxes: dict[Side, Sandbox]) -> dict[str, Any]:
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
    argvs = {side: plan.harness.first_turn_argv(plan.task, _skill_for(side, plan), plan.model_id) for side in SIDES}
    return await _play_turn(battle_id, deps, sandboxes, plan, argvs, FIRST_TURN, earlier=None)


async def _followup(
    battle_id: uuid.UUID, message: str, deps: RunnerDeps, sandboxes: dict[Side, Sandbox]
) -> dict[str, Any]:
    plan = await _load(battle_id, deps)
    async with deps.sessionmaker() as session:
        battle = await session.get_one(Battle, battle_id)
        turn, sessions = battle.turn, dict(battle.sessions)
        earlier = {
            "skill_loaded": bool(battle.skill_loaded),
            "sessions": sessions,
            "harness_versions": dict(battle.harness_versions),
        }
    if set(sandboxes) != set(SIDES) or not all(sessions.get(side) for side in SIDES):
        log.warning("battle %s: follow-up can't run, its sandboxes or sessions are gone", battle_id)
        # nothing ran, so nothing changes about the battle except that follow-ups are over; it stays votable
        return {"status": "ready", "sandboxes_closed_at": datetime.now(UTC)}
    argvs = {side: plan.harness.resume_argv(sessions[side], message, plan.model_id) for side in SIDES}
    return await _play_turn(battle_id, deps, sandboxes, plan, argvs, turn, earlier=earlier)


def _skill_for(side: Side, plan: _Plan) -> str | None:
    return plan.skill_name if side == plan.skill_side else None


async def _play_turn(
    battle_id: uuid.UUID,
    deps: RunnerDeps,
    sandboxes: Mapping[Side, Sandbox],
    plan: _Plan,
    argvs: Mapping[Side, list[str]],
    turn: int,
    *,
    earlier: dict[str, Any] | None,
) -> dict[str, Any]:
    """Runs one turn on both sides and works out the battle's outcome; `earlier` carries what previous turns found."""
    settings = deps.settings
    async with deps.sessionmaker() as session:
        # A side is judged on this turn's upstream errors, so a provider blip on an earlier turn doesn't explain a
        # crash now; the token cap is over the whole battle.
        before = {side: await side_usage(session, battle_id, side) for side in SIDES}
        # fresh tokens every turn, one per side with its own cap, so one side's spending can't starve or blame the other
        tokens = {
            side: await issue_token(
                session, battle_id, side, ttl_s=settings.battle_max_s, token_cap=settings.per_side_token_cap
            )
            for side in SIDES
        }
        await session.commit()

    async with asyncio.TaskGroup() as tg:
        tasks = {
            side: tg.create_task(
                _run_side(battle_id, side, sandboxes[side], plan, argvs[side], tokens[side], turn, deps)
            )
            for side in SIDES
        }
    runs = {side: task.result() for side, task in tasks.items()}
    async with deps.sessionmaker() as session:
        await revoke_tokens(session, battle_id)
        await session.commit()

    async with asyncio.TaskGroup() as tg:
        collecting = {side: tg.create_task(_collect_side(battle_id, side, sandboxes[side], deps)) for side in SIDES}
    collected = {side: task.result() for side, task in collecting.items()}

    # Usage is read only now: the gateway commits a request's usage when its stream ends, which can trail the CLI.
    async with deps.sessionmaker() as session:
        after = {side: await side_usage(session, battle_id, side) for side in SIDES}
        rows = (
            await session.scalars(
                select(BattleEvent).where(BattleEvent.battle_id == battle_id).order_by(BattleEvent.id)
            )
        ).all()
    usages = {
        side: Usage(
            input_tokens=after[side].input_tokens,
            output_tokens=after[side].output_tokens,
            upstream_errors=after[side].upstream_errors - before[side].upstream_errors,
            cache_read_tokens=after[side].cache_read_tokens,
            plan_limited=after[side].plan_limited,
            budget_limited=after[side].budget_limited,
        )
        for side in SIDES
    }

    outcomes: dict[Side, SideOutcome] = {}
    for side in SIDES:
        # the visitor can't fairly judge a side whose files were lost
        outcomes[side] = "infra_failed" if collected[side] is None else _side_outcome(runs[side], usages[side])

    outcome = classify_outcome(outcomes["a"], outcomes["b"], plan.skill_side)
    skill_loaded = (
        runs[plan.skill_side].skill_loaded
        or after[plan.skill_side].skill_loaded
        or bool(earlier and earlier["skill_loaded"])
    )
    leaked = name_leaked(rows, plan.skill_name) or any(
        name_leaked((), plan.skill_name, files) for files in collected.values() if files is not None
    )
    sessions = dict(earlier["sessions"]) if earlier else {}
    sessions.update({side: run.session_id for side, run in runs.items() if run.session_id is not None})
    versions = dict(earlier["harness_versions"]) if earlier else {}
    versions.update({side: run.version for side, run in runs.items() if run.version is not None})
    return {
        "status": outcome.status,
        "result": outcome.result,
        "result_source": "auto" if outcome.status == "auto" else None,
        "counted": outcome.status == "auto" and skill_loaded,
        "skill_loaded": skill_loaded,
        "name_leaked": leaked,
        "sessions": sessions,
        "harness_versions": versions,
        "failure": _failure(outcomes, runs, usages, settings.per_side_token_cap, plan.skill_side),
    }


async def _load(battle_id: uuid.UUID, deps: RunnerDeps) -> _Plan:
    async with deps.sessionmaker() as session:
        battle = await session.get(Battle, battle_id)
        if battle is None:
            raise LookupError(f"battle {battle_id} not found")
        if battle.billing == "chatgpt":
            settings = deps.settings
            if not settings.siwc_enabled or battle.harness != "codex":
                raise ChatGPTDisconnected()
            await get_fresh_access_token(
                session,
                battle.user_id,
                SIWCClient(settings),
                settings.token_encryption_key,
                min_valid_s=settings.turn_timeout_s + 60,
                client_id=settings.siwc_client_id,
            )
        version = await session.get_one(SkillVersion, battle.skill_version_id)
        skill = await session.get_one(Skill, version.skill_id)
        files = await load_files(session, version.id)
    if battle.skill_side not in SIDES:
        raise ValueError(f"battle {battle_id} has skill_side {battle.skill_side!r}")
    return _Plan(
        harness=deps.harnesses[battle.harness],
        model_id=battle.model_id,
        task=battle.task,
        skill_side=battle.skill_side,
        skill_name=skill.name,
        skill_files=files,
    )


async def _run_side(
    battle_id: uuid.UUID,
    side: Side,
    sandbox: Sandbox,
    plan: _Plan,
    argv: list[str],
    token: str,
    turn: int,
    deps: RunnerDeps,
) -> _SideRun:
    skill_name = _skill_for(side, plan)
    env = plan.harness.env(deps.settings.gateway_internal_url, token)
    run = _SideRun()
    # one session per side: the two sides run concurrently and must not share one
    stream = SideStream(plan.harness.skill_dir(skill_name) if skill_name else None)
    async with deps.sessionmaker() as session:

        async def store(events: list[Event]) -> None:
            if not events:
                return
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
                    turn=turn,
                    kind=event.kind,
                    payload=event.payload,
                    hidden_before_vote=event.hidden_before_vote,
                )
                for event in events
            )
            # commit as we go so the API can stream events live
            await session.commit()

        try:
            lines = sandbox.exec_lines(argv, env=env, cwd=WORKSPACE, timeout_s=deps.settings.turn_timeout_s)
            async for line in lines:
                await store(stream.feed(plan.harness.parse_line(line, skill_name)))
            # A message the CLI streamed but never finished still belongs in the answer.
            await store(stream.finish())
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
    # the visitor's plan or daily budget ran out: no fault of the agent, so the battle is void
    if usage.plan_limited or usage.budget_limited or run.error == "sandbox":
        return "infra_failed"
    if run.error is None and run.exit_code == 0 and run.done:
        return "ok"
    # The CLI failed or timed out. If the provider or gateway errored for this side meanwhile, the provider
    # being down is the likely cause, and that voids the battle rather than costing the side a loss.
    return "infra_failed" if usage.upstream_errors > 0 else "agent_failed"


def _failure_reason(outcome: SideOutcome, run: _SideRun, usage: Usage, token_cap: int) -> FailureReason:
    if usage.plan_limited:
        return "plan_limit"
    if usage.budget_limited:
        return "daily_limit"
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
        for limit in ("plan_limit", "daily_limit"):
            limited = [side for side, reason in reasons.items() if reason == limit]
            if limited:
                return {"side": limited[0] if len(limited) == 1 else "both", "reason": limit}
        return {"side": "both", "reason": reasons[skill_side]}
    ((side, reason),) = reasons.items()
    return {"side": side, "reason": reason}


async def _collect_side(
    battle_id: uuid.UUID, side: Side, sandbox: Sandbox, deps: RunnerDeps
) -> dict[str, bytes] | None:
    """Copies the side's workspace files to the FileStore and returns the ones stored; None if the sandbox failed."""
    try:
        found = await sandbox.collect_files(
            WORKSPACE, max_files=MAX_FILES, max_file_bytes=MAX_FILE_BYTES, max_total_bytes=MAX_TOTAL_BYTES
        )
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
            for row in rows:
                await session.merge(row)  # a later turn may rewrite a file an earlier turn made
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
    """Revokes the tokens, saves the outcome, then keeps or closes the sandboxes; each step runs even if another
    fails.

    The outcome is saved before closing so that a hung close can't leave the battle running. It is saved only while
    the battle is still `running`, so a battle changed meanwhile is never overwritten. The sandboxes are kept for
    follow-ups only when the battle is now `ready`, a registry exists and both sandboxes are there.
    """
    try:
        async with deps.sessionmaker() as session:
            await revoke_tokens(session, battle_id)
            await session.commit()
    except Exception:
        log.exception("battle %s: revoking the gateway tokens failed", battle_id)

    keep = (
        fields["status"] == "ready"
        and deps.registry is not None
        and set(sandboxes) == set(SIDES)
        and "sandboxes_closed_at" not in fields
    )
    now = datetime.now(UTC)
    values = {**fields, "finished_at": now}
    if not keep:
        values.setdefault("sandboxes_closed_at", now)
    if "failure" in values and values["failure"] is None:
        values["failure"] = null()  # SQL NULL, not a JSON null
    saved = False
    try:
        async with deps.sessionmaker() as session:
            saved_id = await session.scalar(
                update(Battle)
                .where(Battle.id == battle_id, Battle.status == "running")
                .values(**values)
                .returning(Battle.id)
            )
            await session.commit()
        saved = saved_id is not None
        if not saved:
            log.warning("battle %s: changed while running; its outcome was not saved", battle_id)
    except Exception:
        log.exception("battle %s: saving the outcome failed", battle_id)

    if keep and saved and deps.registry is not None:
        deps.registry.put(battle_id, sandboxes["a"], sandboxes["b"])
        return
    if deps.registry is not None and deps.registry.get(battle_id) is not None:
        await deps.registry.close(battle_id)  # also records sandboxes_closed_at
        return
    await asyncio.gather(*(_close(battle_id, side, box) for side, box in sandboxes.items()))


async def _close(battle_id: uuid.UUID, side: Side, box: Sandbox) -> None:
    try:
        async with asyncio.timeout(CLOSE_TIMEOUT_S):
            await box.close()
    except TimeoutError:
        log.error("battle %s side %s: closing sandbox %s timed out after %ss", battle_id, side, box.id, CLOSE_TIMEOUT_S)
    except Exception:
        log.exception("battle %s side %s: closing sandbox %s failed", battle_id, side, box.id)
