import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from pydantic import ValidationError
from sqlalchemy import func, select, update

from ggskills.api.auth import GitHubUser
from ggskills.api.signin import GoogleOAuthClient, GoogleUser, address, display_name
from ggskills.db.models import EmailCode, User
from tests.api.helpers import PUBLIC_URL, FakeGitHub, api_settings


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
        self.error: Exception | None = None
        self.verifiers: list[str] = []

    async def authorize_url(self, state: str, verifier: str) -> str:
        if self.error:
            raise self.error
        self.verifiers.append(verifier)
        return f"https://google.test/auth?state={state}"

    async def get_user(self, code: str, verifier: str) -> GoogleUser:
        if self.error:
            raise self.error
        self.verifiers.append(verifier)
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
        assert (await c.get("/auth/google/login")).headers["location"] == PUBLIC_URL
        me = (await c.get("/api/me")).json()
        # the developer, as the stand-in for GitHub is
        assert (me["name"], me["is_admin"]) == ("Local", True)


@pytest.mark.docker
async def test_google_and_a_code_to_the_same_address_are_one_account(make_api, db_session):
    mailer = FakeMailer()
    api = make_api(mailer=mailer, google=FakeGoogle(GoogleUser("g1", "ann@example.com", "Ann")))
    async with api.client() as c:
        await send(c, "ann@example.com")
        await enter(c, mailer.sent[-1][1])
    async with api.client() as c:
        # Google knows their name, so nobody asks for it
        assert (await through(c, "google")).headers["location"] == PUBLIC_URL
        assert (await c.get("/api/me")).json()["name"] == "Ann"
        await c.post("/api/me/name", json={"name": "Ann the Great"})
    async with api.client() as c:
        bad = await c.get("/auth/google/callback", params={"code": "c", "state": "made up"})
        assert bad.status_code == 400
        assert (await through(c, "google")).headers["location"] == PUBLIC_URL
        # the name they chose stays
        assert (await c.get("/api/me")).json()["name"] == "Ann the Great"
    [user] = (await db_session.scalars(select(User))).all()
    assert (user.google_id, user.sign_in_email, user.email) == ("g1", "ann@example.com", None)


@pytest.mark.docker
async def test_google_gives_a_name_and_a_picture(make_api):
    google = FakeGoogle(GoogleUser("g1", "ann@example.com", "Ann", "https://pictures.test/ann"))
    async with make_api(google=google).client() as c:
        await through(c, "google")
        me = (await c.get("/api/me")).json()
        assert (me["name"], me["email"], me["picture"]) == ("Ann", "ann@example.com", "https://pictures.test/ann")
        # a new picture at Google is a new one here
        google.user = GoogleUser("g1", "ann@example.com", "Ann", None)
        await through(c, "google")
        assert (await c.get("/api/me")).json()["picture"] is None
        google.user = GoogleUser("g2", "long@example.com", "Wolfeschlegelsteinhausenbergerdorff")
        await through(c, "google")
        assert (await c.get("/api/me")).json()["name"] == "Wolfeschlegelsteinhausen"
        # with no name to go by, they are asked for one
        google.user = GoogleUser("g3", "none@example.com", "")
        assert (await through(c, "google")).headers["location"] == f"{PUBLIC_URL}/signin"
        assert (await c.get("/api/me")).json()["name"] is None


@pytest.mark.docker
async def test_a_corridor_address_is_an_admin_however_it_signs_in(make_api):
    mailer = FakeMailer()
    google = FakeGoogle(GoogleUser("g1", "ann@corridorplatforms.com", "Ann"))
    api = make_api(mailer=mailer, google=google)

    async def with_google(email: str | None) -> bool:
        google.user = GoogleUser("g1", email, "Ann")
        async with api.client() as c:
            await through(c, "google")
            return (await c.get("/api/me")).json()["is_admin"]

    async def with_code(email: str) -> bool:
        async with api.client() as c:
            await send(c, email)
            return (await enter(c, mailer.sent[-1][1])).json()["is_admin"]

    assert await with_google("ann@corridorplatforms.com") is True
    # admin goes when the address does, or when Google hasn't checked it
    assert await with_google("ann@corridorplatforms.com.evil.io") is False
    assert await with_google(None) is False
    assert await with_code("bob@corridorplatforms.com") is True
    assert await with_code("bob@example.com") is False


@pytest.mark.docker
async def test_an_admin_by_github_login_stays_one_through_google(make_api):
    github = FakeGitHub(GitHubUser(id=78, login="octo", created_at=datetime(2011, 1, 25, tzinfo=UTC)))
    google = FakeGoogle(GoogleUser("g1", "octo@example.com", "Octo"))
    api = make_api(github=github, google=google, settings=api_settings(admin_github_logins=["Octo"]))
    async with api.client() as c:
        await through(c, "google")
        assert (await c.get("/api/me")).json()["is_admin"] is False
        await through(c, "github")
        assert (await c.get("/api/me")).json()["is_admin"] is True
        await through(c, "google")
        me = (await c.get("/api/me")).json()
        assert (me["is_admin"], me["github_login"]) == (True, "octo")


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
async def test_each_google_sign_in_proves_it_began_in_this_browser(make_api):
    google = FakeGoogle(GoogleUser("g1", "ann@example.com", "Ann"))
    async with make_api(google=google).client() as c:
        await through(c, "google")
        await through(c, "google")
    first, first_back, second, second_back = google.verifiers
    assert first == first_back and second == second_back and first != second


