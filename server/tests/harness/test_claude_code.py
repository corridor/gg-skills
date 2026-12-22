import json
from pathlib import Path

from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.events import Event

FIXTURES = Path(__file__).parents[1] / "fixtures" / "claude_code"


def test_the_first_prompt_calls_the_skill():
    assert ClaudeCode().first_prompt("Build X", "frontend-design") == "/frontend-design Build X"
    assert ClaudeCode().first_prompt("Build X", None) == "Build X"


def test_reads_what_the_cli_really_prints():
    for file in ("with_skill", "no_skill"):
        lines = (FIXTURES / f"{file}.jsonl").read_text().splitlines()
        emitted = [event for line in lines for event in ClaudeCode().parse_line(line)]
        assert emitted[0].kind == "init" and emitted[0].payload["session_id"]
        assert any(event.kind == "text" for event in emitted)
        assert emitted[-1].kind == "done"


def test_claude_parser_tolerates_non_events_and_reports_failure():
    harness = ClaudeCode()
    assert harness.parse_line("non-json") == []
    assert harness.parse_line('{"type":"result","subtype":"error_during_execution","is_error":true}')[0].kind == "error"


def test_streams_text_deltas_and_shows_tool_input_and_output():
    harness = ClaudeCode()
    line = json.dumps(
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        }
    )
    assert harness.parse_line(line) == [Event("text_delta", {"text": "Hi"})]
    other = {"type": "stream_event", "event": {"type": "message_start"}}
    assert harness.parse_line(json.dumps(other)) == []
    use = {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls", "timeout": 5}}]
        },
    }
    assert harness.parse_line(json.dumps(use)) == [
        Event(
            "tool_call",
            {"tool": "Bash", "summary": "ls", "call_id": "t1", "input": {"command": "ls"}},
        )
    ]
    result = {
        "type": "user",
        "message": {
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "a.txt"}]}]
        },
    }
    assert harness.parse_line(json.dumps(result)) == [
        Event("tool_result", {"is_error": False, "call_id": "t1", "output": "a.txt"})
    ]
