import asyncio
import io
import subprocess
import tarfile

import httpx
import pytest

from ggskills.catalog import github as gh_mod
from ggskills.catalog.github import API, MAX_FOLDER_BYTES, GitHub, get_token

SKILL_MD = b"---\nname: demo\ndescription: d\n---\nbody"


def make_tar(members: dict[str, bytes], prefix: str = "o-r-abc123") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(f"{prefix}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def client_for(handler) -> GitHub:
    gh = GitHub("fake-token")
    gh._client = httpx.AsyncClient(base_url=API, transport=httpx.MockTransport(handler), follow_redirects=True)
    return gh


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    recorded: list[float] = []

    async def fake_sleep(s: float) -> None:
        recorded.append(s)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return recorded


async def test_index_and_extract_folder():
    data = make_tar(
        {
            "skills/demo/SKILL.md": SKILL_MD,
            "skills/demo/LICENSE.txt": b"x",
            "skills/demo/sub/a.txt": b"a",
            "skills/other/SKILL.md": b"---\nname: other\n---\n",
            "README.md": b"r",
        }
    )
    gh = client_for(lambda req: httpx.Response(200, content=data))
    assert await gh.skill_folder_path("o/r", "demo") == "skills/demo"
    assert await gh.skill_folder_path("o/r", "nope") is None
    files = await gh.fetch_folder("o/r", "skills/demo", "sha")
    assert set(files) == {"SKILL.md", "LICENSE.txt", "sub/a.txt"}
    await gh.aclose()


async def test_extract_rejects_unsafe_paths():
    data = make_tar(
        {
            "skills/x/SKILL.md": SKILL_MD,
            "skills/x/../../y": b"evil",
            "skills/x//double": b"evil",
            "skills/x/./dot": b"evil",
            "skills/x/ok.txt": b"ok",
        }
    )
    gh = client_for(lambda req: httpx.Response(200, content=data))
    files = await gh.fetch_folder("o/r", "skills/x", "sha")
    assert set(files) == {"SKILL.md", "ok.txt"}
    await gh.aclose()


async def test_extract_refuses_oversized_folder():
    data = make_tar({"s/SKILL.md": SKILL_MD, "s/big.bin": b"0" * (MAX_FOLDER_BYTES + 1)})
    gh = client_for(lambda req: httpx.Response(200, content=data))
    with pytest.raises(ValueError):
        await gh.fetch_folder("o/r", "s", "sha")
    await gh.aclose()


async def test_corrupt_tarball_is_none_and_cached():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=make_tar({"s/SKILL.md": SKILL_MD})[:40])

    gh = client_for(handler)
    assert await gh.skill_folder_path("o/r", "demo") is None
    assert await gh.skill_folder_path("o/r", "demo") is None
    assert calls == 1
    await gh.aclose()


async def test_download_http_errors_become_none(sleeps):
    gh = client_for(lambda req: httpx.Response(502))
    assert await gh.skill_folder_path("o/r", "demo") is None
    gh2 = client_for(lambda req: httpx.Response(403, headers={"Retry-After": "3"}))
    assert await gh2.skill_folder_path("o/r", "demo") is None
    assert sleeps == [3.0]

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    assert await client_for(boom).skill_folder_path("o/r", "demo") is None


async def test_retry_after_honoured_once(sleeps):
    responses = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(200, json={"license": {"spdx_id": "MIT"}}),
    ]
    gh = client_for(lambda req: responses.pop(0))
    assert await gh.repo_license("o/r") == "MIT"
    assert sleeps == [7.0]


async def test_second_403_raises(sleeps):
    gh = client_for(lambda req: httpx.Response(403, headers={"Retry-After": "1"}))
    with pytest.raises(httpx.HTTPStatusError):
        await gh.repo_license("o/r")
    assert sleeps == [1.0]


async def test_repo_license_noassertion_and_commit():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/commits"):
            assert req.url.params["path"] == "skills/x" and req.url.params["per_page"] == "1"
            return httpx.Response(200, json=[{"sha": "deadbeef"}])
        return httpx.Response(200, json={"license": {"spdx_id": "NOASSERTION"}})

    gh = client_for(handler)
    assert await gh.repo_license("o/r") is None
    assert await gh.latest_commit_for_path("o/r", "skills/x") == "deadbeef"


def test_get_token_env_then_gh(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "from-env")
    assert get_token() == "from-env"
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setattr(
        gh_mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="from-gh\n", stderr="")
    )
    assert get_token() == "from-gh"

    def missing(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(gh_mod.subprocess, "run", missing)
    assert get_token() is None
