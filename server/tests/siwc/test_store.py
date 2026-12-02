import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, select, update

from ggskills.db.models import ChatGPTConnection, User
from ggskills.db.session import make_sessionmaker
from ggskills.siwc.oauth import SIWCError, SIWCReauthRequired, TokenSet
from ggskills.siwc.store import (
    ChatGPTDisconnected,
    delete_connection,
    get_fresh_access_token,
    is_connected,
    save_connection,
)
from tests.api.helpers import make_user
from tests.siwc.helpers import CLIENT_ID

pytestmark = pytest.mark.docker

KEY = Fernet.generate_key().decode()


def tokens(access: str = "at-1", refresh: str = "rt-1", *, expires_in_s: int = 3600, earliest=None) -> TokenSet:
    return TokenSet(
        access_token=access,
        refresh_token=refresh,
        id_token="idt",
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_s),
        earliest_refresh_at=earliest,
        scopes=["openid", "chatgpt.tokens.use.direct"],
        account_id="sub-1",
    )


class FakeClient:
    def __init__(self, result: TokenSet | Exception) -> None:
        self.result = result
        self.refreshed: list[str] = []

    async def refresh(self, refresh_token: str) -> TokenSet:
        self.refreshed.append(refresh_token)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def connected(db_session, **kw) -> uuid.UUID:
    user = await make_user(db_session)
    await save_connection(db_session, user.id, tokens(**kw), client_id=CLIENT_ID, key=KEY)
    return user.id


async def test_saved_tokens_are_encrypted(db_session):
    user_id = await connected(db_session)
    row = await db_session.get(ChatGPTConnection, user_id)
    assert row is not None
    assert b"at-1" not in row.access_token_enc and b"rt-1" not in row.refresh_token_enc
    assert (row.client_id, row.account_id) == (CLIENT_ID, "sub-1")
    assert await is_connected(db_session, user_id)


async def test_valid_token_is_returned_without_refreshing(db_session):
    user_id = await connected(db_session)
    client = FakeClient(tokens("at-2", "rt-2"))
    assert await get_fresh_access_token(db_session, user_id, client, KEY, min_valid_s=600) == "at-1"
    assert client.refreshed == []


async def test_expiring_token_is_refreshed_and_rotated(db_session):
    user_id = await connected(db_session, expires_in_s=30)
    client = FakeClient(tokens("at-2", "rt-2"))

    assert await get_fresh_access_token(db_session, user_id, client, KEY, min_valid_s=600) == "at-2"
    assert client.refreshed == ["rt-1"]
    # the replacement refresh token is the one used next time
    await db_session.execute(
        update(ChatGPTConnection).where(ChatGPTConnection.user_id == user_id).values(expires_at=datetime.now(UTC))
    )
    client.result = tokens("at-3", "rt-3")
    assert await get_fresh_access_token(db_session, user_id, client, KEY, min_valid_s=600) == "at-3"
    assert client.refreshed == ["rt-1", "rt-2"]


async def test_not_refreshed_before_earliest_refresh_while_still_valid(db_session):
    user_id = await connected(db_session, expires_in_s=300, earliest=datetime.now(UTC) + timedelta(minutes=10))
    client = FakeClient(tokens("at-2", "rt-2"))
    assert await get_fresh_access_token(db_session, user_id, client, KEY, min_valid_s=600) == "at-1"
    assert client.refreshed == []


async def test_no_connection_is_disconnected(db_session):
    user = await make_user(db_session)
    with pytest.raises(ChatGPTDisconnected):
        await get_fresh_access_token(db_session, user.id, FakeClient(tokens()), KEY, min_valid_s=60)


async def test_reauth_required_deletes_the_connection(db_session):
    user_id = await connected(db_session, expires_in_s=0)
    with pytest.raises(ChatGPTDisconnected):
        await get_fresh_access_token(
            db_session, user_id, FakeClient(SIWCReauthRequired("invalid_grant")), KEY, min_valid_s=60
        )
    assert not await is_connected(db_session, user_id)


async def test_temporary_refresh_failure_keeps_the_connection(db_session):
    user_id = await connected(db_session, expires_in_s=0)
    with pytest.raises(SIWCError):
        await get_fresh_access_token(db_session, user_id, FakeClient(SIWCError("503")), KEY, min_valid_s=60)
    assert await is_connected(db_session, user_id)


async def test_delete_connection(db_session):
    user_id = await connected(db_session)
    await delete_connection(db_session, user_id)
    assert (
        await db_session.scalars(select(ChatGPTConnection).where(ChatGPTConnection.user_id == user_id))
    ).first() is None


async def test_concurrent_refresh_uses_the_same_rotated_token(engine):
    maker = make_sessionmaker(engine)
    async with maker() as session:
        user_id = await connected(session, expires_in_s=0)
        await session.commit()

    class SlowClient(FakeClient):
        async def refresh(self, refresh_token: str) -> TokenSet:
            await asyncio.sleep(0.05)
            return await super().refresh(refresh_token)

    client = SlowClient(tokens("at-2", "rt-2"))

    async def current_token() -> str:
        async with maker() as session:
            return await get_fresh_access_token(session, user_id, client, KEY, min_valid_s=60)

    try:
        assert await asyncio.gather(current_token(), current_token()) == ["at-2", "at-2"]
        assert client.refreshed == ["rt-1"]
    finally:
        async with maker() as session:
            await session.execute(delete(User).where(User.id == user_id))
            await session.commit()
