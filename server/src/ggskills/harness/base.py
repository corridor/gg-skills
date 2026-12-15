from typing import Protocol

from ggskills.harness.events import Event


class Harness(Protocol):
    id: str
    label: str
    models: dict[str, str]

    def skill_dir(self, skill_name: str) -> str: ...

    def first_prompt(self, task: str, skill_name: str | None) -> str: ...

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]: ...

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]: ...

    def env(self, gateway_url: str, token: str) -> dict[str, str]: ...

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]: ...
