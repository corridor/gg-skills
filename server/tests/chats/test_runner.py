import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import event, select

from ggskills.chats import runner
from ggskills.chats.files import LocalFileStore
from ggskills.chats.runner import RunnerDeps, run_first_turn
from ggskills.config import Settings
from ggskills.db.models import Chat, ChatEvent, ChatFile, GatewayToken
from ggskills.gateway.tokens import add_upstream_error, add_usage, hash_token
from ggskills.harness.events import Event
from ggskills.sandbox.base import SandboxError, SandboxTimeout
from tests.chats.conftest import SKILL, SKILL_FILES, TASK

pytestmark = pytest.mark.docker


def ev(kind: str, *, hidden: bool = False, **payload: Any) -> str:
    return json.dumps({"kind": kind, "payload": payload, "hidden": hidden})


def side_lines(session_id: str, *, skill: bool = False, text: str = "Working on it.") -> list[str]:
    lines = [ev("init", session_id=session_id, version="9.9.9")]
    if skill:
        lines.append(ev("skill_loaded", hidden=True, skill=SKILL))
    return [
        *lines,
        "not json",
        ev("text", text=text),
        ev("tool_call", tool="Write", summary="index.html"),
        ev("tool_result", is_error=False),
        ev("done", duration_ms=12),
    ]


class FakeHarness:
    id = "fake"
    label = "Fake"
    models = {"Fake 1": "fake-1"}

    def skill_dir(self, skill_name: str) -> str:
        return f"/home/agent/.fake/skills/{skill_name}"

    def first_prompt(self, task: str, skill_name: str | None) -> str:
        return task

    def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]:
        prompt = f"/{skill_name} {task}" if skill_name else task
        return ["fake-cli", "--model", model_id, "--", prompt]

    def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]:
        return ["fake-cli", "--resume", session_id, "--model", model_id, "--", message]

    def env(self, gateway_url: str, token: str) -> dict[str, str]:
        return {"FAKE_BASE_URL": gateway_url, "FAKE_API_KEY": token}

    def parse_line(self, line: str, skill_name: str | None) -> list[Event]:
        if line == "boom":
            raise RuntimeError("parser exploded")
        try:
            obj = json.loads(line)
        except ValueError:
            return []
        return [Event(obj["kind"], obj["payload"], obj["hidden"])]


@dataclass
class Script:
    lines: list[str] = field(default_factory=list)
    exit_code: int = 0
    raises: Exception | None = None
    files: dict[str, bytes] = field(default_factory=dict)
    # runs inside exec, like the CLI calling the gateway; receives the env the runner passed
    on_exec: Callable[[Mapping[str, str]], Awaitable[None]] | None = None
    write_raises: Exception | None = None
    collect_raises: Exception | None = None
    on_close: Callable[[], Awaitable[None]] | None = None
    close_hangs: bool = False


def gateway(maker, *, input_tokens: int = 0, output_tokens: int = 0, upstream_errors: int = 0):
    """An on_exec hook that records usage on the token this side was given, as the gateway would."""

    async def hook(env: Mapping[str, str]) -> None:
        token_hash = hash_token(env["FAKE_API_KEY"])
        async with maker() as s:
            if input_tokens or output_tokens:
                await add_usage(s, token_hash, input_tokens, output_tokens)
            for _ in range(upstream_errors):
                await add_upstream_error(s, token_hash)
            await s.commit()

    return hook


class FakeSandbox:
    def __init__(self, name: str, script: Script) -> None:
        self.id = name
        self.script = script
        self.last_exit_code: int | None = None
        self.last_stderr = ""
        self.written: dict[str, bytes] = {}
        self.write_calls = 0
        self.exec_calls: list[tuple[list[str], dict[str, str], str, float]] = []
        self.collected_roots: list[str] = []
        self.close_calls = 0
        self.closed = False

    async def write_files(self, files: Mapping[str, bytes]) -> None:
        self.write_calls += 1
        if self.script.write_raises is not None:
            raise self.script.write_raises
        self.written.update(files)

    async def exec_lines(
        self, argv: Sequence[str], *, env: Mapping[str, str], cwd: str, timeout_s: float
    ) -> AsyncIterator[str]:
        self.exec_calls.append((list(argv), dict(env), cwd, timeout_s))
        self.last_exit_code = None
        if self.script.on_exec is not None:
            await self.script.on_exec(env)
        for line in self.script.lines:
            yield line
        if self.script.raises is not None:
            raise self.script.raises
        self.last_exit_code = self.script.exit_code
        if self.script.exit_code != 0:
            self.last_stderr = "fake-cli: something went wrong"

    async def collect_files(
        self,
        root: str,
        *,
        max_files: int = 50,
        max_file_bytes: int = 5_000_000,
        max_total_bytes: int = 20_000_000,
    ) -> dict[str, bytes]:
        self.collected_roots.append(root)
        if self.script.collect_raises is not None:
            raise self.script.collect_raises
        return dict(self.script.files)

    async def close(self) -> None:
        self.close_calls += 1
        if self.script.on_close is not None:
            await self.script.on_close()
        if self.script.close_hangs:
            await asyncio.Event().wait()
        self.closed = True


