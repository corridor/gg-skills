"""The AI in a repo round: a chat (mode `round`) that works on the visitor's copy of the round's repo, on the
visitor's own computer and Claude Code or Codex subscription (gg-login; see turns.py).

Each turn starts from the attempt's files as last saved, and what the turn leaves is saved back to the attempt. The
visitor can't save while a turn runs, so neither overwrites the other.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import Chat, ChatEvent, ChatFollowup, RoundAttempt, RoundProblem
from ggskills.rounds.store import SKIP_DIRS, bad_path, files_problem

log = logging.getLogger(__name__)

# what an agent leaves behind that isn't part of the repo
SKIP_SUFFIXES = (".pyc",)
# where gg-login puts the CLI's own files, which it never lists
CLI_DIRS = (".claude/", ".agents/")
# how much of the conversation so far a fresh CLI session is told
HISTORY_TURNS = 8
HISTORY_CHARS = 2000

# how the repo's own tests are run by hand, by the round's language
TEST_COMMAND = {"python": "python3 -m pytest", "typescript": "node --test 'tests/**/*.test.ts'"}


def agent_prompt(
    problem: RoundProblem, unlocked: int, message: str, conversation: Sequence[tuple[str, str]] = ()
) -> str:
    """What a fresh CLI session is told: the round as the visitor sees it, what they and the agent have said so far,
    then what they ask now."""
    parts = [
        f"You are pairing with a developer in a timed repo round: {problem.title}. The repository is the current "
        "directory. Work only in it, keep changes focused, and keep explanations short. "
        f"`{TEST_COMMAND[problem.language]}` runs the tests. If this computer can't run them, don't install anything: "
        "say so in one line and ask the developer to press Run tests. Do what the developer asks; if they ask a "
        "question, answer it without changing code.",
        "",
        "## The codebase",
        problem.statement,
    ]
    for n, stage in enumerate(problem.stages[: max(1, unlocked)], start=1):
        title = f"Part {n}: {stage['title']}" if len(problem.stages) > 1 else stage["title"]
        parts += ["", f"## {title}", stage["body"]]
    if conversation:
        parts += ["", "## The conversation so far", "The files may have changed since."]
        for asked, reply in conversation:
            parts += ["", f"Developer: {_clip(asked)}", f"You: {_clip(reply)}"]
    parts += ["", "## The developer's message", message]
    return "\n".join(parts)


def _clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= HISTORY_CHARS else text[:HISTORY_CHARS] + " […]"


async def conversation(session: AsyncSession, attempt_id: uuid.UUID) -> list[tuple[str, str]]:
    """What the visitor asked the round's agents and how each turn's answer ended, oldest first. Turns that never
    answered are left out."""
    chats = (
        await session.scalars(
            select(Chat).where(Chat.round_attempt_id == attempt_id).order_by(Chat.created_at, Chat.id)
        )
    ).all()
    ids = [chat.id for chat in chats]
    asked = {(chat.id, 1): chat.task for chat in chats}
    for f in await session.scalars(select(ChatFollowup).where(ChatFollowup.chat_id.in_(ids))):
        asked[(f.chat_id, f.turn)] = f.text
    replies: dict[tuple[uuid.UUID, int], str] = {}
    texts = select(ChatEvent).where(ChatEvent.chat_id.in_(ids), ChatEvent.kind == "text").order_by(ChatEvent.id)
    for event in await session.scalars(texts):
        # the last message of a turn is its answer; the ones before are what it said while working
        replies[(event.chat_id, event.turn)] = str(event.payload.get("text", ""))
    turns = [(chat.id, turn) for chat in chats for turn in range(1, chat.turn + 1)]
    return [(asked[key], replies[key]) for key in turns if key in asked and replies.get(key)][-HISTORY_TURNS:]


def fingerprint(attempt: RoundAttempt) -> str:
    """The files and open parts a CLI session knows about: while they stay the same, the session can be resumed."""
    state = json.dumps([attempt.unlocked, attempt.files], sort_keys=True)
    return hashlib.sha256(state.encode()).hexdigest()


def repo_files(left: Mapping[str, str]) -> dict[str, str]:
    """The files of the repo among what a turn left in its workspace: caches are dropped."""
    return {
        path: text
        for path, text in left.items()
        if not bad_path(path)
        and not any(part in SKIP_DIRS for part in path.split("/"))
        and not path.endswith(SKIP_SUFFIXES)
        and "\x00" not in text
    }


def save_back(attempt: RoundAttempt, left: Mapping[str, str], *, complete: bool) -> bool:
    """Makes what a turn left in its workspace the attempt's files; the caller commits. Files gg-login doesn't list
    are kept rather than taken as deleted: those in the CLI's folders, and when the workspace had more than it lists
    (`complete` is False), any it didn't reach. Returns False if the files are more than a round holds: the visitor's
    stay as they were."""
    files = repo_files(left)
    if not files and attempt.files:
        # no agent empties a repo: the workspace wasn't read right, and the visitor's files stay
        log.warning("round attempt %s: the workspace came back empty; keeping the files", attempt.id)
        return True
    unseen = attempt.files if not complete else {p: t for p, t in attempt.files.items() if p.startswith(CLI_DIRS)}
    files = {**unseen, **files}
    if files_problem(files) is not None:
        return False
    attempt.files = files
    attempt.updated_at = datetime.now(UTC)
    return True
