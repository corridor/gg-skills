"""Harness and model options, the skill picker, and the leaderboard."""

from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import exists, func, or_, select

from ggskills.api.auth import Sessionmaker
from ggskills.db.models import Battle, Skill, SkillVersion
from ggskills.harness.base import Harness
from ggskills.scoring import RANK_MIN_RESULTS, score, verdict

SCORED_STATUSES = ("voted", "auto")


def _like_pattern(text: str) -> str:
    """A case-insensitive substring pattern in which % and _ are literal (escape character: backslash)."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def router(sessionmaker: Sessionmaker, harnesses: Mapping[str, Harness], *, siwc_enabled: bool = False) -> APIRouter:
    r = APIRouter()

    @r.get("/api/options")
    async def options() -> dict[str, Any]:
        return {
            "siwc_enabled": siwc_enabled,
            "harnesses": [{"id": h.id, "label": h.label, "models": list(h.models)} for h in harnesses.values()],
        }

    @r.get("/api/skills")
    async def skills(q: str = "", limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        live = exists().where(SkillVersion.skill_id == Skill.id, SkillVersion.status == "live")
        query = select(Skill).where(Skill.status == "listed", live)
        if q.strip():
            pattern = _like_pattern(q.strip())
            query = query.where(or_(Skill.name.ilike(pattern, escape="\\"), Skill.repo.ilike(pattern, escape="\\")))
        query = query.order_by(Skill.installs.desc(), Skill.name, Skill.repo).limit(limit)
        async with sessionmaker() as session:
            rows = (await session.scalars(query)).all()
        return [
            {
                "id": str(s.id),
                "name": s.name,
                "repo": s.repo,
                "license": s.license,
                "category": s.category,
                "description": s.description,
                "example_tasks": s.example_tasks,
            }
            for s in rows
        ]

    @r.get("/api/leaderboard")
    async def leaderboard(harness: str = "", model: str = "") -> dict[str, list[dict[str, Any]]]:
        """Counted results per skill, all its versions pooled. A "bad" vote counts as a tie."""
        query = (
            select(
                Skill.name,
                Skill.repo,
                func.count(),
                func.count().filter(Battle.result == "skill"),
                func.count().filter(Battle.result.in_(("tie", "bad"))),
            )
            .select_from(Battle)
            .join(SkillVersion, SkillVersion.id == Battle.skill_version_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(Battle.counted.is_(True), Battle.hidden.is_(False), Battle.status.in_(SCORED_STATUSES))
            .group_by(Skill.id, Skill.name, Skill.repo)
        )
        if harness:
            query = query.where(Battle.harness == harness)
        if model:
            query = query.where(Battle.model == model)
        async with sessionmaker() as session:
            rows = (await session.execute(query)).all()

        ranked: list[dict[str, Any]] = []
        provisional: list[dict[str, Any]] = []
        for name, repo, n, wins, ties in rows:
            if n >= RANK_MIN_RESULTS:
                s = score(wins, ties, n)
                ranked.append(
                    {
                        "name": name,
                        "repo": repo,
                        "rate": s.rate,
                        "low": s.low,
                        "high": s.high,
                        "results": n,
                        "verdict": verdict(s),
                    }
                )
            else:
                provisional.append({"name": name, "repo": repo, "results": n, "needed": RANK_MIN_RESULTS - n})
        ranked.sort(key=lambda e: (-e["low"], -e["rate"], e["repo"], e["name"]))
        provisional.sort(key=lambda e: (-e["results"], e["repo"], e["name"]))
        return {"ranked": ranked, "provisional": provisional}

    return r
