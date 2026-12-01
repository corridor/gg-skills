from ggskills.harness.events import Event

PERMISSION_FLAGS = ["--permission-mode", "bypassPermissions"]


class ClaudeCode:
    id = "claude-code"
    label = "Claude Code"
    models = {
        "Sonnet 5.5": "claude-sonnet-5-5",
        "Opus 5.5": "claude-opus-5-5",
        "Haiku 5.5": "claude-haiku-5-5",
    }

    def skill_dir(self, skill_name: str) -> str:
        return f"/home/agent/.claude/skills/{skill_name}"

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]:
        prompt = f"/{skill_name} {task}" if skill_name else task
        return [
            "claude",
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            model_id,
            *PERMISSION_FLAGS,
            "--",
            prompt,
        ]

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]:
        return [
            "claude",
            "-p",
            "--resume",
            session_id,
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            model_id,
            *PERMISSION_FLAGS,
            "--",
            message,
        ]

    def env(self, gateway_url: str, token: str) -> dict[str, str]:
        return {"ANTHROPIC_BASE_URL": f"{gateway_url}/anthropic", "ANTHROPIC_API_KEY": token}

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]:
        raise NotImplementedError("parse_line pending Task 6 recorded fixtures")
