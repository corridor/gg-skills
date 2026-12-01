from ggskills.harness.claude_code import ClaudeCode

PERMS = ["--permission-mode", "bypassPermissions"]


def test_argv_with_skill_prefixes_mention():
    argv = ClaudeCode().first_turn_argv("Build X", "frontend-design", "claude-haiku-5-5")
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "claude-haiku-5-5",
        *PERMS,
        "--",
        "/frontend-design Build X",
    ]


def test_argv_without_skill_is_plain_task():
    argv = ClaudeCode().first_turn_argv("Build X", None, "claude-haiku-5-5")
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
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
