"""Authorization code exchange and rotating refresh tokens for Sign in with ChatGPT."""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

import httpx
import jwt

from ggskills.config import Settings

PLAN_SCOPE = "chatgpt.tokens.use.direct"
REAUTH_ERRORS = frozenset(
    {
        "invalid_grant",
        "invalid_refresh_token",
        "token_expired",
        "refresh_token_expired",
        "refresh_token_invalidated",
        "refresh_token_reused",
    }
)


class SIWCError(ValueError):
    pass


class SIWCReauthRequired(SIWCError):
    pass


@dataclass(frozen=True)
class TokenSet:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: datetime
    account_id: str | None = None
    id_token: str | None = field(default=None, repr=False)
    earliest_refresh_at: datetime | None = None
    scopes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Authorization:
    url: str
    state: str
    nonce: str
    code_verifier: str = field(repr=False)


class SIWCClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport
        self.redirect_uri = f"{settings.public_url.rstrip('/')}/auth/chatgpt/callback"

    def start(self) -> Authorization:
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return Authorization(self.authorize_url(state, challenge, nonce=nonce), state, nonce, verifier)

    def authorize_url(self, state: str, code_challenge: str, *, nonce: str) -> str:
        return str(
            httpx.URL(self.settings.siwc_authorize_url).copy_merge_params(
                {
                    "client_id": self.settings.siwc_client_id,
                    "response_type": "code",
                    "redirect_uri": self.redirect_uri,
                    "scope": " ".join(self.settings.siwc_scopes),
                    "resource": self.settings.siwc_resource,
                    "state": state,
                    "nonce": nonce,
                    "code_challenge": code_challenge,
                    "code_challenge_method": "S256",
                }
            )
        )

    async def exchange_code(self, code: str, code_verifier: str, *, nonce: str) -> TokenSet:
        return await self._tokens(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": self.redirect_uri,
            },
            nonce=nonce,
        )

    async def refresh(self, refresh_token: str) -> TokenSet:
        return await self._tokens({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def _tokens(self, form: dict[str, str], *, nonce: str | None = None) -> TokenSet:
        form.update(client_id=self.settings.siwc_client_id, resource=self.settings.siwc_resource)
        headers = {"accept": "application/json"}
        if self.settings.siwc_client_secret:
            credentials = f"{quote_plus(self.settings.siwc_client_id)}:{quote_plus(self.settings.siwc_client_secret)}"
            encoded = base64.b64encode(credentials.encode("ascii")).decode("ascii")
            headers["authorization"] = f"Basic {encoded}"

        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=10.0) as client:
                response = await client.post(self.settings.siwc_token_url, data=form, headers=headers)
                if response.is_client_error and form["grant_type"] == "refresh_token":
                    try:
                        body = response.json()
                    except ValueError:
                        body = None
                    error = body.get("error") if isinstance(body, dict) else None
                    if isinstance(error, dict):
                        error = error.get("code")
                    if isinstance(error, str) and error in REAUTH_ERRORS:
                        raise SIWCReauthRequired(error)
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict):
                    raise ValueError("expected a token response object")
                return await self._parse_tokens(client, body, nonce)
        except SIWCError:
            raise
        except httpx.HTTPError, jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError, OSError:
            raise SIWCError("OpenAI returned an invalid or unavailable token response") from None

    async def _parse_tokens(self, client: httpx.AsyncClient, body: dict[str, Any], nonce: str | None) -> TokenSet:
        access, refresh = body["access_token"], body["refresh_token"]
        expires = body["expires_in"]
        if not all(isinstance(token, str) and token for token in (access, refresh)):
            raise ValueError("missing OAuth credential")
        token_type = body.get("token_type")
        if (
            type(expires) is not int
            or expires <= 0
            or not isinstance(token_type, str)
            or token_type.lower() != "bearer"
        ):
            raise ValueError("invalid token type or expiry")
        scope = body.get("scope")
        scopes = scope.split() if isinstance(scope, str) else []
        if (nonce is not None or scope is not None) and PLAN_SCOPE not in scopes:
            raise SIWCReauthRequired("ChatGPT plan permission was not granted")
        identity = body.get("id_token")
        if identity is not None and not isinstance(identity, str):
            raise ValueError("invalid ID token")
        if nonce is not None and not identity:
            raise ValueError("missing ID token")
        account_id = await self._validate_id(client, identity, nonce) if identity else None
        earliest = body.get("earliest_refresh_at")
        if earliest is not None and type(earliest) is not int:
            raise ValueError("invalid refresh timestamp")
        return TokenSet(
            access_token=access,
            refresh_token=refresh,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires),
            account_id=account_id,
            id_token=identity,
            earliest_refresh_at=datetime.fromtimestamp(earliest, UTC) if earliest is not None else None,
            scopes=scopes,
        )

    async def _validate_id(self, client: httpx.AsyncClient, token: str, nonce: str | None) -> str:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            raise SIWCError("unsupported ChatGPT ID token header")
        response = await client.get(self.settings.siwc_jwks_url)
        response.raise_for_status()
        jwks = response.json()
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise SIWCError("invalid ChatGPT JWKS")
        keys = [
            key
            for key in jwks["keys"]
            if isinstance(key, dict)
            and key.get("kid") == kid
            and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig"
            and key.get("alg", "RS256") == "RS256"
        ]
        if len(keys) != 1:
            raise SIWCError("ChatGPT ID token signing key could not be found")
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key,
            algorithms=["RS256"],
            issuer=self.settings.siwc_issuer,
            audience=self.settings.siwc_client_id,
            options={"require": ["iss", "aud", "exp", "sub"]},
        )
        actual = claims.get("nonce")
        if nonce is not None and (
            not isinstance(actual, str) or not hmac.compare_digest(actual.encode(), nonce.encode())
        ):
            raise SIWCError("ChatGPT ID token nonce did not match")
        if not claims["sub"] or (
            isinstance(claims["aud"], list)
            and len(claims["aud"]) > 1
            and claims.get("azp") != self.settings.siwc_client_id
        ):
            raise SIWCError("invalid ChatGPT ID token identity")
        return claims["sub"]