@pytest.mark.docker
@pytest.mark.parametrize("error", [httpx.ConnectError("down"), jwt.InvalidAudienceError("not ours"), KeyError("sub")])
async def test_google_sign_in_that_is_down_or_says_something_odd(make_api, error):
    google = FakeGoogle(GoogleUser("g1", "ann@example.com", "Ann"))
    async with make_api(google=google).client() as c:
        login = await c.get("/auth/google/login")
        state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
        google.error = error
        for r in (
            await c.get("/auth/google/callback", params={"code": "c", "state": state}),
            await c.get("/auth/google/login"),
        ):
            assert (r.status_code, r.json()["error"]) == (502, "google_unavailable")
        assert (await c.get("/api/me")).status_code == 401


KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Issuer:
    """An OpenID Connect provider, like Google or a service in front of it."""

    def __init__(self, url: str, *, secret: str | None = "secret", **claims: Any) -> None:
        self.url = url
        self.secret = secret
        self.claims = claims
        self.key = KEY
        self.challenge = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": "https://issuer.test",
                    "authorization_endpoint": f"{self.url}/authorize",
                    "token_endpoint": f"{self.url}/token",
                    "jwks_uri": f"{self.url}/keys",
                },
            )
        if request.url.path == "/keys":
            public = RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [public | {"kid": "k1", "use": "sig", "alg": "RS256"}]})
        form = dict(parse_qsl(request.content.decode(), keep_blank_values=True))
        sent = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
        asked = (form["client_id"], form.get("client_secret"), form["code"], sent)
        if asked != ("cid", self.secret, "code", self.challenge):
            return httpx.Response(400, json={"error": "invalid_grant"})
        now = datetime.now(UTC)
        claims = {"iss": "https://issuer.test", "aud": "cid", "iat": now, "exp": now + timedelta(minutes=5)}
        token = jwt.encode(claims | self.claims, self.key, algorithm="RS256", headers={"kid": "k1"})
        return httpx.Response(200, json={"access_token": "t", "token_type": "Bearer", "id_token": token})


async def ask(issuer: Issuer, verifier: str = "v" * 43) -> GoogleUser:
    client = GoogleOAuthClient(
        issuer.url, "cid", issuer.secret or "", "https://web.test/auth/google/callback", httpx.MockTransport(issuer)
    )
    query = {k: v for k, [v] in parse_qs(urlsplit(await client.authorize_url("s1", "v" * 43)).query).items()}
    issuer.challenge = query.pop("code_challenge")
    assert query == {
        "client_id": "cid",
        "redirect_uri": "https://web.test/auth/google/callback",
        "response_type": "code",
        "scope": "openid email profile",
        "state": "s1",
        "code_challenge_method": "S256",
    }
    return await client.get_user("code", verifier)


ANN = {"sub": "42", "email": "Ann@Example.com", "email_verified": True}
PICTURE = "https://lh3.googleusercontent.com/a/ann"


async def test_google_says_who_someone_is():
    assert await ask(Issuer("https://issuer.test", **ANN, given_name="Ann")) == GoogleUser(
        "42", "ann@example.com", "Ann"
    )
    # a service in front of Google marks Google's ID and gives only a full name: it is the same account
    ann = ANN | {"sub": "google:42"}
    assert await ask(Issuer("https://issuer.test", **ann, name="Ann Lee")) == GoogleUser("42", "ann@example.com", "Ann")
    # a service that knows us by our address alone gives us no secret, and must be sent none
    assert (await ask(Issuer("https://issuer.test", secret=None, **ann))).id == "42"
    # Google's picture comes small; it is asked for at the size it's shown
    assert (await ask(Issuer("https://issuer.test", **ann, picture=f"{PICTURE}=s96-c"))).picture == f"{PICTURE}=s192-c"
    for odd in ("http://plain.test/ann", "javascript:alert(1)", 7, "https://long.test/" + "a" * 3000):
        assert (await ask(Issuer("https://issuer.test", **ann, picture=odd))).picture is None
    # an address Google hasn't checked is nobody's
    assert await ask(Issuer("https://issuer.test", **ANN | {"email_verified": False})) == GoogleUser("42", None, "")


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "someone else"},
        {"iss": "https://other.test"},
        {"exp": datetime(2026, 1, 1, tzinfo=UTC)},
        {"sub": ""},
    ],
)
async def test_a_reply_that_is_not_for_us_signs_nobody_in(claims):
    with pytest.raises((jwt.PyJWTError, ValueError)):
        await ask(Issuer("https://issuer.test", **ANN | claims))


async def test_a_reply_nobody_signed_or_began_signs_nobody_in():
    forged = Issuer("https://issuer.test", **ANN)
    forged.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(jwt.InvalidSignatureError):
        await ask(forged)
    with pytest.raises(httpx.HTTPStatusError):
        await ask(Issuer("https://issuer.test", **ANN), verifier="w" * 43)
    with pytest.raises(ValueError, match="issuer"):
        await ask(Issuer("https://pretender.test", **ANN))
