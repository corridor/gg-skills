"""Follow-up turns: sandboxes kept between turns, resumed sessions, the registry and its reaper."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from ggskills.chats.runner import SandboxRegistry, run_first_turn, run_followup
from ggskills.db.models import Chat
from tests.chats.test_runner import FakeProvider, Script, deps_for, ev, gateway, load, side_lines

pytestmark = pytest.mark.docker

MESSAGE = "Add a footer"


def turn_two_lines(text: str = "Footer added.") -> list[str]:
    return [ev("text", text=text), ev("tool_call", tool="Edit", summary="index.html"), ev("done", duration_ms=5)]


async def first_turn(maker, seed, tmp_path, *, skill_side: str = "b", registry: bool = True, scripts=None):
    chat_id = await seed(skill_side=skill_side)
    provider = FakeProvider(
        scripts
        or [
            Script(side_lines("sess-a", skill=skill_side == "a")),
            Script(side_lines("sess-b", skill=skill_side == "b")),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)
    if registry:
        deps.registry = SandboxRegistry(maker)
    await run_first_turn(chat_id, deps)
    return chat_id, provider, deps


async def accept_followup(maker, chat_id: uuid.UUID) -> None:
    """What the API does when it accepts a follow-up."""
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == chat_id).values(status="running", turn=Chat.turn + 1))
        await s.commit()


async def test_first_turn_ready_keeps_sandboxes_in_registry(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.sandboxes_closed_at is None
    assert deps.registry.get(chat_id) == tuple(provider.created)
    assert [box.closed for box in provider.created] == [False, False]


async def test_first_turn_not_ready_closes_and_marks_closed(maker, seed, tmp_path):
    scripts = [Script(side_lines("sess-a")), Script(side_lines("sess-b", skill=True), exit_code=1)]
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path, scripts=scripts)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.sandboxes_closed_at is not None
    assert deps.registry.get(chat_id) is None
    assert [box.closed for box in provider.created] == [True, True]


async def test_first_turn_ready_without_registry_closes(maker, seed, tmp_path):
    chat_id, provider, _ = await first_turn(maker, seed, tmp_path, registry=False)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.sandboxes_closed_at is not None
    assert [box.closed for box in provider.created] == [True, True]


async def test_followup_appends_turn_two_events(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    box_a, box_b = provider.created
    box_a.script = Script(turn_two_lines("A footer."))
    box_b.script = Script(turn_two_lines("B footer."))
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    chat, events, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.turn == 2
    turn_two = [e for e in events if e.turn == 2]
    assert {e.side for e in turn_two} == {"a", "b"}
    assert [e.kind for e in turn_two if e.side == "a"] == ["text", "tool_call", "done"]
    # each side resumes its own session with the message
    assert box_a.exec_calls[1][0] == ["fake-cli", "--resume", "sess-a", "--model", "fake-1", "--", MESSAGE]
    assert box_b.exec_calls[1][0] == ["fake-cli", "--resume", "sess-b", "--model", "fake-1", "--", MESSAGE]
    # the sandboxes stay for the next turn
    assert deps.registry.get(chat_id) == (box_a, box_b)
    assert [box.closed for box in provider.created] == [False, False]


async def test_use_mode_keeps_one_sandbox_and_follows_up_on_it(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a", mode="use")
    provider = FakeProvider([Script(side_lines("sess-a", skill=True))])
    deps = deps_for(maker, provider, tmp_path)
    deps.registry = SandboxRegistry(maker)
    await run_first_turn(chat_id, deps)
    (box,) = provider.created
    assert deps.registry.get(chat_id) == (box,)
    assert not box.closed

    box.script = Script(turn_two_lines())
    await accept_followup(maker, chat_id)
    await run_followup(chat_id, MESSAGE, deps)

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "ready"
    assert {e.side for e in events if e.turn == 2} == {"a"}
    assert box.exec_calls[1][0] == ["fake-cli", "--resume", "sess-a", "--model", "fake-1", "--", MESSAGE]
    assert {t.side for t in tokens} == {"a"}
    assert deps.registry.get(chat_id) == (box,)

    await deps.registry.close(chat_id)
    assert box.closed


async def test_followup_issues_fresh_tokens_per_side_and_revokes_them(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    box_a, box_b = provider.created
    first_tokens = {box_a.exec_calls[0][1]["FAKE_API_KEY"], box_b.exec_calls[0][1]["FAKE_API_KEY"]}
    box_a.script = Script(turn_two_lines())
    box_b.script = Script(turn_two_lines())
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    second_tokens = {box_a.exec_calls[1][1]["FAKE_API_KEY"], box_b.exec_calls[1][1]["FAKE_API_KEY"]}
    assert len(second_tokens) == 2
    assert not first_tokens & second_tokens
    _, _, tokens = await load(maker, chat_id)
    assert len(tokens) == 4
    assert all(t.revoked for t in tokens)


async def test_followup_without_sandboxes_returns_to_ready_closed(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    deps.registry = SandboxRegistry(maker)  # e.g. after a worker restart
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    chat, events, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.failure is None
    assert chat.sandboxes_closed_at is not None
    assert not [e for e in events if e.turn == 2]
    assert [len(box.exec_calls) for box in provider.created] == [1, 1]


async def test_followup_side_failure_is_auto_and_closes(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path, skill_side="b")
    box_a, box_b = provider.created
    box_a.script = Script(turn_two_lines())
    box_b.script = Script(turn_two_lines(), exit_code=1)  # the skill side crashes on turn 2
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.result == "baseline"
    assert chat.counted is True
    assert chat.failure == {"side": "b", "reason": "crashed"}
    assert chat.sandboxes_closed_at is not None
    assert deps.registry.get(chat_id) is None
    assert [box.closed for box in provider.created] == [True, True]


async def test_followup_ignores_upstream_errors_from_earlier_turns(maker, seed, tmp_path):
    scripts = [
        Script(side_lines("sess-a"), on_exec=gateway(maker, upstream_errors=1)),  # a provider blip, but a finished
        Script(side_lines("sess-b", skill=True)),
    ]
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path, scripts=scripts)
    box_a, box_b = provider.created
    box_a.script = Script(turn_two_lines(), exit_code=1)  # a genuinely crashes on turn 2
    box_b.script = Script(turn_two_lines())
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"  # not void: turn 1's upstream error doesn't explain turn 2's crash
    assert chat.failure == {"side": "a", "reason": "crashed"}


async def test_final_update_never_overwrites_a_changed_chat(maker, seed, tmp_path):
    chat_id = await seed(skill_side="b")

    async def voided_meanwhile(env) -> None:
        async with maker() as s:
            await s.execute(update(Chat).where(Chat.id == chat_id).values(status="void"))
            await s.commit()

    provider = FakeProvider([Script(side_lines("sess-a"), on_exec=voided_meanwhile), Script(side_lines("sess-b"))])
    deps = deps_for(maker, provider, tmp_path)
    deps.registry = SandboxRegistry(maker)

    await run_first_turn(chat_id, deps)

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.finished_at is None
    # the outcome wasn't saved, so the sandboxes aren't kept for follow-ups
    assert deps.registry.get(chat_id) is None
    assert [box.closed for box in provider.created] == [True, True]


async def set_times(maker, chat_id, **values) -> None:
    async with maker() as s:
        await s.execute(update(Chat).where(Chat.id == chat_id).values(**values))
        await s.commit()


async def test_reaper_closes_idle_ready_chat_without_voiding(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    now = datetime.now(UTC)
    await set_times(maker, chat_id, last_activity_at=now - timedelta(minutes=16))

    closed = await deps.registry.reap(now, idle_s=900, max_s=3600)

    assert closed == [chat_id]
    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"  # still votable
    assert chat.failure is None
    assert chat.sandboxes_closed_at is not None
    assert deps.registry.get(chat_id) is None
    assert [box.closed for box in provider.created] == [True, True]


async def test_reaper_closes_chat_older_than_max(maker, seed, tmp_path):
    chat_id, _, deps = await first_turn(maker, seed, tmp_path)
    now = datetime.now(UTC)
    await set_times(maker, chat_id, started_at=now - timedelta(minutes=61), last_activity_at=now)

    assert await deps.registry.reap(now, idle_s=900, max_s=3600) == [chat_id]


async def test_reaper_keeps_active_and_running_chats(maker, seed, tmp_path):
    active_id, _, deps = await first_turn(maker, seed, tmp_path)
    running_id, _, other = await first_turn(maker, seed, tmp_path)
    deps.registry.put(running_id, *other.registry.get(running_id))
    now = datetime.now(UTC)
    await set_times(maker, active_id, last_activity_at=now - timedelta(minutes=5))
    await set_times(maker, running_id, status="running", last_activity_at=now - timedelta(hours=2))

    assert await deps.registry.reap(now, idle_s=900, max_s=3600) == []
    assert deps.registry.get(active_id) is not None
    assert deps.registry.get(running_id) is not None


async def test_registry_close_shuts_down_and_marks_closed(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)

    await deps.registry.close(chat_id)
    await deps.registry.close(chat_id)  # idempotent

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.sandboxes_closed_at is not None
    assert [box.close_calls for box in provider.created] == [1, 1]


async def test_followup_may_run_until_the_chat_time_limit(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    box_a, box_b = provider.created
    box_a.script = Script(turn_two_lines())
    box_b.script = Script(turn_two_lines())
    # 50 minutes in: the follow-up gets the remaining 10, not a fixed per-turn limit
    await set_times(maker, chat_id, started_at=datetime.now(UTC) - timedelta(minutes=50))
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    for box in (box_a, box_b):
        assert 590 < box.exec_calls[1][3] <= 600


async def test_followup_after_the_chat_time_limit_does_not_run(maker, seed, tmp_path):
    chat_id, provider, deps = await first_turn(maker, seed, tmp_path)
    await set_times(maker, chat_id, started_at=datetime.now(UTC) - timedelta(minutes=61))
    await accept_followup(maker, chat_id)

    await run_followup(chat_id, MESSAGE, deps)

    chat, events, _ = await load(maker, chat_id)
    assert chat.status == "ready"  # still votable, nobody is blamed
    assert chat.failure is None
    assert chat.sandboxes_closed_at is not None
    assert not [e for e in events if e.turn == 2]
    assert all(len(box.exec_calls) == 1 for box in provider.created)
