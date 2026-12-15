"""Gemini CLI in headless JSONL mode, authenticated with a per-side gateway token."""

from ggskills.harness.events import QUIET_SKILL, Event, decode_line, mentions_skill_dir, tool_input, tool_output

SANDBOX_GEMINI_VERSION = "0.72.0"


class Gemini:
    id = "gemini"
    label = "Gemini CLI"

    def __init__(self, models: dict[str, str]) -> None:
        self.models = models

    def skill_dir(self, skill_name: str) -> str:
        return f"/home/agent/.gemini/skills/{skill_name}"

    def _argv(self, prompt: str, model_id: str, *extra: str) -> list[str]:
        return [
            "ggskills-gemini",
            "--output-format=stream-json",
            "--approval-mode=yolo",
            f"--model={model_id}",
            *extra,
            f"--prompt={prompt}",
        ]

    def first_prompt(self, task: str, skill_name: str | None) -> str:
        return (
            f"Activate the {skill_name} skill before starting, then complete this task:\n\n{task}{QUIET_SKILL}"
            if skill_name
            else task
        )

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]:
        return self._argv(self.first_prompt(task, skill_name), model_id)

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]:
        return self._argv(message, model_id, f"--resume={session_id}")

    def env(self, gateway_url: str, token: str) -> dict[str, str]:
        return {
            "GEMINI_API_KEY": token,
            "GGSKILLS_GEMINI_GATEWAY": f"{gateway_url.rstrip('/')}/gemini",
            "GEMINI_CLI_TRUST_WORKSPACE": "true",
            "GEMINI_TELEMETRY_ENABLED": "false",
        }

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]:
        data = decode_line(line)
        directory = self.skill_dir(skill_name) if skill_name else None
        hidden = mentions_skill_dir(line, directory)
        match data.get("type"):
            case "init":
                return [
                    Event(
                        "init",
                        {
                            "session_id": data.get("session_id", ""),
                            "version": SANDBOX_GEMINI_VERSION,
                        },
                        hidden,
                    )
                ]
            case "message" if data.get("role") == "assistant" and isinstance(data.get("content"), str):
                # Streamed chunks carry delta: true; the runner joins them into one text event.
                kind = "text_delta" if data.get("delta") else "text"
                return [Event(kind, {"text": data["content"]}, hidden)]
            case "tool_use":
                tool = data.get("tool_name", "")
                params = data.get("parameters")
                args = params if isinstance(params, dict) else {}
                summary = args.get("file_path") or args.get("command") or tool
                activation = tool == "activate_skill" and args.get("name") == skill_name
                payload = {
                    "tool": tool,
                    "summary": summary,
                    "call_id": str(data.get("tool_id") or ""),
                    "input": tool_input(args),
                }
                return [Event("tool_call", payload, hidden or activation)]
            case "tool_result":
                failed = data.get("status") != "success" or bool(data.get("error"))
                output = data.get("output")
                activated = (
                    directory is not None
                    and isinstance(output, str)
                    and output.startswith(f"Skill **{skill_name}** activated. Resources loaded from `{directory}`:")
                )
                error = data.get("error")
                shown = output if isinstance(output, str) else error.get("message") if isinstance(error, dict) else ""
                payload = {
                    "is_error": failed,
                    "call_id": str(data.get("tool_id") or ""),
                    "output": tool_output(shown),
                }
                events = [Event("tool_result", payload, hidden or activated)]
                if activated and not failed:
                    events.append(Event("skill_loaded", {"skill": skill_name}, True))
                return events
            case "result":
                if data.get("status") != "success":
                    return [Event("error", {"message": "Gemini CLI did not complete the turn."}, hidden)]
                stats = data.get("stats")
                duration = stats.get("duration_ms") if isinstance(stats, dict) else None
                return [Event("done", {"duration_ms": duration}, hidden)]
            case _:
                return []
