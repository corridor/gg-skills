import asyncio
import io
import posixpath
import tarfile
import time
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence

from ggskills.sandbox.base import SandboxError, SandboxTimeout

AGENT_UID = 1001
AGENT_GID = 1001
_READ_LIMIT = 16 * 1024 * 1024
STDERR_TAIL_BYTES = 64 * 1024

_COLLECT_SCRIPT = r"""
import os, stat, sys, tarfile
root, max_files, max_file, max_total = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
SKIP = {"node_modules", ".git", "__pycache__", ".venv"}
found = []
for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
    dirnames[:] = sorted(d for d in dirnames if d not in SKIP)
    for name in filenames:
        full = os.path.join(dirpath, name)
        try:
            st = os.lstat(full)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and st.st_size <= max_file:
            rel = os.path.relpath(full, root)
            found.append((rel.count(os.sep), rel, st.st_size))
found.sort()
total = 0
count = 0
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
    for _, rel, size in found:
        if count >= max_files or total + size > max_total:
            break
        try:
            fd = os.open(os.path.join(root, rel), os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            continue
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                continue
            data = f.read(max_file + 1)
        if len(data) > max_file or total + len(data) > max_total:
            continue
        info = tarfile.TarInfo(rel)
        info.size = len(data)
        info.mode = 0o644
        import io
        tar.addfile(info, io.BytesIO(data))
        total += len(data)
        count += 1
"""


async def _docker(*args: str, stdin: bytes | None = None) -> tuple[int, bytes, bytes]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as e:
        raise SandboxError(f"docker CLI unavailable: {e}") from e
    out, err = await proc.communicate(stdin)
    return proc.returncode if proc.returncode is not None else -1, out, err


async def _drain_tail(stream: asyncio.StreamReader, limit: int = STDERR_TAIL_BYTES) -> bytes:
    """Read a stream to EOF, keeping only the last `limit` bytes."""
    tail = b""
    while chunk := await stream.read(65536):
        tail = (tail + chunk)[-limit:]
    return tail


def _kill_quietly(proc: asyncio.subprocess.Process) -> None:
    try:
        proc.kill()
    except ProcessLookupError:
        pass


def _check_abs(path: str) -> None:
    if not path.startswith("/"):
        raise ValueError(f"path must be absolute: {path!r}")
    if ".." in path.split("/"):
        raise ValueError(f"path must not contain '..': {path!r}")


