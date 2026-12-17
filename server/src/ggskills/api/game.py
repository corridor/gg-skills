"""The daily game. Its rounds are of two kinds: Imposter, five answers of which one is by AI, and "Pick your partner",
two AI answers of which one had a skill. Anyone can play; signed-in players are ranked. Nothing sent before a round ends
says which answer is which, who wrote it, or names the skill."""

import random
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api.auth import SESSION_PLAYER, Sessionmaker, current_user, error_response
from ggskills.db.models import GamePlay, GamePlayer, GamePuzzle
from ggskills.game import rules, store

BOARD_ROWS = 20


class RoundBody(BaseModel):
    number: int
    round: int = Field(ge=1, le=rules.MAX_ROUNDS)


class GuessBody(RoundBody):
    # where the answer is in the player's own order
    position: int = Field(ge=0, lt=rules.ANSWERS)
    # how many guesses the player had made before this one, so one sent twice counts once
    turn: int = Field(ge=0)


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
                select(GamePlayer.id).where(
                    GamePlayer.id == uuid.UUID(raw), GamePlayer.user_id.is_(None), GamePlayer.joined_to.is_(None)
                )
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
        paused = play.paused_at is not None
        answers = []
        # while the clock is stopped there is nothing to read
        for answer in [] if paused else play.shown:
            entry: dict[str, Any] = {"text": rules.answer_text(puzzle, play.with_skill, answer), "by": None}
            if puzzle.kind == rules.BETTER:
                if done:
                    entry["by"] = "skill" if answer == rules.SKILLED else "plain"
            elif done or answer in play.guesses:
                entry["by"] = "ai" if answer == rules.AI else "person"
                if done and answer != rules.AI:
                    person = puzzle.humans[answer]
                    entry["credit"] = {k: person[k] for k in ("author", "year", "url", "license", "license_url")}
            answers.append(entry)
        body: dict[str, Any] = {
            "kind": puzzle.kind,
            "question": "" if paused else puzzle.question,
            "year": puzzle.year,
            "answers": answers,
            "tries": len(play.guesses),
            "elapsed_ms": rules.elapsed_ms(play, utc_now()),
            "paused": paused,
            "done": done,
            "found": play.found,
            "stars": rules.stars(puzzle.kind, play) if done else None,
            "max_stars": rules.max_stars(puzzle.kind),
            "reveal": None,
        }
        skill = {"name": puzzle.skill_name, "url": puzzle.skill_url, "does": puzzle.skill_does}
        if puzzle.kind == rules.BETTER:
            body["favorite"] = play.shown.index(play.guesses[0]) if done else None
            if done:
                body["reveal"] = {
                    "skill": skill,
                    "model": puzzle.model,
                    "liked_rate": await store.liked_rate(session, puzzle.id),
                }
            return body
        body["max_tries"] = rules.MAX_TRIES
        if done:
            body["reveal"] = {
                "with_skill": play.with_skill,
                "skill": skill,
                "model": puzzle.model,
                "first_try_rate": await store.first_try_rate(session, puzzle.id, play.with_skill),
            }
        return body

    async def game_json(session: AsyncSession, rounds: list[GamePuzzle], player: uuid.UUID | None) -> dict[str, Any]:
        first = rounds[0]
        plays = await store.plays_of(session, player, first.number) if player else {}
        upcoming = await store.next_day(session, utc_now().date())
        result = None
        if first.retired_at is None and len(plays) == len(rounds) and all(p.finished_at for p in plays.values()):
            stars, time_ms = rules.day_score((puzzle.kind, plays[puzzle.id]) for puzzle in rounds)
            week = await store.standings(session, first.day, also=player)
            result = {
                "stars": stars,
                "max_stars": sum(rules.max_stars(puzzle.kind) for puzzle in rounds),
                "time_ms": time_ms,
                "rank": next(i for i, s in enumerate(week, 1) if s.player_id == player),
            }
        return {
            "number": first.number,
            "day": first.day.isoformat(),
            "next_at": datetime.combine(upcoming, time(), UTC).isoformat() if upcoming else None,
            "streak": await store.streak(session, player, first.day) if player else 0,
            "rounds": [
                {
                    "kind": puzzle.kind,
                    # a round says nothing more about itself until it is opened
                    "category": puzzle.category if puzzle.id in plays else None,
                    "play": await play_json(session, puzzle, plays[puzzle.id]) if puzzle.id in plays else None,
                }
                for puzzle in rounds
            ],
            "result": result,
        }

    async def is_open(session: AsyncSession, first: GamePuzzle) -> bool:
        """Today's game and yesterday's. An older day can't be made up for later, which would fake a streak."""
        if first.retired_at is not None:
            return False
        today = utc_now().date()
        if today - timedelta(days=1) <= first.day <= today:
            return True
        current = await store.current_rounds(session, today)
        return first.number == current[0].number if current else False

    async def own_play(
        session: AsyncSession, rounds: list[GamePuzzle], player: uuid.UUID | None, number: int
    ) -> GamePlay | None:
        if number > len(rounds) or player is None:
            return None
        key = (rounds[number - 1].id, player)
        return await session.get(GamePlay, key, with_for_update=True, populate_existing=True)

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
            if body.round > len(rounds) or not await is_open(session, rounds[0]):
                return error_response(404, "no_puzzle")
            player = await current_player(request, session, create=True)
            assert player is not None
            puzzle = rounds[body.round - 1]
            with_skill = puzzle.kind == rules.BETTER or random.random() < 0.5
            await store.start_play(session, puzzle, player, with_skill, utc_now())
            await session.commit()
            return _private(await game_json(session, rounds, player))

    @r.post("/api/game/pause")
    async def pause(request: Request, body: RoundBody) -> Response:
        """Stops a round's clock until it is started again."""
        async with sessionmaker() as session:
            player = await current_player(request, session)
            rounds = await store.rounds_of(session, body.number)
            play = await own_play(session, rounds, player, body.round)
            if play is None:
                return error_response(404, "not_started")
            now = utc_now()
            if rules.pause(play, now):
                store.record(session, play, "pause", now)
            await session.commit()
            return _private(await game_json(session, rounds, player))

    @r.post("/api/game/guess")
    async def guess(request: Request, body: GuessBody) -> Response:
        async with sessionmaker() as session:
            player = await current_player(request, session)
            rounds = await store.rounds_of(session, body.number)
            play = await own_play(session, rounds, player, body.round)
            if play is None:
                return error_response(404, "not_started")
            if body.position >= len(play.shown):
                return error_response(422, "no_such_answer")
            # a guess sent twice, during a pause or after the end changes nothing
            if play.finished_at is None and play.paused_at is None and body.turn == len(play.guesses):
                now, answer = utc_now(), play.shown[body.position]
                if rules.guess(rounds[body.round - 1].kind, play, answer, now):
                    store.record(session, play, "guess", now, answer)
                await session.commit()
            return _private(await game_json(session, rounds, player))

    @r.get("/api/game/leaderboard")
    async def leaderboard(request: Request) -> Response:
        """The week's best, by points and then time."""
        async with sessionmaker() as session:
            today = utc_now().date()
            rounds = await store.current_rounds(session, today)
            if not rounds:
                return error_response(404, "no_puzzle")
            current: date = rounds[0].day
            me = await current_player(request, session)
            week = [s for s in await store.standings(session, current) if s.name is not None]
            mine = next((i for i, s in enumerate(week, 1) if s.player_id == me), None)
            rows: list[dict[str, Any]] = [
                {
                    "rank": i,
                    "name": s.name,
                    "points": s.points,
                    "streak": s.streak,
                    "level": s.level,
                    "you": i == mine,
                }
                for i, s in enumerate(week, 1)
                # the top, and the player with whoever is next to beat
                if i <= BOARD_ROWS or (mine and mine - 1 <= i <= mine)
            ]
            return _private(
                {
                    "days_left": max(0, (rules.week_start(current) + timedelta(days=7) - today).days),
                    "rows": rows,
                    "levels": [{"name": name, "points": least} for name, least in rules.LEVELS],
                }
            )

    return r
