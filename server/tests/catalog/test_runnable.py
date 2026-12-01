from ggskills.catalog.runnable import flags


def test_flags():
    assert flags("Requires the GitHub MCP server", {}) == ["mcp"]
    assert flags("Set OPENAI_API_KEY first", {}) == ["needs-credentials"]
    assert flags("# Design\nMake pretty pages.", {}) == []
    assert flags("Please sign in, then brew install foo", {}) == ["needs-account", "external-binary"]
