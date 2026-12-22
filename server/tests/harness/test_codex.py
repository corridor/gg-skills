import json
from pathlib import Path

from ggskills.config import Settings
from ggskills.harness.codex import Codex
from ggskills.harness.registry import harnesses

FIXTURES = Path(__file__).parents[1] / "fixtures" / "codex"


def test_the_first_prompt_calls_the_skill():
    assert Codex({}).first_prompt("Build X", "frontend-design") == "$frontend-design Build X"
    assert Codex({}).first_prompt("Build X", None) == "Build X"


def test_registry_hides_codex_without_models():
    settings = Settings(database_url="postgresql://x", secret_key="x", local_codex_models=[])
    assert list(harnesses(settings)) == ["claude-code"]
    settings = Settings(database_url="postgresql://x", secret_key="x", local_codex_models=["gpt-test"])
    assert harnesses(settings)["codex"].models == {"gpt-test": "gpt-test"}


def test_reads_what_the_cli_really_prints():
    for file in ("with_skill", "no_skill"):
        lines = (FIXTURES / f"{file}.jsonl").read_text().splitlines()
        emitted = [event for line in lines for event in Codex({}).parse_line(line)]
        assert emitted[0].kind == "init" and emitted[0].payload["session_id"]
        assert any(event.kind == "text" for event in emitted)
        assert emitted[-1].kind == "done"


def test_tool_calls_carry_ids_inputs_and_output():
    harness = Codex({"m": "m"})
    item = {"id": "item_3", "type": "command_execution", "command": "ls", "aggregated_output": "", "exit_code": None}
    (call,) = harness.parse_line(json.dumps({"type": "item.started", "item": item}))
    assert call.payload == {
        "tool": "command_execution",
        "summary": "ls",
        "call_id": "item_3",
        "input": {"command": "ls"},
    }
    done = {**item, "aggregated_output": "a.txt\n", "exit_code": 0, "status": "completed"}
    (result,) = harness.parse_line(json.dumps({"type": "item.completed", "item": done}))
    assert result.payload == {"is_error": False, "call_id": "item_3", "output": "a.txt\n"}
    change = {
        "id": "item_4",
        "type": "file_change",
        "changes": [{"path": "index.html", "kind": "add"}],
        "status": "completed",
    }
    (made,) = harness.parse_line(json.dumps({"type": "item.completed", "item": change}))
    assert made.payload["output"] == "add index.html"
