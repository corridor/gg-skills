from ggskills.config import Settings
from ggskills.harness.codex import Codex
from ggskills.harness.registry import harnesses

FLAGS = [
    "--json",
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
    "-C",
    "/workspace",
]


def test_argv_with_skill_prefixes_mention():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", "frontend-design", "gpt-test")
    assert argv == ["codex", "exec", *FLAGS, "-m", "gpt-test", "--", "$frontend-design Build X"]


def test_argv_without_skill_is_plain_task():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("Build X", None, "gpt-test")
    assert argv == ["codex", "exec", *FLAGS, "-m", "gpt-test", "--", "Build X"]


def test_task_starting_with_dash_is_only_the_final_positional():
    argv = Codex({"gpt-test": "gpt-test"}).first_turn_argv("--model evil", None, "gpt-test")
    assert argv[-2:] == ["--", "--model evil"]
    assert argv.count("--model") == 0
    assert argv[argv.index("-m") + 1] == "gpt-test"


def test_resume_argv():
    argv = Codex({"gpt-test": "gpt-test"}).resume_argv("sess-123", "Keep going", "gpt-test")
    assert argv == ["codex", "exec", "resume", "sess-123", *FLAGS, "-m", "gpt-test", "--", "Keep going"]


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
