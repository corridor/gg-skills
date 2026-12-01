from ggskills.harness.events import Event

WORKSPACE = "/workspace"
COMMON_FLAGS = ["--json", "--dangerously-bypass-approvals-and-sandbox", "--skip-git-repo-check", "-C", WORKSPACE]


class Codex:
    id = "codex"
    label = "Codex"

    def __init__(self, models: dict[str, str]) -> None:
        self.models = models

    def skill_dir(self, skill_name: str) -> str:
        # Provisional path: Task 6 confirms the folder Codex loads skills from.
        return f"/home/agent/.agents/skills/{skill_name}"

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]:
        prompt = f"${skill_name} {task}" if skill_name else task
        return ["codex", "exec", *COMMON_FLAGS, "-m", model_id, "--", prompt]

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]:
        return ["codex", "exec", "resume", session_id, *COMMON_FLAGS, "-m", model_id, "--", message]

    def env(self, gateway_url: str, token: str) -> dict[str, str]:
        return {
            "OPENAI_BASE_URL": f"{gateway_url}/openai/v1",
            "OPENAI_API_KEY": token,
            "CODEX_API_KEY": token,
        }

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]:
        raise NotImplementedError("parse_line pending Task 6 recorded fixtures")
