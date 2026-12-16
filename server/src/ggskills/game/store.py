"""Reading and writing Imposter's puzzles, players and plays."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, Field, HttpUrl, TypeAdapter
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import GamePlay, GamePlayer, GamePuzzle, User
from ggskills.game import rules


class HumanAnswer(BaseModel):
    text: str = Field(min_length=1)
    author: str = Field(min_length=1)
    year: int
    url: HttpUrl
    license: str = Field(min_length=1)
    license_url: HttpUrl


class NewPuzzle(BaseModel):
    """One round as `ggskills game add` reads it."""

    category: str = Field(min_length=1)
    question: str = Field(min_length=1)
    year: int
    source_name: str = Field(min_length=1)
    source_url: HttpUrl
    humans: list[HumanAnswer] = Field(min_length=4, max_length=4)
    skill_name: str = Field(min_length=1)
    skill_url: HttpUrl
    skill_does: str = Field(min_length=1)
    model: str = Field(min_length=1)
    ai_with_skill: str = Field(min_length=1)
    ai_without_skill: str = Field(min_length=1)


def _all_different(rounds: list[NewPuzzle]) -> list[NewPuzzle]:
    for field in ("category", "skill_name"):
        if len({getattr(r, field) for r in rounds}) < len(rounds):
            raise ValueError(f"every round of a day needs its own {field}")
    return rounds


NewDay = Annotated[
    list[NewPuzzle], Field(min_length=rules.ROUNDS, max_length=rules.ROUNDS), AfterValidator(_all_different)
]
NewDays = TypeAdapter(list[NewDay])


async def add_days(session: AsyncSession, days: list[list[NewPuzzle]], start: date) -> list[GamePuzzle]:
    """Puts the days one after another, from `start` or the day after the last one, whichever is later."""
    number, last = (await session.execute(select(func.max(GamePuzzle.number), func.max(GamePuzzle.day)))).one()
    first = max(start, last + timedelta(days=1)) if last else start
    rows = [
        GamePuzzle(
            number=(number or 0) + i + 1, round=n, day=first + timedelta(days=i), **puzzle.model_dump(mode="json")
        )
        for i, rounds in enumerate(days)
        for n, puzzle in enumerate(rounds, 1)
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def rounds_of(session: AsyncSession, number: int) -> list[GamePuzzle]:
    return list(await session.scalars(select(GamePuzzle).where(GamePuzzle.number == number).order_by(GamePuzzle.round)))


async def current_rounds(session: AsyncSession, today: date) -> list[GamePuzzle]:
    """Today's rounds, or the latest day's if we have run out."""
    number = await session.scalar(select(func.max(GamePuzzle.number)).where(GamePuzzle.day <= today))
    return await rounds_of(session, number) if number else []


async def plays_of(session: AsyncSession, player_id: uuid.UUID, number: int) -> dict[uuid.UUID, GamePlay]:
    """The player's plays of one day, by puzzle."""
    plays = await session.scalars(
        select(GamePlay)
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .where(GamePlay.player_id == player_id, GamePuzzle.number == number)
    )
    return {p.puzzle_id: p for p in plays}


async def next_day(session: AsyncSession, today: date) -> date | None:
    return await session.scalar(select(func.min(GamePuzzle.day)).where(GamePuzzle.day > today))


async def player_for_user(session: AsyncSession, user_id: uuid.UUID) -> GamePlayer:
    await session.execute(
        insert(GamePlayer)
        .values(id=uuid.uuid4(), user_id=user_id)
        .on_conflict_do_nothing(index_elements=[GamePlayer.user_id])
    )
    return (await session.scalars(select(GamePlayer).where(GamePlayer.user_id == user_id))).one()


