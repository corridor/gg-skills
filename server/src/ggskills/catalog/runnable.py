import re
from collections.abc import Mapping

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("mcp", re.compile(r"mcp server|mcpservers|\.mcp\.json", re.I)),
    ("needs-credentials", re.compile(r"API_KEY|_TOKEN|api key|access token", re.I)),
    ("needs-account", re.compile(r"sign in|log in to|your account", re.I)),
    ("external-binary", re.compile(r"brew install|apt-get install|docker run", re.I)),
]


def flags(skill_md: str, files: Mapping[str, bytes]) -> list[str]:
    """Reasons a skill may not work in an empty sandbox, scanned over SKILL.md and the text files."""
    parts = [skill_md]
    for path, content in files.items():
        if path != "SKILL.md" and path.lower().endswith((".md", ".txt", ".json", ".yml", ".yaml", ".sh", ".py")):
            parts.append(content.decode("utf-8", errors="replace"))
    text = "\n".join(parts)
    found = [name for name, rx in _RULES if rx.search(text)]
    if any(p.rsplit("/", 1)[-1] == ".mcp.json" for p in files) and "mcp" not in found:
        found.insert(0, "mcp")
    return found
