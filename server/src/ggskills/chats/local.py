"""Chats run on the visitor's own computer by gg-login, on the visitor's own Claude Code or Codex subscription.

GG Skills never calls a model for these chats. The visitor's browser drives each turn:

1. `claim` hands the browser one run per side: which CLI, model and prompt to run, and the skill's files for the
   skill side. A turn is handed out once; a second claim of the same turn means the first one was cut off.
2. The browser gives each run to gg-login on 127.0.0.1, which runs the CLI in a fresh workspace on the visitor's
   computer, using the CLI's own sandbox. gg-login streams the CLI's output lines back to the browser.
3. The browser forwards those lines here (`ingest`). They are parsed by the same harness parsers a server sandbox
   uses and stored as chat events, so the live stream, masking, the vote and the reveal work unchanged.
4. When a side's CLI exits, the browser uploads that side's workspace files (`store_file`) and reports how it
   ended (`side_done`). Once every side has, the turn's outcome is worked out and saved (`_finalize`).

Nothing here is metered: the visitor pays their own CLI provider. A side that fails on the visitor's computer is
never scored as a loss (the cause is most often their plan's limit, a sign-out or gg-login stopping); only a side
that ran out of time loses to one that finished.
"""

import base64
import logging
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import func, null, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.catalog.store import load_files
from ggskills.chats.files import FileStore, file_key
from ggskills.chats.rules import Side, SideOutcome, classify_outcome, classify_single, name_leaked, sides_for
from ggskills.chats.stream import SideStream
from ggskills.db.models import Chat, ChatEvent, ChatFile, Skill, SkillVersion
from ggskills.harness.base import Harness
from ggskills.harness.events import Event

log = logging.getLogger(__name__)

FIRST_TURN = 1
# The same caps a server sandbox's files have.
MAX_FILES = 100
MAX_FILE_BYTES = 25_000_000
MAX_TOTAL_BYTES = 100_000_000
MAX_LINES_PER_BATCH = 500
MAX_LINE_CHARS = 1_000_000
# How a side ended on the visitor's computer, as gg-login reports it.
SideError = Literal["timeout", "failed", "cli_missing", "workspace_gone", "stopped"]
# gg-login names these CLIs; the harness ids are GG Skills' own.
CLI_FOR = {"claude-code": "claude", "codex": "codex"}


