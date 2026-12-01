import hashlib

import pytest

from ggskills.gateway.tokens import (
    TokenRejected,
    add_upstream_error,
    add_usage,
    battle_usage,
    check_token,
    issue_token,
)
from tests.gateway.helpers import make_battle

pytestmark = pytest.mark.docker


async def test_issue_and_check_token(db_session):
    battle_id = await make_battle(db_session)
    plain = await issue_token(db_session, battle_id, ttl_s=60, token_cap=100)
    assert plain.startswith("ggb_")
    row = await check_token(db_session, plain)
    assert row.battle_id == battle_id
    assert row.token_hash != plain
    assert row.token_hash == hashlib.sha256(plain.encode()).hexdigest()


async def test_unknown_and_expired_rejected(db_session):
    battle_id = await make_battle(db_session)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, "ggb_nope")
    assert exc.value.status == 401
    plain = await issue_token(db_session, battle_id, ttl_s=-1, token_cap=100)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, plain)
    assert exc.value.status == 401


async def test_usage_accumulates_and_caps(db_session):
    battle_id = await make_battle(db_session)
    plain = await issue_token(db_session, battle_id, ttl_s=60, token_cap=100)
    row = await check_token(db_session, plain)
    await add_usage(db_session, row.token_hash, 60, 40)
    await add_upstream_error(db_session, row.token_hash)
    usage = await battle_usage(db_session, battle_id)
    assert (usage.input_tokens, usage.output_tokens, usage.upstream_errors) == (60, 40, 1)
    with pytest.raises(TokenRejected) as exc:
        await check_token(db_session, plain)
    assert exc.value.status == 429
