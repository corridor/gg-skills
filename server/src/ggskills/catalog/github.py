import asyncio
import os
import subprocess
import tarfile
import tempfile
import time
import zlib
from pathlib import Path, PurePosixPath

import httpx
import yaml

API = "https://api.github.com"
MAX_TARBALL_BYTES = 200 * 1024 * 1024
MAX_FOLDER_BYTES = 2 * 1024 * 1024
MAX_WAIT_S = 120.0


def get_token() -> str | None:
    """GH_TOKEN, else `gh auth token`. Never log the value."""
    token = os.environ.get("GH_TOKEN")
    if token:
        return token
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15, check=True)
    except OSError, subprocess.SubprocessError:
        return None
    return out.stdout.strip() or None


def front_matter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _safe_rel(rel: str) -> bool:
    """A relative archive path with no absolute prefix, empty components, or `..`/`.` segments."""
    return bool(rel) and not rel.startswith("/") and all(part not in ("", ".", "..") for part in rel.split("/"))


class _Tarball:
    def __init__(self, path: Path):
        self.path = path
        self.names: dict[str, list[str]] = {}  # skill name -> folder paths, shallowest first
        self.prefix = ""
        self._index()

    def _index(self) -> None:
        with tarfile.open(self.path, "r:gz") as tar:
            for member in tar:
                if self.prefix == "":
                    self.prefix = member.name.split("/", 1)[0] + "/"
                if not member.isfile() or PurePosixPath(member.name).name != "SKILL.md":
                    continue
                f = tar.extractfile(member)
                if f is None or member.size > MAX_FOLDER_BYTES:
                    continue
                name = front_matter(f.read().decode("utf-8", errors="replace")).get("name")
                if isinstance(name, str):
                    rel = member.name[len(self.prefix) :]
                    if not _safe_rel(rel):
                        continue
                    folder = str(PurePosixPath(rel).parent)
                    self.names.setdefault(name, []).append("" if folder == "." else folder)
        for folders in self.names.values():
            folders.sort(key=lambda p: (p.count("/"), p))


class GitHub:
    def __init__(self, token: str | None):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "ggskills-catalog"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.AsyncClient(base_url=API, headers=headers, follow_redirects=True, timeout=60)
        self._tmp = tempfile.TemporaryDirectory(prefix="ggskills-gh-")
        self._tarballs: dict[str, _Tarball | None] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def aclose(self) -> None:
        await self._client.aclose()
        self._tmp.cleanup()

    async def _get(self, url: str, **params: str | int) -> httpx.Response:
        for attempt in (0, 1):
            resp = await self._client.get(url, params=params or None)
            if resp.status_code in (403, 429) and attempt == 0:
                await asyncio.sleep(_retry_wait(resp))
                continue
            return resp
        raise AssertionError("unreachable")

    async def repo_license(self, repo: str) -> str | None:
        resp = await self._get(f"/repos/{repo}")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        spdx = (resp.json().get("license") or {}).get("spdx_id")
        return None if not spdx or spdx == "NOASSERTION" else spdx

    async def latest_commit_for_path(self, repo: str, path: str) -> str:
        resp = await self._get(f"/repos/{repo}/commits", path=path, per_page=1)
        resp.raise_for_status()
        commits = resp.json()
        if not commits:
            raise LookupError(f"no commits for {repo}:{path}")
        return commits[0]["sha"]

    async def _tarball(self, repo: str) -> _Tarball | None:
        lock = self._locks.setdefault(repo, asyncio.Lock())
        async with lock:
            if repo not in self._tarballs:
                self._tarballs[repo] = await self._download(repo)
            return self._tarballs[repo]

    async def _download(self, repo: str) -> _Tarball | None:
        """None when the repo can't be had (missing, blocked, too large, HTTP/network error, corrupt archive)."""
        dest = Path(self._tmp.name) / (repo.replace("/", "__") + ".tar.gz")
        try:
            if not await self._stream_to(repo, dest):
                return None
            return await asyncio.to_thread(_Tarball, dest)
        except httpx.HTTPError, tarfile.TarError, EOFError, zlib.error, OSError:
            dest.unlink(missing_ok=True)
            return None

    async def _stream_to(self, repo: str, dest: Path) -> bool:
        for attempt in (0, 1):
            async with self._client.stream("GET", f"/repos/{repo}/tarball") as resp:
                if resp.status_code in (403, 429) and attempt == 0:
                    wait = _retry_wait(resp)
                else:
                    if resp.status_code in (404, 409, 451):
                        return False
                    resp.raise_for_status()
                    size = 0
                    with dest.open("wb") as out:
                        async for chunk in resp.aiter_bytes(1 << 16):
                            size += len(chunk)
                            if size > MAX_TARBALL_BYTES:
                                break
                            out.write(chunk)
                    if size > MAX_TARBALL_BYTES:
                        dest.unlink(missing_ok=True)
                        return False
                    return True
            await asyncio.sleep(wait)
        return False

    async def skill_folder_path(self, repo: str, skill_name: str) -> str | None:
        tb = await self._tarball(repo)
        if tb is None:
            return None
        folders = tb.names.get(skill_name)
        return folders[0] if folders else None

    async def fetch_folder(self, repo: str, path: str, sha: str) -> dict[str, bytes]:
        """Files of `path` from the cached default-branch tarball (no later commit touched the folder since `sha`)."""
        tb = await self._tarball(repo)
        if tb is None:
            raise LookupError(f"no tarball for {repo}")
        return await asyncio.to_thread(_extract, tb, path)


def _extract(tb: _Tarball, path: str) -> dict[str, bytes]:
    root = tb.prefix + (path + "/" if path else "")
    files: dict[str, bytes] = {}
    total = 0
    with tarfile.open(tb.path, "r:gz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.startswith(root):
                continue
            rel = member.name[len(root) :]
            if not _safe_rel(rel):
                continue
            total += member.size
            if total > MAX_FOLDER_BYTES:
                raise ValueError(f"skill folder {path} exceeds {MAX_FOLDER_BYTES} bytes")
            f = tar.extractfile(member)
            if f is not None:
                files[rel] = f.read()
    return files


def _retry_wait(resp: httpx.Response) -> float:
    retry_after = resp.headers.get("retry-after")
    if retry_after and retry_after.isdigit():
        return min(float(retry_after), MAX_WAIT_S)
    reset = resp.headers.get("x-ratelimit-reset")
    if reset and reset.isdigit():
        return min(max(float(reset) - time.time(), 1.0), MAX_WAIT_S)
    return 5.0


__all__ = ["GitHub", "front_matter", "get_token"]
