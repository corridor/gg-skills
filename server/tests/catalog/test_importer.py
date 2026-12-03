from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from ggskills.catalog.github import RepoInfo
from ggskills.catalog.importer import import_repo
from ggskills.catalog.store import load_files
from ggskills.db.models import Skill, SkillFile, SkillVersion

pytestmark = pytest.mark.docker

PUSHED = datetime(2026, 1, 1, tzinfo=UTC)


class FakeGitHub:
    def __init__(self, repo_license="MIT", files=None, sha="abc123", pushed=PUSHED, fail_commits=False):
        self.license = repo_license
        self.files = files or {"SKILL.md": b"---\nname: demo\n---\nhi"}
        self.sha = sha
        self.pushed = pushed
        self.fail_commits = fail_commits

    async def repo_info(self, repo):
        if repo == "gone/repo":
            return None
        return RepoInfo(repo=repo, license=self.license, stars=42, pushed_at=self.pushed)

    async def skill_folders(self, repo):
        return {"demo": "skills/demo"}

    async def fetch_folder(self, repo, path, sha=""):
        return self.files

    async def latest_commit_for_path(self, repo, path):
        if self.fail_commits:
            raise httpx.ConnectError("down")
        return self.sha

    def forget(self, repo):
        pass


async def _import(db_session, gh, repo="o/r", **kw):
    return await import_repo(db_session, gh, repo, categorize=None, **kw)


async def test_closed_license_skipped_and_missing_repo_counted(db_session):
    report = await _import(db_session, FakeGitHub(None))
    assert report.excluded_license == 1
    assert (await db_session.scalars(select(Skill))).all() == []
    assert (await _import(db_session, FakeGitHub(), "gone/repo")).missing_repo == 1


async def test_clean_skill_goes_live_and_flagged_waits(db_session):
    report = await _import(db_session, FakeGitHub())
    assert (report.live, report.flagged) == (1, 0)
    skill = (await db_session.scalars(select(Skill))).one()
    assert (skill.status, skill.license, skill.path, skill.stars) == ("listed", "MIT", "skills/demo", 42)

    flagged = {"SKILL.md": b"---\nname: demo\n---\nSet OPENAI_API_KEY first"}
    report = await _import(db_session, FakeGitHub(files=flagged, sha="def456", pushed=None))
    assert report.flagged == 1
    statuses = {v.commit_sha: v.status for v in (await db_session.scalars(select(SkillVersion))).all()}
    assert statuses == {"abc123": "live", "def456": "pending"}


async def test_unchanged_repo_and_folder_make_no_new_version(db_session):
    await _import(db_session, FakeGitHub())
    assert (await _import(db_session, FakeGitHub(sha="zzz"))).unchanged_repos == 1
    report = await _import(db_session, FakeGitHub(sha="zzz"), force=True)
    assert (report.unchanged, report.new_versions) == (1, 0)
    assert len((await db_session.scalars(select(SkillVersion))).all()) == 1


async def test_new_version_retires_old_and_files_are_shared(db_session):
    files = {"SKILL.md": b"---\nname: demo\n---\nhi", "ref.md": b"same"}
    await _import(db_session, FakeGitHub(files=files))
    changed = {**files, "SKILL.md": b"---\nname: demo\n---\nhello"}
    await _import(db_session, FakeGitHub(files=changed, sha="def456"), force=True)
    versions = {v.commit_sha: v for v in (await db_session.scalars(select(SkillVersion))).all()}
    assert (versions["abc123"].status, versions["def456"].status) == ("retired", "live")
    rows = (await db_session.execute(select(SkillFile.blob_sha256))).scalars().all()
    assert len(rows) == 4 and len(set(rows)) == 3  # ref.md stored once
    assert await load_files(db_session, versions["def456"].id) == changed


async def test_commit_lookup_failure_isolated(db_session):
    report = await _import(db_session, FakeGitHub(fail_commits=True))
    assert (report.missing_repo, report.new_versions) == (1, 0)


async def test_skill_license_file_wins_over_repo(db_session):
    files = {"SKILL.md": b"---\nname: demo\n---\n", "LICENSE.txt": b"Apache License\nVersion 2.0, January 2004"}
    await _import(db_session, FakeGitHub(None, files))
    assert (await db_session.scalars(select(Skill))).one().license == "Apache-2.0"


async def test_categorize_only_for_new_skills(db_session):
    from ggskills.catalog.categorize import SkillMeta

    calls: list[str] = []
    tasks = ["Build a landing page for a bakery", "Create a responsive pricing table", "Make a dark mode toggle now"]

    async def fake(name: str, description: str):
        calls.append(name)
        return SkillMeta(category="Frontend", example_tasks=tasks)

    for _ in range(2):
        await import_repo(db_session, FakeGitHub(), "o/r", categorize=fake, force=True)  # ty: ignore[invalid-argument-type]
    assert calls == ["demo"]
    assert (await db_session.scalars(select(Skill))).one().category == "Frontend"


async def test_backfill_categories(db_session):
    from ggskills.catalog.categorize import SkillMeta
    from ggskills.catalog.importer import backfill_categories

    files = {"SKILL.md": b"---\nname: demo\ndescription: Makes pretty UIs\n---\nhi"}
    await _import(db_session, FakeGitHub(files=files))
    seen: list[tuple[str, str]] = []

    async def fake(name: str, description: str):
        seen.append((name, description))
        return SkillMeta(
            category="Design",
            example_tasks=[
                "Build a landing page for a bakery",
                "Create a responsive pricing table",
                "Make a dark mode toggle now",
            ],
        )

    assert await backfill_categories(db_session, fake) == 1
    assert seen == [("demo", "Makes pretty UIs")]
    assert await backfill_categories(db_session, fake) == 0
