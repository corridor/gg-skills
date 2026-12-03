import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.db.models import GatewayToken

TOKEN_PREFIX = "ggb_"

TokenSide = Literal["a", "b"]


class TokenRejected(Exception):
    def __init__(self, status: int, reason: str = "") -> None:
        super().__init__(reason or str(status))
        self.status = status


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    upstream_errors: int
    cache_read_tokens: int = 0
    plan_limited: bool = False
    skill_loaded: bool = False
    budget_limited: bool = False


def hash_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


async def issue_token(
    session: AsyncSession, battle_id: uuid.UUID, side: TokenSide, *, ttl_s: int, token_cap: int
) -> str:
    """A token for one side of a battle, with its own cap."""
    plaintext = TOKEN_PREFIX + secrets.token_urlsafe(32)
    session.add(
        GatewayToken(
            token_hash=hash_token(plaintext),
            battle_id=battle_id,
            side=side,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_s),
            token_cap=token_cap,
        )
    )
    await session.flush()
    return plaintext


async def revoke_tokens(session: AsyncSession, battle_id: uuid.UUID) -> None:
    await session.execute(update(GatewayToken).where(GatewayToken.battle_id == battle_id).values(revoked=True))
    await session.flush()


async def check_token(session: AsyncSession, plaintext: str) -> GatewayToken:
    row = await session.get(GatewayToken, hash_token(plaintext), populate_existing=True)
    if row is None or row.revoked or row.expires_at <= datetime.now(UTC):
        raise TokenRejected(401, "invalid token")
    if row.input_tokens + row.output_tokens >= row.token_cap:
        raise TokenRejected(429, "token budget exhausted")
    return row


async def add_usage(
    session: AsyncSession, token_hash: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0
) -> None:
    await session.execute(
        update(GatewayToken)
        .where(GatewayToken.token_hash == token_hash)
        .values(
            input_tokens=GatewayToken.input_tokens + input_tokens,
            output_tokens=GatewayToken.output_tokens + output_tokens,
            cache_read_tokens=GatewayToken.cache_read_tokens + cache_read_tokens,
        )
    )
    await session.flush()


async def add_upstream_error(session: AsyncSession, token_hash: str) -> None:
    await session.execute(
        update(GatewayToken)
        .where(GatewayToken.token_hash == token_hash)
        .values(upstream_errors=GatewayToken.upstream_errors + 1)
    )
    await session.flush()


async def mark_plan_limited(session: AsyncSession, token_hash: str) -> None:
    await session.execute(update(GatewayToken).where(GatewayToken.token_hash == token_hash).values(plan_limited=True))


async def mark_budget_limited(session: AsyncSession, token_hash: str) -> None:
    await session.execute(update(GatewayToken).where(GatewayToken.token_hash == token_hash).values(budget_limited=True))


async def mark_skill_loaded(session: AsyncSession, token_hash: str) -> None:
    await session.execute(update(GatewayToken).where(GatewayToken.token_hash == token_hash).values(skill_loaded=True))


async def _usage(session: AsyncSession, *where: ColumnElement[bool]) -> Usage:
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(GatewayToken.input_tokens), 0),
                func.coalesce(func.sum(GatewayToken.output_tokens), 0),
                func.coalesce(func.sum(GatewayToken.upstream_errors), 0),
                func.coalesce(func.sum(GatewayToken.cache_read_tokens), 0),
                func.coalesce(func.bool_or(GatewayToken.plan_limited), False),
                func.coalesce(func.bool_or(GatewayToken.skill_loaded), False),
                func.coalesce(func.bool_or(GatewayToken.budget_limited), False),
            ).where(*where)
        )
    ).one()
    return Usage(int(row[0]), int(row[1]), int(row[2]), int(row[3]), row[4], row[5], row[6])


async def battle_usage(session: AsyncSession, battle_id: uuid.UUID) -> Usage:
    """Usage summed over all of the battle's tokens (both sides)."""
    return await _usage(session, GatewayToken.battle_id == battle_id)


async def side_usage(session: AsyncSession, battle_id: uuid.UUID, side: TokenSide) -> Usage:
    return await _usage(session, GatewayToken.battle_id == battle_id, GatewayToken.side == side)
