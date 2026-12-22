"""The turns of a repo round's AI, run on the visitor's own computer by gg-login, on their own Claude Code or Codex
subscription. GG Skills never calls a model for them.

The visitor's browser drives each turn:

1. `claim` hands it what to run: which CLI and model, the prompt, and for a fresh session the round's files and the
   skill. A turn is handed out once; a second claim means the first one was cut off.
2. It gives that to gg-login on 127.0.0.1, which runs the CLI in a workspace of its own and streams back its output.
3. It forwards the lines here (`ingest`), where they are parsed and stored as chat events.
4. When the CLI exits, it reports how that went and the files the CLI left (`finish`), which become the visitor's.

A follow-up resumes the CLI's session while the round is as that session left it. Once the visitor has changed
something, it runs in a fresh workspace, told what was said so far.
"""

import base64
import logging
import secrets
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, null, select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.catalog.store import load_files
from ggskills.db.models import Chat, ChatEvent, RoundAttempt, Skill, SkillVersion
from ggskills.harness.base import Harness
from ggskills.harness.events import Event
from ggskills.rounds import agent, store
from ggskills.rounds.stream import EventStream

log = logging.getLogger(__name__)

Sessionmaker = Callable[[], AbstractAsyncContextManager[AsyncSession]]

# the chats table is from when a chat had two sides; a round's has one
SIDE = "a"
MAX_LINES_PER_BATCH = 500
MAX_LINE_CHARS = 1_000_000
# how a turn ended on the visitor's computer, as gg-login reports it
TurnError = Literal["timeout", "failed", "cli_missing", "workspace_gone", "stopped"]


class TurnRefused(Exception):
    """A request about a turn that can't be accepted; `code` is the API's error code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class EventStreams:
    """Each running turn's EventStream, kept between the browser's line batches. Lives in the API process; if it
    restarts mid-turn, a fresh stream picks up (at worst a streamed message is split in two)."""

    def __init__(self) -> None:
        self._streams: dict[str, EventStream] = {}

    def get(self, run_id: str) -> EventStream:
        return self._streams.setdefault(run_id, EventStream())

    def pop(self, run_id: str) -> EventStream | None:
        return self._streams.pop(run_id, None)


async def _load(session: AsyncSession, chat_id: uuid.UUID, user_id: uuid.UUID) -> Chat:
    """The visitor's own round chat, locked."""
    chat = await session.get(Chat, chat_id, with_for_update=True, populate_existing=True)
    if chat is None or chat.mode != "round" or chat.user_id != user_id:
        raise TurnRefused(404, "not_found")
    return chat


def _harness(chat: Chat, harnesses: Mapping[str, Harness]) -> Harness:
    harness = harnesses.get(chat.harness)
    if harness is None:
        raise TurnRefused(409, "unknown_harness")
    return harness


def _check_run(chat: Chat, run_id: str) -> None:
    current = chat.local_run or {}
    if chat.status != "running" or current.get("run_id") != run_id or current.get("turn") != chat.turn:
        raise TurnRefused(409, "run_over")


async def claim(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    harnesses: Mapping[str, Harness],
    *,
    timeout_s: int,
) -> dict[str, Any]:
    """Hands the browser the chat's current turn to run, once. Claiming a turn already handed out means it was cut
    off (the page reloaded or closed mid-turn): it ends as interrupted and nothing is handed out."""
    chat = await _load(session, chat_id, user_id)
    harness = _harness(chat, harnesses)
    if chat.status != "running":
        raise TurnRefused(409, "not_running")
    state = chat.local_run or {}
    attempt = await session.get(RoundAttempt, chat.round_attempt_id, populate_existing=True)
    problem = await store.current(session, attempt.slug) if attempt is not None else None
    # no problem: the round was taken down meanwhile
    if state.get("turn") == chat.turn or attempt is None or problem is None:
        end(chat, "interrupted")
        await session.commit()
        raise TurnRefused(409, "interrupted")

    message = state.get("message") or chat.task
    run: dict[str, Any] = {
        # gg-login keeps the workspace under this key, so a follow-up resumes in the same folder
        "workspace": str(chat.id),
        "cli": harness.cli,
        "model": chat.model_id,
        "timeout_s": timeout_s,
    }
    session_id = (chat.sessions or {}).get(SIDE)
    resumed = bool(session_id) and state.get("left") == agent.fingerprint(attempt)
    if resumed:
        run |= {"prompt": message, "resume": session_id}
    else:
        said = await agent.conversation(session, attempt.id)
        skill = await _skill(session, chat)
        prompt = agent.agent_prompt(problem, attempt.unlocked, message, said)
        run |= {
            "prompt": harness.first_prompt(prompt, skill["name"] if skill else None),
            "skill": skill,
            "files": _encoded({path: text.encode() for path, text in attempt.files.items()}),
        }
    run_id = secrets.token_urlsafe(18)
    chat.local_run = {"turn": chat.turn, "run_id": run_id, "message": message, "resumed": resumed}
    chat.last_activity_at = datetime.now(UTC)
    await session.commit()
    return {"run_id": run_id, "turn": chat.turn, "run": run}


async def _skill(session: AsyncSession, chat: Chat) -> dict[str, Any] | None:
    """The chat's skill as gg-login installs it: its name, and its files in base64."""
    if chat.skill_version_id is None:
        return None
    version = await session.get_one(SkillVersion, chat.skill_version_id)
    skill = await session.get_one(Skill, version.skill_id)
    return {"name": skill.name, "files": _encoded(await load_files(session, version.id))}