class LocalRunError(Exception):
    """A request about a local run that can't be accepted; `code` is the API's error code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class SideStreams:
    """Each running side's SideStream, kept between the browser's line batches. Lives in the API process; if it
    restarts mid-turn, a fresh stream picks up (at worst a streamed message is split in two)."""

    def __init__(self) -> None:
        self._streams: dict[tuple[str, str], SideStream] = {}

    def get(self, run_id: str, side: str, skill_dir: str | None) -> SideStream:
        key = (run_id, side)
        if key not in self._streams:
            self._streams[key] = SideStream(skill_dir)
        return self._streams[key]

    def pop(self, run_id: str, side: str) -> SideStream | None:
        return self._streams.pop((run_id, side), None)


@dataclass(frozen=True)
class _Run:
    chat: Chat
    harness: Harness
    skill_name: str
    sides: tuple[Side, ...]

    def skill_for(self, side: Side) -> str | None:
        return self.skill_name if side == self.chat.skill_side else None

    def skill_dir(self, side: Side) -> str | None:
        skill = self.skill_for(side)
        return self.harness.skill_dir(skill) if skill else None


def time_left_s(chat: Chat, chat_max_s: int, now: datetime) -> float:
    if chat.started_at is None:
        return float(chat_max_s)
    return chat_max_s - (now - chat.started_at).total_seconds()


async def _load(
    session: AsyncSession, chat_id: uuid.UUID, user_id: uuid.UUID, harnesses: Mapping[str, Harness], *, lock: bool
) -> _Run:
    chat = await session.get(Chat, chat_id, with_for_update=lock, populate_existing=True)
    if chat is None:
        raise LocalRunError(404, "not_found")
    if chat.user_id != user_id:
        raise LocalRunError(403, "not_owner")
    if chat.billing != "local":
        raise LocalRunError(409, "not_local")
    harness = harnesses.get(chat.harness)
    if harness is None:
        raise LocalRunError(409, "unknown_harness")
    version = await session.get_one(SkillVersion, chat.skill_version_id)
    skill = await session.get_one(Skill, version.skill_id)
    return _Run(chat=chat, harness=harness, skill_name=skill.name, sides=sides_for(chat.mode))


def _check_run(run: _Run, run_id: str, side: str | None = None) -> None:
    current = run.chat.local_run or {}
    if run.chat.status != "running" or current.get("run_id") != run_id or current.get("turn") != run.chat.turn:
        raise LocalRunError(409, "run_over")
    if side is not None:
        if side not in run.sides:
            raise LocalRunError(404, "not_found")
        if side in (current.get("done") or {}):
            raise LocalRunError(409, "side_done")


async def claim(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    harnesses: Mapping[str, Harness],
    *,
    chat_max_s: int,
) -> dict[str, Any]:
    """Hands the browser the chat's current turn to run, once. Claiming a turn already handed out means the run
    was cut off (the page reloaded or closed mid-turn): the turn ends as interrupted and nothing is handed out."""
    run = await _load(session, chat_id, user_id, harnesses, lock=True)
    chat = run.chat
    if chat.status != "running":
        raise LocalRunError(409, "not_running")
    if (chat.local_run or {}).get("turn") == chat.turn:
        await _end_interrupted(session, chat)
        await session.commit()
        raise LocalRunError(409, "interrupted")
    now = datetime.now(UTC)
    left = time_left_s(chat, chat_max_s, now)
    if left <= 0:
        await _end_interrupted(session, chat)
        await session.commit()
        raise LocalRunError(409, "interrupted")

    run_id = secrets.token_urlsafe(18)
    sessions = dict(chat.sessions or {})
    message = None
    if chat.turn > FIRST_TURN:
        message = chat.local_run.get("message") if chat.local_run else None
        if not message or not all(sessions.get(side) for side in run.sides):
            # nothing to resume: follow-ups are over, the chat stays votable
            chat.status = "ready"
            chat.sandboxes_closed_at = now
            chat.finished_at = now
            await session.commit()
            raise LocalRunError(409, "follow_up_closed")

    skill_files: dict[str, bytes] = {}
    if chat.turn == FIRST_TURN:
        skill_files = await load_files(session, chat.skill_version_id)
    runs = []
    for side in run.sides:
        skill = run.skill_for(side)
        spec: dict[str, Any] = {
            "side": side,
            # gg-login keeps each side's workspace under this key, so a follow-up resumes in the same folder
            "workspace": f"{chat.id}-{side}",
            "cli": CLI_FOR[chat.harness],
            "model": chat.model_id,
        }
        if message is None:
            spec["prompt"] = run.harness.first_prompt(chat.task, skill)
            spec["skill"] = (
                {
                    "name": skill,
                    "files": {path: base64.b64encode(data).decode() for path, data in skill_files.items()},
                }
                if skill
                else None
            )
        else:
            spec["prompt"] = message
            spec["resume"] = sessions[side]
        runs.append(spec)
    chat.local_run = {"turn": chat.turn, "run_id": run_id, "done": {}}
    chat.last_activity_at = now
    await session.commit()
    return {"run_id": run_id, "turn": chat.turn, "timeout_s": int(left), "runs": runs}


async def ingest(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    side: str,
    run_id: str,
    lines: Sequence[str],
    harnesses: Mapping[str, Harness],
    streams: SideStreams,
) -> int:
    """Parses a batch of one side's CLI output lines and stores their events. An empty batch is a heartbeat: the
    run is still alive. Returns how many events were stored."""
    if len(lines) > MAX_LINES_PER_BATCH or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise LocalRunError(413, "too_large")
    # Lock the chat row BEFORE inserting, as a server sandbox's runner does: the other side then can't draw event
    # ids until this commits, so ids become visible in order and the API's stream cursor never skips one.
    run = await _load(session, chat_id, user_id, harnesses, lock=True)
    _check_run(run, run_id, side)
    typed_side = cast(Side, side)
    stream = streams.get(run_id, side, run.skill_dir(typed_side))
    skill = run.skill_for(typed_side)
    events: list[Event] = []
    for line in lines:
        events.extend(stream.feed(run.harness.parse_line(line, skill)))
    _store(session, run.chat, typed_side, events)
    await session.commit()
    return len(events)


def _store(session: AsyncSession, chat: Chat, side: Side, events: Sequence[Event]) -> None:
    chat.last_activity_at = datetime.now(UTC)
    session.add_all(
        ChatEvent(
            chat_id=chat.id,
            side=side,
            turn=chat.turn,
            kind=event.kind,
            payload=event.payload,
            hidden_before_vote=event.hidden_before_vote,
        )
        for event in events
    )


async def store_file(
    session: AsyncSession,
    files: FileStore,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    side: str,
    run_id: str,
    path: str,
    data: bytes,
    harnesses: Mapping[str, Harness],
) -> None:
    """Stores one file a side made, within the same caps as a server sandbox's files."""
    run = await _load(session, chat_id, user_id, harnesses, lock=True)
    _check_run(run, run_id, side)
    if len(data) > MAX_FILE_BYTES:
        raise LocalRunError(413, "too_large")
    try:
        key = file_key(chat_id, side, path)
    except ValueError:
        raise LocalRunError(400, "invalid_path") from None
    existing = await session.get(ChatFile, (chat_id, side, path))
    count, total = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(ChatFile.size), 0)).where(
                ChatFile.chat_id == chat_id, ChatFile.side == side
            )
        )
    ).one()
    if existing is not None:
        count, total = count - 1, total - existing.size
    if count + 1 > MAX_FILES or total + len(data) > MAX_TOTAL_BYTES:
        raise LocalRunError(413, "too_many_files")
    await files.put(key, data)
    await session.merge(ChatFile(chat_id=chat_id, side=side, path=path, size=len(data), storage_key=key))
    run.chat.last_activity_at = datetime.now(UTC)
    await session.commit()


