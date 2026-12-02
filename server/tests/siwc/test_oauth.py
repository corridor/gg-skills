import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from ggskills.siwc.oauth import SIWCClient, SIWCError, SIWCReauthRequired
from tests.siwc.helpers import ALL_SCOPES, CLIENT_ID, TokenEndpoint, id_token, siwc_settings, token_response

REDIRECT = "https://gg-skills.example/auth/chatgpt/callback"


def test_authorize_url_has_pkce_state_nonce_scopes_and_resource():
    client = SIWCClient(siwc_settings())
    start = client.start()
    url = urlsplit(start.url)
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://auth.openai.com/api/accounts/authorize"
    assert q["client_id"] == CLIENT_ID
    assert q["response_type"] == "code"
    assert q["redirect_uri"] == REDIRECT
    assert q["scope"] == ALL_SCOPES
    assert q["resource"] == "https://api.openai.com/v1"
    assert q["state"] == start.state and len(start.state) >= 32
    assert q["nonce"] == start.nonce and len(start.nonce) >= 32
    assert q["code_challenge_method"] == "S256"
    digest = hashlib.sha256(start.code_verifier.encode()).digest()
    assert q["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert client.start().state != start.state  # fresh every attempt


async def test_exchange_code():
    endpoint = TokenEndpoint(token_response(earliest_refresh_at=1_900_000_000))
    client = SIWCClient(siwc_settings(), transport=endpoint.transport)

    tokens = await client.exchange_code("code-1", "verifier-1", nonce="n-1")

    assert endpoint.forms == [
        {
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": "code-1",
            "code_verifier": "verifier-1",
            "redirect_uri": REDIRECT,
            "resource": "https://api.openai.com/v1",
        }
    ]
    assert (tokens.access_token, tokens.refresh_token, tokens.account_id) == ("at-1", "rt-1", "user-sub-1")
    assert "chatgpt.tokens.use.direct" in tokens.scopes
    assert tokens.earliest_refresh_at is not None and tokens.earliest_refresh_at.year == 2030


async def test_confidential_client_uses_basic_authentication():
    endpoint = TokenEndpoint(token_response())
    client = SIWCClient(siwc_settings(siwc_client_secret="shh: plus+"), transport=endpoint.transport)
    await client.exchange_code("code-1", "verifier-1", nonce="n-1")
    assert "client_secret" not in endpoint.forms[0]
    header = endpoint.authorization[0]
    assert header and header.startswith("Basic ")
    assert base64.b64decode(header[6:]).decode() == f"{CLIENT_ID}:shh%3A+plus%2B"


@pytest.mark.parametrize(
    "response",
    [
        token_response(id_token=id_token(nonce="someone-else")),
        token_response(id_token=id_token(aud="oaiapp_other")),
        token_response(id_token=id_token(iss="https://evil.example")),
        token_response(id_token=id_token(exp=1)),
        token_response(scope="openid profile email offline_access"),  # plan usage not granted
        token_response(id_token="not-a-jwt"),
        token_response(id_token=id_token().rsplit(".", 1)[0] + ".invalid-signature"),
    ],
)
async def test_exchange_code_rejects_bad_results(response):
    client = SIWCClient(siwc_settings(), transport=TokenEndpoint(response).transport)
    with pytest.raises(SIWCError):
        await client.exchange_code("code-1", "verifier-1", nonce="n-1")


async def test_refresh_rotates_the_refresh_token():
    endpoint = TokenEndpoint(token_response(access="at-2", refresh="rt-2", id_token=None))
    client = SIWCClient(siwc_settings(), transport=endpoint.transport)

    tokens = await client.refresh("rt-1")

    assert endpoint.forms == [
        {
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": "rt-1",
            "resource": "https://api.openai.com/v1",
        }
    ]
    assert (tokens.access_token, tokens.refresh_token, tokens.id_token) == ("at-2", "rt-2", None)


@pytest.mark.parametrize("code", ["invalid_grant", "refresh_token_reused", "refresh_token_expired"])
async def test_unusable_refresh_token_requires_a_new_sign_in(code):
    endpoint = TokenEndpoint(httpx.Response(400, json={"error": code}))
    client = SIWCClient(siwc_settings(), transport=endpoint.transport)
    with pytest.raises(SIWCReauthRequired):
        await client.refresh("rt-1")


async def test_server_error_on_refresh_is_not_a_reauth():
    endpoint = TokenEndpoint(httpx.Response(503, text="down"))
    client = SIWCClient(siwc_settings(), transport=endpoint.transport)
    with pytest.raises(SIWCError) as err:
        await client.refresh("rt-1")
    assert not isinstance(err.value, SIWCReauthRequired)


def test_invalid_encryption_key_is_rejected_when_enabled():
    with pytest.raises(ValueError, match="GGSKILLS_TOKEN_ENCRYPTION_KEY"):
        siwc_settings(token_encryption_key="invalid")
