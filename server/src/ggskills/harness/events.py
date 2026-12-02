import json
from dataclasses import dataclass
from typing import Any, Literal

EventKind = Literal["init", "text", "tool_call", "tool_result", "skill_loaded", "done", "error"]


@dataclass(frozen=True)
class Event:
    kind: EventKind
    payload: dict[str, Any]
    hidden_before_vote: bool = False


def decode_line(line: str) -> dict[str, Any]:
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


def mentions_skill_dir(line: str, directory: str | None) -> bool:
    # The same path may appear absolute, under ~, or relative to the sandbox user's home.
    return directory is not None and directory.removeprefix("/home/agent/") in line
