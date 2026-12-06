"""The skill finder: a signed-in visitor describes a task and gets the skills that fit it best, with reasons."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ggskills import billing
from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.config import Settings
from ggskills.db.models import FinderCall
from ggskills.finder.agent import SkillFinder

MAX_TASK_CHARS = 4000


class FindRequest(BaseModel):
    task: str = Field(max_length=MAX_TASK_CHARS)


def router(settings: Settings, sessionmaker: Sessionmaker, finder: SkillFinder | None) -> APIRouter:
    r = APIRouter()

    @r.post("/api/skills/recommend")
    async def recommend(request: Request, body: FindRequest) -> Response:
        task = body.task.strip()
        if not task:
            return error_response(400, "invalid_request", fields=["task"])
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if finder is None:
                return error_response(503, "finder_unavailable")
            if not billing.unlimited(user):
                used = await session.scalar(
                    select(func.count())
                    .select_from(FinderCall)
                    .where(FinderCall.user_id == user.id, FinderCall.created_at >= billing.midnight_utc())
                )
                if (used or 0) >= settings.finder_per_user_per_day:
                    return error_response(429, "finder_limit")
            user_id = user.id
        result = await finder.find(task)
        async with sessionmaker() as session:
            session.add(
                FinderCall(
                    user_id=user_id,
                    model=result.model,
                    input_tokens=result.input_tokens,
                    cache_read_tokens=result.cache_read_tokens,
                    output_tokens=result.output_tokens,
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
        return JSONResponse(
            {
                "skills": [
                    {
                        "id": str(p.skill.id),
                        "name": p.skill.name,
                        "repo": p.skill.repo,
                        "license": p.skill.license,
                        "category": p.skill.category,
                        "description": p.skill.description,
                        "example_tasks": [],
                        "stars": p.skill.stars,
                        "source_url": p.skill.source_url,
                        "reason": p.reason,
                        "score": p.score,
                    }
                    for p in result.picks
                ]
            },
            headers={"Cache-Control": "private, no-store"},
        )

    return r