class FakeProvider:
    """Hands out sandboxes in creation order: the first create() is side a, the second side b."""

    def __init__(self, items: list[Script | Exception]) -> None:
        self.items = list(items)
        self.created: list[FakeSandbox] = []

    async def create(self) -> FakeSandbox:
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        box = FakeSandbox(f"fake-{len(self.created)}", item)
        self.created.append(box)
        return box


def settings(**overrides: Any) -> Settings:
    return Settings(database_url="x", secret_key="s", **overrides)


def deps_for(maker, provider: FakeProvider, tmp_path, **overrides: Any) -> RunnerDeps:
    return RunnerDeps(
        sessionmaker=maker,
        provider=provider,
        harnesses={"fake": FakeHarness()},
        files=LocalFileStore(tmp_path),
        settings=settings(**overrides),
    )


async def load(maker, chat_id: uuid.UUID) -> tuple[Chat, list[ChatEvent], list[GatewayToken]]:
    async with maker() as s:
        chat = await s.get(Chat, chat_id)
        assert chat is not None
        events = (await s.scalars(select(ChatEvent).where(ChatEvent.chat_id == chat_id).order_by(ChatEvent.id))).all()
        tokens = (await s.scalars(select(GatewayToken).where(GatewayToken.chat_id == chat_id))).all()
        return chat, list(events), list(tokens)


async def test_happy_path_ready(maker, seed, tmp_path):
    chat_id = await seed(skill_side="b")
    provider = FakeProvider([Script(side_lines("sess-a")), Script(side_lines("sess-b", skill=True))])
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(chat_id, deps)

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.result is None and chat.result_source is None and chat.counted is False
    assert chat.failure is None
    async with maker() as s:  # stored as SQL NULL, not a JSON null
        assert await s.scalar(select(Chat.id).where(Chat.id == chat_id, Chat.failure.is_(None))) == chat_id
    assert chat.skill_loaded is True
    assert chat.name_leaked is False
    assert chat.sessions == {"a": "sess-a", "b": "sess-b"}
    assert chat.harness_versions == {"a": "9.9.9", "b": "9.9.9"}
    assert chat.finished_at is not None and chat.last_activity_at is not None

    # events stored for both sides, turn 1, in arrival order
    by_side = {side: [e for e in events if e.side == side] for side in ("a", "b")}
    assert [e.kind for e in by_side["a"]] == ["init", "text", "tool_call", "tool_result", "done"]
    assert [e.kind for e in by_side["b"]] == ["init", "skill_loaded", "text", "tool_call", "tool_result", "done"]
    assert {e.turn for e in events} == {1}
    assert [e.hidden_before_vote for e in by_side["b"]] == [False, True, False, False, False, False]

    # skill files only on the skill side (b), under the harness's skill dir
    box_a, box_b = provider.created
    assert box_a.write_calls == 0 and box_a.written == {}
    assert box_b.written == {f"/home/agent/.fake/skills/{SKILL}/{p}": c for p, c in SKILL_FILES.items()}

    # the skill side is told to use the skill; both run in /workspace with the same limits
    harness = FakeHarness()
    ((argv_a, env_a, cwd_a, timeout_a),) = box_a.exec_calls
    ((argv_b, env_b, cwd_b, timeout_b),) = box_b.exec_calls
    assert argv_a == harness.first_turn_argv(TASK, None, "fake-1")
    assert argv_b == harness.first_turn_argv(TASK, SKILL, "fake-1")
    assert cwd_a == cwd_b == "/workspace"
    # no per-turn limit: the turn may run until the chat reaches chat_max_s since it started
    assert 3590 < timeout_a <= 3600 and 3590 < timeout_b <= 3600
    assert env_a["FAKE_BASE_URL"] == env_b["FAKE_BASE_URL"] == deps.settings.gateway_internal_url

    # each side gets its own token with the per-side cap; all are revoked at the end
    assert env_a["FAKE_API_KEY"] != env_b["FAKE_API_KEY"]
    by_token_side = {t.side: t for t in tokens}
    assert len(tokens) == 2 and sorted(by_token_side) == ["a", "b"]
    for side, env in (("a", env_a), ("b", env_b)):
        assert by_token_side[side].token_hash == hash_token(env["FAKE_API_KEY"])
        assert by_token_side[side].token_cap == deps.settings.per_side_token_cap
        assert by_token_side[side].revoked is True

    assert box_a.closed and box_b.closed


