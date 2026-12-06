"""The skill finder endpoint: signed-in visitors only, a daily cap for visitors, and every call's cost recorded."""

import pytest
from sqlalchemy import select

from ggskills.db.models import FinderCall
from ggskills.finder.agent import FinderResult, Pick
from tests.api.helpers import api_settings
from tests.finder.test_agent import candidate

pytestmark = pytest.mark.docker


class FakeFinder:
    def __init__(self) -> None:
        self.tasks: list[str] = []

    async def find(self, task: str) -> FinderResult:
        self.tasks.append(task)
        deck = candidate("slide-deck", "Builds decks")
        return FinderResult(
            picks=[Pick(deck, "Builds decks from an outline.", 7.4)],
            model="gemini-4-hydrogen",
            input_tokens=1_000_000,
            cache_read_tokens=0,
            output_tokens=0,
        )


async def test_finder_recommends_skills_with_reasons_and_records_the_cost(make_api, db_session):
    finder = FakeFinder()
    api = make_api(finder=finder)
    async with api.signed_in("vic") as c:
        r = await c.post("/api/skills/recommend", json={"task": "  Make a pitch deck  "})
        assert r.status_code == 200
        [skill] = r.json()["skills"]
        assert (skill["name"], skill["reason"], skill["category"]) == (
            "slide-deck",
            "Builds decks from an outline.",
            "Design",
        )
        assert skill["source_url"].startswith("https://github.com/")
        assert isinstance(skill["stars"], int)
        assert skill["score"] == 7.4
        assert finder.tasks == ["Make a pitch deck"]
    [call] = (await db_session.scalars(select(FinderCall))).all()
    assert (call.model, call.input_tokens) == ("gemini-4-hydrogen", 1_000_000)


async def test_finder_needs_sign_in_and_a_task(make_api):
    api = make_api(finder=FakeFinder())
    async with api.client() as anon:
        assert (await anon.post("/api/skills/recommend", json={"task": "x"})).status_code == 401
    async with api.signed_in("vic") as c:
        assert (await c.post("/api/skills/recommend", json={"task": "   "})).status_code == 400
        assert (await c.post("/api/skills/recommend", json={"task": "x" * 4001})).status_code == 400


async def test_finder_caps_visitors_per_day_but_not_admins(make_api):
    api = make_api(finder=FakeFinder(), settings=api_settings(finder_per_user_per_day=2))
    async with api.signed_in("vic") as c:
        for _ in range(2):
            assert (await c.post("/api/skills/recommend", json={"task": "t"})).status_code == 200
        r = await c.post("/api/skills/recommend", json={"task": "t"})
        assert (r.status_code, r.json()) == (429, {"error": "finder_limit"})
    async with api.client() as admin:
        await admin.post("/auth/dev-login", json={"login": "ana", "email": "ana@corridorplatforms.com"})
        for _ in range(3):
            assert (await admin.post("/api/skills/recommend", json={"task": "t"})).status_code == 200
        site = (await admin.get("/api/admin/spend")).json()
        # 5 calls of a million input tokens at Hydrogen's $1.50 per million
        assert site["finder"]["today"]["cost_usd"] == pytest.approx(7.5)
        assert site["finder"]["all_time"]["input_tokens"] == 5_000_000


async def test_finder_is_unavailable_without_one(make_api):
    async with make_api().signed_in("vic") as c:
        r = await c.post("/api/skills/recommend", json={"task": "t"})
        assert (r.status_code, r.json()) == (503, {"error": "finder_unavailable"})
