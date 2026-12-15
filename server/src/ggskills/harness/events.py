import json
from dataclasses import dataclass
from typing import Any, Literal

EventKind = Literal["init", "text", "text_delta", "tool_call", "tool_result", "skill_loaded", "done", "error"]

# Caps on what a tool call shows of its arguments and output; payloads are stored per event and sent to browsers.
INPUT_CHARS = 4000
OUTPUT_CHARS = 4000
MAX_INPUT_KEYS = 8
# The arguments a tool step shows: what it did, plus the agent's own words on why (a command's description, a
# plan step's title and summary). Those words may name the skill; the API masks the name until the vote.
SHOWN_INPUT_KEYS = frozenset(
    {
        "description",
        "title",
        "summary",
        "explanation",
        "command",
        "cmd",
        "file_path",
        "path",
        "absolute_path",
        "dir_path",
        "paths",
        "file_paths",
        "content",
        "old_string",
        "new_string",
        "old_str",
        "new_str",
        "edits",
        "pattern",
        "glob",
        "include",
        "query",
        "url",
        "changes",
        "server",
        "tool",
        "arguments",
    }
)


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
    # The same path may appear absolute, under ~, or relative to the sandbox user's home, or (for a skill installed
    # in the workspace of a chat run on the visitor's computer) relative to the workspace.
    return directory is not None and directory.removeprefix("/home/agent/").removeprefix("/workspace/") in line


# Appended to the skill side's first prompt, so the agent's words don't give away which side has the skill.
QUIET_SKILL = (
    "\n\nThis is a blind comparison. Don't mention the skill, its name, or that you are following one in your "
    "messages, plans, or command descriptions. Just do the work."
)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit:,} more characters)"


def tool_input(args: dict[str, Any]) -> dict[str, str]:
    """A tool call's arguments as short strings, for display."""
    shown: dict[str, str] = {}
    kept = [(key, value) for key, value in args.items() if key in SHOWN_INPUT_KEYS and value is not None]
    for key, value in kept[:MAX_INPUT_KEYS]:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        shown[str(key)] = clip(text, INPUT_CHARS)
    return shown


def tool_output(value: Any) -> str:
    """A tool result's content as text: plain strings, or the text parts of a content-block list."""
    if isinstance(value, str):
        text = value
    elif isinstance(value, list):
        text = "\n".join(part["text"] for part in value if isinstance(part, dict) and isinstance(part.get("text"), str))
    else:
        text = ""
    return clip(text, OUTPUT_CHARS)