def _encoded(files: Mapping[str, bytes]) -> dict[str, str]:
    return {path: base64.b64encode(data).decode() for path, data in files.items()}


async def ingest(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    run_id: str,
    lines: Sequence[str],
    harnesses: Mapping[str, Harness],
    streams: EventStreams,
) -> int:
    """Parses a batch of the CLI's output lines and stores their events. An empty batch is a heartbeat: the turn is
    still running. Returns how many events were stored."""
    if len(lines) > MAX_LINES_PER_BATCH or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise TurnRefused(413, "too_large")
    chat = await _load(session, chat_id, user_id)
    harness = _harness(chat, harnesses)
    _check_run(chat, run_id)
    stream = streams.get(run_id)
    events: list[Event] = []
    for line in lines:
        events.extend(stream.feed(harness.parse_line(line)))
    _store(session, chat, events)
    await session.commit()
    return len(events)


def _store(session: AsyncSession, chat: Chat, events: Sequence[Event]) -> None:
    chat.last_activity_at = datetime.now(UTC)
    session.add_all(
        ChatEvent(chat_id=chat.id, side=SIDE, turn=chat.turn, kind=e.kind, payload=e.payload) for e in events
    )


async def finish(
    session: AsyncSession,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    run_id: str,
    *,
    exit_code: int | None,
    error: TurnError | None,
    version: str | None,
    message: str | None,
    left: Mapping[str, str] | None,
    left_complete: bool,
    streams: EventStreams,
) -> bool:
    """Records how the turn ended, and saves the files the CLI left as the visitor's. Returns False when the turn
    never ran, because gg-login no longer has the workspace its session was in: it is open to be claimed once more,
    for a fresh one."""
    chat = await _load(session, chat_id, user_id)
    _check_run(chat, run_id)
    state = dict(chat.local_run or {})
    stream = streams.pop(run_id)
    if stream is not None:
        # a message the CLI streamed but never finished still belongs in the answer
        _store(session, chat, stream.finish())
    if error == "workspace_gone" and state.get("resumed"):
        chat.local_run = {"turn": chat.turn - 1, "message": state.get("message")}
        await session.commit()
        return False
    if error and message:
        # the CLI's own words, such as a usage limit or an expired sign-in
        _store(session, chat, [Event("error", {"message": message[:500]})])
    if left is not None:
        state["left"] = await _save(session, chat, left, complete=left_complete)
    chat.local_run = state
    await session.flush()

    events = (
        await session.scalars(
            select(ChatEvent)
            .where(ChatEvent.chat_id == chat.id, ChatEvent.turn == chat.turn, ChatEvent.kind.in_(("init", "done")))
            .order_by(ChatEvent.id)
        )
    ).all()
    if not state.get("resumed"):
        # the turn ran in a session of its own, which is the one to go on with
        started = [e.payload.get("session_id") for e in events if e.kind == "init"]
        chat.sessions = {SIDE: str(started[0])} if started and started[0] else {}
    if version:
        chat.harness_versions = {SIDE: f"local {version[:80]}"}
    if exit_code == 0 and not error and any(e.kind == "done" for e in events):
        chat.status = "ready"
        chat.failure = null()  # type: ignore[assignment]
        chat.finished_at = datetime.now(UTC)
    else:
        end(chat, "timeout" if error == "timeout" else "local_failed")
    await session.commit()
    return True


async def _save(session: AsyncSession, chat: Chat, left: Mapping[str, str], *, complete: bool) -> str | None:
    """Saves what the CLI left as the visitor's files. Returns the fingerprint its session can be resumed at, or None
    if the visitor's files aren't what the session has."""
    attempt = await session.get(RoundAttempt, chat.round_attempt_id, with_for_update=True, populate_existing=True)
    if attempt is None:
        return None
    if not agent.save_back(attempt, left, complete=complete):
        _store(session, chat, [Event("error", {"message": "The AI left more files than a round can hold."})])
        return None
    return agent.fingerprint(attempt)


def end(chat: Chat, reason: str) -> None:
    """Ends the chat with its turn cut short. The visitor's next message starts a new one, told what was said."""
    chat.status = "void"
    chat.failure = {"side": SIDE, "reason": reason}
    chat.finished_at = datetime.now(UTC)


async def stop(session: AsyncSession, chat_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """The visitor stops the turn: what the CLI did to the files so far is dropped."""
    chat = await _load(session, chat_id, user_id)
    if chat.status != "running":
        raise TurnRefused(409, "not_running")
    end(chat, "stopped")
    await session.commit()


async def sweep(sessionmaker: Sessionmaker, idle_s: float, now: datetime) -> list[uuid.UUID]:
    """Ends turns whose browser stopped reporting: the tab closed, or gg-login stopped."""
    cutoff = now - timedelta(seconds=idle_s)
    async with sessionmaker() as session:
        stale = (
            await session.scalars(
                select(Chat)
                .where(
                    Chat.mode == "round",
                    Chat.status == "running",
                    func.coalesce(Chat.last_activity_at, Chat.started_at, Chat.created_at) < cutoff,
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        for chat in stale:
            log.info("chat %s: its turn stopped reporting; ending it", chat.id)
            end(chat, "interrupted")
        await session.commit()
        return [chat.id for chat in stale]


def start_follow_up(chat: Chat, message: str) -> None:
    """Opens the chat's next turn, for the visitor's browser to claim."""
    left = (chat.local_run or {}).get("left")
    chat.turn += 1
    chat.status = "running"
    chat.local_run = {"turn": chat.turn - 1, "message": message, **({"left": left} if left else {})}
    chat.last_activity_at = datetime.now(UTC)
