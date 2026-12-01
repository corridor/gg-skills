from dataclasses import dataclass
from typing import Any, Literal

EventKind = Literal["init", "text", "tool_call", "tool_result", "skill_loaded", "done", "error"]


@dataclass(frozen=True)
class Event:
    kind: EventKind
    payload: dict[str, Any]
    hidden_before_vote: bool = False
