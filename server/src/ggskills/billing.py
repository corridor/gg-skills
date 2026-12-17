"""What chats cost: model prices, spend over a window, and each visitor's daily budget."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import SupportsInt

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ggskills.config import Settings
from ggskills.db.models import Chat, FinderCall, GatewayToken, User

log = logging.getLogger(__name__)

# USD per million (input, output) tokens
PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
    # Use the standard rate for the spend ceiling, including during introductory discounts.
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}
CACHE_READ_FACTOR = 0.1
CACHE_READ_FACTORS = dict.fromkeys(("gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"), 0.05)

_WARNED: set[str] = set()


def prices(settings: Settings | None) -> dict[str, tuple[float, float]]:
    return {**PRICES_USD_PER_MTOK, **(settings.codex_prices | settings.gemini_prices if settings else {})}


def price(model_id: str, table: dict[str, tuple[float, float]]) -> tuple[float, float]:
    if model_id in table:
        return table[model_id]
    if model_id not in _WARNED:
        _WARNED.add(model_id)
        log.warning("no price for model %r; counting its spend at the highest known rate", model_id)
    return max(p[0] for p in table.values()), max(p[1] for p in table.values())


@dataclass
class Spend:
    input_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: Spend) -> None:
        self.input_tokens += other.input_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd


def midnight_utc(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)).replace(hour=0, minute=0, second=0, microsecond=0)


def month_start_utc(now: datetime | None = None) -> datetime:
    return midnight_utc(now).replace(day=1)


async def spend_by_model(
    session: AsyncSession,
    settings: Settings | None,
    *,
    since: datetime | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Spend]:
    """Model spend of Corridor-billed chats (created since `since`, by `user_id`), from the gateway's metered tokens.

    Chats billed to a visitor's own ChatGPT plan cost Corridor nothing and aren't counted."""
    query = (
        select(
            Chat.model_id,
            func.coalesce(func.sum(GatewayToken.input_tokens), 0),
            func.coalesce(func.sum(GatewayToken.cache_read_tokens), 0),
            func.coalesce(func.sum(GatewayToken.output_tokens), 0),
        )
        .join(GatewayToken, GatewayToken.chat_id == Chat.id)
        .where(Chat.billing == "corridor")
        .group_by(Chat.model_id)
    )
    if since is not None:
        query = query.where(Chat.created_at >= since)
    if user_id is not None:
        query = query.where(Chat.user_id == user_id)
    table = prices(settings)
    return {
        model_id: _priced(model_id, tokens_in, cache_read, tokens_out, table)
        for model_id, tokens_in, cache_read, tokens_out in (await session.execute(query)).all()
    }


def _priced(
    model_id: str, tokens_in: SupportsInt, cache_read: SupportsInt, tokens_out: SupportsInt, table: dict
) -> Spend:
    tokens_in, cache_read, tokens_out = int(tokens_in), int(cache_read), int(tokens_out)  # sums come back Decimal
    in_price, out_price = price(model_id, table)
    cache_price = in_price * CACHE_READ_FACTORS.get(model_id, CACHE_READ_FACTOR)
    cost = (tokens_in * in_price + cache_read * cache_price + tokens_out * out_price) / 1e6
    return Spend(tokens_in, cache_read, tokens_out, cost)


@dataclass
class UserSpend:
    # their GitHub login, or the name they chose
    name: str
    chats: int
    spend: Spend


async def spend_by_user(
    session: AsyncSession, settings: Settings | None, *, since: datetime | None = None, limit: int = 10
) -> list[UserSpend]:
    """The visitors whose Corridor-billed chats cost the most since `since`, most first."""
    shown_as = func.coalesce(User.login, User.name, "No name")
    query = (
        select(
            Chat.user_id,
            shown_as,
            Chat.model_id,
            func.count(func.distinct(Chat.id)),
            func.coalesce(func.sum(GatewayToken.input_tokens), 0),
            func.coalesce(func.sum(GatewayToken.cache_read_tokens), 0),
            func.coalesce(func.sum(GatewayToken.output_tokens), 0),
        )
        .join(GatewayToken, GatewayToken.chat_id == Chat.id)
        .join(User, User.id == Chat.user_id)
        .where(Chat.billing == "corridor")
        .group_by(Chat.user_id, shown_as, Chat.model_id)
    )
    if since is not None:
        query = query.where(Chat.created_at >= since)
    table = prices(settings)
    by_user: dict[uuid.UUID, UserSpend] = {}
    for user_id, name, model_id, chats, tokens_in, cache_read, tokens_out in (await session.execute(query)).all():
        row = by_user.setdefault(user_id, UserSpend(name, 0, Spend()))
        row.chats += int(chats)  # a chat runs one model, so its count isn't split across rows
        row.spend.add(_priced(model_id, tokens_in, cache_read, tokens_out, table))
    return sorted(by_user.values(), key=lambda u: -u.spend.cost_usd)[:limit]


def total(by_model: dict[str, Spend]) -> Spend:
    sum_ = Spend()
    for spend in by_model.values():
        sum_.add(spend)
    return sum_


async def spend_today_usd(
    session: AsyncSession, settings: Settings | None = None, *, user_id: uuid.UUID | None = None
) -> float:
    return total(await spend_by_model(session, settings, since=midnight_utc(), user_id=user_id)).cost_usd


def unlimited(user: User) -> bool:
    """Admins (Corridor staff) have no per-visitor limits."""
    return user.is_admin


async def over_budget(session: AsyncSession, settings: Settings, user: User) -> bool:
    """Whether a visitor has used up today's budget; admins never have."""
    if unlimited(user):
        return False
    return await spend_today_usd(session, settings, user_id=user.id) >= settings.user_daily_budget_usd


async def usage_fraction(session: AsyncSession, settings: Settings, user: User) -> float:
    """Today's share of the visitor's budget, 0 to 1."""
    spent = await spend_today_usd(session, settings, user_id=user.id)
    return min(1.0, spent / settings.user_daily_budget_usd) if settings.user_daily_budget_usd > 0 else 1.0


def resets_at(now: datetime | None = None) -> datetime:
    return midnight_utc(now) + timedelta(days=1)


async def finder_spend(session: AsyncSession, settings: Settings | None, *, since: datetime | None = None) -> Spend:
    """What the skill finder's model calls cost Corridor since `since`."""
    query = select(
        FinderCall.model,
        func.coalesce(func.sum(FinderCall.input_tokens), 0),
        func.coalesce(func.sum(FinderCall.cache_read_tokens), 0),
        func.coalesce(func.sum(FinderCall.output_tokens), 0),
    ).group_by(FinderCall.model)
    if since is not None:
        query = query.where(FinderCall.created_at >= since)
    table = prices(settings)
    out = Spend()
    for model, tokens_in, cache_read, tokens_out in (await session.execute(query)).all():
        if model:  # a plain-search fallback asked no model
            out.add(_priced(model, tokens_in, cache_read, tokens_out, table))
    return out
