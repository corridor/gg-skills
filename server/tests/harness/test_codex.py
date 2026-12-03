import json

from ggskills.config import Settings
from ggskills.harness.codex import Codex
from ggskills.harness.events import QUIET_SKILL
from ggskills.harness.registry import harnesses

FLAGS = [
    "--json",
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
]


def test_argv_with_skill_prefixes_mention():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", "frontend-design", "gpt-test")
    assert argv[:7] == ["codex", "exec", *FLAGS, "-C", "/workspace"]
    assert argv[-4:] == ["-m", "gpt-test", "--", "$frontend-design Build X" + QUIET_SKILL]


def test_argv_without_skill_is_plain_task():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", None, "gpt-test")
    assert argv[:7] == ["codex", "exec", *FLAGS, "-C", "/workspace"]
    assert argv[-4:] == ["-m", "gpt-test", "--", "Build X"]


def test_task_starting_with_dash_is_only_the_final_positional():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("--model evil", None, "gpt-test")
    assert argv[-2:] == ["--", "--model evil"]
    assert argv.count("--model") == 0
    assert argv[argv.index("-m") + 1] == "gpt-test"


def test_resume_argv():
    argv = Codex({"gpt-test": "gpt-test"}).resume_argv("sess-123", "Keep going", "gpt-test")
    assert argv[:7] == ["codex", "exec", "resume", "sess-123", *FLAGS]
    assert argv[-4:] == ["-m", "gpt-test", "--", "Keep going"]


def test_resume_message_starting_with_dash_is_only_the_final_positional():
    argv = Codex({"gpt-test": "gpt-test"}).resume_argv("sess-123", "--model evil", "gpt-test")
    assert argv[-2:] == ["--", "--model evil"]
    assert argv.count("--model") == 0


def test_env_exact():
    assert Codex({}).env("http://gw:8081", "tok") == {
        "OPENAI_BASE_URL": "http://gw:8081/openai/v1",
        "OPENAI_API_KEY": "tok",
        "CODEX_API_KEY": "tok",
    }


def test_skill_dir():
    assert Codex({}).skill_dir("frontend-design") == "/home/agent/.agents/skills/frontend-design"


def test_registry_hides_codex_without_models():
    settings = Settings(database_url="postgresql://x", secret_key="x", codex_models=[])
    assert "codex" not in harnesses(settings)
    assert "claude-code" in harnesses(settings)

    settings = Settings(database_url="postgresql://x", secret_key="x", codex_models=["gpt-test"])
    registry = harnesses(settings)
    assert registry["codex"].id == "codex"
    assert registry["codex"].label == "Codex"
    assert registry["codex"].models == {"gpt-test": "gpt-test"}


def test_actual_cli_fixtures_show_only_a_successful_skill_read_as_loaded():
    from pathlib import Path

    root = Path(__file__).parents[1] / "fixtures" / "codex"
    harness = Codex({})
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


def test_codex_registry_pins_http_provider_on_first_and_followup():
    settings = Settings(
        database_url="postgresql://x", secret_key="x", codex_models=["gpt-test"], gateway_internal_url="http://gw:8081"
    )
    harness = harnesses(settings)["codex"]
    first = harness.first_turn_argv("test", None, "gpt-test")
    resume = harness.resume_argv("thread", "test", "gpt-test")
    for argv in (first, resume):
        assert 'model_provider="ggskills"' in argv
        provider = next(arg for arg in argv if arg.startswith("model_providers.ggskills="))
        assert 'base_url="http://gw:8081/openai/v1"' in provider
        assert "supports_websockets=false" in provider
    assert "-C" in first and "-C" not in resume


def test_tool_calls_carry_ids_inputs_and_output():
    harness = Codex({"m": "m"})
    item = {"id": "item_3", "type": "command_execution", "command": "ls", "aggregated_output": "", "exit_code": None}
    (call,) = harness.parse_line(json.dumps({"type": "item.started", "item": item}), None)
    assert call.payload == {
        "tool": "command_execution",
        "summary": "ls",
        "call_id": "item_3",
        "input": {"command": "ls"},
    }
    done = {**item, "aggregated_output": "a.txt\n", "exit_code": 0, "status": "completed"}
    (result,) = harness.parse_line(json.dumps({"type": "item.completed", "item": done}), None)
    assert result.payload == {"is_error": False, "call_id": "item_3", "output": "a.txt\n"}
    change = {
        "id": "item_4",
        "type": "file_change",
        "changes": [{"path": "index.html", "kind": "add"}],
        "status": "completed",
    }
    (made,) = harness.parse_line(json.dumps({"type": "item.completed", "item": change}), None)
    assert made.payload["output"] == "add index.html"
