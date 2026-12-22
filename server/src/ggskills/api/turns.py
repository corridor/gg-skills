"""The AI in a repo round: its chats with the visitor, read live, and the turns the visitor's browser runs on gg-login.
A message is sent from the round (api/rounds.py)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Mapping
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ggskills.api.auth import Sessionmaker, current_user, error_response
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatEvent, ChatFollowup, Skill, SkillVersion, User
from ggskills.harness.base import Harness
from ggskills.rounds import turns

POLL_S = 0.5
NO_STORE = {"Cache-Control": "private, no-store"}
# longer than any event id; a longer Last-Event-ID isn't one
MAX_ID_DIGITS = 18


class LinesBody(BaseModel):
    run_id: str
    lines: list[str] = []


class DoneBody(BaseModel):
    run_id: str
    exit_code: int | None = None
    error: turns.TurnError | None = None
    version: str | None = None
    message: str | None = None
    # the text files left in the workspace, and whether that is all of them
    files: dict[str, str] | None = None
    files_complete: bool = True


def event_json(row: ChatEvent) -> dict[str, Any]:
    return {"id": row.id, "turn": row.turn, "kind": row.kind, "payload": row.payload}


def last_event_id(raw: str | None) -> int:
    """The event to resume after; anything that isn't an id means from the start."""
    return int(raw) if raw and raw.isascii() and raw.isdigit() and len(raw) <= MAX_ID_DIGITS else 0


async def _events(session: AsyncSession, chat_id: uuid.UUID, after: int = 0) -> list[ChatEvent]:
    query = select(ChatEvent).where(ChatEvent.chat_id == chat_id, ChatEvent.id > after, ChatEvent.kind != "init")
    return list((await session.scalars(query.order_by(ChatEvent.id))).all())


def router(settings: Settings, sessionmaker: Sessionmaker, harnesses: Mapping[str, Harness]) -> APIRouter:
    r = APIRouter()
    streams = turns.EventStreams()

    async def own_chat(session: AsyncSession, request: Request, chat_id: uuid.UUID) -> Chat | None:
        user = await current_user(request, session)
        chat = await session.get(Chat, chat_id, populate_existing=True)
        if chat is None or user is None or chat.mode != "round" or chat.user_id != user.id:
            return None
        return chat

    async def chat_json(session: AsyncSession, chat: Chat) -> dict[str, Any]:
        skill = None
        if chat.skill_version_id is not None:
            skill = await session.scalar(
                select(Skill.name)
                .join(SkillVersion, SkillVersion.skill_id == Skill.id)
                .where(SkillVersion.id == chat.skill_version_id)
            )
        later = await session.scalars(
            select(ChatFollowup).where(ChatFollowup.chat_id == chat.id).order_by(ChatFollowup.turn)
        )
        harness = harnesses.get(chat.harness)
        return {
            "id": str(chat.id),
            "status": chat.status,
            "agent": harness.label if harness is not None else chat.harness,
            "model": chat.model,
            "skill": skill,
            "turn": chat.turn,
            # what the visitor sent, one per turn
            "messages": [
                {"turn": 1, "text": chat.task},
                *({"turn": f.turn, "text": f.text} for f in later),
            ],
            "events": [event_json(row) for row in await _events(session, chat.id)],
            "failure_reason": (chat.failure or {}).get("reason"),
        }

    @r.get("/api/rounds/chats/{chat_id}")
    async def get_chat(request: Request, chat_id: uuid.UUID) -> Response:
        async with sessionmaker() as session:
            chat = await own_chat(session, request, chat_id)
            if chat is None:
                return error_response(404, "not_found")
            return JSONResponse(await chat_json(session, chat), headers=NO_STORE)

    async def follow(chat_id: uuid.UUID, seen: int) -> AsyncIterator[ServerSentEvent]:
        """Polls the chat and relays its events after `seen`, and each change of status; ends when the chat does."""
        last_status: str | None = None
        while True:
            async with sessionmaker() as session:
                # status before events: an event committed before a status change is then always sent with it
                chat = await session.get(Chat, chat_id, populate_existing=True)
                if chat is None:
                    return
                status = chat.status
                rows = await _events(session, chat_id, seen)
            for row in rows:
                seen = row.id
                yield ServerSentEvent(event="chat", id=str(row.id), data=json.dumps(event_json(row)))
            if status != last_status:
                last_status = status
                yield ServerSentEvent(event="status", data=json.dumps({"status": status}))
            if status == "void":
                return
            await asyncio.sleep(POLL_S)

    @r.get("/api/rounds/chats/{chat_id}/stream")
    async def stream(request: Request, chat_id: uuid.UUID) -> Response:
        async with sessionmaker() as session:
            if await own_chat(session, request, chat_id) is None:
                return error_response(404, "not_found")
        return EventSourceResponse(follow(chat_id, last_event_id(request.headers.get("last-event-id"))))

    async def step(request: Request, call) -> Response:
        """Runs one step of a turn for the signed-in visitor, turning a TurnRefused into its error response."""
        async with sessionmaker() as session:
            user: User | None = await current_user(request, session)
            if user is None:
                return error_response(401, "login_required")
            try:
                return JSONResponse(await call(session, user), headers=NO_STORE)
            except turns.TurnRefused as e:
                return error_response(e.status, e.code)

    @r.post("/api/rounds/chats/{chat_id}/stop")
    async def stop(request: Request, chat_id: uuid.UUID) -> Response:
        async def call(session: AsyncSession, user: User) -> dict[str, Any]:
            await turns.stop(session, chat_id, user.id)
            return {"status": "void"}

        return await step(request, call)

    @r.post("/api/rounds/chats/{chat_id}/claim")
    async def claim(request: Request, chat_id: uuid.UUID) -> Response:
        """Hands the visitor's browser the chat's current turn to run on gg-login, once."""

        async def call(session: AsyncSession, user: User) -> dict[str, Any]:
            return await turns.claim(session, chat_id, user.id, harnesses, timeout_s=settings.chat_max_s)

        return await step(request, call)

    @r.post("/api/rounds/chats/{chat_id}/lines")
    async def lines(request: Request, chat_id: uuid.UUID, body: LinesBody) -> Response:
        """A batch of the CLI's output lines; an empty batch keeps the turn alive."""

        async def call(session: AsyncSession, user: User) -> dict[str, Any]:
            stored = await turns.ingest(session, chat_id, user.id, body.run_id, body.lines, harnesses, streams)
            return {"stored": stored}

        return await step(request, call)

    @r.post("/api/rounds/chats/{chat_id}/done")
    async def done(request: Request, chat_id: uuid.UUID, body: DoneBody) -> Response:
        """How the CLI ended, and the files it left. `again`: the turn is to be claimed and run once more."""

        async def call(session: AsyncSession, user: User) -> dict[str, Any]:
            finished = await turns.finish(
                session,
                chat_id,
                user.id,
                body.run_id,
                exit_code=body.exit_code,
                error=body.error,
                version=body.version,
                message=body.message,
                left=body.files,
                left_complete=body.files_complete,
                streams=streams,
            )
            return {"again": not finished}

        return await step(request, call)

    return r
