"""Battles: start one, read it, stream it, vote on it, preview its files, and list the visitor's own."""

import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import posixpath
import re
import secrets
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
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
from ggskills.battles.rules import Side, is_counted, mask_skill, result_from_vote, skill_name_pattern, visible_events
from ggskills.billing import over_budget, unlimited
from ggskills.catalog.github import source_url
from ggskills.config import Settings
from ggskills.db.models import (
    Battle,
    BattleClosure,
    BattleEvent,
    BattleFile,
    BattleFollowup,
    ModerationAttempt,
    Skill,
    SkillVersion,
    User,
)
from ggskills.harness.base import Harness
from ggskills.moderation import ModerationUnavailable, Moderator
from ggskills.siwc.store import is_connected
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
# Owner-only data until the vote: never kept by shared caches or the browser's disk cache.
NO_STORE = {"Cache-Control": "private, no-store"}
# A preview link lets a sandboxed frame load an answer's files without the visitor's cookie, which a frame with
# no origin of its own never sends. The link is the only key, so it expires.
PREVIEW_TTL_S = 12 * 3600
# Module scripts are fetched in CORS mode; .mjs is missing from some mimetypes tables.
mimetypes.add_type("text/javascript", ".mjs")
# Far more events than any battle has; a larger Last-Event-ID is treated as no Last-Event-ID.
MAX_LAST_EVENT_ID = 1_000_000


class NewBattle(BaseModel):
    skill_id: uuid.UUID
    harness: str
    model: str
    task: str
    billing: str = "corridor"


class VoteBody(BaseModel):
    choice: Literal["a", "b", "tie", "bad"]


class FollowUpBody(BaseModel):
    text: str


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


def _preview_sig(secret: str, battle_id: uuid.UUID, side: str, expires: int) -> str:
    message = f"preview|{battle_id}|{side}|{expires}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()[:32]


def preview_key(secret: str, battle_id: uuid.UUID, side: str, now: datetime) -> str:
    expires = int(now.timestamp()) + PREVIEW_TTL_S
    return f"{expires}-{_preview_sig(secret, battle_id, side, expires)}"


def preview_key_valid(secret: str, battle_id: uuid.UUID, side: str, key: str, now: datetime) -> bool:
    expires_raw, _, sig = key.partition("-")
    if not expires_raw.isdigit() or int(expires_raw) < now.timestamp():
        return False
    return hmac.compare_digest(sig, _preview_sig(secret, battle_id, side, int(expires_raw)))


def readable(battle: Battle, user_id: uuid.UUID | None) -> bool:
    """The owner can always read a battle; anyone can once it is revealed, unless an admin hid it."""
    return battle.user_id == user_id or (battle.status in REVEALED and not battle.hidden)


def event_json(row: BattleEvent, position: int, mask: re.Pattern[str] | None = None) -> dict[str, Any]:
    """An event as the API shows it. Its id is its 1-based position among the battle's visible events, never
    BattleEvent.id: those ids are global and contiguous per write, so the gaps hidden events leave in them would
    show which side has the skill. Before the vote, `mask` replaces the skill's name in what the agents wrote."""
    payload = mask_skill(row.payload, mask)
    return {"id": position, "side": row.side, "turn": row.turn, "kind": row.kind, "payload": payload}


def numbered(rows: Sequence[BattleEvent], *, revealed: bool, skill_name: str) -> list[dict[str, Any]]:
    mask = None if revealed else skill_name_pattern(skill_name)
    return [event_json(row, n, mask) for n, row in enumerate(visible_events(rows, revealed=revealed), start=1)]


