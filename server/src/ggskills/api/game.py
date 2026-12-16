"""Imposter, the daily game: five rounds, each with five answers to one question, one of them by AI. Anyone can play;
signed-in players are ranked. Nothing sent before a round ends says which answer is the AI's, who wrote the others, or
names the skill."""

import random
import uuid
from datetime import UTC, date, datetime, time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api.auth import SESSION_PLAYER, Sessionmaker, current_user, error_response
from ggskills.db.models import GamePlay, GamePlayer, GamePuzzle
from ggskills.game import rules, store

BOARD_ROWS = 50


class RoundBody(BaseModel):
    number: int
    round: int = Field(ge=1, le=rules.ROUNDS)


class GuessBody(RoundBody):
    # where the answer is in the player's own order
    position: int = Field(ge=0, lt=rules.ANSWERS)


def _private(body: dict[str, Any]) -> JSONResponse:
    return JSONResponse(body, headers={"Cache-Control": "private, no-store"})


def utc_now() -> datetime:
    return datetime.now(UTC)


async def current_player(request: Request, session: AsyncSession, *, create: bool = False) -> uuid.UUID | None:
    user = await current_user(request, session)
    if user is not None:
        if create:
            return (await store.player_for_user(session, user.id)).id
        return await session.scalar(select(GamePlayer.id).where(GamePlayer.user_id == user.id))
    raw = request.session.get(SESSION_PLAYER)
    if isinstance(raw, str):
        try:
            found = await session.scalar(
                select(GamePlayer.id).where(GamePlayer.id == uuid.UUID(raw), GamePlayer.user_id.is_(None))
            )
        except ValueError:
            found = None
        if found is not None:
            return found
    if not create:
        return None
    player = GamePlayer(id=uuid.uuid4())
    session.add(player)
    await session.flush()
    request.session[SESSION_PLAYER] = str(player.id)
    return player.id


