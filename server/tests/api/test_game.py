import json
import uuid
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api import game as game_api
from ggskills.db.models import GameEvent, GamePlay, GamePlayer, GamePuzzle
from ggskills.game import rules, store

pytestmark = pytest.mark.docker

DAY = date(2026, 12, 17)
PEOPLE = ["first person", "second person", "third person", "fourth person"]


def new_puzzle(question: str = "Tabs or spaces?", skill: str = "humanizer", category: str = "Docs") -> store.NewPuzzle:
    return store.NewPuzzle.model_validate(
        {
            "category": category,
            "question": question,
            "year": 2010,
            "source_name": "Software Engineering",
            "source_url": "https://source.test/q/1",
            "humans": [
                {
                    "text": text,
                    "author": f"author-{i}",
                    "year": 2010,
                    "url": f"https://source.test/a/{i}",
                    "license": "CC BY-SA 2.5",
                    "license_url": "https://license.test/",
                }
                for i, text in enumerate(PEOPLE)
            ],
            "skill_name": skill,
            "skill_url": "https://skill.test/",
            "skill_does": "makes AI writing sound human",
            "model": "Claude Sonnet 5.5",
            "ai_with_skill": "robot with help",
            "ai_without_skill": "robot alone",
        }
    )


def new_day(name: str) -> list[store.NewPuzzle]:
    return [new_puzzle(f"{name}, round {n}?", f"skill-{n}", f"Category {n}") for n in range(1, 6)]


