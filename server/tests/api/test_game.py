import json
import uuid
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.api import game as game_api
from ggskills.db.models import GamePlay, GamePlayer, GamePuzzle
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
    r = await c.post("/api/game/guess", json={"number": game["number"], "round": round_, "position": position})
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
            "rounds": [{"category": f"Category {n}", "play": None} for n in range(1, 6)],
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
        assert (play["done"], play["found"], play["stars"], play["elapsed_ms"]) == (True, True, 3, 41500)
        assert (g["streak"], g["result"]) == (0, None)
        robot = next(a for a in play["answers"] if a["by"] == "ai")
        assert {robot["text"], play["reveal"]["other_text"]} == ROBOT
        assert play["reveal"]["with_skill"] == (robot["text"] == "robot with help")
        assert play["reveal"]["skill"]["name"] == "skill-1"
        assert play["reveal"]["first_try_rate"] is None
        people = [a for a in play["answers"] if a["by"] == "person"]
        assert len(people) == 4
        assert all(a["credit"]["url"] == f"https://source.test/a/{PEOPLE.index(a['text'])}" for a in people)


async def test_three_wrong_guesses_lose_the_round_only(make_api, clock, puzzles):
    async with make_api().client() as c:
        play = play_of(await finish_round(c, wrong=3))
        assert (play["done"], play["found"], play["tries"], play["stars"]) == (True, False, 3, 0)
        assert play_of(await start(c, 2), 2)["done"] is False


async def test_rounds_open_in_order(make_api, clock, puzzles):
    async with make_api().client() as c:
        for n in (2, 5):
            r = await c.post("/api/game/start", json={"number": 1, "round": n})
            assert (r.status_code, r.json()) == (409, {"error": "round_locked"})
        await start(c)
        assert (await c.post("/api/game/start", json={"number": 1, "round": 2})).status_code == 409
        assert (await c.post("/api/game/start", json={"number": 1, "round": 6})).status_code == 400


async def test_a_future_game_cannot_be_started(make_api, clock, puzzles):
    async with make_api().client() as c:
        assert (await c.post("/api/game/start", json={"number": 2, "round": 1})).status_code == 404


async def test_the_day_adds_up(make_api, clock, puzzles):
    async with make_api().client() as c:
        for n, (wrong, seconds) in enumerate([(0, 10), (1, 20), (2, 30), (3, 40)], 1):
            g = await finish_round(c, n, wrong=wrong, clock=clock, seconds=seconds)
            # reading the result isn't on the clock
            clock.forward(minutes=3)
        assert g["result"] is None
        g = await finish_round(c, 5, clock=clock, seconds=5)
        assert g["result"] == {"stars": 3 + 2 + 1 + 0 + 3, "time_ms": 105000, "rank": 1}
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
        g = await start(c)
        wrong = where(g, robot=False)[0]
        g = await guess(c, g, wrong)
        assert play_of(await guess(c, g, wrong))["tries"] == 1
        done = await guess(c, g, where(g, robot=True)[0])
        clock.forward(minutes=5)
        assert play_of(await guess(c, done, 0)) == play_of(done)


async def test_a_guess_needs_a_start_and_a_real_position(make_api, clock, puzzles):
    async with make_api().client() as c:
        body = {"number": 1, "round": 1, "position": 0}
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
        assert (await finish(c, wrong=3))["streak"] == 2


async def test_the_last_game_stays_when_we_run_out(make_api, clock, puzzles):
    clock.forward(days=30)
    async with make_api().client() as c:
        g = (await c.get("/api/game")).json()
        assert (g["number"], g["next_at"]) == (3, None)


