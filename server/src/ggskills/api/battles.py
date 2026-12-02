"""Battles: start one, read it, stream it, vote on it, preview its files, and list the visitor's own."""

import asyncio
import json
import logging
import mimetypes
import posixpath
import secrets
import uuid
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.battles.files import FileStore
from ggskills.battles.rules import Side, is_counted, result_from_vote, visible_events
from ggskills.config import Settings
from ggskills.db.models import Battle, BattleEvent, BattleFile, Skill, SkillVersion, User
from ggskills.harness.base import Harness
from ggskills.moderation import ModerationUnavailable, Moderator
from ggskills.worker import paused, queue_position

log = logging.getLogger(__name__)

SIDES: tuple[Side, Side] = ("a", "b")
# Statuses in which the battle is public (unless hidden) and every event is shown.
REVEALED = ("voted", "auto")
# Statuses a battle never leaves; the stream closes once it has sent one.
FINAL = ("voted", "void", "auto")
MAX_TASK_CHARS = 4000
POLL_S = 0.5
MY_BATTLES_LIMIT = 30
TITLE_CHARS = 60
FILE_CSP = "sandbox allow-scripts"
TEXT_MEDIA_TYPES = {"application/json", "application/javascript", "application/xml"}


class NewBattle(BaseModel):
    skill_id: uuid.UUID
    harness: str
    model: str
    task: str


class VoteBody(BaseModel):
    choice: Literal["a", "b", "tie", "bad"]


def outcome_sentence(result: str | None, skill_name: str) -> str | None:
    match result:
        case "skill":
            return f"That counts as a win for {skill_name}."
        case "baseline":
            return "That counts as a win for no skill."
        case "tie":
            return "That counts as a tie."
        case "bad":
            return 'That counts as a tie, and as "both bad".'
    return None


def readable(battle: Battle, user_id: uuid.UUID | None) -> bool:
    """The owner can always read a battle; anyone can once it is revealed, unless an admin hid it."""
    return battle.user_id == user_id or (battle.status in REVEALED and not battle.hidden)


def event_json(row: BattleEvent) -> dict[str, Any]:
    return {"id": row.id, "side": row.side, "turn": row.turn, "kind": row.kind, "payload": row.payload}


