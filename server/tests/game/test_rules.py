from datetime import UTC, date, datetime, timedelta

from ggskills.db.models import GamePlay
from ggskills.game import rules

T0 = datetime(2026, 12, 17, 9, tzinfo=UTC)
D = [date(2026, 12, d) for d in range(17, 23)]


def play(*guesses: int, seconds: float = 10) -> GamePlay:
    p = GamePlay(with_skill=True, shown=[0, 1, 2, 3, 4], guesses=[], started_at=T0)
    for g in guesses:
        rules.guess(p, g, T0 + timedelta(seconds=seconds))
    return p


def test_the_right_guess_ends_the_play():
    p = play(2, rules.AI)
    assert (p.found, p.guesses) == (True, [2, rules.AI])
    assert p.finished_at is not None


def test_three_wrong_guesses_end_the_play():
    assert play(0, 1).finished_at is None
    p = play(0, 1, 2)
    assert p.found is False
    assert p.finished_at is not None


def test_stars_fall_with_each_try():
    assert [rules.stars(p) for p in (play(4), play(0, 4), play(0, 1, 4), play(0, 1, 2))] == [3, 2, 1, 0]


def test_more_stars_beat_a_faster_time():
    slow_perfect = [play(4, seconds=90), play(4, seconds=90)]
    fast_flawed = [play(4, seconds=2), play(0, 4, seconds=2)]
    faster_perfect = [play(4, seconds=20), play(4, seconds=30)]
    best = sorted([fast_flawed, slow_perfect, faster_perfect], key=rules.rank_key)
    assert best == [faster_perfect, slow_perfect, fast_flawed]
    assert rules.rank_key(faster_perfect) == (-6, 50000)


def test_an_order_holds_every_answer_once():
    assert sorted(rules.new_order()) == [0, 1, 2, 3, 4]


def test_streak_counts_days_in_a_row_to_today():
    assert rules.streak(D[:4], {D[1], D[2], D[3]}, D[3]) == 3


def test_todays_open_puzzle_does_not_break_a_streak():
    assert rules.streak(D[:4], {D[1], D[2]}, D[3]) == 2


def test_a_missed_puzzle_breaks_a_streak():
    assert rules.streak(D[:4], {D[0], D[1], D[3]}, D[3]) == 1
    assert rules.streak(D[:4], {D[0], D[1]}, D[3]) == 0


def test_a_date_without_a_puzzle_does_not_break_a_streak():
    assert rules.streak([D[0], D[3]], {D[0], D[3]}, D[3]) == 2


def test_future_puzzles_are_ignored():
    assert rules.streak(D, {D[0]}, D[0]) == 1
