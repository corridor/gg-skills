import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ggskills.battles.files import LocalFileStore
from ggskills.battles.runner import RunnerDeps, run_first_turn
from ggskills.config import Settings
from ggskills.db.models import Battle, BattleEvent, BattleFile, GatewayToken, Skill, SkillFile, SkillVersion, User
from ggskills.gateway.tokens import add_upstream_error, add_usage, hash_token
from ggskills.harness.events import Event
from ggskills.sandbox.base import SandboxError, SandboxTimeout

pytestmark = pytest.mark.docker

SKILL = "frontend-design"
TASK = "Build a landing page"
SKILL_FILES = {"SKILL.md": b"---\nname: frontend-design\n---\nMake it bold.", "scripts/check.sh": b"echo ok\n"}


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
    return Settings(database_url="x", secret_key="s", turn_timeout_s=42, **overrides)


@pytest_asyncio.fixture
async def maker(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def seed(maker: async_sessionmaker[AsyncSession]):
    """Commits a battle (the runner uses its own sessions) and deletes everything it made afterwards."""
    made: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []

    async def _seed(*, skill_side: str) -> uuid.UUID:
        async with maker() as s:
            user = User(
                github_id=uuid.uuid4().int % 10**12,
                login="u" + uuid.uuid4().hex[:8],
                github_created_at=datetime(2015, 1, 1, tzinfo=UTC),
            )
            skill = Skill(
                repo="acme/" + uuid.uuid4().hex[:8],
                name=SKILL,
                path="skills/frontend-design",
                license="MIT",
                description="d",
                status="listed",
            )
            s.add_all([user, skill])
            await s.flush()
            version = SkillVersion(skill_id=skill.id, commit_sha="a" * 40, status="live")
            s.add(version)
            await s.flush()
            s.add_all(SkillFile(version_id=version.id, path=p, content=c) for p, c in SKILL_FILES.items())
            battle = Battle(
                user_id=user.id,
                skill_version_id=version.id,
                harness="fake",
                model="Fake 1",
                model_id="fake-1",
                task=TASK,
                skill_side=skill_side,
                status="running",
                started_at=datetime.now(UTC),
            )
            s.add(battle)
            await s.commit()
            made.append((battle.id, skill.id, user.id))
            return battle.id

    yield _seed

    async with maker() as s:
        for battle_id, skill_id, user_id in made:
            await s.execute(delete(Battle).where(Battle.id == battle_id))
            await s.execute(delete(Skill).where(Skill.id == skill_id))
            await s.execute(delete(User).where(User.id == user_id))
        await s.commit()


def deps_for(maker, provider: FakeProvider, tmp_path, **overrides: Any) -> RunnerDeps:
    return RunnerDeps(
        sessionmaker=maker,
        provider=provider,
        harnesses={"fake": FakeHarness()},
        files=LocalFileStore(tmp_path),
        settings=settings(**overrides),
    )


async def load(maker, battle_id: uuid.UUID) -> tuple[Battle, list[BattleEvent], list[GatewayToken]]:
    async with maker() as s:
        battle = await s.get(Battle, battle_id)
        assert battle is not None
        events = (
            await s.scalars(select(BattleEvent).where(BattleEvent.battle_id == battle_id).order_by(BattleEvent.id))
        ).all()
        tokens = (await s.scalars(select(GatewayToken).where(GatewayToken.battle_id == battle_id))).all()
        return battle, list(events), list(tokens)


async def test_happy_path_ready(maker, seed, tmp_path):
    battle_id = await seed(skill_side="b")
    provider = FakeProvider([Script(side_lines("sess-a")), Script(side_lines("sess-b", skill=True))])
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(battle_id, deps)

    battle, events, tokens = await load(maker, battle_id)
    assert battle.status == "ready"
    assert battle.result is None and battle.result_source is None and battle.counted is False
    assert battle.failure is None
    async with maker() as s:  # stored as SQL NULL, not a JSON null
        assert await s.scalar(select(Battle.id).where(Battle.id == battle_id, Battle.failure.is_(None))) == battle_id
    assert battle.skill_loaded is True
    assert battle.name_leaked is False
    assert battle.sessions == {"a": "sess-a", "b": "sess-b"}
    assert battle.harness_versions == {"a": "9.9.9", "b": "9.9.9"}
    assert battle.finished_at is not None and battle.last_activity_at is not None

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

    # the skill side is told to use the skill; both share one token and run in /workspace
    harness = FakeHarness()
    ((argv_a, env_a, cwd_a, timeout_a),) = box_a.exec_calls
    ((argv_b, env_b, cwd_b, timeout_b),) = box_b.exec_calls
    assert argv_a == harness.first_turn_argv(TASK, None, "fake-1")
    assert argv_b == harness.first_turn_argv(TASK, SKILL, "fake-1")
    assert cwd_a == cwd_b == "/workspace"
    assert timeout_a == timeout_b == 42
    assert env_a == env_b
    assert env_a["FAKE_BASE_URL"] == deps.settings.gateway_internal_url

    # one token, issued with the battle's cap, revoked at the end
    assert len(tokens) == 1
    assert tokens[0].revoked is True
    assert tokens[0].token_cap == deps.settings.per_battle_token_cap
    assert tokens[0].token_hash == hash_token(env_a["FAKE_API_KEY"])

    assert box_a.closed and box_b.closed


async def test_skill_side_timeout_is_auto_loss(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    timed_out = Script(
        [ev("init", session_id="sess-a", version="9.9.9"), ev("skill_loaded", hidden=True, skill=SKILL)],
        raises=SandboxTimeout("command timed out after 42s"),
    )
    provider = FakeProvider([timed_out, Script(side_lines("sess-b"))])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, events, tokens = await load(maker, battle_id)
    assert battle.status == "auto"
    assert battle.result == "baseline"
    assert battle.result_source == "auto"
    assert battle.skill_loaded is True
    assert battle.counted is True
    assert battle.failure == {"side": "a", "reason": "timeout"}
    assert battle.sessions == {"a": "sess-a", "b": "sess-b"}
    assert [e.kind for e in events if e.side == "a"] == ["init", "skill_loaded"]
    assert all(t.revoked for t in tokens)
    assert all(box.closed for box in provider.created)


async def test_sandbox_create_error_voids(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    provider = FakeProvider([SandboxError("docker run failed"), Script(side_lines("sess-b"))])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, events, tokens = await load(maker, battle_id)
    assert battle.status == "void"
    assert battle.result is None
    assert battle.failure == {"side": "both", "reason": "infra"}
    assert battle.finished_at is not None
    assert events == []
    assert tokens == []
    (box_b,) = provider.created
    assert box_b.exec_calls == [] and box_b.written == {}
    assert box_b.closed


async def test_files_collected(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    page = b"<!doctype html><h1>hi</h1>"
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"index.html": page, "src/app.js": b"1"}),
            Script(side_lines("sess-b"), files={"README.md": b"# b"}),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(battle_id, deps)

    assert await deps.files.get(f"{battle_id}/a/index.html") == page
    assert await deps.files.get(f"{battle_id}/a/src/app.js") == b"1"
    assert await deps.files.get(f"{battle_id}/b/README.md") == b"# b"
    assert all(box.collected_roots == ["/workspace"] for box in provider.created)
    async with maker() as s:
        rows = (await s.scalars(select(BattleFile).where(BattleFile.battle_id == battle_id))).all()
    assert {(r.side, r.path, r.size, r.storage_key) for r in rows} == {
        ("a", "index.html", len(page), f"{battle_id}/a/index.html"),
        ("a", "src/app.js", 1, f"{battle_id}/a/src/app.js"),
        ("b", "README.md", 3, f"{battle_id}/b/README.md"),
    }


async def test_cli_failure_with_upstream_errors_is_infra(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")

    async def gateway_saw_upstream_error(env: Mapping[str, str]) -> None:
        async with maker() as s:
            await add_upstream_error(s, hash_token(env["FAKE_API_KEY"]))
            await s.commit()

    crashed = Script(
        [ev("init", session_id="sess-b", version="9.9.9")], exit_code=1, on_exec=gateway_saw_upstream_error
    )
    provider = FakeProvider([Script(side_lines("sess-a", skill=True)), crashed])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "void"
    assert battle.result is None
    assert battle.failure == {"side": "b", "reason": "infra"}


async def test_cli_failure_at_token_cap_is_auto_loss(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")

    async def burn_budget(env: Mapping[str, str]) -> None:
        async with maker() as s:
            await add_usage(s, hash_token(env["FAKE_API_KEY"]), 60, 40)
            await s.commit()

    out_of_budget = Script([ev("init", session_id="sess-a", version="9.9.9")], exit_code=1, on_exec=burn_budget)
    provider = FakeProvider([out_of_budget, Script(side_lines("sess-b"))])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path, per_battle_token_cap=100))

    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "auto"
    assert battle.result == "baseline"
    assert battle.skill_loaded is False
    assert battle.counted is False
    assert battle.failure == {"side": "a", "reason": "token_cap"}


async def test_both_sides_crash_is_void(maker, seed, tmp_path):
    battle_id = await seed(skill_side="b")
    # exit 0 without a done event is a failure too
    provider = FakeProvider(
        [Script([ev("text", text="hm")], exit_code=0), Script([ev("text", text="hm")], exit_code=2)]
    )

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "void"
    assert battle.result is None
    assert battle.failure == {"side": "both", "reason": "crashed"}
    assert battle.sessions == {} and battle.harness_versions == {}


async def test_unexpected_error_voids_and_cleans_up(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    provider = FakeProvider([Script(side_lines("sess-a", skill=True)), Script(["boom"])])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, _, tokens = await load(maker, battle_id)
    assert battle.status == "void"
    assert battle.failure == {"side": "both", "reason": "infra"}
    assert battle.finished_at is not None
    assert len(tokens) == 1 and tokens[0].revoked is True
    assert all(box.closed for box in provider.created)


async def test_skill_install_error_voids_without_running(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    broken = Script(side_lines("sess-a", skill=True), write_raises=SandboxError("tar failed"))
    provider = FakeProvider([broken, Script(side_lines("sess-b"))])

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, events, tokens = await load(maker, battle_id)
    assert battle.status == "void"
    assert battle.failure == {"side": "a", "reason": "infra"}
    assert events == [] and tokens == []
    assert all(box.exec_calls == [] and box.closed for box in provider.created)


async def test_file_collection_error_is_infra(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    page = b"<h1>a</h1>"
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True), files={"index.html": page}),
            Script(side_lines("sess-b"), collect_raises=SandboxError("container gone")),
        ]
    )
    deps = deps_for(maker, provider, tmp_path)

    await run_first_turn(battle_id, deps)

    battle, _, _ = await load(maker, battle_id)
    # the visitor can't judge a side whose files were lost
    assert battle.status == "void"
    assert battle.failure == {"side": "b", "reason": "infra"}
    assert await deps.files.get(f"{battle_id}/a/index.html") == page


async def test_name_leak_recorded(maker, seed, tmp_path):
    battle_id = await seed(skill_side="a")
    provider = FakeProvider(
        [
            Script(side_lines("sess-a", skill=True, text="I'll use the Frontend-Design skill for this.")),
            Script(side_lines("sess-b")),
        ]
    )

    await run_first_turn(battle_id, deps_for(maker, provider, tmp_path))

    battle, _, _ = await load(maker, battle_id)
    assert battle.status == "ready"
    assert battle.name_leaked is True
