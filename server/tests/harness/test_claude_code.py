import json

from ggskills.harness.claude_code import ClaudeCode
from ggskills.harness.events import QUIET_SKILL, Event

PERMS = ["--permission-mode", "bypassPermissions"]


def test_argv_with_skill_prefixes_mention():
    argv = ClaudeCode().first_turn_argv("Build X", "frontend-design", "claude-haiku-5-5")
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--model",
        "claude-haiku-5-5",
        *PERMS,
        "--",
        "/frontend-design Build X" + QUIET_SKILL,
    ]


def test_argv_without_skill_is_plain_task():
    argv = ClaudeCode().first_turn_argv("Build X", None, "claude-haiku-5-5")
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--model",
        "claude-haiku-5-5",
        *PERMS,
        "--",
        "Build X",
    ]


def test_task_starting_with_dash_is_only_the_final_positional():
    argv = ClaudeCode().first_turn_argv("--model evil", None, "claude-haiku-5-5")
    assert argv[-2:] == ["--", "--model evil"]
    assert argv.count("--model") == 1
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"


def test_resume_argv():
    argv = ClaudeCode().resume_argv("sess-123", "Keep going", "claude-haiku-5-5")
    assert argv == [
        "claude",
        "-p",
        "--resume",
        "sess-123",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--model",
        "claude-haiku-5-5",
        *PERMS,
        "--",
        "Keep going",
    ]


def test_resume_message_starting_with_dash_is_only_the_final_positional():
    argv = ClaudeCode().resume_argv("sess-123", "--model evil", "claude-haiku-5-5")
    assert argv[-2:] == ["--", "--model evil"]
    assert argv.count("--model") == 1


def test_env_exact():
    assert ClaudeCode().env("http://gw:8081", "tok") == {
        "ANTHROPIC_BASE_URL": "http://gw:8081/anthropic",
        "ANTHROPIC_API_KEY": "tok",
    }


def test_skill_dir():
    assert ClaudeCode().skill_dir("frontend-design") == "/home/agent/.claude/skills/frontend-design"


def test_actual_cli_fixtures_show_only_a_successful_skill_read_as_loaded():
    from pathlib import Path

    root = Path(__file__).parents[1] / "fixtures" / "claude_code"
    harness = ClaudeCode()
    for file, skill in (("with_skill", "frontend-design"), ("no_skill", None)):
        lines = (root / f"{file}.jsonl").read_text().splitlines()
        emitted = [event for line in lines for event in harness.parse_line(line, skill)]
        assert emitted[0].kind == "init" and emitted[0].payload["session_id"]
        assert any(event.kind == "text" for event in emitted)
        assert emitted[-1].kind == "done"
        assert [event.hidden_before_vote for event in emitted if event.kind == "skill_loaded"] == (
            [True] if skill else []
        )
        for line in lines:
            if skill and harness.skill_dir(skill) in line:
                assert all(event.hidden_before_vote for event in harness.parse_line(line, skill))


def test_claude_parser_tolerates_non_events_and_reports_failure():
    harness = ClaudeCode()
    assert harness.parse_line("non-json", None) == []
    assert (
        harness.parse_line('{"type":"result","subtype":"error_during_execution","is_error":true}', None)[0].kind
        == "error"
    )


def test_streams_text_deltas_and_shows_tool_input_and_output():
    harness = ClaudeCode()
    line = json.dumps(
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        }
    )
    assert harness.parse_line(line, None) == [Event("text_delta", {"text": "Hi"})]
    other = {"type": "stream_event", "event": {"type": "message_start"}}
    assert harness.parse_line(json.dumps(other), None) == []
    use = {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls", "timeout": 5}}]
        },
    }
    assert harness.parse_line(json.dumps(use), None) == [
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
    assert harness.parse_line(json.dumps(result), None) == [
        Event("tool_result", {"is_error": False, "call_id": "t1", "output": "a.txt"})
    ]
