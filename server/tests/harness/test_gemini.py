import json

from ggskills.config import Settings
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
    assert argv[-1].endswith("--not-a-flag")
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