async def side_done(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    side: str,
    run_id: str,
    *,
    exit_code: int | None,
    error: SideError | None,
    version: str | None,
    message: str | None = None,
    harnesses: Mapping[str, Harness],
    streams: SideStreams,
    files: FileStore,
) -> bool:
    """Records how one side's CLI ended; once every side has, saves the turn's outcome. Returns whether it did."""
    run = await _load(session, chat_id, user_id, harnesses, lock=True)
    _check_run(run, run_id, side)
    typed_side = cast(Side, side)
    stream = streams.pop(run_id, side)
    if stream is not None:
        # a message the CLI streamed but never finished still belongs in the answer
        _store(session, run.chat, typed_side, stream.finish())
    if error and message:
        # the CLI's own words (a usage limit, an expired sign-in), shown in that side's answer
        _store(session, run.chat, typed_side, [Event("error", {"message": message[:500]})])
    local_run = dict(run.chat.local_run or {})
    done = dict(local_run.get("done") or {})
    done[side] = {"exit_code": exit_code, "error": error, "version": (version or "")[:80] or None}
    local_run["done"] = done
    run.chat.local_run = local_run
    finished = all(s in done for s in run.sides)
    if finished:
        await session.flush()
        await _finalize(session, run, files)
    await session.commit()
    return finished


