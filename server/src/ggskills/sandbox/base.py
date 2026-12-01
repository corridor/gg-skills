from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Protocol


class SandboxError(Exception):
    """Infrastructure problem: container gone, docker CLI failure."""


class SandboxTimeout(Exception):
    """A command ran longer than its timeout."""


class Sandbox(Protocol):
    id: str
    last_exit_code: int | None
    last_stderr: str

    async def write_files(self, files: Mapping[str, bytes]) -> None: ...

    def exec_lines(
        self, argv: Sequence[str], *, env: Mapping[str, str], cwd: str, timeout_s: float
    ) -> AsyncIterator[str]: ...

    async def collect_files(
        self,
        root: str,
        *,
        max_files: int = 50,
        max_file_bytes: int = 5_000_000,
        max_total_bytes: int = 20_000_000,
    ) -> dict[str, bytes]: ...

    async def close(self) -> None: ...


class SandboxProvider(Protocol):
    async def create(self) -> Sandbox: ...
