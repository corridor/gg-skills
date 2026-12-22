from ggskills.harness.events import Event, decode_line, tool_input, tool_output


class ClaudeCode:
    id = "claude-code"
    label = "Claude Code"
    cli = "claude"
    models = {
        "Sonnet 5.5": "claude-sonnet-5-5",
        "Opus 5.5": "claude-opus-5-5",
        "Haiku 5.5": "claude-haiku-5-5",
    }

    def first_prompt(self, task: str, skill_name: str | None) -> str:
        return f"/{skill_name} {task}" if skill_name else task

    def parse_line(self, line: str) -> list[Event]:
        data = decode_line(line)
        match data.get("type"):
            case "system" if data.get("subtype") == "init":
                return [
                    Event(
                        "init",
                        {
                            "session_id": data.get("session_id", ""),
                            "version": data.get("claude_code_version", ""),
                        },
                    )
                ]
            case "result":
                if data.get("is_error") or data.get("subtype") != "success":
                    return [Event("error", {"message": "Claude Code did not complete the turn."})]
                return [Event("done", {"duration_ms": data.get("duration_ms")})]
            case "stream_event":
                event = data.get("event")
                delta = event.get("delta") if isinstance(event, dict) else None
                if (
                    isinstance(event, dict)
                    and event.get("type") == "content_block_delta"
                    and isinstance(delta, dict)
                    and delta.get("type") == "text_delta"
                    and isinstance(delta.get("text"), str)
                    and delta["text"]
                ):
                    return [Event("text_delta", {"text": delta["text"]})]
                return []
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
                    events.append(Event("text", {"text": block["text"]}))
                case "tool_use":
                    tool = block.get("name", "")
                    args = block.get("input")
                    args = args if isinstance(args, dict) else {}
                    summary = args.get("file_path") or args.get("command") or tool
                    payload = {
                        "tool": tool,
                        "summary": summary,
                        "call_id": str(block.get("id") or ""),
                        "input": tool_input(args),
                    }
                    events.append(Event("tool_call", payload))
                case "tool_result":
                    payload = {
                        "is_error": bool(block.get("is_error")),
                        "call_id": str(block.get("tool_use_id") or ""),
                        "output": tool_output(block.get("content")),
                    }
                    events.append(Event("tool_result", payload))
        return events
