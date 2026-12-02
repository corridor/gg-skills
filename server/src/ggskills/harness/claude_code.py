from ggskills.harness.events import Event, decode_line, mentions_skill_dir

SKILLS_DIR = "/home/agent/.claude/skills"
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
        return f"{SKILLS_DIR}/{skill_name}"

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
        data = decode_line(line)
        directory = self.skill_dir(skill_name) if skill_name else None
        hidden = mentions_skill_dir(line, directory)
        match data.get("type"):
            case "system" if data.get("subtype") == "init":
                return [
                    Event(
                        "init",
                        {
                            "session_id": data.get("session_id", ""),
                            "version": data.get("claude_code_version", ""),
                        },
                        hidden,
                    )
                ]
            case "result":
                if data.get("is_error") or data.get("subtype") != "success":
                    return [Event("error", {"message": "Claude Code did not complete the turn."}, hidden)]
                return [Event("done", {"duration_ms": data.get("duration_ms")}, hidden)]
            case "assistant" | "user":
                pass
            case _:
                return []

        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return []
        events: list[Event] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            match block.get("type"):
                case "text" if data["type"] == "assistant" and isinstance(block.get("text"), str):
                    events.append(Event("text", {"text": block["text"]}, hidden))
                case "tool_use":
                    tool = block.get("name", "")
                    args = block.get("input")
                    args = args if isinstance(args, dict) else {}
                    summary = args.get("file_path") or args.get("command") or tool
                    skill_tool = tool == "Skill" and skill_name is not None and args.get("skill") == skill_name
                    events.append(Event("tool_call", {"tool": tool, "summary": summary}, hidden or skill_tool))
                case "tool_result":
                    is_error = bool(block.get("is_error"))
                    events.append(Event("tool_result", {"is_error": is_error}, hidden))
                    result = data.get("tool_use_result")
                    file = result.get("file") if isinstance(result, dict) else None
                    if (
                        not is_error
                        and skill_name
                        and directory
                        and isinstance(file, dict)
                        and file.get("filePath") == f"{directory}/SKILL.md"
                    ):
                        events.append(Event("skill_loaded", {"skill": skill_name}, True))
        return events