async def join_player(session: AsyncSession, player_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Moves what a browser played before sign-in to the user. Where both played a puzzle, the user's play stays."""
    browser = await session.scalar(select(GamePlayer).where(GamePlayer.id == player_id).with_for_update())
    if browser is None or browser.user_id is not None:
        return
    mine = await player_for_user(session, user_id)
    played = select(GamePlay.puzzle_id).where(GamePlay.player_id == mine.id).scalar_subquery()
    await session.execute(
        update(GamePlay)
        .where(GamePlay.player_id == browser.id, GamePlay.puzzle_id.not_in(played))
        .values(player_id=mine.id)
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(GamePlayer).where(GamePlayer.id == browser.id).execution_options(synchronize_session=False)
    )
    session.expire_all()


async def start_play(
    session: AsyncSession, puzzle: GamePuzzle, player_id: uuid.UUID, with_skill: bool, now: datetime
) -> GamePlay:
    """Starts the clock, once: starting again returns the play as it is."""
    await session.execute(
        insert(GamePlay)
        .values(
            puzzle_id=puzzle.id,
            player_id=player_id,
            with_skill=with_skill,
            shown=rules.new_order(),
            guesses=[],
            started_at=now,
        )
        .on_conflict_do_nothing()
    )
    return await session.get_one(GamePlay, (puzzle.id, player_id))


async def streaks(session: AsyncSession, player_ids: list[uuid.UUID], current: date) -> dict[uuid.UUID, int]:
    if not player_ids:
        return {}
    days = list(await session.scalars(select(GamePuzzle.day).distinct().where(GamePuzzle.day <= current)))
    finished: dict[uuid.UUID, set[date]] = {p: set() for p in player_ids}
    rows = await session.execute(
        select(GamePlay.player_id, GamePuzzle.day)
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .where(GamePlay.player_id.in_(player_ids), GamePlay.finished_at.is_not(None))
        .group_by(GamePlay.player_id, GamePuzzle.day)
        .having(func.count() == rules.ROUNDS)
    )
    for player_id, day in rows:
        finished[player_id].add(day)
    return {p: rules.streak(days, done, current) for p, done in finished.items()}


async def first_try_rate(session: AsyncSession, puzzle_id: uuid.UUID, with_skill: bool) -> float | None:
    """The share of players of this version who found the AI first time; None until enough have played."""
    plays, first = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(GamePlay.found.is_(True), func.jsonb_array_length(GamePlay.guesses) == 1),
            ).where(
                GamePlay.puzzle_id == puzzle_id, GamePlay.with_skill == with_skill, GamePlay.finished_at.is_not(None)
            )
        )
    ).one()
    return first / plays if plays >= rules.MIN_PLAYS_FOR_RATE else None


@dataclass(frozen=True)
class Finisher:
    player_id: uuid.UUID
    login: str
    key: tuple[int, int]
    # per round, in order
    stars: list[int]


async def finishers(session: AsyncSession, number: int) -> list[Finisher]:
    """Signed-in players who finished every round of the day, best first."""
    rows = await session.execute(
        select(GamePlay, User.login)
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .join(GamePlayer, GamePlayer.id == GamePlay.player_id)
        .join(User, User.id == GamePlayer.user_id)
        .where(GamePuzzle.number == number, GamePlay.finished_at.is_not(None))
        .order_by(GamePuzzle.round)
    )
    players: dict[uuid.UUID, tuple[str, list[GamePlay]]] = {}
    for play, login in rows:
        players.setdefault(play.player_id, (login, []))[1].append(play)
    done = [
        Finisher(player_id, login, rules.rank_key(plays), [rules.stars(p) for p in plays])
        for player_id, (login, plays) in players.items()
        if len(plays) == rules.ROUNDS
    ]
    return sorted(done, key=lambda f: (f.key, f.login.casefold()))


async def named_players(session: AsyncSession, number: int) -> list[tuple[uuid.UUID, str]]:
    """Signed-in players who could have a streak: they finished a round of this game or the one before."""
    rows = await session.execute(
        select(GamePlayer.id, User.login)
        .join(User, User.id == GamePlayer.user_id)
        .where(
            GamePlayer.id.in_(
                select(GamePlay.player_id)
                .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
                .where(GamePuzzle.number.in_((number, number - 1)), GamePlay.finished_at.is_not(None))
            )
        )
    )
    return [(player_id, login) for player_id, login in rows]


@dataclass(frozen=True)
class Result:
    skill: str
    with_skill: bool
    puzzles: int
    plays: int
    first_try: int


async def results(session: AsyncSession) -> list[Result]:
    """Per skill, how often players found its AI answers first time, against the same AI without the skill."""
    rows: Any = await session.execute(
        select(
            GamePuzzle.skill_name,
            GamePlay.with_skill,
            func.count(GamePuzzle.id.distinct()),
            func.count(),
            func.count().filter(GamePlay.guesses[0].as_integer() == rules.AI),
        )
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .where(func.jsonb_array_length(GamePlay.guesses) > 0)
        .group_by(GamePuzzle.skill_name, GamePlay.with_skill)
        .order_by(GamePuzzle.skill_name, GamePlay.with_skill.desc())
    )
    return [Result(*row) for row in rows]
