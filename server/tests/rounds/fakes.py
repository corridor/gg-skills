"""Sandboxes that follow a script, for tests of grading."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field


@dataclass
class Script:
    lines: list[str] = field(default_factory=list)
    exit_code: int = 0
    raises: Exception | None = None
    files: dict[str, bytes] = field(default_factory=dict)


class FakeSandbox:
    def __init__(self, name: str, script: Script) -> None:
        self.id = name
        self.script = script
        self.last_exit_code: int | None = None
        self.last_stderr = ""
        self.written: dict[str, bytes] = {}
        self.commands: list[list[str]] = []
        self.closed = False

    async def write_files(self, files: Mapping[str, bytes]) -> None:
        self.written.update(files)

    async def exec_lines(
        self, argv: Sequence[str], *, env: Mapping[str, str], cwd: str, timeout_s: float
    ) -> AsyncIterator[str]:
        self.commands.append(list(argv))
        for line in self.script.lines:
            yield line
        if self.script.raises is not None:
            raise self.script.raises
        self.last_exit_code = self.script.exit_code

    async def collect_files(
        self,
        root: str,
        *,
        max_files: int = 50,
        max_file_bytes: int = 5_000_000,
        max_total_bytes: int = 20_000_000,
    ) -> dict[str, bytes]:
        return dict(self.script.files)

    async def close(self) -> None:
        self.closed = True


class FakeProvider:
    """Hands out one sandbox per script, in order."""

    def __init__(self, scripts: list[Script]) -> None:
        self.scripts = list(scripts)
        self.created: list[FakeSandbox] = []

    async def create(self) -> FakeSandbox:
        box = FakeSandbox(f"fake-{len(self.created)}", self.scripts.pop(0))
        self.created.append(box)
        return box
