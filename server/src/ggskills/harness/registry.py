from ggskills.config import Settings
from ggskills.harness.base import Harness
from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.codex import Codex


def harnesses(settings: Settings) -> dict[str, Harness]:
    registry: dict[str, Harness] = {ClaudeCode.id: ClaudeCode()}
    if settings.codex_models:
        registry[Codex.id] = Codex({model: model for model in settings.codex_models}, settings.gateway_internal_url)
    return registry
