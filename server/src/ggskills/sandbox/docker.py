import asyncio
import io
import posixpath
import tarfile
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence

from ggskills.sandbox.base import SandboxError, SandboxTimeout

AGENT_UID = 1001
AGENT_GID = 1001
_READ_LIMIT = 16 * 1024 * 1024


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
        dirs: set[str] = set()
        with tarfile.open(fileobj=buf, mode="w") as tar:

            def own(info: tarfile.TarInfo) -> tarfile.TarInfo:
                info.uid, info.gid, info.uname, info.gname = AGENT_UID, AGENT_GID, "agent", "agent"
                return info

            for path, data in files.items():
                norm = posixpath.normpath(path)
                parents = []
                parent = posixpath.dirname(norm)
                while parent not in ("/", ""):
                    parents.append(parent)
                    parent = posixpath.dirname(parent)
                for d in reversed(parents):
                    if d not in dirs:
                        dirs.add(d)
                        info = own(tarfile.TarInfo(d.lstrip("/")))
                        info.type, info.mode = tarfile.DIRTYPE, 0o755
                        tar.addfile(info)
                info = own(tarfile.TarInfo(norm.lstrip("/")))
                info.size, info.mode = len(data), 0o644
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
        stderr_task = asyncio.create_task(proc.stderr.read())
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
        # Stream a tar of regular files only (find -type f never follows symlinks, and -P keeps tar from doing so).
        script = (
            f'cd "$1" && find . -type f -size -{max_file_bytes + 1}c -print0 | tar -c --null -T - --no-recursion -f -'
        )
        code, out, err = await _docker("exec", "--user", "agent", self.id, "sh", "-c", script, "sh", root)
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
