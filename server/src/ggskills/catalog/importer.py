import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.catalog.categorize import SkillMeta
from ggskills.catalog.corpus import CorpusSkill
from ggskills.catalog.github import GitHub, front_matter
from ggskills.catalog.licenses import effective_license, is_open
from ggskills.catalog.runnable import flags
from ggskills.db.models import Skill, SkillFile, SkillVersion

# categorize(name, description) -> SkillMeta | None; called only for newly created skills
Categorize = Callable[[str, str], Awaitable[SkillMeta | None]]


logger = logging.getLogger(__name__)


async def _safe_categorize(categorize: Categorize, name: str, description: str) -> SkillMeta | None:
    try:
        return await categorize(name, description)
    except Exception as exc:  # one bad call must not abort a long import
        logger.warning("categorize failed for %s: %s", name, type(exc).__name__)
        return None


@dataclass
class ImportReport:
    listed_candidates: int = 0
    excluded_license: int = 0
    missing_repo: int = 0


async def import_skills(
    session: AsyncSession, gh: GitHub, corpus: list[CorpusSkill], *, categorize: Categorize | None
) -> ImportReport:
    report = ImportReport()
    repo_licenses: dict[str, str | None] = {}
    for item in corpus:
        repo = item.source
        folder = await gh.skill_folder_path(repo, item.name)
        if folder is None:
            report.missing_repo += 1
            continue
        try:
            sha = await gh.latest_commit_for_path(repo, folder)
            files = await gh.fetch_folder(repo, folder, sha)
            if repo not in repo_licenses:
                repo_licenses[repo] = await gh.repo_license(repo)
        except ValueError, LookupError, httpx.HTTPError:
            report.missing_repo += 1
            continue
        if "SKILL.md" not in files:
            report.missing_repo += 1
            continue
        spdx = effective_license(files, repo_licenses[repo])
        if spdx is None or not is_open(spdx):
            report.excluded_license += 1
            continue

        skill_md = files["SKILL.md"].decode("utf-8", errors="replace")
        description = str(front_matter(skill_md).get("description") or "")
        skill = await session.scalar(select(Skill).where(Skill.repo == repo, Skill.name == item.name))
        if skill is None:
            skill = Skill(repo=repo, name=item.name)
            session.add(skill)
            if categorize:
                meta = await _safe_categorize(categorize, item.name, description)
                if meta:
                    skill.category = meta.category
                    skill.example_tasks = meta.example_tasks
        skill.path = folder
        skill.license = spdx
        skill.description = description
        skill.installs = item.installs
        skill.flags = flags(skill_md, files)
        await session.flush()

        if (
            await session.scalar(
                select(SkillVersion.id).where(SkillVersion.skill_id == skill.id, SkillVersion.commit_sha == sha)
            )
            is None
        ):
            version = SkillVersion(skill_id=skill.id, commit_sha=sha, status="pending")
            session.add(version)
            await session.flush()
            session.add_all(SkillFile(version_id=version.id, path=p, content=c) for p, c in files.items())
        report.listed_candidates += 1
        await session.commit()  # keep progress if a later skill fails
    await session.flush()
    return report


async def backfill_categories(session: AsyncSession, categorize: Categorize, *, all_skills: bool = False) -> int:
    """Fill category/example_tasks for skills lacking a category (or every skill). Returns skills updated."""
    query = select(Skill).order_by(Skill.repo, Skill.name)
    if not all_skills:
        query = query.where(Skill.category.is_(None))
    updated = 0
    for skill in (await session.scalars(query)).all():
        description = skill.description
        newest = await session.scalar(
            select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.created_at.desc())
        )
        if newest is not None:
            md = await session.scalar(
                select(SkillFile.content).where(SkillFile.version_id == newest.id, SkillFile.path == "SKILL.md")
            )
            if md is not None:
                description = str(front_matter(md.decode("utf-8", errors="replace")).get("description") or description)
        meta = await _safe_categorize(categorize, skill.name, description)
        if meta:
            skill.category = meta.category
            skill.example_tasks = meta.example_tasks
            updated += 1
        await session.commit()
    return updated
