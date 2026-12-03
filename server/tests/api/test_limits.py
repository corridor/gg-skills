"""Admins (a verified Corridor email) have no limits and see costs; others get a daily budget shown as a meter."""

from urllib.parse import parse_qs, urlsplit

import pytest

from ggskills.api.auth import GitHubUser
from ggskills.db.models import Battle
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from tests.api.helpers import FakeGitHub, battle_body, make_skill, user_by_login

pytestmark = pytest.mark.docker


async def spend(db_session, login: str, input_tokens: int) -> None:
    """Gives `login` a battle that used `input_tokens` of Sonnet 5.5 ($2 per million)."""
    user = await user_by_login(db_session, login)
    skill, version = await make_skill(db_session)
    battle = Battle(
        user_id=user.id,
        skill_version_id=version.id,
        harness="claude-code",
        model="Sonnet 5.5",
        model_id="claude-sonnet-5-5",
        task="t",
        skill_side="a",
        status="ready",
    )
    db_session.add(battle)
    await db_session.flush()
    token = await issue_token(db_session, battle.id, "a", ttl_s=60, token_cap=10**9)
    await add_usage(db_session, hash_token(token), input_tokens, 0)


async def test_visitor_sees_a_meter_and_is_stopped_at_the_budget(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("vic") as c:
        await spend(db_session, "vic", 500_000)  # $1 of $2
        usage = (await c.get("/api/me/usage")).json()
        assert (usage["limited"], usage["used"]) == (True, 0.5)
        assert "cost_usd" not in str(usage)

        await spend(db_session, "vic", 500_000)
        assert (await c.get("/api/me/usage")).json()["used"] == 1.0
        r = await c.post("/api/battles", json=battle_body(skill.id))
        assert (r.status_code, r.json()) == (429, {"error": "daily_limit"})


async def test_admin_has_no_limit_and_sees_cost(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.client() as c:
        r = await c.post("/auth/dev-login", json={"login": "ana", "email": "ana@CorridorPlatforms.com"})
        assert r.json()["is_admin"] is True
        await c.post("/api/me/consent")
        await spend(db_session, "ana", 5_000_000)  # $10
        usage = (await c.get("/api/me/usage")).json()
        assert usage["limited"] is False
        assert usage["today"]["cost_usd"] == pytest.approx(10.0)
        assert usage["by_model"][0]["model"] == "claude-sonnet-5-5"
        assert (await c.post("/api/battles", json=battle_body(skill.id))).status_code == 201


async def test_github_admin_needs_a_verified_corridor_email(make_api):
    github = FakeGitHub()
    api = make_api(github=github)

    async def sign_in(emails: tuple[str, ...]) -> bool:
        github.user = GitHubUser(id=77, login="octo", created_at=github.user.created_at, emails=emails)
        async with api.client() as c:
            state = parse_qs(urlsplit((await c.get("/auth/github/login")).headers["location"]).query)["state"][0]
            await c.get("/auth/github/callback", params={"code": "c", "state": state})
            return (await c.get("/api/me")).json()["is_admin"]

    assert await sign_in(("octo@gmail.com",)) is False
    assert await sign_in(("octo@gmail.com", "octo@corridorplatforms.com")) is True
    assert await sign_in(("octo@corridorplatforms.com.evil.io",)) is False  # and admin goes when the email does
