"""Runs a chat's turns. A blind test runs the same CLI in two sandboxes with the skill installed on one side only;
a chat that just uses the skill runs one sandbox, side a, with the skill.

After a first turn that ends `ready`, the sandboxes stay in a SandboxRegistry so follow-up messages can resume their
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

from ggskills.catalog.store import load_files
from ggskills.chats.files import FileStore, file_key
from ggskills.chats.rules import Side, SideOutcome, classify_outcome, classify_single, name_leaked, sides_for
from ggskills.chats.stream import SideStream
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatEvent, ChatFile, Skill, SkillVersion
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

FailureReason = Literal[
    "timeout", "token_cap", "crashed", "infra", "plan_limit", "daily_limit", "chatgpt_disconnected", "stopped"
]


class SandboxRegistry:
    """The sandboxes of `ready` chats, kept between turns. Lives in the worker process that ran the first turn."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker
        self._boxes: dict[uuid.UUID, tuple[Sandbox, ...]] = {}

    def put(self, chat_id: uuid.UUID, *boxes: Sandbox) -> None:
        """Keeps the chat's sandboxes, in side order: a then b, or a alone."""
        self._boxes[chat_id] = boxes

    def get(self, chat_id: uuid.UUID) -> tuple[Sandbox, ...] | None:
        return self._boxes.get(chat_id)

    def chat_ids(self) -> list[uuid.UUID]:
        return list(self._boxes)

    async def close(self, chat_id: uuid.UUID) -> None:
        """Shuts the chat's sandboxes down and records it; follow-ups then stop. Idempotent."""
        boxes = self._boxes.pop(chat_id, None)
        try:
            async with self._sessionmaker() as session:
                await session.execute(
                    update(Chat)
                    .where(Chat.id == chat_id, Chat.sandboxes_closed_at.is_(None))
                    .values(sandboxes_closed_at=datetime.now(UTC))
                )
                await session.commit()
        except Exception:
            log.exception("chat %s: recording the sandboxes as closed failed", chat_id)
        if boxes is not None:
            await asyncio.gather(*(_close(chat_id, side, box) for side, box in zip(SIDES, boxes, strict=False)))

    async def close_all(self) -> None:
        for chat_id in self.chat_ids():
            await self.close(chat_id)

    async def reap(self, now: datetime, idle_s: float, max_s: float) -> list[uuid.UUID]:
        """Closes the sandboxes of chats idle for `idle_s` or started more than `max_s` ago, and of chats that are
        no longer waiting for a follow-up. A chat mid-turn is left alone (the turn timeout bounds it). The chat
        itself is never voided: it stays votable."""
        if not self._boxes:
            return []
        async with self._sessionmaker() as session:
            chats = {b.id: b for b in (await session.scalars(select(Chat).where(Chat.id.in_(self.chat_ids())))).all()}
        idle, too_old = timedelta(seconds=idle_s), timedelta(seconds=max_s)
        doomed: list[uuid.UUID] = []
        for chat_id in self.chat_ids():
            chat = chats.get(chat_id)
            if chat is not None and chat.status == "running":
                continue
            if chat is None or chat.status != "ready" or chat.vote is not None:
                doomed.append(chat_id)
                continue
            last = chat.last_activity_at or chat.finished_at or chat.started_at
            if (last is not None and now - last >= idle) or (
                chat.started_at is not None and now - chat.started_at >= too_old
            ):
                doomed.append(chat_id)
        for chat_id in doomed:
            await self.close(chat_id)
        return doomed


@dataclass
class RunnerDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    provider: SandboxProvider
    harnesses: Mapping[str, Harness]
    files: FileStore
    settings: Settings
    # where `ready` chats keep their sandboxes for follow-ups; without one they are closed after each turn
    registry: SandboxRegistry | None = None


@dataclass(frozen=True)
class _Plan:
    harness: Harness
    model_id: str
    task: str
    skill_side: Side
    skill_name: str
    skill_files: dict[str, bytes]
    started_at: datetime | None = None
    # the sides this chat runs: both for a blind test, side a alone when it just uses the skill
    sides: tuple[Side, ...] = SIDES


def _time_left_s(plan: _Plan, settings: Settings) -> float:
    """Seconds until the chat reaches chat_max_s since it started: the only limit on how long a turn may run."""
    if plan.started_at is None:
        return float(settings.chat_max_s)
    return settings.chat_max_s - (datetime.now(UTC) - plan.started_at).total_seconds()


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


