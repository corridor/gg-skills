"""Encrypted connection storage with transaction-scoped refresh serialization."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import ChatGPTConnection
from ggskills.siwc.crypto import TokenDecryptError, decrypt, encrypt
from ggskills.siwc.oauth import SIWCReauthRequired, TokenSet


class ChatGPTDisconnected(Exception):
    pass


class RefreshClient(Protocol):
    async def refresh(self, refresh_token: str) -> TokenSet: ...


async def is_connected(session: AsyncSession, user_id: uuid.UUID, *, client_id: str | None = None) -> bool:
    query = select(ChatGPTConnection.user_id).where(ChatGPTConnection.user_id == user_id)
    if client_id is not None:
        query = query.where(ChatGPTConnection.client_id == client_id)
    return await session.scalar(query) is not None


async def save_connection(
    session: AsyncSession, user_id: uuid.UUID, tokens: TokenSet, *, client_id: str, key: str
) -> None:
    if tokens.account_id is None or tokens.id_token is None:
        raise ValueError("a new ChatGPT connection requires an authenticated identity")
    values = {
        "client_id": client_id,
        "account_id": tokens.account_id,
        "access_token_enc": encrypt(key, tokens.access_token),
        "refresh_token_enc": encrypt(key, tokens.refresh_token),
        "id_token_enc": encrypt(key, tokens.id_token),
        "scopes": tokens.scopes,
        "expires_at": tokens.expires_at,
        "earliest_refresh_at": tokens.earliest_refresh_at,
    }
    await session.execute(
        insert(ChatGPTConnection)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=[ChatGPTConnection.user_id], set_={**values, "updated_at": func.now()})
    )


async def delete_connection(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(delete(ChatGPTConnection).where(ChatGPTConnection.user_id == user_id))


async def get_fresh_access_token(
    session: AsyncSession,
    user_id: uuid.UUID,
    client: RefreshClient,
    key: str,
    *,
    min_valid_s: int,
    client_id: str | None = None,
) -> str:
    """Use a dedicated session. Commit rotations and terminal deletions before releasing the lock."""
    row = await session.get(ChatGPTConnection, user_id, with_for_update=True, populate_existing=True)
    if row is None or (client_id is not None and row.client_id != client_id):
        raise ChatGPTDisconnected()
    now = datetime.now(UTC)
    try:
        enough_time = row.expires_at > now + timedelta(seconds=min_valid_s)
        refresh_too_early = row.earliest_refresh_at is not None and now < row.earliest_refresh_at
        if enough_time or (row.expires_at > now and refresh_too_early):
            return decrypt(key, row.access_token_enc)

        tokens = await client.refresh(decrypt(key, row.refresh_token_enc))
        if tokens.account_id is not None and tokens.account_id != row.account_id:
            raise SIWCReauthRequired("ChatGPT account changed during refresh")
    except SIWCReauthRequired:
        await session.delete(row)
        await session.commit()
        raise ChatGPTDisconnected() from None
    except TokenDecryptError:
        raise ChatGPTDisconnected() from None

    row.access_token_enc = encrypt(key, tokens.access_token)
    row.refresh_token_enc = encrypt(key, tokens.refresh_token)
    row.expires_at = tokens.expires_at
    row.earliest_refresh_at = tokens.earliest_refresh_at
    if tokens.id_token is not None:
        row.id_token_enc = encrypt(key, tokens.id_token)
    if tokens.scopes:
        row.scopes = tokens.scopes
    await session.commit()
    return tokens.access_token
