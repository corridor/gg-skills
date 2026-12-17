from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update

from ggskills.api.auth import GitHubUser
from ggskills.api.signin import GoogleOAuthClient, GoogleUser, address, display_name
from ggskills.db.models import EmailCode, User
from tests.api.helpers import PUBLIC_URL, FakeGitHub, api_settings, chat_body, make_chat, make_skill


class FakeMailer:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[tuple[str, str]] = []

    async def send_code(self, to: str, code: str) -> None:
        if self.error:
            raise self.error
        self.sent.append((to, code))


class FakeGoogle:
    def __init__(self, user: GoogleUser) -> None:
        self.user = user

    def authorize_url(self, state: str) -> str:
        return f"https://google.test/auth?state={state}"

    async def get_user(self, code: str) -> GoogleUser:
        return self.user


async def send(c: httpx.AsyncClient, email: str) -> httpx.Response:
    return await c.post("/auth/email/send", json={"email": email})


async def enter(c: httpx.AsyncClient, code: str) -> httpx.Response:
    return await c.post("/auth/email/verify", json={"code": code})


async def through(c: httpx.AsyncClient, provider: str) -> httpx.Response:
    r = await c.get(f"/auth/{provider}/login")
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    return await c.get(f"/auth/{provider}/callback", params={"code": "c", "state": state})


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10**6:06}"


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        (" Ann@Example.com ", "ann@example.com"),
        ("ann+game@mail.example.co.uk", "ann+game@mail.example.co.uk"),
        ("ann", None),
        ("ann@example", None),
        ("ann@b.com, bob@b.com", None),
        ("ann@b.com\nBcc: bob@b.com", None),
        ("Ann <ann@b.com>", None),
    ],
)
def test_address(raw, kept):
    assert address(raw) == kept


@pytest.mark.parametrize(
    ("raw", "kept"),
    [("  Ann   Lee ", "Ann Lee"), ("José", "José"), ("", None), ("…!", None), ("a" * 25, None), ("a‮b", None)],
)
def test_display_name(raw, kept):
    assert display_name(raw) == kept


def test_email_needs_a_sender():
    with pytest.raises(ValidationError, match="GGSKILLS_EMAIL_FROM"):
        api_settings(smtp_host="smtp.test")


@pytest.mark.docker
async def test_a_code_signs_in_and_the_name_is_kept(make_api, db_session):
    mailer = FakeMailer()
    api = make_api(mailer=mailer)
    async with api.client() as c:
        r = await send(c, "Ann@Example.com")
        assert (r.status_code, r.json()) == (200, {})  # the code goes to the inbox only
        [(to, code)] = mailer.sent
        assert to == "ann@example.com" and len(code) == 6
        assert (await enter(c, wrong(code))).json()["error"] == "wrong_code"
        assert (await c.get("/api/me")).status_code == 401
        r = await enter(c, f" {code[:3]} {code[3:]} ")
        assert r.status_code == 200
        assert (r.json()["name"], r.json()["github_login"], r.json()["is_admin"]) == (None, None, False)
        assert (await c.post("/api/me/name", json={"name": " "})).json()["error"] == "invalid_name"
        assert (await c.post("/api/me/name", json={"name": " Ann  Lee "})).json()["name"] == "Ann Lee"
        # a code works once
        assert (await enter(c, code)).json()["error"] == "code_expired"
    # the same address, on another device, is the same person
    async with api.client() as c:
        await send(c, "ann@example.com")
        assert (await enter(c, mailer.sent[-1][1])).json()["name"] == "Ann Lee"
    assert await db_session.scalar(select(func.count()).select_from(User)) == 1


