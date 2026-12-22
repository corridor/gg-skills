from ggskills.config import Settings
from ggskills.harness.base import Harness
from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.codex import Codex


def harnesses(settings: Settings) -> dict[str, Harness]:
    """The CLIs gg-login runs on the visitor's computer, on their own Claude or ChatGPT subscription."""
    registry: dict[str, Harness] = {ClaudeCode.id: ClaudeCode()}
    if settings.local_codex_models:
        registry[Codex.id] = Codex({model: model for model in settings.local_codex_models})
    return registry