class DockerSandbox:
    def __init__(self, container_id: str) -> None:
        self.id = container_id
        self.last_exit_code: int | None = None
        self.last_stderr = ""
        self._closed = False

    async def _ensure_running(self) -> None:
        code, out, _ = await _docker("inspect", "-f", "{{.State.Running}}", self.id)
        if code != 0 or out.strip() != b"true":
            raise SandboxError(f"container {self.id[:12]} is gone")

    async def write_files(self, files: Mapping[str, bytes]) -> None:
        for path in files:
            _check_abs(path)
        buf = io.BytesIO()
        now = int(time.time())
        with tarfile.open(fileobj=buf, mode="w") as tar:
            # Only file entries: GNU tar creates missing parents owned by the extracting user and leaves
            # existing ones (e.g. root-owned /home) alone, so no explicit directory entries.
            for path, data in files.items():
                info = tarfile.TarInfo(posixpath.normpath(path).lstrip("/"))
                info.uid, info.gid, info.uname, info.gname = AGENT_UID, AGENT_GID, "agent", "agent"
                info.size, info.mode, info.mtime = len(data), 0o644, now
                tar.addfile(info, io.BytesIO(data))
        await self._ensure_running()
        code, _, err = await _docker(
            "exec", "-i", "--user", "agent", self.id, "tar", "-x", "-C", "/", stdin=buf.getvalue()
        )
        if code != 0:
            raise SandboxError(f"writing files failed: {err.decode(errors='replace').strip()}")

    async def exec_lines(
        self, argv: Sequence[str], *, env: Mapping[str, str], cwd: str, timeout_s: float
    ) -> AsyncIterator[str]:
        await self._ensure_running()
        token = uuid.uuid4().hex
        # Run under a shell that records its PID so a timeout can kill the whole process group.
        wrapper = f'echo $$ > /tmp/.exec-{token}; exec "$@"'
        args = ["exec", "--user", "agent", "-w", cwd]
        for k, v in env.items():
            args += ["-e", f"{k}={v}"]
        args += [self.id, "setsid", "-w", "sh", "-c", wrapper, "sh", *argv]
        proc = await asyncio.create_subprocess_exec(
            "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=_READ_LIMIT
        )
        assert proc.stdout is not None and proc.stderr is not None
        self.last_exit_code = None
        self.last_stderr = ""
        stderr_task = asyncio.create_task(_drain_tail(proc.stderr))
        deadline = asyncio.get_running_loop().time() + timeout_s
        try:
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError
                raw = await asyncio.wait_for(proc.stdout.readline(), remaining)
                if not raw:
                    break
                yield raw.decode(errors="replace").rstrip("\n")
            await asyncio.wait_for(proc.wait(), max(deadline - asyncio.get_running_loop().time(), 0.001))
        except TimeoutError:
            await self._kill(token)
            _kill_quietly(proc)
            await proc.wait()
            self.last_exit_code = None
            self.last_stderr = (await stderr_task).decode(errors="replace")
            raise SandboxTimeout(f"command timed out after {timeout_s}s") from None
        except BaseException:
            # consumer stopped early or was cancelled
            if proc.returncode is None:
                await asyncio.shield(self._kill(token))
                _kill_quietly(proc)
            stderr_task.cancel()
            raise
        self.last_stderr = (await stderr_task).decode(errors="replace")
        self.last_exit_code = proc.returncode
        if proc.returncode == 255 and "No such container" in self.last_stderr:
            raise SandboxError(f"container {self.id[:12]} is gone")

    async def _kill(self, token: str) -> None:
        pidfile = f"/tmp/.exec-{token}"
        script = f"pid=$(cat {pidfile} 2>/dev/null) && kill -KILL -$pid 2>/dev/null; rm -f {pidfile}"
        await _docker("exec", "--user", "agent", self.id, "sh", "-c", script)

    async def collect_files(
        self,
        root: str,
        *,
        max_files: int = 50,
        max_file_bytes: int = 5_000_000,
        max_total_bytes: int = 20_000_000,
    ) -> dict[str, bytes]:
        _check_abs(root)
        await self._ensure_running()
        # The caps are enforced in the container; the host only reads a bounded stream.
        budget = max_total_bytes + max_files * 2048 + 65536
        proc = await asyncio.create_subprocess_exec(
            "docker", "exec", "--user", "agent", self.id, "python3", "-c", _COLLECT_SCRIPT, root,
            str(max_files), str(max_file_bytes), str(max_total_bytes),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        assert proc.stdout is not None and proc.stderr is not None
        stderr_task = asyncio.create_task(_drain_tail(proc.stderr))
        chunks: list[bytes] = []
        size = 0
        while chunk := await proc.stdout.read(65536):
            size += len(chunk)
            if size > budget:
                _kill_quietly(proc)
                await proc.wait()
                raise SandboxError("collect_files output exceeded its budget")
            chunks.append(chunk)
        code = await proc.wait()
        err = await stderr_task
        out = b"".join(chunks)
        if code != 0 and not out:
            raise SandboxError(f"collecting files failed: {err.decode(errors='replace').strip()}")
        result: dict[str, bytes] = {}
        total = 0
        with tarfile.open(fileobj=io.BytesIO(out), mode="r:") as tar:
            for member in tar:
                if not member.isreg() or member.size > max_file_bytes:
                    continue
                name = posixpath.normpath(member.name)
                if name.startswith(("/", "..")):
                    continue
                if len(result) >= max_files or total + member.size > max_total_bytes:
                    break
                f = tar.extractfile(member)
                if f is None:
                    continue
                result[name] = f.read()
                total += member.size
        return result

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        code, _, err = await _docker("rm", "-f", self.id)
        if code != 0 and b"No such container" not in err:
            raise SandboxError(f"docker rm failed: {err.decode(errors='replace').strip()}")


class DockerSandboxProvider:
    def __init__(self, image: str, network: str) -> None:
        self.image = image
        self.network = network

    async def create(self) -> DockerSandbox:
        code, out, err = await _docker(
            "run", "-d", "--rm", "--network", self.network, "--user", "agent",
            "--memory", "4g", "--cpus", "2", "--pids-limit", "512",
            self.image, "sleep", "infinity",
        )  # fmt: skip
        if code != 0:
            raise SandboxError(f"docker run failed: {err.decode(errors='replace').strip()}")
        return DockerSandbox(out.decode().strip())