async def run_first_turn(chat_id: uuid.UUID, deps: RunnerDeps) -> None:
    sandboxes: dict[Side, Sandbox] = {}
    fields: dict[str, Any] | None = None
    try:
        fields = await _first_turn(chat_id, deps, sandboxes)
    except ChatGPTDisconnected:
        fields = _void("both", "chatgpt_disconnected")
    except Exception:
        log.exception("chat %s: first turn crashed; voiding it", chat_id)
    finally:
        # also runs on cancellation, which leaves fields unset and voids the chat
        await asyncio.shield(_finish(chat_id, deps, sandboxes, fields or _void("both", "infra")))


async def run_followup(chat_id: uuid.UUID, message: str, deps: RunnerDeps) -> None:
    """Sends `message` to the chat's sides by resuming their sessions; the API has already set the chat `running`
    and advanced its turn. The same failure rules as the first turn apply."""
    held = deps.registry.get(chat_id) if deps.registry is not None else None
    sandboxes: dict[Side, Sandbox] = dict(zip(SIDES, held, strict=False)) if held is not None else {}
    fields: dict[str, Any] | None = None
    try:
        fields = await _followup(chat_id, message, deps, sandboxes)
    except ChatGPTDisconnected:
        fields = _void("both", "chatgpt_disconnected")
    except Exception:
        log.exception("chat %s: follow-up crashed; voiding it", chat_id)
    finally:
        await asyncio.shield(_finish(chat_id, deps, sandboxes, fields or _void("both", "infra")))


async def _first_turn(chat_id: uuid.UUID, deps: RunnerDeps, sandboxes: dict[Side, Sandbox]) -> dict[str, Any]:
    plan = await _load(chat_id, deps)

    created = await asyncio.gather(*(deps.provider.create() for _ in plan.sides), return_exceptions=True)
    for side, box in zip(plan.sides, created, strict=True):
        if not isinstance(box, BaseException):
            sandboxes[side] = box
    errors = [e for e in created if isinstance(e, BaseException)]
    for e in errors:
        if not isinstance(e, SandboxError):
            raise e
    if errors:
        log.warning("chat %s: creating sandboxes failed: %s", chat_id, "; ".join(map(str, errors)))
        return _void("both", "infra")

    skill_dir = plan.harness.skill_dir(plan.skill_name)
    try:
        await sandboxes[plan.skill_side].write_files(
            {f"{skill_dir}/{path}": content for path, content in plan.skill_files.items()}
        )
    except SandboxError as e:
        log.warning("chat %s: installing the skill failed: %s", chat_id, e)
        return _void(plan.skill_side, "infra")

    # one token per side, each with its own cap, so one side's spending can't starve or blame the other
    argvs = {
        side: plan.harness.first_turn_argv(plan.task, _skill_for(side, plan), plan.model_id) for side in plan.sides
    }
    return await _play_turn(chat_id, deps, sandboxes, plan, argvs, FIRST_TURN, earlier=None)


async def _followup(
    chat_id: uuid.UUID, message: str, deps: RunnerDeps, sandboxes: dict[Side, Sandbox]
) -> dict[str, Any]:
    plan = await _load(chat_id, deps)
    async with deps.sessionmaker() as session:
        chat = await session.get_one(Chat, chat_id)
        turn, sessions = chat.turn, dict(chat.sessions)
        earlier = {
            "skill_loaded": bool(chat.skill_loaded),
            "sessions": sessions,
            "harness_versions": dict(chat.harness_versions),
        }
    if set(sandboxes) != set(plan.sides) or not all(sessions.get(side) for side in plan.sides):
        log.warning("chat %s: follow-up can't run, its sandboxes or sessions are gone", chat_id)
        # nothing ran, so nothing changes about the chat except that follow-ups are over; it stays votable
        return {"status": "ready", "sandboxes_closed_at": datetime.now(UTC)}
    if _time_left_s(plan, deps.settings) <= 0:
        log.info("chat %s: follow-up arrived after the chat's time limit; follow-ups are over", chat_id)
        # nobody's fault, so like above the chat just stops taking follow-ups and stays votable
        return {"status": "ready", "sandboxes_closed_at": datetime.now(UTC)}
    argvs = {side: plan.harness.resume_argv(sessions[side], message, plan.model_id) for side in plan.sides}
    return await _play_turn(chat_id, deps, sandboxes, plan, argvs, turn, earlier=earlier)


def _skill_for(side: Side, plan: _Plan) -> str | None:
    return plan.skill_name if side == plan.skill_side else None


