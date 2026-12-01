"""Pure battle rules: no I/O, no database access."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from ggskills.db.models import BattleEvent

Side = Literal["a", "b"]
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


def visible_events(rows: Sequence[BattleEvent], *, revealed: bool) -> list[BattleEvent]:
    return [r for r in rows if r.kind != "init" and (revealed or not r.hidden_before_vote)]


def name_leaked(rows: Sequence[BattleEvent], skill_name: str, files: Mapping[str, bytes] | None = None) -> bool:
    """Whether the skill's name appears in anything the visitor sees before voting.

    That is: visible text and tool-call summaries, plus the paths and UTF-8 text of the files the agents made.
    Files that aren't valid UTF-8 are skipped.
    """
    needle = skill_name.casefold()
    if not needle:
        return False
    for row in visible_events(rows, revealed=False):
        if row.kind == "text":
            shown = row.payload.get("text")
        elif row.kind == "tool_call":
            shown = row.payload.get("summary")
        else:
            continue
        if isinstance(shown, str) and needle in shown.casefold():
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
