"""The daily game's rules: whose turn it is, how long it took, how many days in a row, and what all of it is worth."""

import random
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from ggskills.db.models import GamePlay, GamePuzzle

MIN_ROUNDS = 2
MAX_ROUNDS = 5

# Imposter: four people and one AI, and two tries to find the AI
IMPOSTER = "imposter"
MAX_TRIES = 2
AI = 4
ANSWERS = 5

# Pick your partner: the same AI without a skill and with it, and one vote. It has no right answer, so it earns no stars
BETTER = "better"
PLAIN = 0
SKILLED = 1

# what a round is worth on the leaderboard. A vote earns the same whichever answer it is for
STAR_POINTS = 50
VOTE_POINTS = 10
# each more day in a row adds a tenth to a day's points, until they are doubled
MAX_EXTRA_TENTHS = 10
# a player's level comes from all the points they ever earned, so it never falls
LEVELS = (("Recruit", 0), ("Agent", 300), ("Detective", 1000), ("Inspector", 3000), ("Chief", 8000), ("Legend", 20000))

# a share of players is shown only once this many have played the same version
MIN_PLAYS_FOR_RATE = 20


def new_order(kind: str) -> list[int]:
    count = ANSWERS if kind == IMPOSTER else 2
    return random.sample(range(count), count)


def answer_text(puzzle: GamePuzzle, with_skill: bool, answer: int) -> str:
    if puzzle.kind == BETTER:
        return puzzle.ai_with_skill if answer == SKILLED else puzzle.ai_without_skill
    if answer == AI:
        return puzzle.ai_with_skill if with_skill else puzzle.ai_without_skill
    return puzzle.humans[answer]["text"]


def guess(kind: str, play: GamePlay, answer: int, now: datetime) -> bool:
    """Records a guess, and ends the play when it is right or was the last try. A vote ends its play at once. False if
    this answer had been guessed before."""
    if answer in play.guesses:
        return False
    play.guesses = [*play.guesses, answer]
    if kind == BETTER:
        play.finished_at = now
    elif answer == AI or len(play.guesses) >= MAX_TRIES:
        play.found = answer == AI
        play.finished_at = now
    return True


def elapsed_ms(play: GamePlay, now: datetime) -> int:
    return max(0, int(((play.finished_at or play.paused_at or now) - play.started_at).total_seconds() * 1000))


def pause(play: GamePlay, now: datetime) -> bool:
    """False if the clock had already stopped."""
    if play.finished_at is not None or play.paused_at is not None:
        return False
    play.paused_at = now
    return True


def resume(play: GamePlay, now: datetime) -> bool:
    """False if the clock was running."""
    if play.paused_at is None:
        return False
    play.started_at += now - play.paused_at
    play.paused_at = None
    return True


def max_stars(kind: str) -> int:
    return MAX_TRIES if kind == IMPOSTER else 0


def stars(kind: str, play: GamePlay) -> int:
    """Two for finding the AI first time, one for the second, and none when it got away."""
    # plays from when there were three tries can have three guesses
    return max(0, MAX_TRIES + 1 - len(play.guesses)) if kind == IMPOSTER and play.found else 0


def day_score(plays: Iterable[tuple[str, GamePlay]]) -> tuple[int, int]:
    """A finished day's stars and time, from the kind and play of each round. A vote isn't a race, so only Imposter's
    time counts."""
    plays = list(plays)
    assert all(p.finished_at for _, p in plays)
    return sum(stars(kind, p) for kind, p in plays), sum(
        elapsed_ms(p, p.started_at) for kind, p in plays if kind == IMPOSTER
    )


def with_streak(earned: int, run: int) -> int:
    """A day's points, once the days in a row up to it have counted."""
    return earned * (10 + min(run - 1, MAX_EXTRA_TENTHS)) // 10


def level(total: int) -> str:
    return next(name for name, least in reversed(LEVELS) if total >= least)


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def runs(game_days: Iterable[date], finished: set[date]) -> dict[date, int]:
    """For each game day, how many in a row the player had finished up to it. A date that had no game breaks nothing."""
    count = 0
    counts: dict[date, int] = {}
    for day in sorted(game_days):
        count = count + 1 if day in finished else 0
        counts[day] = count
    return counts


def streak(game_days: Iterable[date], finished: set[date], current: date) -> int:
    """Days in a row up to the current one, which doesn't break them while it is still open."""
    days = sorted(d for d in game_days if d <= current)
    if days and days[-1] == current and current not in finished:
        days.pop()
    return runs(days, finished).get(days[-1], 0) if days else 0
