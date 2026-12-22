"""Repo round problems: reading one from its folder, and keeping versions of it in the database."""

import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import RoundProblem

DIFFICULTIES = ("easy", "medium", "hard")
LANGUAGES = ("python", "typescript")
# what `interview` and `source` in problem.yaml can say (see RoundProblem), and which of it must be there
INTERVIEW = ("company", "round", "minutes", "reports", "url")
INTERVIEW_REQUIRED = ("company", "round", "minutes")
SOURCE = ("name", "url", "about", "license", "stars", "fix")
SOURCE_REQUIRED = ("name", "url", "license")
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".git", ".venv", ".mypy_cache", ".ruff_cache"}
SKIP_FILES = {".DS_Store"}
MAX_PATH_CHARS = 200
MAX_FILES = 300
MAX_TOTAL_BYTES = 2_000_000
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class ProblemError(ValueError):
    """A problem folder that can't be loaded, and why."""


@dataclass
class ProblemSpec:
    slug: str
    title: str
    difficulty: str
    language: str
    summary: str
    statement: str
    stages: list[dict[str, Any]]
    stage_tests: list[dict[str, str]]
    files: dict[str, str]
    tags: list[str] = field(default_factory=list)
    number: int | None = None
    interview: dict[str, Any] | None = None
    source: dict[str, Any] | None = None


def bad_path(path: str) -> bool:
    """Whether a file path from outside can't be a file in a round's repo: it must be relative, with plain parts."""
    if not path or len(path) > MAX_PATH_CHARS or "\\" in path or "\x00" in path or path.startswith("/"):
        return True
    parts = path.split("/")
    return any(part in ("", ".", "..") for part in parts) or posixpath.normpath(path) != path


def files_problem(files: Mapping[str, str]) -> str | None:
    """None if the files can be a round's working copy, else the error code saying why not."""
    if len(files) > MAX_FILES:
        return "too_many_files"
    if any(bad_path(path) for path in files):
        return "bad_path"
    if sum(len(path.encode()) + len(text.encode()) for path, text in files.items()) > MAX_TOTAL_BYTES:
        return "too_large"
    return None


