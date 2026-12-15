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


# Where a chat run on the visitor's computer (gg-login) installs the skill. gg-login reports its workspace as
# /workspace, so paths in the CLI's output look the same as in a server sandbox.
LOCAL_WORKSPACE = "/workspace"
LOCAL_SKILLS_DIRS = {ClaudeCode.id: f"{LOCAL_WORKSPACE}/.claude/skills", Codex.id: f"{LOCAL_WORKSPACE}/.agents/skills"}


def local_harnesses(settings: Settings) -> dict[str, Harness]:
    """The CLIs gg-login can run on the visitor's computer, on the visitor's own Claude or ChatGPT subscription."""
    registry: dict[str, Harness] = {ClaudeCode.id: ClaudeCode(skills_dir=LOCAL_SKILLS_DIRS[ClaudeCode.id])}
    if settings.local_codex_models:
        registry[Codex.id] = Codex(
            {model: model for model in settings.local_codex_models}, skills_dir=LOCAL_SKILLS_DIRS[Codex.id]
        )
    return registry
