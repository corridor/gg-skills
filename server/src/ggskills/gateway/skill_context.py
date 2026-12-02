"""Recognize skill instructions embedded by the pinned CLIs before their first model call."""

from collections.abc import Iterator
from typing import Any

from ggskills.harness.claude_code import SKILLS_DIR as CLAUDE_SKILLS_DIR
from ggskills.harness.codex import SKILLS_DIR as CODEX_SKILLS_DIR

SKILL_MARKERS = {
    ("claude-code", "anthropic", "v1/messages"): b"Base directory for this skill:",
    ("codex", "openai", "v1/responses"): b"<skill>",
}


def _user_blocks(messages: Any) -> Iterator[list[dict[str, Any]]]:
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict) and message.get("role") == "user":
                content = message.get("content")
                if isinstance(content, list):
                    yield [block for block in content if isinstance(block, dict)]


def has_skill_context(harness: str, payload: dict[str, Any], skill: str) -> bool:
    if harness == "claude-code":
        command = f"<command-name>/{skill}</command-name>"
        expanded = f"Base directory for this skill: {CLAUDE_SKILLS_DIR}/{skill}\n\n"
        for blocks in _user_blocks(payload.get("messages")):
            texts = [
                block["text"] for block in blocks if block.get("type") == "text" and isinstance(block.get("text"), str)
            ]
            if any(
                command in invocation.splitlines() and text.startswith(expanded)
                for invocation, text in zip(texts, texts[1:], strict=False)
            ):
                return True
        return False

    expected = f"<skill>\n<name>{skill}</name>\n<path>{CODEX_SKILLS_DIR}/{skill}/SKILL.md</path>\n"
    return any(
        isinstance(text, str) and text.startswith(expected) and text.endswith("\n</skill>")
        for blocks in _user_blocks(payload.get("input"))
        for block in blocks
        if block.get("type") == "input_text"
        for text in [block.get("text")]
    )