def _read_tree(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or path.name in SKIP_FILES or not path.is_file():
            continue
        try:
            files[rel.as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as e:
            raise ProblemError(f"{rel} isn't UTF-8 text") from e
    return files


def _read_block(name: str, raw: Any, known: Sequence[str], required: Sequence[str]) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or any(not raw.get(key) for key in required):
        raise ProblemError(f"{name} needs {', '.join(required)}")
    if unknown := set(raw) - set(known):
        raise ProblemError(f"{name} has unknown keys: {', '.join(sorted(unknown))}")
    for key in ("url", "fix"):
        if raw.get(key) and not str(raw[key]).startswith("https://"):
            raise ProblemError(f"{name}.{key} must be an https link")
    for key in ("minutes", "reports", "stars"):
        if raw.get(key) and not isinstance(raw[key], int):
            raise ProblemError(f"{name}.{key} must be a whole number")
    return {key: raw[key] for key in known if raw.get(key)}


def _read_interview(raw: Any) -> dict[str, Any] | None:
    interview = _read_block("interview", raw, INTERVIEW, INTERVIEW_REQUIRED)
    if interview is not None and ("reports" in interview) != ("url" in interview):
        raise ProblemError("interview needs both reports and url, where candidates reported it, or neither")
    return interview


def _read_stage(n: int, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not raw.get("title") or not raw.get("body"):
        raise ProblemError(f"stage {n} needs a title and a body")
    if bool(raw.get("question")) != bool(raw.get("answer")):
        raise ProblemError(f"stage {n} needs both a question and an answer, or neither")
    stage: dict[str, Any] = {
        key: str(raw[key]).strip() for key in ("title", "body", "question", "answer") if raw.get(key)
    }
    if raw.get("skills"):
        stage["skills"] = [str(name) for name in raw["skills"]]
    return stage


def read_problem(folder: Path) -> ProblemSpec:
    """Reads `problem.yaml`, the starting repo in `repo/` and each part's hidden tests in `stageN/`. A `solution/`
    folder, if there is one, is never read."""
    meta_path = folder / "problem.yaml"
    if not meta_path.is_file():
        raise ProblemError(f"{meta_path} is missing")
    meta: dict[str, Any] = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    slug = str(meta.get("slug") or folder.name)
    if not _SLUG.fullmatch(slug):
        raise ProblemError(f"slug {slug!r} must be lowercase words joined by hyphens")
    difficulty = str(meta.get("difficulty", ""))
    language = str(meta.get("language", ""))
    if difficulty not in DIFFICULTIES:
        raise ProblemError(f"difficulty must be one of {DIFFICULTIES}")
    if language not in LANGUAGES:
        raise ProblemError(f"language must be one of {LANGUAGES}")
    stages_meta = meta.get("stages") or []
    if not isinstance(stages_meta, list) or not stages_meta:
        raise ProblemError("a problem needs at least one stage")
    stages: list[dict[str, Any]] = []
    stage_tests: list[dict[str, str]] = []
    for n, stage in enumerate(stages_meta, start=1):
        stages.append(_read_stage(n, stage))
        tests_dir = folder / str(stage.get("tests") or f"stage{n}")
        if not tests_dir.is_dir():
            raise ProblemError(f"stage {n}'s tests folder {tests_dir} is missing")
        tests = _read_tree(tests_dir)
        if not tests:
            raise ProblemError(f"stage {n} has no tests")
        stage_tests.append(tests)
    repo = folder / "repo"
    if not repo.is_dir():
        raise ProblemError(f"{repo} is missing")
    files = _read_tree(repo)
    if not files:
        raise ProblemError("the repo is empty")
    if len(files) > MAX_FILES or sum(len(t.encode()) for t in files.values()) > MAX_TOTAL_BYTES:
        raise ProblemError(f"the repo must be at most {MAX_FILES} files and {MAX_TOTAL_BYTES} bytes")
    for path in files:
        if bad_path(path):
            raise ProblemError(f"bad path in repo: {path!r}")
    for key in ("title", "summary", "statement"):
        if not str(meta.get(key) or "").strip():
            raise ProblemError(f"{key} is missing")
    number = meta.get("number")
    return ProblemSpec(
        slug=slug,
        title=str(meta["title"]).strip(),
        difficulty=difficulty,
        language=language,
        summary=str(meta["summary"]).strip(),
        statement=str(meta["statement"]).strip(),
        stages=stages,
        stage_tests=stage_tests,
        files=files,
        tags=[str(t) for t in meta.get("tags") or []],
        number=int(number) if number is not None else None,
        interview=_read_interview(meta.get("interview")),
        source=_read_block("source", meta.get("source"), SOURCE, SOURCE_REQUIRED),
    )


async def current(session: AsyncSession, slug: str) -> RoundProblem | None:
    return await session.scalar(
        select(RoundProblem).where(RoundProblem.slug == slug, RoundProblem.retired_at.is_(None))
    )


async def listed(session: AsyncSession) -> list[RoundProblem]:
    rows = await session.scalars(
        select(RoundProblem).where(RoundProblem.retired_at.is_(None)).order_by(RoundProblem.number, RoundProblem.slug)
    )
    return list(rows.all())


async def add_problem(session: AsyncSession, spec: ProblemSpec) -> RoundProblem:
    """Adds a problem, or a new version of one: the old version is retired, never changed, and keeps its number unless
    the spec gives one. The caller commits."""
    old = await current(session, spec.slug)
    if spec.number is not None:
        number = spec.number
    elif old is not None:
        number = old.number
    else:
        number = int(await session.scalar(select(func.coalesce(func.max(RoundProblem.number), 0))) or 0) + 1
    if old is not None:
        await session.execute(
            update(RoundProblem).where(RoundProblem.id == old.id).values(retired_at=datetime.now(UTC))
        )
        await session.flush()
    problem = RoundProblem(
        slug=spec.slug,
        number=number,
        title=spec.title,
        difficulty=spec.difficulty,
        language=spec.language,
        tags=spec.tags,
        summary=spec.summary,
        statement=spec.statement,
        interview=spec.interview,
        source=spec.source,
        stages=spec.stages,
        stage_tests=spec.stage_tests,
        files=spec.files,
    )
    session.add(problem)
    await session.flush()
    return problem


async def retire(session: AsyncSession, slug: str) -> bool:
    """Takes a problem off the list; its rows stay. The caller commits."""
    result = await session.execute(
        update(RoundProblem)
        .where(RoundProblem.slug == slug, RoundProblem.retired_at.is_(None))
        .values(retired_at=datetime.now(UTC))
        .returning(RoundProblem.id)
    )
    return result.first() is not None