async def _play_turn(
    chat_id: uuid.UUID,
    deps: RunnerDeps,
    sandboxes: Mapping[Side, Sandbox],
    plan: _Plan,
    argvs: Mapping[Side, list[str]],
    turn: int,
    *,
    earlier: dict[str, Any] | None,
) -> dict[str, Any]:
    """Runs one turn on the chat's sides and works out its outcome; `earlier` carries what previous turns found."""
    settings = deps.settings
    sides = plan.sides
    async with deps.sessionmaker() as session:
        # A side is judged on this turn's upstream errors, so a provider blip on an earlier turn doesn't explain a
        # crash now; the token cap is over the whole chat.
        before = {side: await side_usage(session, chat_id, side) for side in sides}
        # fresh tokens every turn, one per side with its own cap, so one side's spending can't starve or blame the other
        tokens = {
            side: await issue_token(
                session, chat_id, side, ttl_s=settings.chat_max_s, token_cap=settings.per_side_token_cap
            )
            for side in sides
        }
        await session.commit()

    async def run_then_collect(side: Side) -> tuple[_SideRun, dict[str, bytes] | None]:
        # A side's files are stored as soon as that side ends, so the visitor can open them while the other side
        # is still working.
        run = await _run_side(chat_id, side, sandboxes[side], plan, argvs[side], tokens[side], turn, deps)
        return run, await _collect_side(chat_id, side, sandboxes[side], deps)

    async with asyncio.TaskGroup() as tg:
        tasks = {side: tg.create_task(run_then_collect(side)) for side in sides}
    runs = {side: task.result()[0] for side, task in tasks.items()}
    collected = {side: task.result()[1] for side, task in tasks.items()}
    async with deps.sessionmaker() as session:
        await revoke_tokens(session, chat_id)
        await session.commit()

    # Usage is read only now: the gateway commits a request's usage when its stream ends, which can trail the CLI.
    async with deps.sessionmaker() as session:
        after = {side: await side_usage(session, chat_id, side) for side in sides}
        rows = (
            await session.scalars(select(ChatEvent).where(ChatEvent.chat_id == chat_id).order_by(ChatEvent.id))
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
        for side in sides
    }

    outcomes: dict[Side, SideOutcome] = {}
    for side in sides:
        # the visitor can't fairly judge a side whose files were lost
        outcomes[side] = "infra_failed" if collected[side] is None else _side_outcome(runs[side], usages[side])

    blind = len(sides) == 2
    outcome = (
        classify_outcome(outcomes["a"], outcomes["b"], plan.skill_side)
        if blind
        else classify_single(outcomes[plan.skill_side])
    )
    skill_loaded = (
        runs[plan.skill_side].skill_loaded
        or after[plan.skill_side].skill_loaded
        or bool(earlier and earlier["skill_loaded"])
    )
    # Only a blind test hides the skill's name; a chat that just uses the skill shows it.
    leaked = (
        name_leaked(rows, plan.skill_name)
        or any(name_leaked((), plan.skill_name, files) for files in collected.values() if files is not None)
        if blind
        else None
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
        "failure": _failure(outcomes, runs, usages, settings.per_side_token_cap, plan.skill_side, sides),
    }


async def _load(chat_id: uuid.UUID, deps: RunnerDeps) -> _Plan:
    async with deps.sessionmaker() as session:
        chat = await session.get(Chat, chat_id)
        if chat is None:
            raise LookupError(f"chat {chat_id} not found")
        if chat.billing == "chatgpt":
            settings = deps.settings
            if not settings.siwc_enabled or chat.harness != "codex":
                raise ChatGPTDisconnected()
            await get_fresh_access_token(
                session,
                chat.user_id,
                SIWCClient(settings),
                settings.token_encryption_key,
                # the gateway refreshes the ChatGPT token on each model call; this only checks it works now
                min_valid_s=60,
                client_id=settings.siwc_client_id,
            )
        version = await session.get_one(SkillVersion, chat.skill_version_id)
        skill = await session.get_one(Skill, version.skill_id)
        files = await load_files(session, version.id)
    sides = sides_for(chat.mode)
    if chat.skill_side not in sides:
        raise ValueError(f"chat {chat_id} has skill_side {chat.skill_side!r} for its sides {sides}")
    return _Plan(
        harness=deps.harnesses[chat.harness],
        model_id=chat.model_id,
        task=chat.task,
        skill_side=chat.skill_side,
        skill_name=skill.name,
        skill_files=files,
        started_at=chat.started_at,
        sides=sides,
    )