@pytest.mark.docker
async def test_a_code_is_hard_to_guess_or_take(make_api, db_session):
    mailer = FakeMailer()
    api = make_api(mailer=mailer)
    async with api.client() as c, api.client() as other:
        await send(c, "ann@example.com")
        code = mailer.sent[-1][1]
        # only the browser that asked can enter it
        assert (await enter(other, code)).json()["error"] == "code_expired"
        for _ in range(5):
            assert (await enter(c, wrong(code))).json()["error"] == "wrong_code"
        assert (await enter(c, code)).json()["error"] == "code_expired"

        await send(c, "ann@example.com")
        await db_session.execute(update(EmailCode).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        assert (await enter(c, mailer.sent[-1][1])).json()["error"] == "code_expired"
    kept = (await db_session.scalars(select(EmailCode.digest))).all()
    assert not any(code in digest for _, code in mailer.sent for digest in kept)


@pytest.mark.docker
async def test_codes_are_limited(make_api):
    mailer = FakeMailer()
    async with make_api(mailer=mailer, settings=api_settings(email_codes_per_day=7)).client() as c:
        assert [(await send(c, "ann@example.com")).status_code for _ in range(6)] == [200] * 5 + [429]
        assert [(await send(c, f"{who}@example.com")).status_code for who in ("bob", "cy", "di")] == [200, 200, 429]
        assert (await send(c, "not an address")).json()["error"] == "invalid_email"
    assert len(mailer.sent) == 7


@pytest.mark.docker
async def test_email_that_cannot_be_sent(make_api):
    async with make_api(mailer=FakeMailer(OSError("no route"))).client() as c:
        r = await send(c, "ann@example.com")
        assert (r.status_code, r.json()["error"]) == (502, "email_unavailable")


@pytest.mark.docker
async def test_only_what_is_set_up_is_offered(make_api):
    live = api_settings(dev_login=False)
    async with make_api(settings=live).client() as c:
        assert (await c.get("/auth/methods")).json() == {"google": False, "github": True, "email": False}
        r = await send(c, "ann@example.com")
        assert r.status_code == 404 and "local_code" not in r.json()
        assert (await c.get("/auth/google/login")).status_code == 404
    google = FakeGoogle(GoogleUser("g1", None, ""))
    async with make_api(settings=live, google=google, mailer=FakeMailer()).client() as c:
        assert (await c.get("/auth/methods")).json() == {"google": True, "github": True, "email": True}


@pytest.mark.docker
async def test_a_local_stack_needs_no_google_client_or_inbox(make_api):
    async with make_api().client() as c:
        assert (await c.get("/auth/methods")).json() == {"google": True, "github": True, "email": True}
        code = (await send(c, "ann@example.com")).json()["local_code"]
        assert (await enter(c, code)).status_code == 200
        assert (await c.post("/auth/logout")).status_code == 204
        assert (await c.get("/auth/google/login")).headers["location"] == f"{PUBLIC_URL}/signin"
        me = (await c.get("/api/me")).json()
        assert (me["name"], me["suggested_name"]) == (None, "Local")


@pytest.mark.docker
async def test_google_and_a_code_to_the_same_address_are_one_account(make_api, db_session):
    mailer = FakeMailer()
    api = make_api(mailer=mailer, google=FakeGoogle(GoogleUser("g1", "ann@example.com", "Ann")))
    async with api.client() as c:
        await send(c, "ann@example.com")
        await enter(c, mailer.sent[-1][1])
    async with api.client() as c:
        # no name yet, so they come back to where one is asked for
        assert (await through(c, "google")).headers["location"] == f"{PUBLIC_URL}/signin"
        me = (await c.get("/api/me")).json()
        assert (me["name"], me["suggested_name"]) == (None, "Ann")
        await c.post("/api/me/name", json={"name": "Ann"})
        assert "suggested_name" not in (await c.get("/api/me")).json()
    async with api.client() as c:
        bad = await c.get("/auth/google/callback", params={"code": "c", "state": "made up"})
        assert bad.status_code == 400
        assert (await through(c, "google")).headers["location"] == PUBLIC_URL
        assert (await c.get("/api/me")).json()["name"] == "Ann"
    [user] = (await db_session.scalars(select(User))).all()
    assert (user.google_id, user.sign_in_email, user.email) == ("g1", "ann@example.com", None)


@pytest.mark.docker
async def test_adding_github_keeps_the_account(make_api, db_session):
    created = datetime(2011, 1, 25, tzinfo=UTC)
    api = make_api(github=FakeGitHub(GitHubUser(id=583231, login="octocat", created_at=created)))
    async with api.client() as c:
        await enter(c, (await send(c, "ann@example.com")).json()["local_code"])
        await c.post("/api/me/name", json={"name": "Ann"})
        await through(c, "github")
        me = (await c.get("/api/me")).json()
        assert (me["name"], me["github_login"]) == ("Ann", "octocat")
        await c.post("/auth/logout")
        # someone else's browser can't take over a GitHub account that already has its own
        await enter(c, (await send(c, "bob@example.com")).json()["local_code"])
        await through(c, "github")
        assert (await c.get("/api/me")).json()["name"] == "Ann"
    assert await db_session.scalar(select(func.count()).select_from(User)) == 2


@pytest.mark.docker
async def test_chats_and_votes_work_without_github(make_api, db_session):
    skill, version = await make_skill(db_session)
    async with make_api().client() as c:
        await enter(c, (await send(c, "ann@example.com")).json()["local_code"])
        assert (await c.post("/api/me/consent")).status_code == 204
        assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 201

        # a brand-new account's vote counts like anyone's
        user = (await db_session.scalars(select(User))).one()
        chat = await make_chat(db_session, user=user, version=version)
        assert (await c.post(f"/api/chats/{chat.id}/vote", json={"choice": "a"})).status_code == 200
        await db_session.refresh(chat)
        assert chat.counted is True


async def test_google_client_talks_to_google():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29"})
        verified = len(seen) <= 2
        return httpx.Response(
            200, json={"sub": "42", "email": "Ann@Example.com", "email_verified": verified, "given_name": "Ann"}
        )

    client = GoogleOAuthClient("cid", "secret", "http://web.test/auth/google/callback", httpx.MockTransport(handler))
    query = parse_qs(urlsplit(client.authorize_url("s1")).query)
    assert (query["client_id"], query["state"], query["scope"]) == (["cid"], ["s1"], ["openid email profile"])
    assert await client.get_user("code") == GoogleUser("42", "ann@example.com", "Ann")
    assert seen[1].headers["authorization"] == "Bearer ya29"
    # an address Google hasn't checked is nobody's
    assert (await client.get_user("code")).email is None
