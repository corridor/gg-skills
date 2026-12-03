import json

from ggskills.config import Settings
from ggskills.harness.events import QUIET_SKILL
from ggskills.harness.gemini import Gemini
from ggskills.harness.registry import harnesses

MODEL = "gemini-4-hydrogen"


def test_gemini_options_require_a_key_and_models():
    def available(**overrides):
        return harnesses(Settings(database_url="x", secret_key="s", **overrides))

    assert "gemini" not in available(gemini_api_key="")
    assert "gemini" not in available(gemini_api_key="test-key", gemini_models=[])
    assert available(gemini_api_key="test-key")["gemini"].models == {
        MODEL: MODEL,
        "gemini-4-neon": "gemini-4-neon",
        "gemini-4-carbon": "gemini-4-carbon",
    }


def test_headless_commands_and_gateway_env():
    harness = Gemini({MODEL: MODEL})
    argv = harness.first_turn_argv("--not-a-flag", "tdd", MODEL)
    assert argv[0] == "ggskills-gemini"
    assert argv[-1].startswith("--prompt=Activate the tdd skill")
    assert argv[-1].endswith("--not-a-flag" + QUIET_SKILL)
    assert harness.first_turn_argv("Build X", None, MODEL)[-1] == "--prompt=Build X"
    resume = harness.resume_argv("test-session", "--not-a-flag", MODEL)
    assert "--resume=test-session" in resume
    assert resume[-1] == "--prompt=--not-a-flag"
    assert harness.env("http://gateway:8081", "ggb_test")["GEMINI_API_KEY"] == "ggb_test"


def test_streams_answer_and_hides_skill_activation_until_vote():
    harness = Gemini({MODEL: MODEL})
    events = [
        {"type": "init", "session_id": "session"},
        {"type": "message", "role": "user", "content": "Activate tdd"},
        {"type": "message", "role": "assistant", "content": "Made a file."},
        {"type": "tool_use", "tool_name": "activate_skill", "parameters": {"name": "tdd"}},
        {
            "type": "tool_result",
            "status": "success",
            "output": ("Skill **tdd** activated. Resources loaded from `/home/agent/.gemini/skills/tdd`:"),
        },
        {"type": "result", "status": "success", "stats": {"duration_ms": 42}},
    ]
    parsed = [event for raw in events for event in harness.parse_line(json.dumps(raw), "tdd")]
    assert [event.kind for event in parsed] == ["init", "text", "tool_call", "tool_result", "skill_loaded", "done"]
    assert parsed[1].payload == {"text": "Made a file."}
    assert all(event.hidden_before_vote for event in parsed[2:5])
    assert parsed[-1].payload == {"duration_ms": 42}


def test_streamed_chunks_are_text_deltas_and_tools_carry_ids():
    harness = Gemini({})
    chunk = {"type": "message", "role": "assistant", "content": "Hel", "delta": True}
    assert [(e.kind, e.payload) for e in harness.parse_line(json.dumps(chunk), None)] == [
        ("text_delta", {"text": "Hel"})
    ]
    use = {"type": "tool_use", "tool_name": "run_shell_command", "tool_id": "g1", "parameters": {"command": "ls"}}
    (call,) = harness.parse_line(json.dumps(use), None)
    assert call.payload == {"tool": "run_shell_command", "summary": "ls", "call_id": "g1", "input": {"command": "ls"}}
    res = {"type": "tool_result", "tool_id": "g1", "status": "success", "output": "a.txt"}
    (out,) = harness.parse_line(json.dumps(res), None)
    assert out.payload == {"is_error": False, "call_id": "g1", "output": "a.txt"}


def test_narration_is_shown_with_tool_arguments():
    harness = Gemini({})
    topic = {
        "type": "tool_use",
        "tool_name": "update_topic",
        "tool_id": "u1",
        "parameters": {"title": "Exploring", "summary": "Looking around", "strategic_intent": "x"},
    }
    (call,) = harness.parse_line(json.dumps(topic), None)
    assert call.hidden_before_vote is False
    assert call.payload["input"] == {"title": "Exploring", "summary": "Looking around"}
    shell = {
        "type": "tool_use",
        "tool_name": "run_shell_command",
        "tool_id": "s1",
        "parameters": {"command": "node --test", "description": "Run the tests", "is_background": False},
    }
    (run,) = harness.parse_line(json.dumps(shell), None)
    assert run.payload["input"] == {"command": "node --test", "description": "Run the tests"}