def router(sessionmaker: Sessionmaker) -> APIRouter:
    r = APIRouter()

    async def play_json(session: AsyncSession, puzzle: GamePuzzle, play: GamePlay) -> dict[str, Any]:
        done = play.finished_at is not None
        answers = []
        for answer in play.shown:
            entry: dict[str, Any] = {"text": rules.answer_text(puzzle, play.with_skill, answer), "by": None}
            if done or answer in play.guesses:
                entry["by"] = "ai" if answer == rules.AI else "person"
            if done and answer != rules.AI:
                person = puzzle.humans[answer]
                entry["credit"] = {k: person[k] for k in ("author", "year", "url", "license", "license_url")}
            answers.append(entry)
        body: dict[str, Any] = {
            "question": puzzle.question,
            "year": puzzle.year,
            "answers": answers,
            "tries": len(play.guesses),
            "max_tries": rules.MAX_TRIES,
            "elapsed_ms": rules.elapsed_ms(play, utc_now()),
            "done": done,
            "found": play.found,
            "stars": rules.stars(play) if done else None,
            "reveal": None,
        }
        if done:
            body["reveal"] = {
                "with_skill": play.with_skill,
                "skill": {"name": puzzle.skill_name, "url": puzzle.skill_url, "does": puzzle.skill_does},
                "model": puzzle.model,
                "other_text": rules.answer_text(puzzle, not play.with_skill, rules.AI),
                "first_try_rate": await store.first_try_rate(session, puzzle.id, play.with_skill),
            }
        return body

    async def game_json(session: AsyncSession, rounds: list[GamePuzzle], player: uuid.UUID | None) -> dict[str, Any]:
        first = rounds[0]
        plays = await store.plays_of(session, player, first.number) if player else {}
        upcoming = await store.next_day(session, utc_now().date())
        streaks = await store.streaks(session, [player], first.day) if player else {}
        result = None
        if len(plays) == len(rounds) and all(p.finished_at for p in plays.values()):
            key = rules.rank_key(plays.values())
            ranked = await store.finishers(session, first.number)
            result = {
                "stars": -key[0],
                "time_ms": key[1],
                "rank": 1 + sum(f.key < key for f in ranked if f.player_id != player),
            }
        return {
            "number": first.number,
            "day": first.day.isoformat(),
            "next_at": datetime.combine(upcoming, time(), UTC).isoformat() if upcoming else None,
            "streak": streaks.get(player, 0) if player else 0,
            "rounds": [
                {
                    "category": puzzle.category,
                    "play": await play_json(session, puzzle, plays[puzzle.id]) if puzzle.id in plays else None,
                }
                for puzzle in rounds
            ],
            "result": result,
        }

    @r.get("/api/game")
    async def game(request: Request) -> Response:
        """The current game. A round's question stays back until the player starts it, because its clock starts then."""
        async with sessionmaker() as session:
            rounds = await store.current_rounds(session, utc_now().date())
            if not rounds:
                return error_response(404, "no_puzzle")
            return _private(await game_json(session, rounds, await current_player(request, session)))

    @r.post("/api/game/start")
    async def start(request: Request, body: RoundBody) -> Response:
        async with sessionmaker() as session:
            # by number, so a game begun before midnight can still be finished after it
            rounds = await store.rounds_of(session, body.number)
            if not rounds or rounds[0].day > utc_now().date():
                return error_response(404, "no_puzzle")
            player = await current_player(request, session, create=True)
            assert player is not None
            plays = await store.plays_of(session, player, body.number)
            for earlier in rounds[: body.round - 1]:
                play = plays.get(earlier.id)
                if play is None or play.finished_at is None:
                    return error_response(409, "round_locked")
            await store.start_play(session, rounds[body.round - 1], player, random.random() < 0.5, utc_now())
            await session.commit()
            return _private(await game_json(session, rounds, player))

    @r.post("/api/game/guess")
    async def guess(request: Request, body: GuessBody) -> Response:
        async with sessionmaker() as session:
            player = await current_player(request, session)
            rounds = await store.rounds_of(session, body.number)
            play = (
                await session.get(
                    GamePlay, (rounds[body.round - 1].id, player), with_for_update=True, populate_existing=True
                )
                if rounds and player
                else None
            )
            if play is None:
                return error_response(404, "not_started")
            answer = play.shown[body.position]
            # a guess sent twice, or after the end, changes nothing
            if play.finished_at is None and answer not in play.guesses:
                rules.guess(play, answer, utc_now())
                await session.commit()
            return _private(await game_json(session, rounds, player))

    @r.get("/api/game/leaderboard")
    async def leaderboard(request: Request) -> Response:
        """Today's best, by most stars and then time, and the longest streaks."""
        async with sessionmaker() as session:
            rounds = await store.current_rounds(session, utc_now().date())
            if not rounds:
                return error_response(404, "no_puzzle")
            me = await current_player(request, session)
            number: int = rounds[0].number
            current: date = rounds[0].day
            named = await store.named_players(session, number)
            days = await store.streaks(session, [p for p, _ in named], current)
            today: list[dict[str, Any]] = [
                {
                    "rank": i,
                    "login": f.login,
                    "stars": -f.key[0],
                    "rounds": f.stars,
                    "time_ms": f.key[1],
                    "streak": days.get(f.player_id, 0),
                    "you": f.player_id == me,
                }
                for i, f in enumerate(await store.finishers(session, number), 1)
            ]
            by_streak = sorted(((days[p], login, p) for p, login in named), key=lambda s: (-s[0], s[1].casefold()))
            streaks: list[dict[str, Any]] = [
                {"rank": i, "login": login, "streak": n, "you": p == me}
                for i, (n, login, p) in enumerate(by_streak, 1)
                if n
            ]
            return _private(
                {
                    "number": number,
                    "day": current.isoformat(),
                    # the top rows, and the player's own wherever it is
                    "today": [row for row in today if row["rank"] <= BOARD_ROWS or row["you"]],
                    "streaks": [row for row in streaks if row["rank"] <= BOARD_ROWS or row["you"]],
                }
            )

    return r
