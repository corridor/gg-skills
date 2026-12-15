import json
import re

from ggskills.harness.events import OUTPUT_CHARS, QUIET_SKILL, Event, clip, decode_line, mentions_skill_dir, tool_input

WORKSPACE = "/workspace"
SKILLS_DIR = "/home/agent/.agents/skills"
SANDBOX_CODEX_VERSION = "0.172.0"
COMMON_FLAGS = ["--json", "--dangerously-bypass-approvals-and-sandbox", "--skip-git-repo-check"]
READ_COMMAND = re.compile(r"\b(?:cat|head|tail|sed|nl|bat)\s")


class Codex:
    id = "codex"
    label = "Codex"

    def __init__(
        self, models: dict[str, str], gateway_url: str = "http://gateway:8081", skills_dir: str = SKILLS_DIR
    ) -> None:
        self.models = models
        # where the skill is installed; a chat run on the visitor's computer has it in its workspace
        self.skills_dir = skills_dir
        base_url = json.dumps(f"{gateway_url.rstrip('/')}/openai/v1")
        self.provider_flags = [
            "-c",
            'model_provider="ggskills"',
            "-c",
            'model_providers.ggskills={name="ggskills",base_url='
            + base_url
            + ',env_key="OPENAI_API_KEY",wire_api="responses",requires_openai_auth=false,supports_websockets=false}',
        ]

    def skill_dir(self, skill_name: str) -> str:
        return f"{self.skills_dir}/{skill_name}"

    def first_prompt(self, task: str, skill_name: str | None) -> str:
        return f"${skill_name} {task}{QUIET_SKILL}" if skill_name else task

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]:
        prompt = self.first_prompt(task, skill_name)
        return ["codex", "exec", *COMMON_FLAGS, "-C", WORKSPACE, *self.provider_flags, "-m", model_id, "--", prompt]

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]:
        # The sandbox already uses /workspace. The resume subcommand does not accept -C.
        return [
            "codex",
            "exec",
            "resume",
            session_id,
            *COMMON_FLAGS,
            *self.provider_flags,
            "-m",
            model_id,
            "--",
            message,
        ]

    def env(self, gateway_url: str, token: str) -> dict[str, str]:
        return {
            "OPENAI_BASE_URL": f"{gateway_url}/openai/v1",
            "OPENAI_API_KEY": token,
            "CODEX_API_KEY": token,
        }

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]:
        data = decode_line(line)
        kind = data.get("type")
        directory = self.skill_dir(skill_name) if skill_name else None
        hidden = mentions_skill_dir(line, directory)
        if kind == "thread.started":
            return [Event("init", {"session_id": data.get("thread_id", ""), "version": SANDBOX_CODEX_VERSION}, hidden)]
        if kind == "turn.completed":
            return [Event("done", {"duration_ms": None}, hidden)]
        if kind == "turn.failed":
            return [Event("error", {"message": "Codex did not complete the turn."}, hidden)]

        item = data.get("item")
        if not isinstance(item, dict):
            return []
        item_type = item.get("type")
        if kind == "item.completed" and item_type == "agent_message" and isinstance(item.get("text"), str):
            return [Event("text", {"text": item["text"]}, hidden)]
        if item_type not in ("command_execution", "file_change", "mcp_tool_call", "web_search"):
            return []
        summary = item.get("command") or item.get("tool") or item.get("query") or item_type
        call_id = str(item.get("id") or "")
        if kind == "item.started":
            args = {
                key: item[key]
                for key in ("command", "server", "tool", "arguments", "query", "changes")
                if item.get(key) not in (None, "", [])
            }
            payload = {"tool": item_type, "summary": summary, "call_id": call_id, "input": tool_input(args)}
            return [Event("tool_call", payload, hidden)]
        if kind != "item.completed":
            return []
        failed = item.get("status") == "failed" or item.get("exit_code") not in (0, None)
        output = item.get("aggregated_output")
        if not isinstance(output, str):
            changes = item.get("changes")
            output = (
                "\n".join(f"{c.get('kind', 'change')} {c.get('path', '')}" for c in changes if isinstance(c, dict))
                if isinstance(changes, list)
                else ""
            )
        payload = {"is_error": failed, "call_id": call_id, "output": clip(output, OUTPUT_CHARS)}
        events = [Event("tool_result", payload, hidden)]
        if (
            skill_name
            and directory
            and not failed
            and item.get("exit_code") == 0
            and isinstance(summary, str)
            and f"{directory}/SKILL.md" in summary
            and READ_COMMAND.search(summary)
            and item.get("aggregated_output")
        ):
            events.append(Event("skill_loaded", {"skill": skill_name}, True))
        return events