def _parse_id(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _last_event_id(raw: str | None) -> int:
    """The position to resume after. Anything that isn't a plausible position (not plain ASCII digits, or too
    large) means "from the start"."""
    if not raw or len(raw) > len(str(MAX_LAST_EVENT_ID)) or not (raw.isascii() and raw.isdigit()):
        return 0
    value = int(raw)
    return value if value <= MAX_LAST_EVENT_ID else 0


def _open_for_follow_up(battle: Battle, settings: Settings) -> str | None:
    """None if the battle can take a follow-up now, else the 409 error code saying why not."""
    if battle.status != "ready" or battle.vote is not None:
        return "not_ready"
    if battle.turn >= settings.max_turns:
        return "max_turns"
    if battle.sandboxes_closed_at is not None:
        return "follow_up_closed"
    return None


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
        now = datetime.now(UTC)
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
            "skill": {
                "id": str(skill.id),
                "name": skill.name,
                "repo": skill.repo,
                "source_url": source_url(skill.repo, skill.path, version.commit_sha),
            },
            "harness": battle.harness,
            "harness_label": harness.label if harness is not None else battle.harness,
            "model": battle.model,
            "billing": battle.billing,
            "task": battle.task,
            "turn": battle.turn,
            "max_turns": settings.max_turns,
            "is_owner": is_owner,
            "can_vote": is_owner and battle.status == "ready" and battle.vote is None,
            "can_follow_up": is_owner and _open_for_follow_up(battle, settings) is None,
            "events": numbered(rows, revealed=revealed, skill_name=skill.name),
            "files": {side: [f.path for f in made if f.side == side] for side in SIDES},
            "preview": {
                side: f"/api/preview/{battle.id}/{side}/{preview_key(settings.secret_key, battle.id, side, now)}"
                for side in SIDES
            },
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

    async def moderated_today(session: AsyncSession, user_id: uuid.UUID) -> int:
        since = datetime.now(UTC) - timedelta(days=1)
        count = await session.scalar(
            select(func.count())
            .select_from(ModerationAttempt)
            .where(ModerationAttempt.user_id == user_id, ModerationAttempt.created_at > since)
        )
        return int(count or 0)

    async def at_daily_limit(session: AsyncSession, user: User) -> bool:
        """A visitor's battles per day and their daily budget; admins have neither."""
        if unlimited(user):
            return False
        return await started_today(session, user.id) >= settings.battles_per_user_per_day or await over_budget(
            session, settings, user
        )

    async def screen(session: AsyncSession, user: User, text: str) -> Response | ModerationAttempt:
        """Runs `text` past moderation; returns the error response, or the (still not allowed) attempt to mark allowed.

        Every moderation call is a model call and a rejected text makes nothing, so attempts have their own daily
        cap. The attempt is recorded before the call (as not allowed until a verdict says so), under the user's row
        lock, so parallel requests can't both pass the count. The lock is released (committed) before the call.
        """
        await session.execute(select(User.id).where(User.id == user.id).with_for_update())
        if not unlimited(user) and await moderated_today(session, user.id) >= settings.moderation_attempts_per_day:
            return error_response(429, "daily_limit")
        attempt = ModerationAttempt(user_id=user.id, allowed=False)
        session.add(attempt)
        await session.commit()
        try:
            verdict = await moderator.check(text)
        except ModerationUnavailable:
            return error_response(503, "moderation_unavailable")
        if not verdict.allowed:
            return error_response(422, "moderation", reason=verdict.reason)
        return attempt

    @r.post("/api/battles")
    async def create_battle(request: Request, body: NewBattle) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if user.consented_at is None:
                return error_response(403, "consent_required")
            if body.billing not in ("corridor", "chatgpt") or (
                body.billing == "chatgpt"
                and (
                    body.harness != "codex"
                    or not settings.siwc_enabled
                    or not await is_connected(session, user.id, client_id=settings.siwc_client_id)
                )
            ):
                return error_response(400, "billing")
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
            if await at_daily_limit(session, user):
                return error_response(429, "daily_limit")
            if await paused(session, settings):
                return error_response(503, "paused")

            attempt = await screen(session, user, body.task)
            if isinstance(attempt, Response):
                return attempt
            attempt.allowed = True

            # Lock the user's row and count again, so two starts at once can't both slip under the cap.
            await session.execute(select(User.id).where(User.id == user.id).with_for_update())
            if await at_daily_limit(session, user):
                await session.commit()  # keeps the attempt's verdict
                return error_response(429, "daily_limit")
            battle = Battle(
                user_id=user.id,
                skill_version_id=version.id,
                harness=harness.id,
                model=body.model,
                model_id=model_id,
                task=body.task,
                billing=body.billing,
                skill_side=secrets.choice(["a", "b"]),
                status="queued",
            )
            session.add(battle)
            await session.commit()
            return JSONResponse({"id": str(battle.id), "billing": battle.billing}, status_code=201)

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
            return JSONResponse(await battle_json(session, battle, user), headers=NO_STORE)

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
            # the battle is over: ask the worker holding its sandboxes to shut them down
            await session.merge(BattleClosure(battle_id=battle.id))
            await session.commit()
            return JSONResponse(await battle_json(session, battle, user), headers=NO_STORE)

    @r.post("/api/battles/{battle_id}/messages")
    async def follow_up(request: Request, battle_id: str, body: FollowUpBody) -> Response:
        """Sends the same follow-up message to both sides; the worker runs it like a battle."""
        parsed = _parse_id(battle_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            battle = await session.get(Battle, parsed, populate_existing=True)
            if battle is None:
                return _not_found()
            if battle.user_id != user.id:
                return error_response(403, "not_owner")
            text = body.text.strip()
            if not text or len(text) > MAX_TASK_CHARS:
                return error_response(400, "invalid_message")
            closed = _open_for_follow_up(battle, settings)
            if closed is not None:
                return error_response(409, closed)
            if await over_budget(session, settings, user):
                return error_response(429, "daily_limit")
            if await paused(session, settings):
                return error_response(503, "paused")

            attempt = await screen(session, user, text)
            if isinstance(attempt, Response):
                return attempt
            attempt.allowed = True

            # Lock the battle and check again: a vote or another follow-up may have landed during moderation.
            battle = await session.get(Battle, parsed, with_for_update=True, populate_existing=True)
            closed = _open_for_follow_up(battle, settings) if battle is not None else "not_ready"
            if battle is None or closed is not None:
                await session.commit()  # keeps the attempt's verdict
                return error_response(409, closed or "not_ready")
            battle.turn += 1
            battle.status = "running"
            session.add(BattleFollowup(battle_id=battle.id, turn=battle.turn, text=text))
            await session.commit()
            return JSONResponse({"turn": battle.turn}, status_code=202)

    async def follow(
        battle_id: uuid.UUID, user_id: uuid.UUID | None, resume_after: int
    ) -> AsyncIterator[ServerSentEvent]:
        """Polls the battle and relays what the visitor may see; ends after a final status or if access is lost.

        Each event's SSE id is its position among visible events, as in GET, and the stream sends those after
        position `resume_after`. Which events count as visible is fixed when the stream opens: if the vote
        reveals hidden events while it is open, they aren't sent (the stream closes at that final status and the
        page refetches the battle), so positions already sent never shift.
        """
        last_status: dict[str, Any] | None = None
        revealed: bool | None = None
        mask: re.Pattern[str] | None = None
        seen_row = 0  # internal cursor over BattleEvent.id; never sent
        position = 0
        while True:
            async with sessionmaker() as session:
                # Status before events: an event committed before a status change is then always sent with it.
                battle = await session.get(Battle, battle_id, populate_existing=True)
                if battle is None or not readable(battle, user_id):
                    return
                if revealed is None:
                    revealed = battle.status in REVEALED
                    if not revealed:
                        version = await session.get_one(SkillVersion, battle.skill_version_id)
                        skill = await session.get_one(Skill, version.skill_id)
                        mask = skill_name_pattern(skill.name)
                status = {
                    "status": battle.status,
                    "queue_position": await queue_position(session, battle_id) if battle.status == "queued" else 0,
                }
                rows = (
                    await session.scalars(
                        select(BattleEvent)
                        .where(BattleEvent.battle_id == battle_id, BattleEvent.id > seen_row)
                        .order_by(BattleEvent.id)
                    )
                ).all()
            for row in visible_events(rows, revealed=revealed):
                position += 1
                if position > resume_after:
                    data = json.dumps(event_json(row, position, mask))
                    yield ServerSentEvent(event="battle", id=str(position), data=data)
            if rows:
                seen_row = rows[-1].id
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
        resume_after = _last_event_id(request.headers.get("last-event-id"))
        return EventSourceResponse(follow(parsed, user_id, resume_after))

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
        headers = {"Content-Security-Policy": FILE_CSP, "X-Content-Type-Options": "nosniff", **NO_STORE}
        if media_type.startswith("text/") or media_type in TEXT_MEDIA_TYPES:
            media_type += "; charset=utf-8"
        else:
            headers["Content-Disposition"] = f"attachment; filename*=utf-8''{quote(posixpath.basename(path))}"
        return Response(data, media_type=media_type, headers=headers)

    @r.get("/api/preview/{battle_id}/{side}/{key}/{path:path}")
    async def preview_file(battle_id: str, side: str, key: str, path: str) -> Response:
        """An answer's file for the sandboxed preview frame, authorized by the signed link instead of a cookie."""
        parsed = _parse_id(battle_id)
        if parsed is None or side not in SIDES:
            return _not_found()
        if not preview_key_valid(settings.secret_key, parsed, side, key, datetime.now(UTC)):
            return _not_found()
        async with sessionmaker() as session:
            row = await session.get(BattleFile, (parsed, side, path))
            if row is None:
                return _not_found()
            storage_key = row.storage_key
        try:
            data = await files.get(storage_key)
        except (OSError, ValueError) as exc:
            log.warning("battle %s: preview file %s/%s unreadable: %s", parsed, side, path, type(exc).__name__)
            return _not_found()
        media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if media_type.startswith("text/") or media_type in TEXT_MEDIA_TYPES:
            media_type += "; charset=utf-8"
        headers = {
            "Content-Security-Policy": FILE_CSP,
            "X-Content-Type-Options": "nosniff",
            # The frame has no origin, so its module scripts and fonts are cross-origin requests.
            "Access-Control-Allow-Origin": "*",
            **NO_STORE,
        }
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
            ],
            headers=NO_STORE,
        )

    return r
