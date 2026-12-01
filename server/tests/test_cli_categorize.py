from typer.testing import CliRunner

from ggskills.cli import app


def test_categorize_refuses_without_key(monkeypatch):
    monkeypatch.delenv("GGSKILLS_ANTHROPIC_API_KEY", raising=False)
    result = CliRunner().invoke(app, ["catalog", "categorize"])
    assert result.exit_code != 0
    assert "GGSKILLS_ANTHROPIC_API_KEY" in result.output
