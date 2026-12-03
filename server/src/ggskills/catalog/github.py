import asyncio
import os
import subprocess
import tarfile
import tempfile
import time
import zlib
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

import httpx
import yaml

API = "https://api.github.com"
MAX_TARBALL_BYTES = 200 * 1024 * 1024
MAX_FOLDER_BYTES = 2 * 1024 * 1024
MAX_WAIT_S = 120.0
SEARCH_PAGE = 100
SEARCH_CAP = 1000  # GitHub returns at most this many results per search
MAX_CODE_SIZE = 400_000  # code search only indexes files under 384 KB
CODE_SEARCH_GAP_S = 6.5  # 10 code searches a minute
REPO_SEARCH_GAP_S = 2.1  # 30 searches a minute


@dataclass(frozen=True)
class RepoInfo:
    repo: str
    license: str | None
    stars: int
    pushed_at: datetime | None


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


def source_url(repo: str, path: str, ref: str | None = None) -> str:
    """The skill's folder on GitHub, at `ref` (a commit) or the default branch."""
    url = f"https://github.com/{repo}/tree/{ref or 'HEAD'}"
    return f"{url}/{path}" if path else url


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
    def __init__(self, path: Path, repo: str = ""):
        self.path = path
        self.repo_name = repo.rsplit("/", 1)[-1]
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
                rel = member.name[len(self.prefix) :]
                if not _safe_rel(rel):
                    continue
                folder = str(PurePosixPath(rel).parent)
                folder = "" if folder == "." else folder
                name = front_matter(f.read().decode("utf-8", errors="replace")).get("name")
                if not isinstance(name, str) or not name.strip():
                    name = PurePosixPath(folder).name or self.repo_name
                if name:
                    self.names.setdefault(name.strip(), []).append(folder)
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
        self._last_search: dict[str, float] = {}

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

    async def repo_info(self, repo: str) -> RepoInfo | None:
        resp = await self._get(f"/repos/{repo}")
        if resp.status_code in (404, 451):
            return None
        resp.raise_for_status()
        data = resp.json()
        spdx = (data.get("license") or {}).get("spdx_id")
        pushed = data.get("pushed_at")
        return RepoInfo(
            repo=data.get("full_name") or repo,
            license=None if not spdx or spdx == "NOASSERTION" else spdx,
            stars=int(data.get("stargazers_count") or 0),
            pushed_at=datetime.fromisoformat(pushed.replace("Z", "+00:00")) if pushed else None,
        )

    async def repo_license(self, repo: str) -> str | None:
        info = await self.repo_info(repo)
        return info.license if info else None

    async def _search(self, kind: str, q: str, page: int) -> dict:
        """One page of GitHub search, paced under its per-minute limit; empty on a query GitHub rejects."""
        gap = CODE_SEARCH_GAP_S if kind == "code" else REPO_SEARCH_GAP_S
        wait = self._last_search.get(kind, 0.0) + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_search[kind] = time.monotonic()
        resp = await self._get(f"/search/{kind}", q=q, per_page=SEARCH_PAGE, page=page)
        if resp.status_code == 422:
            return {}
        resp.raise_for_status()
        return resp.json()

    async def search_repos_with_code(self, q: str, lo: int = 0, hi: int = MAX_CODE_SIZE) -> AsyncIterator[str]:
        """Repos with a file matching `q`, past the 1,000-results cap by splitting the search on file size."""
        query = f"{q} size:{lo}..{hi}"
        first = await self._search("code", query, 1)
        total = int(first.get("total_count") or 0)
        if total > SEARCH_CAP and hi > lo:
            mid = (lo + hi) // 2
            async for repo in self.search_repos_with_code(q, lo, mid):
                yield repo
            async for repo in self.search_repos_with_code(q, mid + 1, hi):
                yield repo
            return
        page, data = 1, first
        while True:
            items = data.get("items") or []
            for item in items:
                name = (item.get("repository") or {}).get("full_name")
                if name:
                    yield name
            if len(items) < SEARCH_PAGE or page * SEARCH_PAGE >= min(total, SEARCH_CAP):
                return
            page += 1
            data = await self._search("code", query, page)

    async def search_repos(self, q: str) -> AsyncIterator[str]:
        page = 1
        while True:
            data = await self._search("repositories", q, page)
            items = data.get("items") or []
            for item in items:
                if item.get("full_name"):
                    yield item["full_name"]
            total = int(data.get("total_count") or 0)
            if len(items) < SEARCH_PAGE or page * SEARCH_PAGE >= min(total, SEARCH_CAP):
                return
            page += 1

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
            return await asyncio.to_thread(_Tarball, dest, repo)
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

    async def skill_folders(self, repo: str) -> dict[str, str] | None:
        """Every skill in the repo's default branch, name -> shallowest folder; None if the repo can't be had."""
        tb = await self._tarball(repo)
        if tb is None:
            return None
        return {name: folders[0] for name, folders in tb.names.items()}

    def forget(self, repo: str) -> None:
        """Drop the repo's cached tarball from disk."""
        tb = self._tarballs.pop(repo, None)
        self._locks.pop(repo, None)
        if tb is not None:
            tb.path.unlink(missing_ok=True)

    async def fetch_folder(self, repo: str, path: str, sha: str = "") -> dict[str, bytes]:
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


__all__ = ["GitHub", "RepoInfo", "front_matter", "get_token", "source_url"]
