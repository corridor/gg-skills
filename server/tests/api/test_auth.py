from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from ggskills.api.app import create_app
from ggskills.api.auth import GitHubOAuthClient, GitHubUser
from ggskills.db.models import User
from tests.api.helpers import (
    PUBLIC_URL,
    FakeGitHub,
    FakeModerator,
    MemoryFileStore,
    api_settings,
    chat_body,
    make_skill,
)
from tests.gateway.helpers import shared_sessionmaker


@pytest.mark.docker
async def test_me_requires_login(make_api):
    async with make_api().client() as c:
        r = await c.get("/api/me")
        assert r.status_code == 401
        assert (await c.post("/api/me/consent")).status_code == 401


@pytest.mark.docker
async def test_dev_login_then_me(make_api, db_session):
    async with make_api().client() as c:
        r = await c.post("/auth/dev-login", json={"login": "alice"})
        assert r.status_code == 200
        assert "ggs" in r.cookies
        set_cookie = r.headers["set-cookie"].lower()
        assert "samesite=lax" in set_cookie and "httponly" in set_cookie
        assert (await c.get("/api/me")).json() == {
            "name": "alice",
            "github_login": "alice",
            "is_admin": False,
            "consented": False,
            "chatgpt_connected": False,
            "chatgpt_welcome_pending": False,
        }
        assert (await c.post("/api/me/consent")).status_code == 204
        assert (await c.get("/api/me")).json() == {
            "name": "alice",
            "github_login": "alice",
            "is_admin": False,
            "consented": True,
            "chatgpt_connected": False,
            "chatgpt_welcome_pending": False,
        }
        assert (await c.post("/auth/logout")).status_code == 204
        assert (await c.get("/api/me")).status_code == 401
        # signing in again finds the same user
        assert (await c.post("/auth/dev-login", json={"login": "alice"})).json() == {
            "name": "alice",
            "github_login": "alice",
            "is_admin": False,
            "consented": True,
            "chatgpt_connected": False,
            "chatgpt_welcome_pending": False,
        }
    users = (await db_session.scalars(select(User).where(User.login == "alice"))).all()
    assert len(users) == 1
    age = datetime.now(UTC) - users[0].github_created_at
    assert timedelta(days=399) < age < timedelta(days=401)


@pytest.mark.docker
async def test_dev_login_only_when_enabled(make_api):
    async with make_api(settings=api_settings(dev_login=False)).client() as c:
        assert (await c.post("/auth/dev-login", json={"login": "alice"})).status_code == 404
    async with make_api().client() as c:
        assert (await c.post("/auth/dev-login", json={"login": "not a login!"})).status_code == 400


@pytest.mark.docker
async def test_consent_required_before_chat(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("bob", consent=False) as c:
        r = await c.post("/api/chats", json=chat_body(skill.id))
        assert r.status_code == 403
        assert r.json() == {"error": "consent_required"}
        assert api.moderator.seen == []
        assert (await c.post("/api/me/consent")).status_code == 204
        assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 201
    async with api.client() as anon:
        assert (await anon.post("/api/chats", json=chat_body(skill.id))).status_code == 401


@pytest.mark.docker
async def test_github_login_and_callback(make_api, db_session):
    created = datetime(2011, 1, 25, 18, 44, 36, tzinfo=UTC)
    github = FakeGitHub(GitHubUser(id=583231, login="octocat", created_at=created))
    api = make_api(github=github)
    async with api.client() as c:
        r = await c.get("/auth/github/login")
        assert r.status_code == 302
        state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
        bad = await c.get("/auth/github/callback", params={"code": "c1", "state": state + "x"})
        assert bad.status_code == 400
        # a state is good for one callback only
        assert (await c.get("/auth/github/callback", params={"code": "c1", "state": state})).status_code == 400
        assert github.codes == []

        r = await c.get("/auth/github/login")
        state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
        r = await c.get("/auth/github/callback", params={"code": "c2", "state": state})
        assert r.status_code == 302
        assert r.headers["location"] == PUBLIC_URL
        assert github.codes == ["c2"]
        assert (await c.get("/api/me")).json() == {
            "name": "octocat",
            "github_login": "octocat",
            "is_admin": False,
            "consented": False,
            "chatgpt_connected": False,
            "chatgpt_welcome_pending": False,
        }

    # a renamed account updates the same row
    github.user = GitHubUser(id=583231, login="octocat2", created_at=created)
    async with api.client() as c:
        r = await c.get("/auth/github/login")
        state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
        assert (await c.get("/auth/github/callback", params={"code": "c3", "state": state})).status_code == 302
        assert (await c.get("/api/me")).json()["github_login"] == "octocat2"
    users = (await db_session.scalars(select(User).where(User.github_id == 583231))).all()
    assert [(u.login, u.github_created_at) for u in users] == [("octocat2", created)]


@pytest.mark.docker
async def test_create_app_requires_long_secret(db_session):
    with pytest.raises(ValueError, match="32 characters"):
        create_app(
            api_settings(secret_key="too-short"),
            shared_sessionmaker(db_session),
            FakeModerator(),
            MemoryFileStore(),
            FakeGitHub(),
        )


async def test_github_client_talks_to_github():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": "gho_abc", "token_type": "bearer"})
        return httpx.Response(200, json={"id": 1, "login": "octocat", "created_at": "2011-01-25T18:44:36Z"})

    client = GitHubOAuthClient("cid", "csecret", "http://web.test/auth/github/callback", httpx.MockTransport(handler))
    url = urlsplit(client.authorize_url("st"))
    assert (url.netloc, url.path) == ("github.com", "/login/oauth/authorize")
    query = parse_qs(url.query)
    assert query["client_id"] == ["cid"] and query["state"] == ["st"]
    assert query["redirect_uri"] == ["http://web.test/auth/github/callback"]

    assert await client.exchange_code("the-code") == "gho_abc"
    token_request = seen[0]
    assert str(token_request.url) == "https://github.com/login/oauth/access_token"
    assert parse_qs(token_request.content.decode()) == {
        "client_id": ["cid"],
        "client_secret": ["csecret"],
        "code": ["the-code"],
        "redirect_uri": ["http://web.test/auth/github/callback"],
    }
    user = await client.get_user("gho_abc")
    assert user == GitHubUser(id=1, login="octocat", created_at=datetime(2011, 1, 25, 18, 44, 36, tzinfo=UTC))
    assert str(seen[1].url) == "https://api.github.com/user"
    assert seen[1].headers["authorization"] == "Bearer gho_abc"


async def test_github_client_rejects_missing_token():
    client = GitHubOAuthClient(
        "cid", "csecret", "http://x/cb", httpx.MockTransport(lambda r: httpx.Response(200, json={"error": "bad"}))
    )
    with pytest.raises(ValueError, match="bad"):
        await client.exchange_code("c")


async def test_github_login_signs_in_the_local_tester_without_a_github_app(make_api):
    api = make_api(settings=api_settings(github_client_id=""))
    async with api.client() as c:
        r = await c.get("/auth/github/login", follow_redirects=False)
        assert r.status_code == 302
        assert "github.com" not in r.headers["location"]
        me = await c.get("/api/me")
        assert me.status_code == 200
        assert me.json()["github_login"] == "local-tester"
        assert me.json()["is_admin"] is True  # the developer: no daily limits
