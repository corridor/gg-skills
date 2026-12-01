from ggskills.config import Settings
from ggskills.harness.codex import Codex
from ggskills.harness.registry import harnesses


def test_argv_with_skill_prefixes_mention():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", "frontend-design", "gpt-test")
    assert "$frontend-design Build X" in argv
    assert "--json" in argv
    assert "-m" in argv


def test_argv_without_skill_is_plain_task():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", None, "gpt-test")
    assert "Build X" in argv
    assert not any(arg.startswith("$") for arg in argv)


def test_resume_argv():
    argv = Codex({"gpt-test": "gpt-test"}).resume_argv("sess-123", "Keep going", "gpt-test")
    assert "sess-123" in argv
    assert "Keep going" in argv
    assert argv[argv.index("resume") + 1] == "sess-123"


def test_registry_hides_codex_without_models():
    settings = Settings(database_url="postgresql://x", secret_key="x", codex_models=[])
    assert "codex" not in harnesses(settings)
    assert "claude-code" in harnesses(settings)

    settings = Settings(database_url="postgresql://x", secret_key="x", codex_models=["gpt-test"])
    registry = harnesses(settings)
    assert registry["codex"].id == "codex"
    assert registry["codex"].label == "Codex"
    assert registry["codex"].models == {"gpt-test": "gpt-test"}
