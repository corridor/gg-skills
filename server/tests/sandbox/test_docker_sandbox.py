import subprocess
import time
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from ggskills.sandbox.base import Sandbox, SandboxTimeout
from ggskills.sandbox.docker import DockerSandboxProvider

pytestmark = pytest.mark.docker

IMAGE = "ggskills-sandbox:dev"
NETWORK = "ggskills_sandbox"


@pytest.fixture(scope="session", autouse=True)
def sandbox_network() -> None:
    if subprocess.run(["docker", "network", "inspect", NETWORK], capture_output=True).returncode != 0:
        subprocess.run(["docker", "network", "create", "--internal", NETWORK], check=True, capture_output=True)


@pytest_asyncio.fixture
async def sandbox() -> AsyncIterator[Sandbox]:
    sb = await DockerSandboxProvider(IMAGE, NETWORK).create()
    try:
        yield sb
    finally:
        await sb.close()


async def test_exec_streams_lines(sandbox: Sandbox) -> None:
    start = time.monotonic()
    lines: list[str] = []
    first_at = None
    async for line in sandbox.exec_lines(
        ["sh", "-c", "echo one; sleep 1; echo two"], env={}, cwd="/workspace", timeout_s=20
    ):
        if first_at is None:
            first_at = time.monotonic() - start
        lines.append(line)
    assert lines == ["one", "two"]
    assert first_at is not None and first_at < 1
    assert sandbox.last_exit_code == 0


async def test_exec_timeout(sandbox: Sandbox) -> None:
    with pytest.raises(SandboxTimeout):
        async for _ in sandbox.exec_lines(["sleep", "5"], env={}, cwd="/workspace", timeout_s=1):
            pass
    # the sandbox stays usable
    out = [line async for line in sandbox.exec_lines(["echo", "ok"], env={}, cwd="/workspace", timeout_s=20)]
    assert out == ["ok"]


async def test_write_then_collect(sandbox: Sandbox) -> None:
    await sandbox.write_files({"/workspace/a/index.html": b"<h1>hi</h1>"})
    assert await sandbox.collect_files("/workspace") == {"a/index.html": b"<h1>hi</h1>"}
    owner = [
        line
        async for line in sandbox.exec_lines(
            ["stat", "-c", "%U", "/workspace/a/index.html"], env={}, cwd="/", timeout_s=20
        )
    ]
    assert owner == ["agent"]


async def test_write_rejects_bad_paths(sandbox: Sandbox) -> None:
    for bad in ("relative.txt", "/workspace/../etc/x"):
        with pytest.raises(ValueError):
            await sandbox.write_files({bad: b"x"})


async def test_collect_files_respects_caps(sandbox: Sandbox) -> None:
    await sandbox.write_files({f"/workspace/many/f{i}.txt": b"x" for i in range(60)})
    assert len(await sandbox.collect_files("/workspace/many")) == 50
    await sandbox.write_files({"/workspace/big/big.bin": b"x" * 6_000_000, "/workspace/big/small.txt": b"y"})
    assert await sandbox.collect_files("/workspace/big") == {"small.txt": b"y"}


async def test_collect_skips_symlinks(sandbox: Sandbox) -> None:
    await sandbox.write_files({"/workspace/s/ok.txt": b"ok"})
    async for _ in sandbox.exec_lines(["ln", "-s", "/etc/passwd", "/workspace/s/link"], env={}, cwd="/", timeout_s=20):
        pass
    assert await sandbox.collect_files("/workspace/s") == {"ok.txt": b"ok"}


async def test_no_internet(sandbox: Sandbox) -> None:
    async for _ in sandbox.exec_lines(["curl", "-sS", "-m", "5", "https://example.com"], env={}, cwd="/", timeout_s=20):
        pass
    assert sandbox.last_exit_code not in (0, None)