def _parse_id(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _last_event_id(raw: str | None) -> int:
    try:
        value = int(raw or 0)
    except ValueError:
        return 0
    return max(value, 0)


def _not_found() -> JSONResponse:
    return error_response(404, "not_found")


def router(
    settings: Settings,
    sessionmaker: Sessionmaker,
    moderator: Moderator,
    files: FileStore,
    harnesses: Mapping[str, Harness],
) -> APIRouter:
    r = APIRouter()

    async def battle_json(session: AsyncSession, battle: Battle, user: User | None) -> dict[str, Any]:
        version = await session.get_one(SkillVersion, battle.skill_version_id)
        skill = await session.get_one(Skill, version.skill_id)
        revealed = battle.status in REVEALED
        rows = (
            await session.scalars(
                select(BattleEvent).where(BattleEvent.battle_id == battle.id).order_by(BattleEvent.id)
            )
        ).all()
        made = (
            await session.scalars(select(BattleFile).where(BattleFile.battle_id == battle.id).order_by(BattleFile.path))
        ).all()
        is_owner = user is not None and user.id == battle.user_id
        failure = battle.failure or {}
        failure_side = failure.get("side")
        harness = harnesses.get(battle.harness)
        return {
            "id": str(battle.id),
            "status": battle.status,
            "queue_position": await queue_position(session, battle.id) if battle.status == "queued" else 0,
            "skill": {"id": str(skill.id), "name": skill.name, "repo": skill.repo},
            "harness": battle.harness,
            "harness_label": harness.label if harness is not None else battle.harness,
            "model": battle.model,
            "task": battle.task,
            "turn": battle.turn,
            "max_turns": settings.max_turns,
            "is_owner": is_owner,
            "can_vote": is_owner and battle.status == "ready" and battle.vote is None,
            "events": [event_json(row) for row in visible_events(rows, revealed=revealed)],
            "files": {side: [f.path for f in made if f.side == side] for side in SIDES},
            "failure_side": failure_side if failure_side in SIDES else None,
            "failure_reason": failure.get("reason"),
            "vote": battle.vote,
            "reveal": (
                {
                    "skill_side": battle.skill_side,
                    "skill_loaded": battle.skill_loaded,
                    "outcome": outcome_sentence(battle.result, skill.name),
                }
                if revealed
                else None
            ),
        }

    async def started_today(session: AsyncSession, user_id: uuid.UUID) -> int:
        since = datetime.now(UTC) - timedelta(days=1)
        count = await session.scalar(
            select(func.count()).select_from(Battle).where(Battle.user_id == user_id, Battle.created_at > since)
        )
        return int(count or 0)

    @r.post("/api/battles")
    async def create_battle(request: Request, body: NewBattle) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if user.consented_at is None:
                return error_response(403, "consent_required")
            harness = harnesses.get(body.harness)
            if harness is None:
                return error_response(400, "unknown_harness")
            model_id = harness.models.get(body.model)
            if model_id is None:
                return error_response(400, "unknown_model")
            if not body.task.strip() or len(body.task) > MAX_TASK_CHARS:
                return error_response(400, "invalid_task")
            version = await session.scalar(
                select(SkillVersion)
                .join(Skill, Skill.id == SkillVersion.skill_id)
                .where(Skill.id == body.skill_id, Skill.status == "listed", SkillVersion.status == "live")
            )
            if version is None:
                return error_response(400, "unknown_skill")
            if await started_today(session, user.id) >= settings.battles_per_user_per_day:
                return error_response(429, "daily_limit")
            if await paused(session, settings):
                return error_response(503, "paused")
            # end the read transaction rather than hold it open across the moderation call
            await session.commit()

            try:
                verdict = await moderator.check(body.task)
            except ModerationUnavailable:
                return error_response(503, "moderation_unavailable")
            if not verdict.allowed:
                return error_response(422, "moderation", reason=verdict.reason)

            # Lock the user's row and count again, so two starts at once can't both slip under the cap.
            await session.execute(select(User.id).where(User.id == user.id).with_for_update())
            if await started_today(session, user.id) >= settings.battles_per_user_per_day:
                return error_response(429, "daily_limit")
            battle = Battle(
                user_id=user.id,
                skill_version_id=version.id,
                harness=harness.id,
                model=body.model,
                model_id=model_id,
                task=body.task,
                skill_side=secrets.choice(["a", "b"]),
                status="queued",
            )
            session.add(battle)
            await session.commit()
            return JSONResponse({"id": str(battle.id)}, status_code=201)

    @r.get("/api/battles/{battle_id}")
    async def get_battle(request: Request, battle_id: str) -> Response:
        parsed = _parse_id(battle_id)
        if parsed is None:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            battle = await session.get(Battle, parsed, populate_existing=True)
            if battle is None or not readable(battle, user.id if user else None):
                return _not_found()
            return JSONResponse(await battle_json(session, battle, user))

    @r.post("/api/battles/{battle_id}/vote")
    async def vote(request: Request, battle_id: str, body: VoteBody) -> Response:
        parsed = _parse_id(battle_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            battle = await session.get(Battle, parsed, with_for_update=True, populate_existing=True)
            if battle is None:
                return _not_found()
            if battle.user_id != user.id:
                return error_response(403, "not_owner")
            if battle.status != "ready" or battle.vote is not None:
                return error_response(409, "not_votable")
            version = await session.get_one(SkillVersion, battle.skill_version_id)
            skill = await session.get_one(Skill, version.skill_id)
            battle.vote = body.choice
            battle.result = result_from_vote(body.choice, cast(Side, battle.skill_side))
            battle.result_source = "vote"
            battle.counted = is_counted(
                skill_loaded=battle.skill_loaded,
                voter_github_created_at=user.github_created_at,
                voter_login=user.login,
                skill_repo=skill.repo,
                now=datetime.now(UTC),
            )
            battle.status = "voted"
            await session.commit()
            return JSONResponse(await battle_json(session, battle, user))

    async def follow(battle_id: uuid.UUID, user_id: uuid.UUID | None, after: int) -> AsyncIterator[ServerSentEvent]:
        """Polls the battle and relays what the visitor may see; ends after a final status or if access is lost."""
        last_status: dict[str, Any] | None = None
        while True:
            async with sessionmaker() as session:
                # Status before events: an event committed before a status change is then always sent with it.
                battle = await session.get(Battle, battle_id, populate_existing=True)
                if battle is None or not readable(battle, user_id):
                    return
                status = {
                    "status": battle.status,
                    "queue_position": await queue_position(session, battle_id) if battle.status == "queued" else 0,
                }
                rows = (
                    await session.scalars(
                        select(BattleEvent)
                        .where(BattleEvent.battle_id == battle_id, BattleEvent.id > after)
                        .order_by(BattleEvent.id)
                    )
                ).all()
            for row in visible_events(rows, revealed=status["status"] in REVEALED):
                yield ServerSentEvent(event="battle", id=str(row.id), data=json.dumps(event_json(row)))
            if rows:
                # past hidden rows too: they are not re-sent if the vote reveals them while streaming
                after = rows[-1].id
            if status != last_status:
                last_status = status
                yield ServerSentEvent(event="status", data=json.dumps(status))
            if status["status"] in FINAL:
                return
            await asyncio.sleep(POLL_S)

    @r.get("/api/battles/{battle_id}/stream")
    async def stream(request: Request, battle_id: str) -> Response:
        parsed = _parse_id(battle_id)
        if parsed is None:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            battle = await session.get(Battle, parsed, populate_existing=True)
            user_id = user.id if user else None
            if battle is None or not readable(battle, user_id):
                return _not_found()
        after = _last_event_id(request.headers.get("last-event-id"))
        return EventSourceResponse(follow(parsed, user_id, after))

    @r.get("/api/battles/{battle_id}/files/{side}/{path:path}")
    async def battle_file(request: Request, battle_id: str, side: str, path: str) -> Response:
        parsed = _parse_id(battle_id)
        if parsed is None or side not in SIDES:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            battle = await session.get(Battle, parsed, populate_existing=True)
            if battle is None or not readable(battle, user.id if user else None):
                return _not_found()
            # The URL only selects a stored row; the storage key comes from the row, never from the URL.
            row = await session.get(BattleFile, (parsed, side, path))
            if row is None:
                return _not_found()
            key = row.storage_key
        try:
            data = await files.get(key)
        except (OSError, ValueError) as exc:
            log.warning("battle %s: file %s/%s unreadable: %s", parsed, side, path, type(exc).__name__)
            return _not_found()

        media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        headers = {"Content-Security-Policy": FILE_CSP, "X-Content-Type-Options": "nosniff"}
        if media_type.startswith("text/") or media_type in TEXT_MEDIA_TYPES:
            media_type += "; charset=utf-8"
        else:
            headers["Content-Disposition"] = f"attachment; filename*=utf-8''{quote(posixpath.basename(path))}"
        return Response(data, media_type=media_type, headers=headers)

    @r.get("/api/my/battles")
    async def my_battles(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            rows = (
                await session.execute(
                    select(Battle.id, Battle.task, Battle.created_at)
                    .where(Battle.user_id == user.id)
                    .order_by(Battle.created_at.desc(), Battle.id.desc())
                    .limit(MY_BATTLES_LIMIT)
                )
            ).all()
        return JSONResponse(
            [
                {"id": str(battle_id), "title": task[:TITLE_CHARS], "created_at": created_at.isoformat()}
                for battle_id, task, created_at in rows
            ]
        )

    return r
