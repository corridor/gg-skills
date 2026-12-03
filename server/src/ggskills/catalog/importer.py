import asyncio
import logging
from collections.abc import AsyncIterable, Awaitable, Callable, Iterable
from dataclasses import dataclass, fields
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ggskills.catalog.categorize import SkillMeta
from ggskills.catalog.github import GitHub, front_matter
from ggskills.catalog.licenses import effective_license, is_open
from ggskills.catalog.runnable import flags
from ggskills.catalog.store import folder_digest, load_files, save_files
from ggskills.db.models import Skill, SkillRepo, SkillVersion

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
    repos: int = 0
    unchanged_repos: int = 0
    missing_repo: int = 0
    new_versions: int = 0
    live: int = 0
    flagged: int = 0
    unchanged: int = 0
    excluded_license: int = 0

    def add(self, other: ImportReport) -> None:
        for f in fields(self):
            setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))


async def import_repo(
    session: AsyncSession, gh: GitHub, repo: str, *, categorize: Categorize | None, force: bool = False
) -> ImportReport:
    """Imports every skill in the repo's default branch. A changed skill folder becomes a new version, which goes
    live at once unless the runnable check flags it (then it waits for `catalog approve`). Skips a repo nobody has
    pushed to since its last scan, unless `force`."""
    report = ImportReport(repos=1)
    try:
        info = await gh.repo_info(repo)
    except httpx.HTTPError:
        info = None
    if info is None:
        report.missing_repo += 1
        return report
    repo = info.repo
    scanned = await session.get(SkillRepo, repo)
    if not force and scanned is not None and info.pushed_at is not None and scanned.pushed_at == info.pushed_at:
        report.unchanged_repos += 1
        return report
    try:
        folders = await gh.skill_folders(repo)
        if folders is None:
            report.missing_repo += 1
            return report
        for name, folder in sorted(folders.items()):
            await _import_skill(session, gh, report, repo, name, folder, info.license, info.stars, categorize)
            await session.commit()  # keep progress if a later skill fails
    finally:
        gh.forget(repo)
    if scanned is None:
        scanned = SkillRepo(repo=repo)
        session.add(scanned)
    scanned.pushed_at, scanned.stars, scanned.skills = info.pushed_at, info.stars, len(folders)
    scanned.scanned_at = datetime.now(UTC)
    await session.commit()
    return report


async def _import_skill(
    session: AsyncSession,
    gh: GitHub,
    report: ImportReport,
    repo: str,
    name: str,
    folder: str,
    repo_license: str | None,
    stars: int,
    categorize: Categorize | None,
) -> None:
    try:
        files = await gh.fetch_folder(repo, folder)
    except ValueError, LookupError:
        report.missing_repo += 1
        return
    if "SKILL.md" not in files:
        report.missing_repo += 1
        return
    spdx = effective_license(files, repo_license)
    if spdx is None or not is_open(spdx):
        report.excluded_license += 1
        return

    skill_md = files["SKILL.md"].decode("utf-8", errors="replace")
    description = str(front_matter(skill_md).get("description") or "")
    skill = await session.scalar(select(Skill).where(Skill.repo == repo, Skill.name == name))
    if skill is None:
        skill = Skill(repo=repo, name=name)
        session.add(skill)
        if categorize:
            meta = await _safe_categorize(categorize, name, description)
            if meta:
                skill.category = meta.category
                skill.example_tasks = meta.example_tasks
    skill.path = folder
    skill.license = spdx
    skill.description = description
    skill.stars = stars
    skill.flags = flags(skill_md, files)
    await session.flush()

    digest = folder_digest(files)
    newest = await session.scalar(
        select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.created_at.desc())
    )
    if newest is not None and newest.digest == digest:
        report.unchanged += 1
        return
    try:
        sha = await gh.latest_commit_for_path(repo, folder)
    except LookupError, httpx.HTTPError:
        report.missing_repo += 1
        return
    version = await session.scalar(
        select(SkillVersion).where(SkillVersion.skill_id == skill.id, SkillVersion.commit_sha == sha)
    )
    if version is not None:  # stored before versions had digests
        version.digest = digest
        report.unchanged += 1
        return
    version = SkillVersion(skill_id=skill.id, commit_sha=sha, digest=digest, status="pending")
    session.add(version)
    await session.flush()
    await save_files(session, version.id, files)
    report.new_versions += 1
    if skill.flags or skill.status == "rejected":
        report.flagged += 1
        return
    await go_live(session, skill, version)
    report.live += 1


async def go_live(session: AsyncSession, skill: Skill, version: SkillVersion) -> None:
    """List the skill with `version` live and its earlier live version retired."""
    for v in (await session.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill.id))).all():
        if v.status == "live" and v.id != version.id:
            v.status = "retired"
    version.status = "live"
    skill.status = "listed"
    await session.flush()


async def import_repos(
    sessionmaker: async_sessionmaker[AsyncSession],
    gh: GitHub,
    repos: AsyncIterable[str] | Iterable[str],
    *,
    categorize: Categorize | None,
    concurrency: int = 4,
    force: bool = False,
) -> ImportReport:
    """Imports repos as they arrive, a few at a time; one failing repo is logged and skipped."""
    total = ImportReport()
    gate = asyncio.Semaphore(concurrency)
    tasks: set[asyncio.Task[None]] = set()

    async def one(repo: str) -> None:
        try:
            async with sessionmaker() as session:
                total.add(await import_repo(session, gh, repo, categorize=categorize, force=force))
        except Exception:
            logger.exception("importing %s failed", repo)
        finally:
            gate.release()

    async def each() -> AsyncIterable[str]:
        if isinstance(repos, AsyncIterable):
            async for r in repos:
                yield r
        else:
            for r in repos:
                yield r

    async for repo in each():
        await gate.acquire()
        task = asyncio.create_task(one(repo))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    await asyncio.gather(*tasks)
    return total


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
            md = (await load_files(session, newest.id, "SKILL.md")).get("SKILL.md")
            if md is not None:
                description = str(front_matter(md.decode("utf-8", errors="replace")).get("description") or description)
        meta = await _safe_categorize(categorize, skill.name, description)
        if meta:
            skill.category = meta.category
            skill.example_tasks = meta.example_tasks
            updated += 1
        await session.commit()
    return updated
