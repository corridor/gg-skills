import httpx
import pytest
from sqlalchemy import select

from ggskills.catalog.corpus import CorpusSkill
from ggskills.catalog.importer import import_skills
from ggskills.db.models import Skill, SkillFile, SkillVersion

pytestmark = pytest.mark.docker


class FakeGitHub:
    def __init__(self, repo_license: str | None, files: dict[str, bytes] | None = None):
        self._license = repo_license
        self._files = files or {"SKILL.md": b"---\nname: demo\n---\nhi"}

    async def repo_license(self, repo: str) -> str | None:
        return self._license

    async def skill_folder_path(self, repo: str, skill_name: str) -> str | None:
        return "skills/demo" if repo != "gone/repo" else None

    async def latest_commit_for_path(self, repo: str, path: str) -> str:
        return "abc123"

    async def fetch_folder(self, repo: str, path: str, sha: str) -> dict[str, bytes]:
        return self._files


async def test_import_skips_closed_licenses(db_session):
    corpus = [CorpusSkill("o/r", "demo", 10, "skills/o__r/demo/SKILL.md")]
    report = await import_skills(db_session, FakeGitHub(None), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert report.excluded_license == 1
    assert report.listed_candidates == 0
    assert (await db_session.scalars(select(Skill))).all() == []


async def test_import_stores_open_skill_and_counts_missing(db_session):
    corpus = [
        CorpusSkill("o/r", "demo", 10, "x"),
        CorpusSkill("gone/repo", "demo", 5, "y"),
    ]
    report = await import_skills(db_session, FakeGitHub("MIT"), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert (report.listed_candidates, report.missing_repo) == (1, 1)
    skill = (await db_session.scalars(select(Skill))).one()
    assert (skill.status, skill.license, skill.path) == ("candidate", "MIT", "skills/demo")


class ConfigurableGitHub(FakeGitHub):
    def __init__(self, repo_license, files=None, sha="abc123", fail_repos=()):
        super().__init__(repo_license, files)
        self.sha = sha
        self.fail_repos = set(fail_repos)

    async def latest_commit_for_path(self, repo, path):
        if repo in self.fail_repos:
            raise httpx.ConnectError("down")
        return self.sha


async def test_skill_license_file_wins_over_repo(db_session):
    files = {"SKILL.md": b"---\nname: demo\n---\n", "LICENSE.txt": b"Apache License\nVersion 2.0, January 2004"}
    corpus = [CorpusSkill("o/r", "demo", 1, "x")]
    report = await import_skills(db_session, ConfigurableGitHub(None, files), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert report.listed_candidates == 1
    assert (await db_session.scalars(select(Skill))).one().license == "Apache-2.0"
    files["LICENSE.txt"] = b"All rights reserved"
    report = await import_skills(db_session, ConfigurableGitHub("MIT", files), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert report.excluded_license == 1


async def test_reimport_idempotent_and_new_version(db_session):
    corpus = [CorpusSkill("o/r", "demo", 10, "x")]
    for _ in range(2):
        await import_skills(db_session, ConfigurableGitHub("MIT"), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert len((await db_session.scalars(select(Skill))).all()) == 1
    assert len((await db_session.scalars(select(SkillVersion))).all()) == 1
    assert len((await db_session.scalars(select(SkillFile))).all()) == 1
    await import_skills(db_session, ConfigurableGitHub("MIT", sha="def456"), corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    versions = (await db_session.scalars(select(SkillVersion))).all()
    assert sorted(v.commit_sha for v in versions) == ["abc123", "def456"]
    assert all(v.status == "pending" for v in versions)


async def test_http_error_isolated_per_skill(db_session):
    corpus = [CorpusSkill("bad/repo", "demo", 5, "y"), CorpusSkill("o/r", "demo", 10, "x")]
    gh = ConfigurableGitHub("MIT", fail_repos={"bad/repo"})
    report = await import_skills(db_session, gh, corpus, categorize=None)  # ty: ignore[invalid-argument-type]
    assert (report.listed_candidates, report.missing_repo) == (1, 1)


async def test_categorize_only_for_new_skills(db_session):
    from ggskills.catalog.categorize import SkillMeta

    calls: list[str] = []
    tasks = [
        "Build a landing page for a coffee shop",
        "Create a responsive pricing table",
        "Make a dark mode toggle now",
    ]

    async def fake(name: str, description: str):
        calls.append(name)
        return SkillMeta(category="Frontend", example_tasks=tasks)

    corpus = [CorpusSkill("o/r", "demo", 10, "x")]
    for _ in range(2):
        await import_skills(db_session, ConfigurableGitHub("MIT"), corpus, categorize=fake)  # ty: ignore[invalid-argument-type]
    assert calls == ["demo"]
    skill = (await db_session.scalars(select(Skill))).one()
    assert (skill.category, skill.example_tasks) == ("Frontend", tasks)


TASKS3 = ["Build a landing page for a coffee shop", "Create a responsive pricing table", "Make a dark mode toggle now"]


async def test_categorize_exception_isolated(db_session):
    async def boom(name: str, description: str):
        raise RuntimeError("nope")

    corpus = [CorpusSkill("o/r", "demo", 10, "x")]
    report = await import_skills(db_session, ConfigurableGitHub("MIT"), corpus, categorize=boom)  # ty: ignore[invalid-argument-type]
    assert report.listed_candidates == 1
    skill = (await db_session.scalars(select(Skill))).one()
    assert (skill.category, skill.example_tasks) == (None, [])


async def test_backfill_categories(db_session):
    from ggskills.catalog.categorize import SkillMeta
    from ggskills.catalog.importer import backfill_categories

    files = {"SKILL.md": b"---\nname: demo\ndescription: Makes pretty UIs\n---\nhi"}
    await import_skills(
        db_session,
        ConfigurableGitHub("MIT", files),  # ty: ignore[invalid-argument-type]
        [CorpusSkill("o/r", "demo", 10, "x")],
        categorize=None,
    )
    seen: list[tuple[str, str]] = []

    async def fake(name: str, description: str):
        seen.append((name, description))
        return SkillMeta(category="Design", example_tasks=TASKS3)

    assert await backfill_categories(db_session, fake) == 1
    assert seen == [("demo", "Makes pretty UIs")]
    skill = (await db_session.scalars(select(Skill))).one()
    assert (skill.category, skill.example_tasks) == ("Design", TASKS3)
    assert await backfill_categories(db_session, fake) == 0  # already categorised
    assert await backfill_categories(db_session, fake, all_skills=True) == 1
