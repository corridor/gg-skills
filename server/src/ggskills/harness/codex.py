from ggskills.harness.events import OUTPUT_CHARS, Event, clip, decode_line, tool_input


class Codex:
    id = "codex"
    label = "Codex"
    cli = "codex"

    def __init__(self, models: dict[str, str]) -> None:
        self.models = models

    def first_prompt(self, task: str, skill_name: str | None) -> str:
        return f"${skill_name} {task}" if skill_name else task

    def parse_line(self, line: str) -> list[Event]:
        data = decode_line(line)
        kind = data.get("type")
        if kind == "thread.started":
            return [Event("init", {"session_id": data.get("thread_id", "")})]
        if kind == "turn.completed":
            return [Event("done", {"duration_ms": None})]
        if kind == "turn.failed":
            return [Event("error", {"message": "Codex did not complete the turn."})]

        item = data.get("item")
        if not isinstance(item, dict):
            return []
        item_type = item.get("type")
        if kind == "item.completed" and item_type == "agent_message" and isinstance(item.get("text"), str):
            return [Event("text", {"text": item["text"]})]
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
            return [Event("tool_call", payload)]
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
        return [Event("tool_result", payload)]