async def _finalize(session: AsyncSession, run: _Run, files: FileStore) -> None:
    chat = run.chat
    done: dict[str, dict[str, Any]] = (chat.local_run or {}).get("done") or {}
    now = datetime.now(UTC)
    if chat.turn > FIRST_TURN and any(d.get("error") == "workspace_gone" for d in done.values()):
        # gg-login no longer has a side's workspace (it restarted): nothing ran, follow-ups are over, the chat
        # stays votable
        chat.status = "ready"
        chat.finished_at = now
        chat.sandboxes_closed_at = now
        return

    rows = (await session.scalars(select(ChatEvent).where(ChatEvent.chat_id == chat.id).order_by(ChatEvent.id))).all()
    this_turn = [r for r in rows if r.turn == chat.turn]
    outcomes: dict[Side, SideOutcome] = {}
    reasons: dict[Side, str] = {}
    for side in run.sides:
        report = done.get(side) or {}
        finished = any(r.side == side and r.kind == "done" for r in this_turn)
        if report.get("exit_code") == 0 and finished and not report.get("error"):
            outcomes[side] = "ok"
        elif report.get("error") == "timeout":
            outcomes[side], reasons[side] = "agent_failed", "timeout"
        else:
            outcomes[side], reasons[side] = "infra_failed", "local_failed"

    blind = len(run.sides) == 2
    outcome = (
        classify_outcome(outcomes["a"], outcomes["b"], cast(Side, chat.skill_side))
        if blind
        else classify_single(outcomes["a"])
    )
    skill_side = cast(Side, chat.skill_side)
    # There is no gateway to see the skill reach the model. The first prompt invokes the skill explicitly (`/name`
    # for Claude Code, `$name` for Codex) and the CLI itself expands it from the installed copy, so a skill side
    # that finished its first turn had the skill, as does one that read its SKILL.md.
    skill_loaded = (
        bool(chat.skill_loaded)
        or any(r.side == skill_side and r.kind == "skill_loaded" for r in rows)
        or (chat.turn == FIRST_TURN and outcomes[skill_side] == "ok")
    )
    leaked = None
    if blind:
        made = (await session.scalars(select(ChatFile).where(ChatFile.chat_id == chat.id))).all()
        texts: dict[str, bytes] = {}
        for f in made:
            try:
                texts[f.path] = await files.get(f.storage_key)
            except OSError, ValueError:
                continue
        leaked = name_leaked(rows, run.skill_name, texts)

    sessions = dict(chat.sessions or {})
    for r in this_turn:
        if r.kind == "init" and r.payload.get("session_id") and r.side not in sessions:
            sessions[r.side] = str(r.payload["session_id"])
    versions = dict(chat.harness_versions or {})
    for side, report in done.items():
        if report.get("version"):
            versions[side] = f"local {report['version']}"

    failure: dict[str, str] | None = None
    if reasons:
        if len(reasons) == 2:
            failure = {"side": "both", "reason": reasons[skill_side]}
        else:
            ((side, reason),) = reasons.items()
            failure = {"side": side, "reason": reason}

    chat.status = outcome.status
    chat.result = outcome.result
    chat.result_source = "auto" if outcome.status == "auto" else None
    chat.counted = outcome.status == "auto" and skill_loaded
    chat.skill_loaded = skill_loaded
    chat.name_leaked = leaked
    chat.sessions = sessions
    chat.harness_versions = versions
    chat.failure = failure if failure is not None else null()  # type: ignore[assignment]
    chat.finished_at = now
    if outcome.status != "ready":
        chat.sandboxes_closed_at = now


async def _end_interrupted(session: AsyncSession, chat: Chat) -> None:
    """A turn cut off on the visitor's computer: a first turn is void; a follow-up returns the chat to `ready`
    (still votable, follow-ups still open, since gg-login may still hold the workspaces)."""
    now = datetime.now(UTC)
    chat.finished_at = now
    chat.local_run = {**(chat.local_run or {}), "done": {"interrupted": True}}
    if chat.turn == FIRST_TURN:
        chat.status = "void"
        chat.result = None
        chat.result_source = None
        chat.counted = False
        chat.failure = {"side": "both", "reason": "interrupted"}
        chat.sandboxes_closed_at = now
    else:
        chat.status = "ready"


async def sweep(sessionmaker: async_sessionmaker[AsyncSession], idle_s: float, now: datetime) -> list[uuid.UUID]:
    """Ends local chats whose browser stopped reporting (the tab closed or gg-login stopped mid-turn)."""
    cutoff = now - timedelta(seconds=idle_s)
    async with sessionmaker() as session:
        stale = (
            await session.scalars(
                select(Chat)
                .where(
                    Chat.billing == "local",
                    Chat.status == "running",
                    func.coalesce(Chat.last_activity_at, Chat.started_at, Chat.created_at) < cutoff,
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        for chat in stale:
            log.info("chat %s: its run on the visitor's computer stopped reporting; ending the turn", chat.id)
            await _end_interrupted(session, chat)
        await session.commit()
        return [chat.id for chat in stale]


async def start_follow_up(session: AsyncSession, chat: Chat, message: str) -> None:
    """Opens the next turn of a local chat; the visitor's browser claims it and runs it on gg-login."""
    chat.turn += 1
    chat.status = "running"
    chat.local_run = {"turn": chat.turn - 1, "message": message, "done": {}}
    chat.last_activity_at = datetime.now(UTC)
