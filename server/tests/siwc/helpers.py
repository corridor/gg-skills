"""A fake OpenAI token endpoint and test ID tokens for the Sign in with ChatGPT tests."""

import time
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from ggskills.config import Settings

CLIENT_ID = "oaiapp_test"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
JWKS_URL = "https://auth.openai.com/test-jwks"
KEY = Fernet.generate_key().decode()
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ALL_SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"


def siwc_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://x/x",
        "secret_key": "k" * 40,
        "siwc_enabled": True,
        "siwc_client_id": CLIENT_ID,
        "siwc_jwks_url": JWKS_URL,
        "token_encryption_key": KEY,
        "public_url": "https://gg-skills.example",
        **overrides,
    }
    return Settings(**values)


def id_token(*, nonce: str | None = "n-1", sub: str = "user-sub-1", aud: str = CLIENT_ID, **claims: Any) -> str:
    """An ID token signed by the fake provider."""
    now = int(time.time())
    payload: dict[str, Any] = {"iss": "https://auth.openai.com", "aud": aud, "sub": sub, "iat": now, "exp": now + 3600}
    if nonce is not None:
        payload["nonce"] = nonce
    payload.update(claims)
    return jwt.encode(payload, SIGNING_KEY, algorithm="RS256", headers={"kid": "test-key"})


def token_response(
    *, access: str = "at-1", refresh: str = "rt-1", scope: str = ALL_SCOPES, expires_in: int = 3600, **extra: Any
) -> dict[str, Any]:
    return {
        "access_token": access,
        "refresh_token": refresh,
        "id_token": extra.pop("id_token", id_token()),
        "token_type": "Bearer",
        "expires_in": expires_in,
        "scope": scope,
        **extra,
    }


class TokenEndpoint:
    """Records form posts to the token URL and answers with queued responses."""

    def __init__(self, *responses: httpx.Response | dict[str, Any]) -> None:
        self.responses = list(responses)
        self.forms: list[dict[str, str]] = []
        self.authorization: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url == JWKS_URL:
            public_key = RSAAlgorithm.to_jwk(SIGNING_KEY.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [{**public_key, "kid": "test-key", "alg": "RS256"}]})
        assert request.url == "https://auth.openai.com/api/accounts/oauth/token"
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append(form)
        self.authorization.append(request.headers.get("authorization"))
        item = self.responses.pop(0)
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