async def _run_side(
    chat_id: uuid.UUID,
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
            # Lock the chat row BEFORE inserting: the other side then can't draw event ids until this
            # commits, so ids become visible in order and the API's stream cursor never skips one.
            await session.execute(update(Chat).where(Chat.id == chat_id).values(last_activity_at=datetime.now(UTC)))
            session.add_all(
                ChatEvent(
                    chat_id=chat_id,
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
            # No per-turn limit: a turn may run until the chat as a whole reaches its time limit.
            time_left = max(_time_left_s(plan, deps.settings), 1.0)
            lines = sandbox.exec_lines(argv, env=env, cwd=WORKSPACE, timeout_s=time_left)
            async for line in lines:
                await store(stream.feed(plan.harness.parse_line(line, skill_name)))
            # A message the CLI streamed but never finished still belongs in the answer.
            await store(stream.finish())
        except SandboxTimeout as e:
            log.info("chat %s side %s: %s", chat_id, side, e)
            run.error = "timeout"
        except SandboxError as e:
            log.warning("chat %s side %s: sandbox failed: %s", chat_id, side, e)
            run.error = "sandbox"
        else:
            run.exit_code = sandbox.last_exit_code
            if run.exit_code != 0 or not run.done:
                stderr = sandbox.last_stderr[-STDERR_LOG_CHARS:].replace(token, "[token]")
                log.warning(
                    "chat %s side %s: CLI exited %s (done event: %s); stderr tail: %s",
                    chat_id,
                    side,
                    run.exit_code,
                    run.done,
                    stderr,
                )
    return run


def _side_outcome(run: _SideRun, usage: Usage) -> SideOutcome:
    """Classifies one side from its own run and its own token's usage."""
    # the visitor's plan or daily budget ran out: no fault of the agent, so the chat is void
    if usage.plan_limited or usage.budget_limited or run.error == "sandbox":
        return "infra_failed"
    if run.error is None and run.exit_code == 0 and run.done:
        return "ok"
    # The CLI failed or timed out. If the provider or gateway errored for this side meanwhile, the provider
    # being down is the likely cause, and that voids the chat rather than costing the side a loss.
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
    sides: tuple[Side, ...] = SIDES,
) -> dict[str, str] | None:
    reasons = {
        side: _failure_reason(outcomes[side], runs[side], usages[side], token_cap)
        for side in sides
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


async def _collect_side(chat_id: uuid.UUID, side: Side, sandbox: Sandbox, deps: RunnerDeps) -> dict[str, bytes] | None:
    """Copies the side's workspace files to the FileStore and returns the ones stored; None if the sandbox failed."""
    try:
        found = await sandbox.collect_files(
            WORKSPACE, max_files=MAX_FILES, max_file_bytes=MAX_FILE_BYTES, max_total_bytes=MAX_TOTAL_BYTES
        )
    except SandboxError as e:
        log.warning("chat %s side %s: collecting files failed: %s", chat_id, side, e)
        return None
    stored: dict[str, bytes] = {}
    rows: list[ChatFile] = []
    for path, data in found.items():
        try:
            key = file_key(chat_id, side, path)
            await deps.files.put(key, data)
        except (ValueError, OSError) as e:
            log.warning("chat %s side %s: skipped file %r: %s", chat_id, side, path, e)
            continue
        stored[path] = data
        rows.append(ChatFile(chat_id=chat_id, side=side, path=path, size=len(data), storage_key=key))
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
    chat_id: uuid.UUID, deps: RunnerDeps, sandboxes: Mapping[Side, Sandbox], fields: dict[str, Any]
) -> None:
    """Revokes the tokens, saves the outcome, then keeps or closes the sandboxes; each step runs even if another
    fails.

    The outcome is saved before closing so that a hung close can't leave the chat running. It is saved only while
    the chat is still `running`, so a chat changed meanwhile is never overwritten. The sandboxes are kept for
    follow-ups only when the chat is now `ready`, a registry exists and the turn had its sandboxes.
    """
    try:
        async with deps.sessionmaker() as session:
            await revoke_tokens(session, chat_id)
            await session.commit()
    except Exception:
        log.exception("chat %s: revoking the gateway tokens failed", chat_id)

    keep = (
        fields["status"] == "ready"
        and deps.registry is not None
        and bool(sandboxes)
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
                update(Chat).where(Chat.id == chat_id, Chat.status == "running").values(**values).returning(Chat.id)
            )
            await session.commit()
        saved = saved_id is not None
        if not saved:
            log.warning("chat %s: changed while running; its outcome was not saved", chat_id)
    except Exception:
        log.exception("chat %s: saving the outcome failed", chat_id)

    if keep and saved and deps.registry is not None:
        deps.registry.put(chat_id, *(sandboxes[side] for side in SIDES if side in sandboxes))
        return
    if deps.registry is not None and deps.registry.get(chat_id) is not None:
        await deps.registry.close(chat_id)  # also records sandboxes_closed_at
        return
    await asyncio.gather(*(_close(chat_id, side, box) for side, box in sandboxes.items()))


async def _close(chat_id: uuid.UUID, side: Side, box: Sandbox) -> None:
    try:
        async with asyncio.timeout(CLOSE_TIMEOUT_S):
            await box.close()
    except TimeoutError:
        log.error("chat %s side %s: closing sandbox %s timed out after %ss", chat_id, side, box.id, CLOSE_TIMEOUT_S)
    except Exception:
        log.exception("chat %s side %s: closing sandbox %s failed", chat_id, side, box.id)
