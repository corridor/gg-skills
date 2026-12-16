"""Imposter's rules: whose turn it is, how long it took, and how many days in a row."""

import random
from collections.abc import Iterable
from datetime import date, datetime

from ggskills.db.models import GamePlay, GamePuzzle

MAX_TRIES = 3
AI = 4
ANSWERS = 5
ROUNDS = 5
# a share of players is shown only once this many have played the same version
MIN_PLAYS_FOR_RATE = 20


def new_order() -> list[int]:
    return random.sample(range(ANSWERS), ANSWERS)


def answer_text(puzzle: GamePuzzle, with_skill: bool, answer: int) -> str:
    if answer == AI:
        return puzzle.ai_with_skill if with_skill else puzzle.ai_without_skill
    return puzzle.humans[answer]["text"]


def guess(play: GamePlay, answer: int, now: datetime) -> None:
    """Records a guess, and ends the play when it is right or was the last try."""
    play.guesses = [*play.guesses, answer]
    if answer == AI or len(play.guesses) >= MAX_TRIES:
        play.found = answer == AI
        play.finished_at = now


def elapsed_ms(play: GamePlay, now: datetime) -> int:
    return max(0, int(((play.finished_at or now) - play.started_at).total_seconds() * 1000))


def stars(play: GamePlay) -> int:
    """Three for finding the AI first time, two, one, and none when it got away."""
    return MAX_TRIES + 1 - len(play.guesses) if play.found else 0


def rank_key(plays: Iterable[GamePlay]) -> tuple[int, int]:
    """A finished day's place: most stars first, which is fewest tries, then the fastest."""
    plays = list(plays)
    assert all(p.finished_at for p in plays)
    return -sum(map(stars, plays)), sum(elapsed_ms(p, p.started_at) for p in plays)


def streak(game_days: Iterable[date], finished: set[date], current: date) -> int:
    """Game days in a row on which the player finished every round, up to the current one. The current one still being
    open doesn't break it, and neither does a date that had no game."""
    count = 0
    for day in sorted((d for d in game_days if d <= current), reverse=True):
        if day in finished:
            count += 1
        elif day != current:
            break
    return count
