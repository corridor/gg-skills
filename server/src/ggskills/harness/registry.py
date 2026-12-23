from ggskills.harness.base import Harness
from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.codex import Codex


def harnesses() -> dict[str, Harness]:
    """The CLIs gg-login runs on the visitor's computer, on their own Claude or ChatGPT subscription. Which models each
    one has is for the CLI to say: gg-login asks it, and the page offers that list."""
    return {ClaudeCode.id: ClaudeCode(), Codex.id: Codex()}