async def test_use_mode_runs_one_side_with_the_skill(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a", mode="use")
    page = b"<h1>hi</h1>"
    provider = FakeProvider([Script(side_lines("sess-a", skill=True), files={"index.html": page})])
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(chat_id, deps)

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.result is None and chat.counted is False
    assert chat.failure is None
    assert chat.skill_loaded is True
    assert chat.name_leaked is None  # nothing is masked, so nothing can leak
    assert chat.sessions == {"a": "sess-a"}
    assert {e.side for e in events} == {"a"}

    # one sandbox, with the skill installed and the CLI told to use it
    (box,) = provider.created
    assert box.written == {f"/home/agent/.fake/skills/{SKILL}/{p}": c for p, c in SKILL_FILES.items()}
    ((argv, env, _, _),) = box.exec_calls
    assert argv == FakeHarness().first_turn_argv(TASK, SKILL, "fake-1")
    assert [t.side for t in tokens] == ["a"] and tokens[0].revoked is True
    assert tokens[0].token_hash == hash_token(env["FAKE_API_KEY"])
    assert await deps.files.get(f"{chat_id}/a/index.html") == page
    assert box.closed


async def test_use_mode_failure_voids_with_the_reason(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a", mode="use")
    timed_out = Script([ev("init", session_id="sess-a", version="9.9.9")], raises=SandboxTimeout("timed out"))
    provider = FakeProvider([timed_out])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.result is None and chat.counted is False
    assert chat.failure == {"side": "a", "reason": "timeout"}
    assert len(provider.created) == 1 and provider.created[0].closed


async def test_events_are_inserted_under_the_chat_row_lock(maker, seed, tmp_path, engine):
    """Both sides write events at once. Each transaction must lock the chat row before its INSERT draws ids,
    so a chat's event ids become visible in id order and the API's stream cursor (Last-Event-ID) never
    skips an event that commits late with a lower id."""
    locked: dict[int, bool] = {}
    unlocked_inserts: list[str] = []

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE chats"):
            locked[id(conn)] = True
        elif statement.startswith("INSERT INTO chat_events") and not locked.get(id(conn)):
            unlocked_inserts.append(statement)

    def on_end(conn):
        locked.pop(id(conn), None)

    chat_id = await seed(skill_side="a")
    provider = FakeProvider([Script(side_lines("sess-a", skill=True)), Script(side_lines("sess-b"))])
    listeners = [("before_cursor_execute", on_execute), ("commit", on_end), ("rollback", on_end)]
    for name, fn in listeners:
        event.listen(engine.sync_engine, name, fn)
    try:
        await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))
    finally:
        for name, fn in listeners:
            event.remove(engine.sync_engine, name, fn)

    _, events, _ = await load(maker, chat_id)
    assert len(events) == 11
    assert unlocked_inserts == []


