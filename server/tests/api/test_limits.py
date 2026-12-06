"""Admins (a verified Corridor email, or a GitHub login on the admin list) have no limits and see costs.

Others get a daily budget shown as a meter."""

from urllib.parse import parse_qs, urlsplit

import pytest

from ggskills.api.auth import GitHubUser
from ggskills.db.models import Battle
from ggskills.gateway.tokens import add_usage, hash_token, issue_token
from tests.api.helpers import FakeGitHub, api_settings, battle_body, make_skill, user_by_login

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


async def test_github_admin_by_login_needs_no_email(make_api):
    github = FakeGitHub()
    api = make_api(github=github, settings=api_settings(admin_github_logins=["Octo", "someone-else"]))

    async def sign_in(login: str) -> bool:
        github.user = GitHubUser(id=78, login=login, created_at=github.user.created_at)
        async with api.client() as c:
            state = parse_qs(urlsplit((await c.get("/auth/github/login")).headers["location"]).query)["state"][0]
            await c.get("/auth/github/callback", params={"code": "c", "state": state})
            return (await c.get("/api/me")).json()["is_admin"]

    assert await sign_in("octo") is True  # GitHub logins are case-insensitive
    assert await sign_in("octo-renamed") is False  # admin goes when the login leaves the list


async def test_admin_sees_site_wide_spend_and_top_visitors(make_api, db_session):
    api = make_api(settings=api_settings(daily_spend_ceiling_usd=50.0))
    async with api.signed_in("vic"):
        pass
    async with api.signed_in("wes"):
        pass
    async with api.client() as admin:
        await admin.post("/auth/dev-login", json={"login": "ana", "email": "ana@corridorplatforms.com"})
        await spend(db_session, "vic", 1_500_000)  # $3
        await spend(db_session, "vic", 500_000)  # $1
        await spend(db_session, "wes", 250_000)  # $0.50
        await spend(db_session, "ana", 5_000_000)  # $10

        body = (await admin.get("/api/admin/spend")).json()
        assert body["ceiling_usd"] == 50.0
        for window in ("today", "this_month", "all_time"):
            assert body[window]["cost_usd"] == pytest.approx(14.5)
            assert body[window]["input_tokens"] == 7_250_000
        assert [m["model"] for m in body["by_model"]] == ["claude-sonnet-5-5"]
        assert body["by_model"][0]["cost_usd"] == pytest.approx(14.5)
        top = [(u["login"], u["battles"], u["cost_usd"]) for u in body["top_users"]]
        assert top == [("ana", 1, pytest.approx(10.0)), ("vic", 2, pytest.approx(4.0)), ("wes", 1, pytest.approx(0.5))]

        usage = (await admin.get("/api/me/usage")).json()
        assert usage["this_month"]["cost_usd"] == pytest.approx(10.0)


async def test_site_spend_is_for_admins_only(make_api):
    api = make_api()
    async with api.client() as anon:
        assert (await anon.get("/api/admin/spend")).status_code == 401
    async with api.signed_in("vic") as c:
        r = await c.get("/api/admin/spend")
        assert (r.status_code, r.json()) == (403, {"error": "admin_only"})