ROBOT = {"robot with help", "robot alone"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 17, 9, tzinfo=UTC)

    def forward(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(game_api, "utc_now", lambda: c.now)
    return c


@pytest.fixture
async def puzzles(db_session: AsyncSession) -> list[GamePuzzle]:
    return await store.add_days(db_session, [new_day(f"Day {i}") for i in range(3)], DAY)


async def start(c: httpx.AsyncClient, round_: int = 1, number: int | None = None) -> dict:
    number = number or (await c.get("/api/game")).json()["number"]
    r = await c.post("/api/game/start", json={"number": number, "round": round_})
    assert r.status_code == 200, r.text
    return r.json()


def play_of(game: dict, round_: int = 1) -> dict:
    return game["rounds"][round_ - 1]["play"]


def where(game: dict, *, robot: bool, round_: int = 1) -> list[int]:
    answers = play_of(game, round_)["answers"]
    return [i for i, a in enumerate(answers) if (a["text"] in ROBOT) == robot and a["by"] is None]


async def guess(c: httpx.AsyncClient, game: dict, position: int, round_: int = 1) -> dict:
    body = {"number": game["number"], "round": round_, "position": position, "turn": play_of(game, round_)["tries"]}
    r = await c.post("/api/game/guess", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def finish_round(
    c: httpx.AsyncClient, round_: int = 1, *, wrong: int = 0, clock: Clock | None = None, seconds: float = 0
) -> dict:
    g = await start(c, round_)
    if clock:
        clock.forward(seconds=seconds)
    for _ in range(wrong):
        g = await guess(c, g, where(g, robot=False, round_=round_)[0], round_)
    return g if play_of(g, round_)["done"] else await guess(c, g, where(g, robot=True, round_=round_)[0], round_)


async def finish(c: httpx.AsyncClient, *, wrong: int = 0, clock: Clock | None = None, seconds: float = 0) -> dict:
    """Plays a whole day, with the wrong guesses all in the last round."""
    for n in range(1, 5):
        await finish_round(c, n)
    return await finish_round(c, 5, wrong=wrong, clock=clock, seconds=seconds)


async def test_no_game_yet(make_api, clock):
    async with make_api().client() as c:
        body = {"number": 1, "round": 1}
        for r in (
            await c.get("/api/game"),
            await c.post("/api/game/start", json=body),
            await c.get("/api/game/leaderboard"),
        ):
            assert (r.status_code, r.json()) == (404, {"error": "no_puzzle"})


async def test_questions_wait_for_their_start(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        r = await c.get("/api/game")
        assert r.json() == {
            "number": 1,
            "day": "2026-12-17",
            "next_at": "2026-12-18T00:00:00+00:00",
            "streak": 0,
            "rounds": [{"kind": "imposter", "category": None, "play": None}] * 5,
            "result": None,
        }
        assert r.headers["cache-control"] == "private, no-store"
        assert "set-cookie" not in r.headers
    assert await db_session.scalar(select(func.count()).select_from(GamePlayer)) == 0


async def test_nothing_leaks_before_the_end(make_api, clock, puzzles):
    async with make_api().client() as c:
        g = await start(c)
        assert sorted(a["text"] for a in play_of(g)["answers"] if a["text"] not in ROBOT) == sorted(PEOPLE)
        assert play_of(g)["reveal"] is None
        for state in (g, await guess(c, g, where(g, robot=False)[0])):
            body = json.dumps(state)
            for secret in ("skill-", "author-", "source.test", "with_skill", "Sonnet", "round 2?"):
                assert secret not in body
        assert [a["by"] for a in play_of(state)["answers"]].count("person") == 1
        assert not any("credit" in a for a in play_of(state)["answers"])


async def test_finding_the_ai_reveals_everything(make_api, clock, puzzles):
    async with make_api().client() as c:
        g = await start(c)
        clock.forward(seconds=41.5)
        g = await guess(c, g, where(g, robot=True)[0])
        play = play_of(g)
        assert (play["done"], play["found"], play["stars"], play["elapsed_ms"]) == (True, True, 2, 41500)
        assert (g["streak"], g["result"]) == (0, None)
        robot = next(a for a in play["answers"] if a["by"] == "ai")
        assert play["reveal"]["with_skill"] == (robot["text"] == "robot with help")
        assert play["reveal"]["skill"]["name"] == "skill-1"
        assert play["reveal"]["first_try_rate"] is None
        people = [a for a in play["answers"] if a["by"] == "person"]
        assert len(people) == 4
        assert all(a["credit"]["url"] == f"https://source.test/a/{PEOPLE.index(a['text'])}" for a in people)


async def test_two_wrong_guesses_lose_the_round_only(make_api, clock, puzzles):
    async with make_api().client() as c:
        play = play_of(await finish_round(c, wrong=2))
        assert (play["done"], play["found"], play["tries"], play["stars"]) == (True, False, 2, 0)
        assert play_of(await start(c, 2), 2)["done"] is False


async def test_rounds_can_be_played_in_any_order(make_api, clock, puzzles):
    async with make_api().client() as c:
        g = await finish_round(c, 5)
        assert [r["play"] is not None for r in g["rounds"]] == [False, False, False, False, True]
        for n in (3, 1, 2):
            assert (await finish_round(c, n))["result"] is None
        assert (await finish_round(c, 4))["result"]["stars"] == 10
        assert (await c.post("/api/game/start", json={"number": 1, "round": 6})).status_code == 400


async def test_a_future_game_cannot_be_started(make_api, clock, puzzles):
    async with make_api().client() as c:
        assert (await c.post("/api/game/start", json={"number": 2, "round": 1})).status_code == 404


async def test_the_day_adds_up(make_api, clock, puzzles):
    async with make_api().client() as c:
        for n, (wrong, seconds) in enumerate([(0, 10), (1, 20), (2, 30), (0, 40)], 1):
            g = await finish_round(c, n, wrong=wrong, clock=clock, seconds=seconds)
            # reading the result isn't on the clock
            clock.forward(minutes=3)
        assert g["result"] is None
        g = await finish_round(c, 5, clock=clock, seconds=5)
        assert g["result"] == {"stars": 2 + 1 + 0 + 2 + 2, "max_stars": 10, "time_ms": 105000, "rank": 1}
        assert g["streak"] == 1


async def test_reload_keeps_the_play_and_the_clock(make_api, clock, puzzles):
    async with make_api().client() as c:
        before = play_of(await start(c))
        clock.forward(seconds=30)
        for again in (play_of(await start(c)), play_of((await c.get("/api/game")).json())):
            assert [a["text"] for a in again["answers"]] == [a["text"] for a in before["answers"]]
            assert again["elapsed_ms"] == 30000


async def test_repeated_and_late_guesses_change_nothing(make_api, clock, puzzles):
    async with make_api().client() as c:
        first = await start(c)
        wrong = where(first, robot=False)
        g = await guess(c, first, wrong[0])
        assert play_of(await guess(c, g, wrong[0]))["tries"] == 1
        # sent from a page that hasn't seen the guess before it
        assert play_of(await guess(c, first, wrong[1]))["tries"] == 1
        done = await guess(c, g, where(g, robot=True)[0])
        clock.forward(minutes=5)
        assert play_of(await guess(c, done, 0)) == play_of(done)


async def test_a_guess_needs_a_start_and_a_real_position(make_api, clock, puzzles):
    async with make_api().client() as c:
        body = {"number": 1, "round": 1, "position": 0, "turn": 0}
        assert (await c.post("/api/game/guess", json=body)).status_code == 404
        await start(c)
        assert (await c.post("/api/game/guess", json=body | {"round": 2})).status_code == 404
        assert (await c.post("/api/game/guess", json=body | {"number": 2})).status_code == 404
        assert (await c.post("/api/game/guess", json=body | {"position": 5})).status_code == 400


async def test_a_game_begun_before_midnight_can_be_finished_after_it(make_api, clock, puzzles):
    async with make_api().client() as c:
        await finish_round(c)
        clock.forward(days=1)
        g = await start(c, 2, number=1)
        g = await guess(c, g, where(g, robot=True, round_=2)[0], 2)
        assert (g["number"], play_of(g, 2)["found"]) == (1, True)
        assert (await c.get("/api/game")).json()["number"] == 2


async def test_streaks_need_whole_days(make_api, clock, puzzles):
    async with make_api().client() as c:
        await finish(c)
        clock.forward(days=1)
        assert (await c.get("/api/game")).json()["streak"] == 1
        assert (await finish_round(c))["streak"] == 1
        clock.forward(days=1)
        assert (await c.get("/api/game")).json()["streak"] == 0
    async with make_api().client() as c:
        clock.forward(days=-2)
        await finish(c)
        clock.forward(days=1)
        assert (await finish(c, wrong=2))["streak"] == 2


async def test_the_last_game_stays_when_we_run_out(make_api, clock, puzzles):
    clock.forward(days=30)
    async with make_api().client() as c:
        g = (await c.get("/api/game")).json()
        assert (g["number"], g["next_at"]) == (3, None)


async def test_the_week_ranks_signed_in_finishers_by_points_then_time(make_api, clock, puzzles):
    api = make_api()
    for login, wrong, seconds in (("fast-miss", 1, 5), ("slow", 0, 90), ("quick", 0, 20), ("fooled", 2, 9)):
        async with api.signed_in(login) as c:
            await finish(c, wrong=wrong, clock=clock, seconds=seconds)
            board = (await c.get("/api/game/leaderboard")).json()
    async with api.signed_in("halfway") as c:
        await finish_round(c)
    async with api.client() as c:
        assert (await finish(c))["result"]["rank"] == 1
        everyone = (await c.get("/api/game/leaderboard")).json()
    assert [(r["rank"], r["name"], r["points"]) for r in everyone["rows"]] == [
        (1, "quick", 500),
        (2, "slow", 500),
        (3, "fast-miss", 450),
        (4, "fooled", 400),
    ]
    assert {(r["streak"], r["level"]) for r in everyone["rows"]} == {(1, "Agent")}
    assert not any(r["you"] for r in everyone["rows"])
    assert [r["name"] for r in board["rows"] if r["you"]] == ["fooled"]
    assert everyone["levels"][0] == {"name": "Recruit", "points": 0}


async def test_a_streak_is_worth_points_and_the_week_starts_over(make_api, clock, db_session):
    # Thursday to Monday
    await store.add_days(db_session, [new_day(f"Day {i}") for i in range(5)], DAY)
    seen = []
    async with make_api().signed_in("keeper") as c:
        for _ in range(5):
            await finish(c)
            board = (await c.get("/api/game/leaderboard")).json()
            seen.append((board["days_left"], *(board["rows"][0][k] for k in ("points", "streak", "level"))))
            clock.forward(days=1)
    assert seen == [
        (4, 500, 1, "Agent"),
        (3, 500 + 550, 2, "Detective"),
        (2, 500 + 550 + 600, 3, "Detective"),
        (1, 500 + 550 + 600 + 650, 4, "Detective"),
        # Monday's board is new, and the streak and the level carry over
        (7, 700, 5, "Inspector"),
    ]


async def test_only_the_top_and_those_around_the_player_are_listed(make_api, clock, puzzles, monkeypatch):
    monkeypatch.setattr("ggskills.api.game.BOARD_ROWS", 1)
    api = make_api()
    for i, login in enumerate("abcd"):
        async with api.signed_in(login) as c:
            await finish(c, clock=clock, seconds=10 + i)
    async with api.signed_in("d") as c:
        rows = (await c.get("/api/game/leaderboard")).json()["rows"]
    assert [(r["rank"], r["name"], r["you"]) for r in rows] == [(1, "a", False), (3, "c", False), (4, "d", True)]


async def test_an_old_day_cannot_be_made_up_for_later(make_api, clock, puzzles):
    async with make_api().client() as c:
        body = {"number": 1, "round": 1}
        clock.forward(days=1)
        assert (await c.post("/api/game/start", json=body)).status_code == 200
        clock.forward(days=1)
        assert (await c.post("/api/game/start", json={**body, "round": 2})).status_code == 404


async def test_signing_in_keeps_what_the_browser_played(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        mine = await finish(c, wrong=1)
        assert (await c.post("/auth/dev-login", json={"login": "keeper"})).status_code == 200
        after = (await c.get("/api/game")).json()
        assert (after["rounds"], after["streak"]) == (mine["rounds"], 1)
        board = (await c.get("/api/game/leaderboard")).json()
        assert [(r["name"], r["points"], r["you"]) for r in board["rows"]] == [("keeper", 450, True)]
    user = (await db_session.scalars(select(GamePlayer).where(GamePlayer.user_id.is_not(None)))).one()
    assert set(await db_session.scalars(select(GamePlay.player_id))) == {user.id}
    # what was recorded on the way came along
    assert set(await db_session.scalars(select(GameEvent.player_id))) == {user.id}


async def test_signing_in_never_replaces_the_users_own_play(make_api, clock, puzzles, db_session):
    api = make_api()
    async with api.signed_in("cheater") as c:
        await finish_round(c, wrong=2)
    async with api.client() as c:
        await finish_round(c)
        await c.post("/auth/dev-login", json={"login": "cheater"})
        assert play_of((await c.get("/api/game")).json())["found"] is False
    # the browser's second go is kept, but says nothing about the skill: they had seen the answer
    user = (await db_session.scalars(select(GamePlayer).where(GamePlayer.user_id.is_not(None)))).one()
    browser = (await db_session.scalars(select(GamePlayer).where(GamePlayer.joined_to == user.id))).one()
    assert set(await db_session.scalars(select(GamePlay.player_id))) == {user.id, browser.id}
    assert [(r.plays, r.first_try) for r in await store.results(db_session)] == [(1, 0)]


async def test_github_sign_in_keeps_the_play_too(make_api, clock, puzzles):
    async with make_api().client() as c:
        await finish(c)
        login = await c.get("/auth/github/login")
        state = httpx.URL(login.headers["location"]).params["state"]
        assert (await c.get(f"/auth/github/callback?code=x&state={state}")).status_code == 302
        board = (await c.get("/api/game/leaderboard")).json()
        assert [(r["name"], r["you"]) for r in board["rows"]] == [("octocat", True)]


async def test_the_first_try_rate_waits_for_enough_plays(make_api, clock, puzzles, db_session):
    for i in range(rules.MIN_PLAYS_FOR_RATE):
        player = GamePlayer(id=uuid.uuid4())
        db_session.add(player)
        await db_session.flush()
        assert await store.first_try_rate(db_session, puzzles[0].id, True) is None
        play = await store.start_play(db_session, puzzles[0], player.id, True, clock.now)
        if i % 4:
            rules.guess(rules.IMPOSTER, play, 0, clock.now)
        rules.guess(rules.IMPOSTER, play, rules.AI, clock.now)
        await db_session.flush()
    assert await store.first_try_rate(db_session, puzzles[0].id, True) == 0.25
    assert await store.first_try_rate(db_session, puzzles[0].id, False) is None
    assert await store.results(db_session) == [store.Result("skill-1", True, 1, rules.MIN_PLAYS_FOR_RATE, 5)]


async def test_added_days_follow_the_last_one(puzzles, db_session):
    more = await store.add_days(db_session, [new_day("Later")], DAY)
    assert [(p.number, p.round, p.day) for p in more] == [(4, n, DAY + timedelta(days=3)) for n in range(1, 6)]
    later = await store.add_days(db_session, [new_day("Much later")], DAY + timedelta(days=30))
    assert {(p.number, p.day) for p in later} == {(5, DAY + timedelta(days=30))}


@pytest.mark.parametrize(
    "change",
    [{"skill_name": "skill-1"}, {"category": "Category 1"}, {"humans": []}, {"year": None}, {"kind": "better"}, None],
)
def test_a_day_needs_rounds_with_their_own_skill_and_category_and_the_right_parts(change):
    day = [p.model_dump(mode="json") for p in new_day("Day")]
    store.NewDays.validate_python([day])
    store.NewDays.validate_python([day[:2]])
    with pytest.raises(ValidationError, match="needs an imposter round"):
        store.NewDays.validate_python(
            [[better_round(1).model_dump(mode="json"), better_round(2).model_dump(mode="json")]]
        )
    if change is None:
        day = day[:1]
    else:
        day[1] |= change
    with pytest.raises(ValidationError):
        store.NewDays.validate_python([day])


async def test_pausing_stops_the_clock_and_hides_the_round(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        body = {"number": 1, "round": 1}
        assert (await c.post("/api/game/pause", json=body)).status_code == 404
        g = await start(c)
        robot = where(g, robot=True)[0]
        clock.forward(seconds=10)
        for _ in range(2):  # a second press changes nothing
            play = play_of((await c.post("/api/game/pause", json=body)).json())
            assert (play["paused"], play["elapsed_ms"], play["question"], play["answers"]) == (True, 10_000, "", [])
            clock.forward(hours=3)
        assert play_of(await guess(c, g, robot))["tries"] == 0
        g = await start(c)
        assert (play_of(g)["paused"], play_of(g)["elapsed_ms"], len(play_of(g)["answers"])) == (False, 10_000, 5)
        clock.forward(seconds=5)
        assert play_of(await guess(c, g, robot))["elapsed_ms"] == 15_000
        # a finished round can't be paused
        assert play_of((await c.post("/api/game/pause", json=body)).json())["paused"] is False


def better_round(n: int) -> store.NewPuzzle:
    """A round of "Pick your partner"."""
    whole = new_puzzle(f"Task {n}", f"skill-{n}", f"Category {n}").model_dump(mode="json")
    people = ("year", "source_name", "source_url", "humans")
    return store.NewPuzzle.model_validate({k: v for k, v in whole.items() if k not in people} | {"kind": "better"})


@pytest.fixture
async def mixed(db_session: AsyncSession) -> list[GamePuzzle]:
    """Two days that take turns between the two games."""
    day = [new_puzzle("Tabs or spaces?", "skill-1", "Category 1"), better_round(2)]
    day += [new_puzzle("Vim or Emacs?", "skill-3", "Category 3"), better_round(4)]
    return await store.add_days(db_session, [day, day], DAY)


async def choose(c: httpx.AsyncClient, game: dict, round_: int, text: str) -> dict:
    texts = [a["text"] for a in play_of(game, round_)["answers"]]
    return await guess(c, game, texts.index(text), round_)


async def test_which_is_better_is_one_vote_that_reveals_the_skill(make_api, clock, mixed):
    async with make_api().client() as c:
        first = await start(c, 2)
        play = play_of(first, 2)
        assert {a["text"] for a in play["answers"]} == ROBOT
        assert (play["kind"], play["favorite"], play["reveal"]) == ("better", None, None)
        # until the vote is in, nothing says that a skill is involved
        assert "makes AI writing" not in json.dumps(play)
        assert "skill-2" not in json.dumps(play)
        play = play_of(await choose(c, first, 2, "robot alone"), 2)
        assert (play["done"], play["found"], play["stars"], play["max_stars"]) == (True, None, 0, 0)
        assert {a["text"]: a["by"] for a in play["answers"]} == {"robot alone": "plain", "robot with help": "skill"}
        assert play["answers"][play["favorite"]]["text"] == "robot alone"
        assert (play["reveal"]["skill"]["name"], play["reveal"]["liked_rate"]) == ("skill-2", None)
        # a vote can't be changed
        assert play_of(await choose(c, first, 2, "robot with help"), 2) == play


async def test_a_vote_needs_one_of_the_two_answers(make_api, clock, mixed):
    async with make_api().client() as c:
        await start(c, 2)
        body = {"number": 1, "round": 2, "position": 2, "turn": 0}
        assert (await c.post("/api/game/guess", json=body)).status_code == 422
        assert (await c.post("/api/game/start", json={"number": 1, "round": 5})).status_code == 404


async def test_a_mixed_day_adds_up_and_only_imposter_is_timed(make_api, clock, mixed):
    async with make_api().signed_in("player") as c:
        await finish_round(c, 1, wrong=1, clock=clock, seconds=10)
        g = await start(c, 2)
        clock.forward(minutes=9)
        await choose(c, g, 2, "robot alone")
        await finish_round(c, 3, clock=clock, seconds=20)
        g = await choose(c, await start(c, 4), 4, "robot with help")
        assert g["result"] == {"stars": 1 + 2, "max_stars": 4, "time_ms": 30_000, "rank": 1}
        assert g["streak"] == 1
        board = (await c.get("/api/game/leaderboard")).json()
        # 50 and 100 for the AIs found, and 10 for each vote
        assert [r["points"] for r in board["rows"]] == [170]


async def test_votes_become_a_rate_and_results(make_api, clock, mixed, db_session):
    for i in range(rules.MIN_PLAYS_FOR_RATE):
        player = GamePlayer(id=uuid.uuid4())
        db_session.add(player)
        await db_session.flush()
        assert await store.liked_rate(db_session, mixed[1].id) is None
        play = await store.start_play(db_session, mixed[1], player.id, True, clock.now)
        rules.guess(rules.BETTER, play, rules.SKILLED if i % 4 else rules.PLAIN, clock.now)
        await db_session.flush()
    assert await store.liked_rate(db_session, mixed[1].id) == 0.75
    assert await store.preferences(db_session) == [store.Preference("skill-2", 1, 20, 15)]
    assert await store.results(db_session) == []


async def test_every_step_of_a_play_is_kept(make_api, clock, puzzles, db_session):
    began = clock.now
    async with make_api().client() as c:
        g = await start(c)
        clock.forward(seconds=10)
        for _ in range(2):  # a repeated press adds nothing
            await c.post("/api/game/pause", json={"number": 1, "round": 1})
        clock.forward(hours=1)
        for _ in range(2):
            g = await start(c)
        clock.forward(seconds=5)
        person, robot = where(g, robot=False)[0], where(g, robot=True)[0]
        g = await guess(c, g, person)
        clock.forward(seconds=7)
        g = await guess(c, g, robot)
        await guess(c, g, robot)
    play = (await db_session.scalars(select(GamePlay))).one()
    events = list(await db_session.scalars(select(GameEvent).order_by(GameEvent.id)))
    assert [(e.event, e.answer, (e.at - began).total_seconds()) for e in events] == [
        ("start", None, 0),
        ("pause", None, 10),
        ("resume", None, 3610),
        ("guess", play.shown[person], 3615),
        ("guess", rules.AI, 3622),
    ]


async def test_a_day_taken_off_the_schedule_keeps_its_history(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        old = await start(c)
        for number in (1, 2, 3):
            await store.retire_day(db_session, number, clock.now)
        new = await store.add_days(db_session, [new_day("Better")], DAY)
        assert {(p.number, p.day) for p in new} == {(4, DAY)}
        # the new day is up, and the old one can't be begun any more
        g = (await c.get("/api/game")).json()
        assert (g["number"], g["rounds"][0]["play"], g["next_at"]) == (4, None, None)
        assert (await c.post("/api/game/start", json={"number": 1, "round": 2})).status_code == 404
        # a round that was open can still be finished, and is kept, but only the new day counts for a streak
        assert play_of(await guess(c, old, where(old, robot=True)[0]))["found"] is True
        g = await finish(c)
        assert (g["streak"], g["result"]["rank"]) == (1, 1)
    assert await db_session.scalar(select(func.count()).select_from(GamePuzzle)) == 20
    # both games' plays say something about their skills
    assert sum(r.plays for r in await store.results(db_session)) == 6


async def test_a_day_that_was_played_stays_on_the_schedule(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        await finish_round(c)
    with pytest.raises(ValueError, match="finished a round"):
        await store.retire_day(db_session, 1, clock.now)
    clock.forward(days=2)
    with pytest.raises(ValueError, match="is over"):
        await store.retire_day(db_session, 2, clock.now)
    with pytest.raises(ValueError, match="no game #9"):
        await store.retire_day(db_session, 9, clock.now)


async def test_a_question_keeps_the_prompt_its_answers_came_from(db_session):
    day = [p.model_copy(update={"prompt": f"Prompt {i}"}) for i, p in enumerate(new_day("Day"))]
    rows = await store.add_days(db_session, [day], DAY)
    assert [p.prompt for p in rows] == [f"Prompt {i}" for i in range(5)]
