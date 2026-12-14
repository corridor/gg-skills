"""Pure chat rules: no I/O, no database access."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from ggskills.db.models import ChatEvent

Side = Literal["a", "b"]
Mode = Literal["test", "use"]
Vote = Literal["a", "b", "tie", "bad"]
Result = Literal["skill", "baseline", "tie", "bad"]
SideOutcome = Literal["ok", "agent_failed", "infra_failed"]

MIN_ACCOUNT_AGE = timedelta(days=30)


def result_from_vote(vote: Vote, skill_side: Side) -> Result:
    if vote == "tie" or vote == "bad":
        return vote
    return "skill" if vote == skill_side else "baseline"


@dataclass(frozen=True)
class Outcome:
    status: Literal["ready", "void", "auto"]
    result: Result | None


def sides_for(mode: str) -> tuple[Side, ...]:
    """The sides a chat runs: a blind test has two, one of them with the skill; using the skill has one."""
    return ("a",) if mode == "use" else ("a", "b")


def classify_single(outcome: SideOutcome) -> Outcome:
    """A chat with one side has nothing to compare: it finished and waits for follow-ups, or it is void."""
    return Outcome("ready", None) if outcome == "ok" else Outcome("void", None)


def classify_outcome(a: SideOutcome, b: SideOutcome, skill_side: Side) -> Outcome:
    if a == "ok" and b == "ok":
        return Outcome("ready", None)
    if "infra_failed" in (a, b) or (a == "agent_failed" and b == "agent_failed"):
        return Outcome("void", None)
    # exactly one side failed as an agent; the side that finished wins
    finished: Side = "a" if a == "ok" else "b"
    return Outcome("auto", "skill" if finished == skill_side else "baseline")


def is_counted(
    *,
    skill_loaded: bool | None,
    voter_github_created_at: datetime,
    voter_login: str,
    skill_repo: str,
    now: datetime,
) -> bool:
    owner = skill_repo.split("/")[0]
    return (
        skill_loaded is True
        and now - voter_github_created_at >= MIN_ACCOUNT_AGE
        and voter_login.casefold() != owner.casefold()
    )


SKILL_MASK = "[skill]"


def skill_name_pattern(skill_name: str) -> re.Pattern[str] | None:
    """Matches the skill's name as a word, however it is cased or separated ("frontend-design", "Frontend Design",
    "frontend_design")."""
    parts = [re.escape(p) for p in re.split(r"[-_\s]+", skill_name.strip()) if p]
    if not parts:
        return None
    return re.compile(r"(?<![A-Za-z0-9])" + r"[-_\s]?".join(parts) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def mask_skill(value: Any, pattern: re.Pattern[str] | None) -> Any:
    """`value` (a string, or a payload of them) with the skill's name replaced, for showing before the vote."""
    if pattern is None:
        return value
    if isinstance(value, str):
        return pattern.sub(SKILL_MASK, value)
    if isinstance(value, dict):
        return {k: mask_skill(v, pattern) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_skill(v, pattern) for v in value]
    return value


def visible_events(rows: Sequence[ChatEvent], *, revealed: bool) -> list[ChatEvent]:
    return [r for r in rows if r.kind != "init" and (revealed or not r.hidden_before_vote)]


def name_leaked(rows: Sequence[ChatEvent], skill_name: str, files: Mapping[str, bytes] | None = None) -> bool:
    """Whether the skill's name appears in anything the visitor sees before voting.

    That is: visible text (whole and streamed), tool-call summaries, inputs and outputs, plus the paths and UTF-8
    text of the files the agents made.
    Files that aren't valid UTF-8 are skipped.
    """
    needle = skill_name.casefold()
    if not needle:
        return False
    streamed: dict[tuple[str, int], str] = {}
    for row in visible_events(rows, revealed=False):
        if row.kind == "text_delta":
            # Chunks can split the name, so check each side's streamed text joined up.
            key = (row.side, row.turn)
            streamed[key] = streamed.get(key, "") + str(row.payload.get("text", ""))
            continue
        if row.kind == "text":
            shown = [row.payload.get("text")]
        elif row.kind == "tool_call":
            raw = row.payload.get("input")
            shown = [row.payload.get("summary"), *(raw.values() if isinstance(raw, dict) else [])]
        elif row.kind == "tool_result":
            shown = [row.payload.get("output")]
        else:
            continue
        if any(isinstance(s, str) and needle in s.casefold() for s in shown):
            return True
    if any(needle in text.casefold() for text in streamed.values()):
        return True
    for path, data in (files or {}).items():
        if needle in path.casefold():
            return True
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if needle in text.casefold():
            return True
    return False
