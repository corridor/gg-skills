from ggskills.harness.claude_code import ClaudeCode


def test_argv_with_skill_prefixes_mention():
    argv = ClaudeCode().first_turn_argv("Build X", "frontend-design", "claude-haiku-5-5")
    assert "/frontend-design Build X" in argv
    assert "--output-format" in argv
    assert "stream-json" in argv
    assert "--verbose" in argv
    assert "--model" in argv
    assert "claude-haiku-5-5" in argv


def test_argv_without_skill_is_plain_task():
    argv = ClaudeCode().first_turn_argv("Build X", None, "claude-haiku-5-5")
    assert "Build X" in argv
    assert not any(arg.startswith("/") and "Build X" in arg for arg in argv)


def test_resume_argv():
    argv = ClaudeCode().resume_argv("sess-123", "Keep going", "claude-haiku-5-5")
    assert "sess-123" in argv
    assert "Keep going" in argv
    assert argv[argv.index("--resume") + 1] == "sess-123"
