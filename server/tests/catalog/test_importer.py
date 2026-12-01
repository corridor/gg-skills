import pytest
from sqlalchemy import select

from ggskills.catalog.corpus import CorpusSkill
from ggskills.catalog.importer import import_skills
from ggskills.db.models import Skill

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
