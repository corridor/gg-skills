"""Chats: start one, read it, stream it, vote on it, preview its files, and list the visitor's own."""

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
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.billing import over_budget, unlimited
from ggskills.catalog.github import source_url
from ggskills.chats import local as local_runs
from ggskills.chats.files import FileStore
from ggskills.chats.rules import (
    Mode,
    Side,
    is_counted,
    mask_skill,
    result_from_vote,
    skill_name_pattern,
    visible_events,
)
from ggskills.config import Settings
from ggskills.db.models import (
    Chat,
    ChatClosure,
    ChatEvent,
    ChatFile,
    ChatFollowup,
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
# Statuses in which the chat is public (unless hidden) and every event is shown.
REVEALED = ("voted", "auto")
# Statuses a chat never leaves; the stream closes once it has sent one.
FINAL = ("voted", "void", "auto")
MAX_TASK_CHARS = 4000
POLL_S = 0.5
MY_CHATS_LIMIT = 30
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
# Far more events than any chat has; a larger Last-Event-ID is treated as no Last-Event-ID.
MAX_LAST_EVENT_ID = 1_000_000


class NewChat(BaseModel):
    skill_id: uuid.UUID
    harness: str
    model: str
    task: str
    billing: str = "corridor"
    mode: Mode = "test"


class VoteBody(BaseModel):
    choice: Literal["a", "b", "tie", "bad"]


class FollowUpBody(BaseModel):
    text: str


class LocalLines(BaseModel):
    run_id: str
    lines: list[str] = []


class LocalDone(BaseModel):
    run_id: str
    exit_code: int | None = None
    error: Literal["timeout", "failed", "cli_missing", "workspace_gone", "stopped"] | None = None
    version: str | None = None
    message: str | None = None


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


def _preview_sig(secret: str, chat_id: uuid.UUID, side: str, expires: int) -> str:
    message = f"preview|{chat_id}|{side}|{expires}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()[:32]


def preview_key(secret: str, chat_id: uuid.UUID, side: str, now: datetime) -> str:
    expires = int(now.timestamp()) + PREVIEW_TTL_S
    return f"{expires}-{_preview_sig(secret, chat_id, side, expires)}"


def preview_key_valid(secret: str, chat_id: uuid.UUID, side: str, key: str, now: datetime) -> bool:
    expires_raw, _, sig = key.partition("-")
    if not expires_raw.isdigit() or int(expires_raw) < now.timestamp():
        return False
    return hmac.compare_digest(sig, _preview_sig(secret, chat_id, side, int(expires_raw)))


def shows_all(chat: Chat) -> bool:
    """Whether every event is shown unmasked: after a blind test's reveal, and always in a chat that just uses the
    skill, which has nothing to keep blind. Who may read the chat is a separate rule (`readable`)."""
    return chat.mode == "use" or chat.status in REVEALED


def readable(chat: Chat, user_id: uuid.UUID | None) -> bool:
    """The owner can always read a chat; anyone can once it is revealed, unless an admin hid it. A chat that just
    uses the skill is never revealed, so it stays its owner's."""
    return chat.user_id == user_id or (chat.status in REVEALED and not chat.hidden)


def event_json(row: ChatEvent, position: int, mask: re.Pattern[str] | None = None) -> dict[str, Any]:
    """An event as the API shows it. Its id is its 1-based position among the chat's visible events, never
    ChatEvent.id: those ids are global and contiguous per write, so the gaps hidden events leave in them would
    show which side has the skill. Before the vote, `mask` replaces the skill's name in what the agents wrote."""
    payload = mask_skill(row.payload, mask)
    return {"id": position, "side": row.side, "turn": row.turn, "kind": row.kind, "payload": payload}


def numbered(rows: Sequence[ChatEvent], *, revealed: bool, skill_name: str) -> list[dict[str, Any]]:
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


def _open_for_follow_up(chat: Chat, settings: Settings) -> str | None:
    """None if the chat can take a follow-up now, else the 409 error code saying why not."""
    if chat.status != "ready" or chat.vote is not None:
        return "not_ready"
    if chat.turn >= settings.max_turns:
        return "max_turns"
    if chat.sandboxes_closed_at is not None:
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
    local_harnesses: Mapping[str, Harness] | None = None,
) -> APIRouter:
    r = APIRouter()
    # the CLIs gg-login runs on the visitor's own computer, and each running side's stream between line batches
    local = local_harnesses or {}
    streams = local_runs.SideStreams()

    def harness_for(chat: Chat) -> Harness | None:
        return (local if chat.billing == "local" else harnesses).get(chat.harness)

    async def chat_json(session: AsyncSession, chat: Chat, user: User | None) -> dict[str, Any]:
        version = await session.get_one(SkillVersion, chat.skill_version_id)
        skill = await session.get_one(Skill, version.skill_id)
        revealed = chat.status in REVEALED
        blind = chat.mode == "test"
        now = datetime.now(UTC)
        rows = (
            await session.scalars(select(ChatEvent).where(ChatEvent.chat_id == chat.id).order_by(ChatEvent.id))
        ).all()
        made = (
            await session.scalars(select(ChatFile).where(ChatFile.chat_id == chat.id).order_by(ChatFile.path))
        ).all()
        followups = (
            await session.scalars(
                select(ChatFollowup).where(ChatFollowup.chat_id == chat.id).order_by(ChatFollowup.turn)
            )
        ).all()
        is_owner = user is not None and user.id == chat.user_id
        failure = chat.failure or {}
        failure_side = failure.get("side")
        harness = harness_for(chat)
        return {
            "id": str(chat.id),
            "status": chat.status,
            "queue_position": await queue_position(session, chat.id) if chat.status == "queued" else 0,
            "skill": {
                "id": str(skill.id),
                "name": skill.name,
                "repo": skill.repo,
                "source_url": source_url(skill.repo, skill.path, version.commit_sha),
            },
            "harness": chat.harness,
            "harness_label": harness.label if harness is not None else chat.harness,
            "model": chat.model,
            "billing": chat.billing,
            "mode": chat.mode,
            "task": chat.task,
            # what the visitor sent after the task, one per later turn, so the page can show each above its answers
            "messages": [{"turn": f.turn, "text": f.text} for f in followups],
            "turn": chat.turn,
            "max_turns": settings.max_turns,
            "is_owner": is_owner,
            "can_vote": is_owner and blind and chat.status == "ready" and chat.vote is None,
            "can_follow_up": is_owner and _open_for_follow_up(chat, settings) is None,
            "events": numbered(rows, revealed=shows_all(chat), skill_name=skill.name),
            "files": {side: [f.path for f in made if f.side == side] for side in SIDES},
            "preview": {
                side: f"/api/preview/{chat.id}/{side}/{preview_key(settings.secret_key, chat.id, side, now)}"
                for side in SIDES
            },
            "failure_side": failure_side if failure_side in SIDES else None,
            "failure_reason": failure.get("reason"),
            "vote": chat.vote,
            "reveal": (
                {
                    "skill_side": chat.skill_side,
                    "skill_loaded": chat.skill_loaded,
                    "outcome": outcome_sentence(chat.result, skill.name),
                }
                if revealed and blind
                else None
            ),
        }

    async def started_today(session: AsyncSession, user_id: uuid.UUID) -> int:
        since = datetime.now(UTC) - timedelta(days=1)
        count = await session.scalar(
            select(func.count()).select_from(Chat).where(Chat.user_id == user_id, Chat.created_at > since)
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
        """A visitor's chats per day and their daily budget; admins have neither."""
        if unlimited(user):
            return False
        return await started_today(session, user.id) >= settings.chats_per_user_per_day or await over_budget(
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

    async def create_local_chat(session: AsyncSession, user: User, body: NewChat) -> Response:
        """A chat the visitor's browser runs on their own computer with gg-login, on their own CLI subscription.
        It costs Corridor nothing but moderation, so no chat limit, budget or spend pause applies; it starts
        `running` at once, since no worker queue is involved."""
        harness = local.get(body.harness)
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
        attempt = await screen(session, user, body.task)
        if isinstance(attempt, Response):
            return attempt
        attempt.allowed = True
        now = datetime.now(UTC)
        chat = Chat(
            user_id=user.id,
            skill_version_id=version.id,
            harness=harness.id,
            model=body.model,
            model_id=model_id,
            task=body.task,
            billing="local",
            mode=body.mode,
            skill_side=secrets.choice(["a", "b"]) if body.mode == "test" else "a",
            status="running",
            started_at=now,
            last_activity_at=now,
        )
        session.add(chat)
        await session.commit()
        return JSONResponse({"id": str(chat.id), "billing": chat.billing}, status_code=201)

    @r.post("/api/chats")
    async def create_chat(request: Request, body: NewChat) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if user.consented_at is None:
                return error_response(403, "consent_required")
            if body.billing == "local":
                return await create_local_chat(session, user, body)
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
            chat = Chat(
                user_id=user.id,
                skill_version_id=version.id,
                harness=harness.id,
                model=body.model,
                model_id=model_id,
                task=body.task,
                billing=body.billing,
                mode=body.mode,
                # a blind test draws the skill's side; a chat that just uses the skill runs side a alone
                skill_side=secrets.choice(["a", "b"]) if body.mode == "test" else "a",
                status="queued",
            )
            session.add(chat)
            await session.commit()
            return JSONResponse({"id": str(chat.id), "billing": chat.billing}, status_code=201)

    @r.get("/api/chats/{chat_id}")
    async def get_chat(request: Request, chat_id: str) -> Response:
        parsed = _parse_id(chat_id)
        if parsed is None:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            chat = await session.get(Chat, parsed, populate_existing=True)
            if chat is None or not readable(chat, user.id if user else None):
                return _not_found()
            return JSONResponse(await chat_json(session, chat, user), headers=NO_STORE)

    @r.post("/api/chats/{chat_id}/vote")
    async def vote(request: Request, chat_id: str, body: VoteBody) -> Response:
        parsed = _parse_id(chat_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            chat = await session.get(Chat, parsed, with_for_update=True, populate_existing=True)
            if chat is None:
                return _not_found()
            if chat.user_id != user.id:
                return error_response(403, "not_owner")
            if chat.mode != "test" or chat.status != "ready" or chat.vote is not None:
                return error_response(409, "not_votable")
            version = await session.get_one(SkillVersion, chat.skill_version_id)
            skill = await session.get_one(Skill, version.skill_id)
            chat.vote = body.choice
            chat.result = result_from_vote(body.choice, cast(Side, chat.skill_side))
            chat.result_source = "vote"
            chat.counted = is_counted(
                skill_loaded=chat.skill_loaded,
                voter_github_created_at=user.github_created_at,
                voter_login=user.login,
                skill_repo=skill.repo,
                now=datetime.now(UTC),
            )
            chat.status = "voted"
            # the chat is over: ask the worker holding its sandboxes to shut them down
            await session.merge(ChatClosure(chat_id=chat.id))
            await session.commit()
            return JSONResponse(await chat_json(session, chat, user), headers=NO_STORE)

    @r.post("/api/chats/{chat_id}/stop")
    async def stop(request: Request, chat_id: str) -> Response:
        """The owner stops a queued or running chat. It ends there and doesn't count; the worker sees the chat is no
        longer running, cancels its turn and shuts its sandboxes down."""
        parsed = _parse_id(chat_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            chat = await session.get(Chat, parsed, with_for_update=True, populate_existing=True)
            if chat is None:
                return _not_found()
            if chat.user_id != user.id:
                return error_response(403, "not_owner")
            if chat.status not in ("queued", "running"):
                return error_response(409, "not_running")
            chat.status = "void"
            chat.result = None
            chat.result_source = None
            chat.counted = False
            chat.failure = {"side": "both", "reason": "stopped"}
            chat.finished_at = datetime.now(UTC)
            # a follow-up the worker hasn't picked up yet must never run
            await session.execute(
                update(ChatFollowup)
                .where(ChatFollowup.chat_id == chat.id, ChatFollowup.status == "queued")
                .values(status="done")
            )
            await session.merge(ChatClosure(chat_id=chat.id))
            await session.commit()
            return JSONResponse(await chat_json(session, chat, user), headers=NO_STORE)

    @r.post("/api/chats/{chat_id}/messages")
    async def follow_up(request: Request, chat_id: str, body: FollowUpBody) -> Response:
        """Sends the same follow-up message to the chat's sides; the worker runs it like a chat."""
        parsed = _parse_id(chat_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            chat = await session.get(Chat, parsed, populate_existing=True)
            if chat is None:
                return _not_found()
            if chat.user_id != user.id:
                return error_response(403, "not_owner")
            text = body.text.strip()
            if not text or len(text) > MAX_TASK_CHARS:
                return error_response(400, "invalid_message")
            closed = _open_for_follow_up(chat, settings)
            if closed is not None:
                return error_response(409, closed)
            is_local = chat.billing == "local"
            if not is_local and await over_budget(session, settings, user):
                return error_response(429, "daily_limit")
            if not is_local and await paused(session, settings):
                return error_response(503, "paused")

            attempt = await screen(session, user, text)
            if isinstance(attempt, Response):
                return attempt
            attempt.allowed = True

            # Lock the chat and check again: a vote or another follow-up may have landed during moderation.
            chat = await session.get(Chat, parsed, with_for_update=True, populate_existing=True)
            closed = _open_for_follow_up(chat, settings) if chat is not None else "not_ready"
            if chat is None or closed is not None:
                await session.commit()  # keeps the attempt's verdict
                return error_response(409, closed or "not_ready")
            if is_local:
                # the visitor's browser claims the turn and runs it on gg-login; the message is kept with the
                # chat's others, already done, so no worker ever picks it up
                await local_runs.start_follow_up(session, chat, text)
                session.add(ChatFollowup(chat_id=chat.id, turn=chat.turn, text=text, status="done"))
            else:
                chat.turn += 1
                chat.status = "running"
                session.add(ChatFollowup(chat_id=chat.id, turn=chat.turn, text=text))
            await session.commit()
            return JSONResponse({"turn": chat.turn}, status_code=202)

    async def follow(
        chat_id: uuid.UUID, user_id: uuid.UUID | None, resume_after: int
    ) -> AsyncIterator[ServerSentEvent]:
        """Polls the chat and relays what the visitor may see; ends after a final status or if access is lost.

        Each event's SSE id is its position among visible events, as in GET, and the stream sends those after
        position `resume_after`. Which events count as visible is fixed when the stream opens: if the vote
        reveals hidden events while it is open, they aren't sent (the stream closes at that final status and the
        page refetches the chat), so positions already sent never shift.
        """
        last_status: dict[str, Any] | None = None
        revealed: bool | None = None
        mask: re.Pattern[str] | None = None
        seen_row = 0  # internal cursor over ChatEvent.id; never sent
        position = 0
        last_files: dict[str, list[str]] | None = None
        while True:
            async with sessionmaker() as session:
                # Status before events: an event committed before a status change is then always sent with it.
                chat = await session.get(Chat, chat_id, populate_existing=True)
                if chat is None or not readable(chat, user_id):
                    return
                if revealed is None:
                    revealed = shows_all(chat)
                    if not revealed:
                        version = await session.get_one(SkillVersion, chat.skill_version_id)
                        skill = await session.get_one(Skill, version.skill_id)
                        mask = skill_name_pattern(skill.name)
                status = {
                    "status": chat.status,
                    "queue_position": await queue_position(session, chat_id) if chat.status == "queued" else 0,
                }
                rows = (
                    await session.scalars(
                        select(ChatEvent)
                        .where(ChatEvent.chat_id == chat_id, ChatEvent.id > seen_row)
                        .order_by(ChatEvent.id)
                    )
                ).all()
                # a side's files are stored when that side ends, which may be well before the other side does
                made = (
                    await session.execute(
                        select(ChatFile.side, ChatFile.path).where(ChatFile.chat_id == chat_id).order_by(ChatFile.path)
                    )
                ).all()
            files = {side: [path for s, path in made if s == side] for side in SIDES}
            for row in visible_events(rows, revealed=revealed):
                position += 1
                if position > resume_after:
                    data = json.dumps(event_json(row, position, mask))
                    yield ServerSentEvent(event="chat", id=str(position), data=data)
            if rows:
                seen_row = rows[-1].id
            if files != last_files:
                # the first poll sends them too, which is harmless: they match what GET already gave
                last_files = files
                yield ServerSentEvent(event="files", data=json.dumps(files))
            if status != last_status:
                last_status = status
                yield ServerSentEvent(event="status", data=json.dumps(status))
            if status["status"] in FINAL:
                return
            await asyncio.sleep(POLL_S)

    @r.get("/api/chats/{chat_id}/stream")
    async def stream(request: Request, chat_id: str) -> Response:
        parsed = _parse_id(chat_id)
        if parsed is None:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            chat = await session.get(Chat, parsed, populate_existing=True)
            user_id = user.id if user else None
            if chat is None or not readable(chat, user_id):
                return _not_found()
        resume_after = _last_event_id(request.headers.get("last-event-id"))
        return EventSourceResponse(follow(parsed, user_id, resume_after))

    @r.get("/api/chats/{chat_id}/files/{side}/{path:path}")
    async def chat_file(request: Request, chat_id: str, side: str, path: str) -> Response:
        parsed = _parse_id(chat_id)
        if parsed is None or side not in SIDES:
            return _not_found()
        async with sessionmaker() as session:
            user = await current_user(request, session)
            chat = await session.get(Chat, parsed, populate_existing=True)
            if chat is None or not readable(chat, user.id if user else None):
                return _not_found()
            # The URL only selects a stored row; the storage key comes from the row, never from the URL.
            row = await session.get(ChatFile, (parsed, side, path))
            if row is None:
                return _not_found()
            key = row.storage_key
        try:
            data = await files.get(key)
        except (OSError, ValueError) as exc:
            log.warning("chat %s: file %s/%s unreadable: %s", parsed, side, path, type(exc).__name__)
            return _not_found()

        media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        headers = {"Content-Security-Policy": FILE_CSP, "X-Content-Type-Options": "nosniff", **NO_STORE}
        if media_type.startswith("text/") or media_type in TEXT_MEDIA_TYPES:
            media_type += "; charset=utf-8"
        else:
            headers["Content-Disposition"] = f"attachment; filename*=utf-8''{quote(posixpath.basename(path))}"
        return Response(data, media_type=media_type, headers=headers)

    @r.get("/api/preview/{chat_id}/{side}/{key}/{path:path}")
    async def preview_file(chat_id: str, side: str, key: str, path: str) -> Response:
        """An answer's file for the sandboxed preview frame, authorized by the signed link instead of a cookie."""
        parsed = _parse_id(chat_id)
        if parsed is None or side not in SIDES:
            return _not_found()
        if not preview_key_valid(settings.secret_key, parsed, side, key, datetime.now(UTC)):
            return _not_found()
        async with sessionmaker() as session:
            row = await session.get(ChatFile, (parsed, side, path))
            if row is None:
                return _not_found()
            storage_key = row.storage_key
        try:
            data = await files.get(storage_key)
        except (OSError, ValueError) as exc:
            log.warning("chat %s: preview file %s/%s unreadable: %s", parsed, side, path, type(exc).__name__)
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

    async def local_call(request: Request, chat_id: str, call) -> Response:
        """Runs one step of a local chat's turn for its owner, turning a LocalRunError into its error response."""
        parsed = _parse_id(chat_id)
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            if parsed is None:
                return _not_found()
            try:
                return await call(session, parsed, user)
            except local_runs.LocalRunError as e:
                return error_response(e.status, e.code)

    @r.post("/api/chats/{chat_id}/local/claim")
    async def local_claim(request: Request, chat_id: str) -> Response:
        """Hands the owner's browser the chat's current turn to run on gg-login, once."""

        async def call(session: AsyncSession, parsed: uuid.UUID, user: User) -> Response:
            spec = await local_runs.claim(session, parsed, user.id, local, chat_max_s=settings.chat_max_s)
            return JSONResponse(spec, headers=NO_STORE)

        return await local_call(request, chat_id, call)

    @r.post("/api/chats/{chat_id}/local/{side}/lines")
    async def local_lines(request: Request, chat_id: str, side: str, body: LocalLines) -> Response:
        """A batch of one side's CLI output lines, as gg-login read them; an empty batch keeps the run alive."""

        async def call(session: AsyncSession, parsed: uuid.UUID, user: User) -> Response:
            stored = await local_runs.ingest(session, parsed, user.id, side, body.run_id, body.lines, local, streams)
            return JSONResponse({"stored": stored})

        return await local_call(request, chat_id, call)

    @r.put("/api/chats/{chat_id}/local/{side}/files/{path:path}")
    async def local_file(request: Request, chat_id: str, side: str, path: str, run_id: str) -> Response:
        """One file a side made on the visitor's computer, as raw bytes."""
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > local_runs.MAX_FILE_BYTES:
            return error_response(413, "too_large")
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > local_runs.MAX_FILE_BYTES:
                return error_response(413, "too_large")

        async def call(session: AsyncSession, parsed: uuid.UUID, user: User) -> Response:
            await local_runs.store_file(session, files, parsed, user.id, side, run_id, path, bytes(data), local)
            return Response(status_code=204)

        return await local_call(request, chat_id, call)

    @r.post("/api/chats/{chat_id}/local/{side}/done")
    async def local_done(request: Request, chat_id: str, side: str, body: LocalDone) -> Response:
        """How one side's CLI ended. When it is the last side, the turn's outcome is saved."""

        async def call(session: AsyncSession, parsed: uuid.UUID, user: User) -> Response:
            finished = await local_runs.side_done(
                session,
                parsed,
                user.id,
                side,
                body.run_id,
                exit_code=body.exit_code,
                error=body.error,
                version=body.version,
                message=body.message,
                harnesses=local,
                streams=streams,
                files=files,
            )
            return JSONResponse({"turn_finished": finished})

        return await local_call(request, chat_id, call)

    @r.get("/api/my/chats")
    async def my_chats(request: Request) -> Response:
        async with sessionmaker() as session:
            user = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            rows = (
                await session.execute(
                    select(Chat.id, Chat.task, Chat.created_at)
                    .where(Chat.user_id == user.id)
                    .order_by(Chat.created_at.desc(), Chat.id.desc())
                    .limit(MY_CHATS_LIMIT)
                )
            ).all()
        return JSONResponse(
            [
                {"id": str(chat_id), "title": task[:TITLE_CHARS], "created_at": created_at.isoformat()}
                for chat_id, task, created_at in rows
            ],
            headers=NO_STORE,
        )

    return r