async def test_skill_side_timeout_is_auto_loss(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    timed_out = Script(
        [ev("init", session_id="sess-a", version="9.9.9"), ev("skill_loaded", hidden=True, skill=SKILL)],
        raises=SandboxTimeout("command timed out after 42s"),
    )
    provider = FakeProvider([timed_out, Script(side_lines("sess-b"))])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.result == "baseline"
    assert chat.result_source == "auto"
    assert chat.skill_loaded is True
    assert chat.counted is True
    assert chat.failure == {"side": "a", "reason": "timeout"}
    assert chat.sessions == {"a": "sess-a", "b": "sess-b"}
    assert [e.kind for e in events if e.side == "a"] == ["init", "skill_loaded"]
    assert all(t.revoked for t in tokens)
    assert all(box.closed for box in provider.created)


async def test_sandbox_create_error_voids(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    provider = FakeProvider([SandboxError("docker run failed"), Script(side_lines("sess-b"))])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.result is None
    assert chat.failure == {"side": "both", "reason": "infra"}
    assert chat.finished_at is not None
    assert events == []
    assert tokens == []
    (box_b,) = provider.created
    assert box_b.exec_calls == [] and box_b.written == {}
    assert box_b.closed


async def test_files_collected(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    page = b"<!doctype html><h1>hi</h1>"
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"index.html": page, "src/app.js": b"1"}),
            Script(side_lines("sess-b"), files={"README.md": b"# b"}),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(chat_id, deps)

    assert await deps.files.get(f"{chat_id}/a/index.html") == page
    assert await deps.files.get(f"{chat_id}/a/src/app.js") == b"1"
    assert await deps.files.get(f"{chat_id}/b/README.md") == b"# b"
    assert all(box.collected_roots == ["/workspace"] for box in provider.created)
    chat, _, _ = await load(maker, chat_id)
    assert chat.name_leaked is False
    async with maker() as s:
        rows = (await s.scalars(select(ChatFile).where(ChatFile.chat_id == chat_id))).all()
    assert {(r.side, r.path, r.size, r.storage_key) for r in rows} == {
        ("a", "index.html", len(page), f"{chat_id}/a/index.html"),
        ("a", "src/app.js", 1, f"{chat_id}/a/src/app.js"),
        ("b", "README.md", 3, f"{chat_id}/b/README.md"),
    }


async def test_a_sides_files_are_stored_while_the_other_side_still_works(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    seen_while_b_worked: list[str] = []

    async def wait_for_side_a(env: Mapping[str, str]) -> None:
        # side b keeps working until side a's files are listed, as a slower agent would
        async with asyncio.timeout(5):
            while True:
                async with maker() as s:
                    rows = (
                        await s.scalars(select(ChatFile).where(ChatFile.chat_id == chat_id, ChatFile.side == "a"))
                    ).all()
                if rows:
                    seen_while_b_worked.extend(r.path for r in rows)
                    return
                await asyncio.sleep(0.05)

    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"deck.pptx": b"PK"}),
            Script(side_lines("sess-b"), files={"deck.pdf": b"%PDF"}, on_exec=wait_for_side_a),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(chat_id, deps)

    assert seen_while_b_worked == ["deck.pptx"]
    assert await deps.files.get(f"{chat_id}/b/deck.pdf") == b"%PDF"


async def test_cli_failure_with_upstream_errors_is_infra(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    crashed = Script(
        [ev("init", session_id="sess-b", version="9.9.9")], exit_code=1, on_exec=gateway(maker, upstream_errors=1)
    )
    provider = FakeProvider([Script(side_lines("sess-a", skill=True)), crashed])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.result is None
    assert chat.failure == {"side": "b", "reason": "infra"}


async def test_cli_failure_at_token_cap_is_auto_loss(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    out_of_budget = Script(
        [ev("init", session_id="sess-a", version="9.9.9")],
        exit_code=1,
        on_exec=gateway(maker, input_tokens=60, output_tokens=40),
    )
    provider = FakeProvider([out_of_budget, Script(side_lines("sess-b"))])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path, per_side_token_cap=100))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.result == "baseline"
    assert chat.skill_loaded is False
    assert chat.counted is False
    assert chat.failure == {"side": "a", "reason": "token_cap"}


async def test_both_sides_crash_is_void(maker, seed, tmp_path):
    chat_id = await seed(skill_side="b")
    # exit 0 without a done event is a failure too
    provider = FakeProvider(
        [Script([ev("text", text="hm")], exit_code=0), Script([ev("text", text="hm")], exit_code=2)]
    )

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.result is None
    assert chat.failure == {"side": "both", "reason": "crashed"}
    assert chat.sessions == {} and chat.harness_versions == {}


