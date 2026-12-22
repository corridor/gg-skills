from typing import Protocol

from ggskills.harness.events import Event


class Harness(Protocol):
    """A coding agent's CLI, as gg-login runs it on the visitor's computer."""

    id: str
    label: str
    # gg-login's name for the CLI
    cli: str
    # what the visitor sees, and the CLI's own id for it
    models: dict[str, str]

    def first_prompt(self, task: str, skill_name: str | None) -> str: ...

    def parse_line(self, line: str) -> list[Event]: ...
