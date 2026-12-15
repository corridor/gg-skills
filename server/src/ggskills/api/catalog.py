"""Harness and model options, the skill picker, and the leaderboard."""

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import case, func, or_, select

from ggskills.api.auth import Sessionmaker
from ggskills.catalog.categorize import CATEGORIES
from ggskills.catalog.github import source_url
from ggskills.db.models import Chat, Skill, SkillVersion
from ggskills.harness.base import Harness
from ggskills.scoring import RANK_MIN_RESULTS, score, verdict

SCORED_STATUSES = ("voted", "auto")


def _like_pattern(text: str) -> str:
    """A case-insensitive substring pattern in which % and _ are literal (escape character: backslash)."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def router(
    sessionmaker: Sessionmaker,
    harnesses: Mapping[str, Harness],
    *,
    siwc_enabled: bool = False,
    local_harnesses: Mapping[str, Harness] | None = None,
) -> APIRouter:
    r = APIRouter()

    @r.get("/api/options")
    async def options() -> dict[str, Any]:
        return {
            "siwc_enabled": siwc_enabled,
            "harnesses": [{"id": h.id, "label": h.label, "models": list(h.models)} for h in harnesses.values()],
            # what gg-login can run on the visitor's own computer, on their own subscription
            "local_harnesses": [
                {"id": h.id, "label": h.label, "models": list(h.models)} for h in (local_harnesses or {}).values()
            ],
        }

    def playable():
        return (
            select(Skill, SkillVersion.commit_sha)
            .join(SkillVersion, (SkillVersion.skill_id == Skill.id) & (SkillVersion.status == "live"))
            .where(Skill.status == "listed")
        )

    @r.get("/api/skills")
    async def skills(
        q: str = "",
        category: str = "",
        min_stars: Annotated[int, Query(ge=0)] = 0,
        sort: Literal["popular", "stars", "newest", "name"] = "popular",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[dict[str, Any]]:
        """Playable skills with at least `min_stars`: name, repo or description matches first, then in `sort` order
        (popular: installs, then stars)."""
        query = playable()
        if min_stars:
            query = query.where(Skill.stars >= min_stars)
        order: list[Any] = []
        if q.strip():
            pattern = _like_pattern(q.strip())
            in_name = Skill.name.ilike(pattern, escape="\\")
            in_repo = Skill.repo.ilike(pattern, escape="\\")
            query = query.where(or_(in_name, in_repo, Skill.description.ilike(pattern, escape="\\")))
            order.append(case((in_name, 0), (in_repo, 1), else_=2))
        if category:
            query = query.where(Skill.category == category)
        order += {
            "popular": [Skill.installs.desc(), Skill.stars.desc()],
            "stars": [Skill.stars.desc(), Skill.installs.desc()],
            "newest": [Skill.created_at.desc()],
            "name": [],
        }[sort]
        order += [Skill.name, Skill.repo]
        query = query.order_by(*order).limit(limit).offset(offset)
        async with sessionmaker() as session:
            rows = (await session.execute(query)).all()
        return [
            {
                "id": str(s.id),
                "name": s.name,
                "repo": s.repo,
                "license": s.license,
                "category": s.category,
                "description": s.description,
                "example_tasks": s.example_tasks,
                "stars": s.stars,
                "source_url": source_url(s.repo, s.path, sha),
            }
            for s, sha in rows
        ]

    @r.get("/api/skill-categories")
    async def skill_categories() -> dict[str, Any]:
        """How many playable skills there are in all and in each category, in the catalog's category order."""
        live = playable().subquery()
        async with sessionmaker() as session:
            rows = (await session.execute(select(live.c.category, func.count()).group_by(live.c.category))).all()
        counts = {c: n for c, n in rows}
        return {
            "total": sum(counts.values()),
            "categories": [{"name": c, "count": counts[c]} for c in CATEGORIES if counts.get(c)],
        }

    @r.get("/api/leaderboard")
    async def leaderboard(harness: str = "", model: str = "") -> dict[str, list[dict[str, Any]]]:
        """Counted results per skill, all its versions pooled. A "bad" vote counts as a tie."""
        query = (
            select(
                Skill.name,
                Skill.repo,
                Skill.path,
                func.count(),
                func.count().filter(Chat.result == "skill"),
                func.count().filter(Chat.result.in_(("tie", "bad"))),
            )
            .select_from(Chat)
            .join(SkillVersion, SkillVersion.id == Chat.skill_version_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(Chat.counted.is_(True), Chat.hidden.is_(False), Chat.status.in_(SCORED_STATUSES))
            .group_by(Skill.id, Skill.name, Skill.repo, Skill.path)
        )
        if harness:
            query = query.where(Chat.harness == harness)
        if model:
            query = query.where(Chat.model == model)
        async with sessionmaker() as session:
            rows = (await session.execute(query)).all()

        ranked: list[dict[str, Any]] = []
        provisional: list[dict[str, Any]] = []
        for name, repo, path, n, wins, ties in rows:
            url = source_url(repo, path)
            if n >= RANK_MIN_RESULTS:
                s = score(wins, ties, n)
                ranked.append(
                    {
                        "name": name,
                        "repo": repo,
                        "source_url": url,
                        "rate": s.rate,
                        "low": s.low,
                        "high": s.high,
                        "results": n,
                        "verdict": verdict(s),
                    }
                )
            else:
                provisional.append(
                    {"name": name, "repo": repo, "source_url": url, "results": n, "needed": RANK_MIN_RESULTS - n}
                )
        ranked.sort(key=lambda e: (-e["low"], -e["rate"], e["repo"], e["name"]))
        provisional.sort(key=lambda e: (-e["results"], e["repo"], e["name"]))
        return {"ranked": ranked, "provisional": provisional}

    return r
