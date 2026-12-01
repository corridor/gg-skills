import subprocess
import time
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from ggskills.sandbox.base import Sandbox, SandboxTimeout
from ggskills.sandbox.docker import DockerSandboxProvider
from ggskills.sandbox.network import ensure_sandbox_network

pytestmark = pytest.mark.docker

IMAGE = "ggskills-sandbox:dev"
NETWORK = "ggskills_sandbox"


@pytest.fixture(scope="session", autouse=True)
def sandbox_network() -> None:
    ensure_sandbox_network(NETWORK)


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
    async for _ in sandbox.exec_lines(["curl", "-sS", "-m", "5", "https://1.1.1.1"], env={}, cwd="/", timeout_s=20):
        pass
    assert sandbox.last_exit_code not in (0, None)


async def test_write_under_home_agent(sandbox: Sandbox) -> None:
    path = "/home/agent/.claude/skills/x/SKILL.md"
    await sandbox.write_files({path: b"skill"})
    out = [line async for line in sandbox.exec_lines(["cat", path], env={}, cwd="/", timeout_s=20)]
    assert out == ["skill"]
    mtime = [line async for line in sandbox.exec_lines(["stat", "-c", "%Y", path], env={}, cwd="/", timeout_s=20)]
    assert int(mtime[0]) > 1_700_000_000


async def test_collect_respects_total_cap(sandbox: Sandbox) -> None:
    await sandbox.write_files({f"/workspace/t/f{i}.bin": b"x" * 1000 for i in range(10)})
    got = await sandbox.collect_files("/workspace/t", max_total_bytes=3500)
    assert len(got) == 3


async def test_collect_skips_junk_dirs_and_prefers_top_level(sandbox: Sandbox) -> None:
    files = {f"/workspace/j/node_modules/m{i}.js": b"x" for i in range(5)}
    files.update({"/workspace/j/.git/HEAD": b"x", "/workspace/j/a/deep/z.txt": b"z", "/workspace/j/top.txt": b"t"})
    await sandbox.write_files(files)
    assert await sandbox.collect_files("/workspace/j", max_files=1) == {"top.txt": b"t"}
    assert set(await sandbox.collect_files("/workspace/j")) == {"top.txt", "a/deep/z.txt"}


async def test_stderr_is_bounded(sandbox: Sandbox) -> None:
    async for _ in sandbox.exec_lines(
        ["sh", "-c", "head -c 3000000 /dev/zero | tr '\\0' e >&2; echo END >&2"], env={}, cwd="/", timeout_s=30
    ):
        pass
    assert len(sandbox.last_stderr) <= 64 * 1024
    assert sandbox.last_stderr.endswith("END\n")


async def test_sandbox_cannot_reach_host(sandbox: Sandbox) -> None:
    port = "18999"
    probe = subprocess.run(
        ["docker", "run", "-d", "--rm", "-p", f"{port}:{port}", IMAGE, "python3", "-m", "http.server", port],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    try:
        time.sleep(2)
        gateway = subprocess.run(
            ["docker", "network", "inspect", NETWORK, "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        targets = ["host.docker.internal"] + ([gateway] if gateway else [])
        for host in targets:
            async for _ in sandbox.exec_lines(
                ["curl", "-sS", "-m", "4", f"http://{host}:{port}/"], env={}, cwd="/", timeout_s=20
            ):
                pass
            assert sandbox.last_exit_code not in (0, None), host
    finally:
        subprocess.run(["docker", "rm", "-f", probe], capture_output=True)
