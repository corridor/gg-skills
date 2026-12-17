from datetime import UTC, date, datetime, timedelta

from ggskills.db.models import GamePlay
from ggskills.game import rules

T0 = datetime(2026, 12, 17, 9, tzinfo=UTC)
D = [date(2026, 12, d) for d in range(17, 23)]


def play(*guesses: int, seconds: float = 10, kind: str = rules.IMPOSTER) -> GamePlay:
    p = GamePlay(with_skill=True, shown=[], guesses=[], started_at=T0)
    for g in guesses:
        rules.guess(kind, p, g, T0 + timedelta(seconds=seconds))
    return p


def test_the_right_guess_ends_the_play():
    p = play(2, rules.AI)
    assert (p.found, p.guesses) == (True, [2, rules.AI])
    assert p.finished_at is not None


def test_two_wrong_guesses_end_the_play():
    assert play(0).finished_at is None
    p = play(0, 1)
    assert p.found is False
    assert p.finished_at is not None


def test_stars_fall_with_each_try():
    plays = (play(4), play(0, 4), play(0, 1))
    assert [rules.stars(rules.IMPOSTER, p) for p in plays] == [2, 1, 0]


def test_a_play_from_when_there_were_three_tries_still_counts():
    p = GamePlay(with_skill=True, shown=[], guesses=[0, 1, rules.AI], started_at=T0, finished_at=T0, found=True)
    assert rules.stars(rules.IMPOSTER, p) == 0


def test_one_vote_ends_its_play_with_nothing_won_or_lost():
    for vote in (rules.PLAIN, rules.SKILLED):
        p = play(vote, kind=rules.BETTER)
        assert p.finished_at is not None
        assert (p.found, rules.stars(rules.BETTER, p), rules.max_stars(rules.BETTER)) == (None, 0, 0)


def test_a_day_adds_up_its_stars_and_only_imposters_time():
    vote = play(rules.SKILLED, seconds=500, kind=rules.BETTER)
    day = [(rules.IMPOSTER, play(4, seconds=20)), (rules.BETTER, vote), (rules.IMPOSTER, play(0, 4, seconds=10))]
    assert rules.day_score(day) == (3, 30000)


def test_each_day_in_a_row_adds_a_tenth_until_points_double():
    assert [rules.with_streak(170, run) for run in (1, 2, 5, 11, 40)] == [170, 187, 238, 340, 340]


def test_a_level_comes_from_all_points():
    assert [rules.level(n) for n in (0, 299, 300, 2999, 3000, 10**6)] == [
        "Recruit",
        "Recruit",
        "Agent",
        "Detective",
        "Inspector",
        "Legend",
    ]


def test_a_week_starts_on_monday():
    assert {rules.week_start(d) for d in D[:4]} == {date(2026, 12, 14)}
    assert rules.week_start(D[4]) == D[4]


def test_runs_count_up_to_each_day():
    assert rules.runs(D[:5], {D[0], D[1], D[3], D[4]}) == {D[0]: 1, D[1]: 2, D[2]: 0, D[3]: 1, D[4]: 2}


def test_an_order_holds_every_answer_once():
    assert sorted(rules.new_order(rules.IMPOSTER)) == [0, 1, 2, 3, 4]
    assert sorted(rules.new_order(rules.BETTER)) == [0, 1]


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
