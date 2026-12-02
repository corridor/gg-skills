import hashlib

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ggskills.db.models import GatewayToken
from ggskills.gateway.tokens import (
    TokenRejected,
    Usage,
    add_upstream_error,
    add_usage,
    battle_usage,
    check_token,
    hash_token,
    issue_token,
    revoke_tokens,
    side_usage,
)
from tests.gateway.helpers import make_battle

pytestmark = pytest.mark.docker


async def test_issue_and_check_token(db_session):
    battle_id = await make_battle(db_session)
    plain = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=100)
    assert plain.startswith("ggb_")
    row = await check_token(db_session, plain)
    assert row.battle_id == battle_id
    assert row.side == "a"
    assert row.token_hash != plain
    assert row.token_hash == hashlib.sha256(plain.encode()).hexdigest()


async def test_unknown_and_expired_rejected(db_session):
    battle_id = await make_battle(db_session)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, "ggb_nope")
    assert exc.value.status == 401
    plain = await issue_token(db_session, battle_id, "a", ttl_s=-1, token_cap=100)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, plain)
    assert exc.value.status == 401


async def test_usage_accumulates_and_caps(db_session):
    battle_id = await make_battle(db_session)
    plain = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=100)
    row = await check_token(db_session, plain)
    await add_usage(db_session, row.token_hash, 60, 40)
    await add_upstream_error(db_session, row.token_hash)
    usage = await battle_usage(db_session, battle_id)
    assert (usage.input_tokens, usage.output_tokens, usage.upstream_errors) == (60, 40, 1)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, plain)
    assert exc.value.status == 429


async def test_tokens_per_side_keep_separate_usage(db_session):
    battle_id = await make_battle(db_session)
    a = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=100)
    b = await issue_token(db_session, battle_id, "b", ttl_s=60, token_cap=100)
    assert a != b
    await add_usage(db_session, hash_token(a), 100, 0)
    await add_usage(db_session, hash_token(b), 3, 4)
    await add_upstream_error(db_session, hash_token(b))

    assert await side_usage(db_session, battle_id, "a") == Usage(100, 0, 0)
    assert await side_usage(db_session, battle_id, "b") == Usage(3, 4, 1)
    assert await battle_usage(db_session, battle_id) == Usage(103, 4, 1)
    # a's cap is spent; b's is not
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, a)
    assert exc.value.status == 429
    assert (await check_token(db_session, b)).side == "b"

    await revoke_tokens(db_session, battle_id)
    rows = (await db_session.scalars(select(GatewayToken).where(GatewayToken.battle_id == battle_id))).all()
    assert sorted(r.side for r in rows) == ["a", "b"]
    assert all(r.revoked for r in rows)


async def test_side_usage_without_token_is_zero(db_session):
    battle_id = await make_battle(db_session)
    assert await side_usage(db_session, battle_id, "b") == Usage(0, 0, 0)


async def test_token_side_is_checked(db_session):
    battle_id = await make_battle(db_session)
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await issue_token(db_session, battle_id, "c", ttl_s=60, token_cap=100)  # ty: ignore[invalid-argument-type]


async def test_cache_reads_are_stored_apart_and_not_capped(db_session):
    battle_id = await make_battle(db_session)
    plain = await issue_token(db_session, battle_id, "a", ttl_s=60, token_cap=100)
    row = await check_token(db_session, plain)
    await add_usage(db_session, row.token_hash, 10, 5, 1_000_000)
    usage = await battle_usage(db_session, battle_id)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (10, 5, 1_000_000)
    await check_token(db_session, plain)  # cache reads do not count against the cap