async def test_unexpected_error_voids_and_cleans_up(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    provider = FakeProvider([Script(side_lines("sess-a", skill=True)), Script(["boom"])])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, tokens = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.failure == {"side": "both", "reason": "infra"}
    assert chat.finished_at is not None
    assert len(tokens) == 2 and all(t.revoked for t in tokens)
    assert all(box.closed for box in provider.created)


async def test_skill_install_error_voids_without_running(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    broken = Script(side_lines("sess-a", skill=True), write_raises=SandboxError("tar failed"))
    provider = FakeProvider([broken, Script(side_lines("sess-b"))])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, events, tokens = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.failure == {"side": "a", "reason": "infra"}
    assert events == [] and tokens == []
    assert all(box.exec_calls == [] and box.closed for box in provider.created)


async def test_file_collection_error_is_infra(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    page = b"<h1>a</h1>"
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"index.html": page}),
            Script(side_lines("sess-b"), collect_raises=SandboxError("container gone")),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(chat_id, deps)

    chat, _, _ = await load(maker, chat_id)
    # the visitor can't judge a side whose files were lost
    assert chat.status == "void"
    assert chat.failure == {"side": "b", "reason": "infra"}
    assert await deps.files.get(f"{chat_id}/a/index.html") == page


async def test_name_leak_recorded(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True, text="I'll use the Frontend-Design skill for this.")),
            Script(side_lines("sess-b")),
        ]
    )

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.name_leaked is True


async def test_name_leak_in_files_recorded(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"index.html": b"<h1>a</h1>"}),
            Script(side_lines("sess-b"), files={"index.html": b"<!-- frontend-design --><h1>b</h1>"}),
        ]
    )

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.name_leaked is True


async def test_other_sides_cap_does_not_change_classification(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    crashed = Script([ev("text", text="hm")], exit_code=1, on_exec=gateway(maker, input_tokens=5, output_tokens=5))
    # the baseline spends its whole budget and still finishes
    spender = Script(side_lines("sess-b"), on_exec=gateway(maker, input_tokens=90, output_tokens=10))
    provider = FakeProvider([crashed, spender])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path, per_side_token_cap=100))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.result == "baseline"
    assert chat.failure == {"side": "a", "reason": "crashed"}


async def test_other_sides_upstream_errors_do_not_change_classification(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    crashed = Script([ev("text", text="hm")], exit_code=1)
    # the baseline's CLI retried through an upstream error and finished
    retried = Script(side_lines("sess-b"), on_exec=gateway(maker, upstream_errors=2))
    provider = FakeProvider([crashed, retried])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "auto"
    assert chat.result == "baseline"
    assert chat.failure == {"side": "a", "reason": "crashed"}


async def test_timeout_with_own_upstream_errors_is_infra(maker, seed, tmp_path):
    chat_id = await seed(skill_side="a")
    # the provider was down, so the CLI kept retrying until the turn timed out
    stuck = Script(
        [ev("init", session_id="sess-a", version="9.9.9")],
        raises=SandboxTimeout("command timed out after 42s"),
        on_exec=gateway(maker, upstream_errors=3),
    )
    provider = FakeProvider([stuck, Script(side_lines("sess-b"))])

    await run_first_turn(chat_id, deps_for(maker, provider, tmp_path))

    chat, _, _ = await load(maker, chat_id)
    assert chat.status == "void"
    assert chat.result is None
    assert chat.failure == {"side": "a", "reason": "infra"}


async def test_hung_close_still_finishes_the_chat(maker, seed, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "CLOSE_TIMEOUT_S", 0.2)
    chat_id = await seed(skill_side="a")
    seen_at_close: list[tuple[str, bool]] = []

    async def check_outcome_saved() -> None:
        async with maker() as s:
            chat = await s.get(Chat, chat_id)
            assert chat is not None
            seen_at_close.append((chat.status, chat.finished_at is not None))

    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), on_close=check_outcome_saved, close_hangs=True),
            Script(side_lines("sess-b")),
        ]
    )

    await asyncio.wait_for(run_first_turn(chat_id, deps_for(maker, provider, tmp_path)), 10)

    chat, _, tokens = await load(maker, chat_id)
    assert chat.status == "ready"
    assert chat.finished_at is not None
    # the outcome was saved before any sandbox was closed
    assert seen_at_close == [("ready", True)]
    assert len(tokens) == 2 and all(t.revoked for t in tokens)
    box_a, box_b = provider.created
    assert box_a.close_calls == 1 and not box_a.closed
    assert box_b.closed
