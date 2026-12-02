from ggskills.config import Settings
from ggskills.harness.base import Harness
from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.codex import Codex
from ggskills.harness.gemini import Gemini


def harnesses(settings: Settings) -> dict[str, Harness]:
    registry: dict[str, Harness] = {ClaudeCode.id: ClaudeCode()}
    if settings.codex_models:
        registry[Codex.id] = Codex({model: model for model in settings.codex_models}, settings.gateway_internal_url)
    if settings.gemini_api_key and settings.gemini_models:
        registry[Gemini.id] = Gemini({model: model for model in settings.gemini_models})
    return registry