async def test_the_board_ranks_signed_in_finishers_by_stars_then_time(make_api, clock, puzzles):
    api = make_api()
    for login, wrong, seconds in (("fast-miss", 1, 5), ("slow", 0, 90), ("quick", 0, 20), ("fooled", 3, 9)):
        async with api.signed_in(login) as c:
            await finish(c, wrong=wrong, clock=clock, seconds=seconds)
            board = (await c.get("/api/game/leaderboard")).json()
    async with api.signed_in("halfway") as c:
        await finish_round(c)
    async with api.client() as c:
        assert (await finish(c))["result"]["rank"] == 1
        everyone = (await c.get("/api/game/leaderboard")).json()
    assert [(r["rank"], r["login"], r["stars"], r["rounds"], r["time_ms"]) for r in everyone["today"]] == [
        (1, "quick", 15, [3, 3, 3, 3, 3], 20000),
        (2, "slow", 15, [3, 3, 3, 3, 3], 90000),
        (3, "fast-miss", 14, [3, 3, 3, 3, 2], 5000),
        (4, "fooled", 12, [3, 3, 3, 3, 0], 9000),
    ]
    assert not any(r["you"] for r in everyone["today"])
    assert [(r["login"], r["streak"]) for r in everyone["streaks"]] == [
        ("fast-miss", 1),
        ("fooled", 1),
        ("quick", 1),
        ("slow", 1),
    ]
    assert [r["login"] for r in board["streaks"] if r["you"]] == ["fooled"]


async def test_signing_in_keeps_what_the_browser_played(make_api, clock, puzzles, db_session):
    async with make_api().client() as c:
        mine = await finish(c, wrong=1)
        assert (await c.post("/auth/dev-login", json={"login": "keeper"})).status_code == 200
        after = (await c.get("/api/game")).json()
        assert (after["rounds"], after["streak"]) == (mine["rounds"], 1)
        board = (await c.get("/api/game/leaderboard")).json()
        assert [(r["login"], r["stars"], r["you"]) for r in board["today"]] == [("keeper", 14, True)]
    assert await db_session.scalar(select(func.count()).select_from(GamePlayer)) == 1


async def test_signing_in_never_replaces_the_users_own_play(make_api, clock, puzzles, db_session):
    api = make_api()
    async with api.signed_in("cheater") as c:
        await finish_round(c, wrong=3)
    async with api.client() as c:
        await finish_round(c)
        await c.post("/auth/dev-login", json={"login": "cheater"})
        assert play_of((await c.get("/api/game")).json())["found"] is False
    assert await db_session.scalar(select(func.count()).select_from(GamePlay)) == 1


async def test_github_sign_in_keeps_the_play_too(make_api, clock, puzzles):
    async with make_api().client() as c:
        await finish(c)
        login = await c.get("/auth/github/login")
        state = httpx.URL(login.headers["location"]).params["state"]
        assert (await c.get(f"/auth/github/callback?code=x&state={state}")).status_code == 302
        board = (await c.get("/api/game/leaderboard")).json()
        assert [(r["login"], r["you"]) for r in board["today"]] == [("octocat", True)]


async def test_the_first_try_rate_waits_for_enough_plays(make_api, clock, puzzles, db_session):
    for i in range(rules.MIN_PLAYS_FOR_RATE):
        player = GamePlayer(id=uuid.uuid4())
        db_session.add(player)
        await db_session.flush()
        assert await store.first_try_rate(db_session, puzzles[0].id, True) is None
        play = await store.start_play(db_session, puzzles[0], player.id, True, clock.now)
        if i % 4:
            rules.guess(play, 0, clock.now)
        rules.guess(play, rules.AI, clock.now)
        await db_session.flush()
    assert await store.first_try_rate(db_session, puzzles[0].id, True) == 0.25
    assert await store.first_try_rate(db_session, puzzles[0].id, False) is None
    assert await store.results(db_session) == [store.Result("skill-1", True, 1, rules.MIN_PLAYS_FOR_RATE, 5)]


async def test_added_days_follow_the_last_one(puzzles, db_session):
    more = await store.add_days(db_session, [new_day("Later")], DAY)
    assert [(p.number, p.round, p.day) for p in more] == [(4, n, DAY + timedelta(days=3)) for n in range(1, 6)]
    later = await store.add_days(db_session, [new_day("Much later")], DAY + timedelta(days=30))
    assert {(p.number, p.day) for p in later} == {(5, DAY + timedelta(days=30))}


@pytest.mark.parametrize("change", [{"skill_name": "skill-1"}, {"category": "Category 1"}, None])
def test_a_day_needs_five_rounds_with_their_own_skill_and_category(change):
    day = [p.model_dump(mode="json") for p in new_day("Day")]
    store.NewDays.validate_python([day])
    if change is None:
        day.pop()
    else:
        day[1] |= change
    with pytest.raises(ValidationError):
        store.NewDays.validate_python([day])
