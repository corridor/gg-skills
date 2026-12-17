"""Reading and writing the daily game's puzzles, players and plays."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, Field, HttpUrl, TypeAdapter, model_validator
from sqlalchemy import case, delete, func, or_, select, update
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
    kind: Literal["imposter", "better"] = "imposter"
    question: str = Field(min_length=1)
    year: int | None = None
    source_name: str | None = Field(default=None, min_length=1)
    source_url: HttpUrl | None = None
    humans: list[HumanAnswer] = []
    skill_name: str = Field(min_length=1)
    skill_url: HttpUrl
    skill_does: str = Field(min_length=1)
    model: str = Field(min_length=1)
    ai_with_skill: str = Field(min_length=1)
    ai_without_skill: str = Field(min_length=1)

    @model_validator(mode="after")
    def _people_only_in_imposter(self) -> Self:
        if self.kind == rules.IMPOSTER:
            if len(self.humans) != rules.AI or not (self.year and self.source_name and self.source_url):
                raise ValueError("an imposter round needs four humans, a year, a source_name and a source_url")
        elif self.humans:
            raise ValueError("a better round has no humans in it")
        return self


def _a_fair_day(rounds: list[NewPuzzle]) -> list[NewPuzzle]:
    for field in ("category", "skill_name"):
        if len({getattr(r, field) for r in rounds}) < len(rounds):
            raise ValueError(f"every round of a day needs its own {field}")
    if all(r.kind == rules.BETTER for r in rounds):
        raise ValueError("a day needs an imposter round, where its stars come from")
    return rounds


NewDay = Annotated[
    list[NewPuzzle], Field(min_length=rules.MIN_ROUNDS, max_length=rules.MAX_ROUNDS), AfterValidator(_a_fair_day)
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
    """Starts the clock, once: starting again only takes it off pause."""
    await session.execute(
        insert(GamePlay)
        .values(
            puzzle_id=puzzle.id,
            player_id=player_id,
            with_skill=with_skill,
            shown=rules.new_order(puzzle.kind),
            guesses=[],
            started_at=now,
        )
        .on_conflict_do_nothing()
    )
    play = await session.get_one(GamePlay, (puzzle.id, player_id), with_for_update=True, populate_existing=True)
    rules.resume(play, now)
    await session.flush()
    return play


async def _rounds_per_day(session: AsyncSession, current: date) -> dict[date, int]:
    rows = await session.execute(
        select(GamePuzzle.day, func.count()).where(GamePuzzle.day <= current).group_by(GamePuzzle.day)
    )
    return {day: n for day, n in rows}


async def streak(session: AsyncSession, player_id: uuid.UUID, current: date) -> int:
    rounds = await _rounds_per_day(session, current)
    rows = await session.execute(
        select(GamePuzzle.day, func.count())
        .join(GamePlay, GamePlay.puzzle_id == GamePuzzle.id)
        .where(GamePlay.player_id == player_id, GamePlay.finished_at.is_not(None))
        .group_by(GamePuzzle.day)
    )
    return rules.streak(rounds, {day for day, played in rows if played == rounds.get(day)}, current)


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


async def liked_rate(session: AsyncSession, puzzle_id: uuid.UUID) -> float | None:
    """The share of votes for the answer with the skill; None until enough have voted."""
    votes, liked = (
        await session.execute(
            select(func.count(), func.count().filter(GamePlay.guesses[0].as_integer() == rules.SKILLED)).where(
                GamePlay.puzzle_id == puzzle_id, func.jsonb_array_length(GamePlay.guesses) > 0
            )
        )
    ).one()
    return liked / votes if votes >= rules.MIN_PLAYS_FOR_RATE else None


@dataclass(frozen=True)
class Standing:
    player_id: uuid.UUID
    # None for someone who hasn't signed in, or hasn't chosen one yet
    name: str | None
    # this week's, with each day's streak counted in
    points: int
    seconds: float
    streak: int
    level: str

    @property
    def key(self) -> tuple[int, float]:
        """Most points first, then the fastest."""
        return -self.points, self.seconds


# what a finished round earns before the streak counts
_EARNED = case(
    (GamePuzzle.kind == rules.BETTER, rules.VOTE_POINTS),
    (
        GamePlay.found.is_(True),
        rules.STAR_POINTS * func.greatest(0, rules.MAX_TRIES + 1 - func.jsonb_array_length(GamePlay.guesses)),
    ),
    else_=0,
)
_SECONDS = case(
    (GamePuzzle.kind == rules.IMPOSTER, func.extract("epoch", GamePlay.finished_at - GamePlay.started_at)), else_=0
)


async def standings(session: AsyncSession, current: date, also: uuid.UUID | None = None) -> list[Standing]:
    """The week's players up to the current day, best first: everyone with a name, and `also`, who finished every round
    of a day in it."""
    rounds = await _rounds_per_day(session, current)
    name = func.coalesce(User.name, User.login)
    rows = await session.execute(
        select(GamePlay.player_id, name, GamePuzzle.day, func.count(), func.sum(_EARNED), func.sum(_SECONDS))
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .join(GamePlayer, GamePlayer.id == GamePlay.player_id)
        .outerjoin(User, User.id == GamePlayer.user_id)
        .where(
            GamePlay.finished_at.is_not(None),
            GamePuzzle.day <= current,
            or_(name.is_not(None), GamePlayer.id == also),
        )
        .group_by(GamePlay.player_id, name, GamePuzzle.day)
    )
    players: dict[tuple[uuid.UUID, str | None], dict[date, tuple[int, float]]] = {}
    for player_id, shown_as, day, played, earned, seconds in rows:
        if played == rounds[day]:
            players.setdefault((player_id, shown_as), {})[day] = (int(earned), float(seconds))
    monday = rules.week_start(current)
    board = []
    for (player_id, shown_as), days in players.items():
        if max(days) < monday:
            continue
        runs = rules.runs(rounds, set(days))
        points = {day: rules.with_streak(earned, runs[day]) for day, (earned, _) in days.items()}
        board.append(
            Standing(
                player_id,
                shown_as,
                sum(n for day, n in points.items() if day >= monday),
                sum(seconds for day, (_, seconds) in days.items() if day >= monday),
                rules.streak(rounds, set(days), current),
                rules.level(sum(points.values())),
            )
        )
    return sorted(board, key=lambda s: (s.key, (s.name or "").casefold()))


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
        .where(GamePuzzle.kind == rules.IMPOSTER, func.jsonb_array_length(GamePlay.guesses) > 0)
        .group_by(GamePuzzle.skill_name, GamePlay.with_skill)
        .order_by(GamePuzzle.skill_name, GamePlay.with_skill.desc())
    )
    return [Result(*row) for row in rows]


@dataclass(frozen=True)
class Preference:
    skill: str
    puzzles: int
    votes: int
    liked: int


async def preferences(session: AsyncSession) -> list[Preference]:
    """Per skill, how often players preferred its answer in "Pick your partner"."""
    rows: Any = await session.execute(
        select(
            GamePuzzle.skill_name,
            func.count(GamePuzzle.id.distinct()),
            func.count(),
            func.count().filter(GamePlay.guesses[0].as_integer() == rules.SKILLED),
        )
        .join(GamePuzzle, GamePuzzle.id == GamePlay.puzzle_id)
        .where(GamePuzzle.kind == rules.BETTER, func.jsonb_array_length(GamePlay.guesses) > 0)
        .group_by(GamePuzzle.skill_name)
        .order_by(GamePuzzle.skill_name)
    )
    return [Preference(*row) for row in rows]
