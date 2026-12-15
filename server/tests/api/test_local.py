"""Chats run on the visitor's own computer by gg-login: the browser claims each turn, forwards the CLI's output
lines and files, and reports how each side ended."""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from ggskills.api import chats as chats_api
from ggskills.catalog.store import save_files
from ggskills.chats import local as local_runs
from ggskills.db.models import Chat, ChatFollowup
from tests.api.helpers import api_settings, chat_body, make_chat, make_skill, make_user, user_by_login
from tests.gateway.helpers import shared_sessionmaker

pytestmark = pytest.mark.docker

SKILL_MD = b"---\nname: haiku\n---\nWrite haiku.\n"


def claude_lines(session_id: str, *, read_skill: str | None = None, text: str = "Done.") -> list[str]:
    lines = [json.dumps({"type": "system", "subtype": "init", "session_id": session_id, "claude_code_version": "x"})]
    if read_skill:
        path = f"/workspace/.claude/skills/{read_skill}/SKILL.md"
        lines += [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": path}}]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Write haiku."}]},
                    "tool_use_result": {"file": {"filePath": path}},
                }
            ),
        ]
    lines += [
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 5}),
    ]
    return lines


async def start(api, c, skill_id, **overrides):
    r = await c.post("/api/chats", json=chat_body(skill_id, billing="local", **overrides))
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_options_list_local_harnesses(make_api):
    api = make_api(settings=api_settings(local_codex_models=["gpt-6.2-sol"]))
    async with api.client() as c:
        body = (await c.get("/api/options")).json()
    local = {h["id"]: h["models"] for h in body["local_harnesses"]}
    assert local == {"claude-code": ["Sonnet 5.5", "Opus 5.5", "Haiku 5.5"], "codex": ["gpt-6.2-sol"]}


async def test_local_chat_starts_running_without_limits(make_api, db_session):
    skill, _ = await make_skill(db_session)
    # no chat cap and a spent budget: neither applies to a chat the visitor runs on their own computer
    api = make_api(settings=api_settings(chats_per_user_per_day=0, daily_spend_ceiling_usd=0.0))
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id, harness="codex", model="gpt-6.2-sol")
        r = await c.get(f"/api/chats/{chat_id}")
    body = r.json()
    assert body["status"] == "running"
    assert body["billing"] == "local"
    assert body["harness_label"] == "Codex"
    assert api.moderator.seen == ["Build a landing page for a bakery"]


async def test_unknown_local_model_rejected(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        r = await c.post("/api/chats", json=chat_body(skill.id, billing="local", model="Nope"))
    assert r.status_code == 400
    assert r.json()["error"] == "unknown_model"


async def test_blind_test_end_to_end(make_api, db_session, monkeypatch):
    skill, version = await make_skill(db_session, name="haiku")
    await save_files(db_session, version.id, {"SKILL.md": SKILL_MD})
    monkeypatch.setattr(chats_api.secrets, "choice", lambda options: "b")
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id)
        r = await c.post(f"/api/chats/{chat_id}/local/claim")
        assert r.status_code == 200, r.text
        spec = r.json()
        run_id = spec["run_id"]
        runs = {run["side"]: run for run in spec["runs"]}
        assert spec["turn"] == 1 and spec["timeout_s"] > 3500
        assert runs["a"]["cli"] == "claude" and runs["a"]["model"] == "claude-sonnet-5-5"
        assert runs["a"]["skill"] is None
        assert runs["a"]["prompt"] == "Build a landing page for a bakery"
        assert runs["b"]["prompt"].startswith("/haiku Build a landing page for a bakery")
        assert runs["b"]["skill"] == {"name": "haiku", "files": {"SKILL.md": base64.b64encode(SKILL_MD).decode()}}
        assert runs["a"]["workspace"] == f"{chat_id}-a"

        for side, lines in (
            ("a", claude_lines("sess-a")),
            ("b", claude_lines("sess-b", read_skill="haiku", text="Wrote it.")),
        ):
            r = await c.post(f"/api/chats/{chat_id}/local/{side}/lines", json={"run_id": run_id, "lines": lines})
            assert r.status_code == 200, r.text
        r = await c.put(f"/api/chats/{chat_id}/local/a/files/site/index.html?run_id={run_id}", content=b"<h1>A</h1>")
        assert r.status_code == 204, r.text

        r = await c.post(f"/api/chats/{chat_id}/local/a/done", json={"run_id": run_id, "exit_code": 0, "version": "v1"})
        assert r.json() == {"turn_finished": False}
        r = await c.post(f"/api/chats/{chat_id}/local/b/done", json={"run_id": run_id, "exit_code": 0, "version": "v1"})
        assert r.json() == {"turn_finished": True}

        body = (await c.get(f"/api/chats/{chat_id}")).json()
        assert body["status"] == "ready" and body["can_vote"] and body["can_follow_up"]
        assert body["files"] == {"a": ["site/index.html"], "b": []}
        kinds = [(e["side"], e["kind"]) for e in body["events"]]
        # the skill side's read of its skill stays hidden until the vote
        assert ("b", "tool_call") not in kinds and ("b", "skill_loaded") not in kinds
        assert ("b", "text") in kinds and ("a", "done") in kinds

        chat = await db_session.get(Chat, uuid.UUID(chat_id), populate_existing=True)
        assert chat.skill_loaded is True
        assert chat.sessions == {"a": "sess-a", "b": "sess-b"}
        assert chat.harness_versions == {"a": "local v1", "b": "local v1"}

        # a finished run takes no more lines
        r = await c.post(f"/api/chats/{chat_id}/local/a/lines", json={"run_id": run_id, "lines": []})
        assert r.status_code == 409

        r = await c.post(f"/api/chats/{chat_id}/vote", json={"choice": "b"})
        assert r.json()["reveal"]["skill_side"] == "b"


async def test_follow_up_resumes_sessions(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id, mode="use")
        run_id = (await c.post(f"/api/chats/{chat_id}/local/claim")).json()["run_id"]
        await c.post(f"/api/chats/{chat_id}/local/a/lines", json={"run_id": run_id, "lines": claude_lines("s1")})
        await c.post(f"/api/chats/{chat_id}/local/a/done", json={"run_id": run_id, "exit_code": 0})

        r = await c.post(f"/api/chats/{chat_id}/messages", json={"text": "Make it blue"})
        assert r.status_code == 202
        spec = (await c.post(f"/api/chats/{chat_id}/local/claim")).json()
    assert spec["turn"] == 2
    assert spec["runs"] == [
        {
            "side": "a",
            "workspace": f"{chat_id}-a",
            "cli": "claude",
            "model": "claude-sonnet-5-5",
            "prompt": "Make it blue",
            "resume": "s1",
        }
    ]
    chat = await db_session.get(Chat, uuid.UUID(chat_id), populate_existing=True)
    # the first prompt invoked the skill and the turn finished
    assert chat.skill_loaded is True
    # kept with the chat, but never a worker job: the browser runs it
    rows = (await db_session.scalars(select(ChatFollowup).where(ChatFollowup.chat_id == chat.id))).all()
    assert [(r.turn, r.text, r.status) for r in rows] == [(2, "Make it blue", "done")]


async def test_second_claim_means_interrupted(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id)
        assert (await c.post(f"/api/chats/{chat_id}/local/claim")).status_code == 200
        r = await c.post(f"/api/chats/{chat_id}/local/claim")
        assert r.status_code == 409 and r.json()["error"] == "interrupted"
        body = (await c.get(f"/api/chats/{chat_id}")).json()
    assert body["status"] == "void" and body["failure_reason"] == "interrupted"


@pytest.mark.parametrize(
    ("a", "b", "status", "reason"),
    [
        ({"exit_code": 0}, {"error": "timeout"}, "auto", "timeout"),
        ({"exit_code": 0}, {"exit_code": 1, "error": "failed"}, "void", "local_failed"),
        ({"exit_code": 0}, {"error": "cli_missing"}, "void", "local_failed"),
    ],
    ids=["timeout loses", "failure voids", "missing cli voids"],
)
async def test_failed_sides(make_api, db_session, a, b, status, reason):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id)
        run_id = (await c.post(f"/api/chats/{chat_id}/local/claim")).json()["run_id"]
        await c.post(f"/api/chats/{chat_id}/local/a/lines", json={"run_id": run_id, "lines": claude_lines("s")})
        await c.post(f"/api/chats/{chat_id}/local/a/done", json={"run_id": run_id, **a})
        await c.post(f"/api/chats/{chat_id}/local/b/done", json={"run_id": run_id, **b})
        body = (await c.get(f"/api/chats/{chat_id}")).json()
    assert body["status"] == status
    assert body["failure_reason"] == reason


async def test_only_the_owner_with_the_run_id(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id)
        run_id = (await c.post(f"/api/chats/{chat_id}/local/claim")).json()["run_id"]
        r = await c.post(f"/api/chats/{chat_id}/local/a/lines", json={"run_id": "wrong", "lines": []})
        assert r.status_code == 409
        r = await c.put(f"/api/chats/{chat_id}/local/a/files/../x?run_id={run_id}", content=b"x")
        assert r.status_code in (400, 404)
    async with api.signed_in("mallory") as other:
        r = await other.post(f"/api/chats/{chat_id}/local/a/lines", json={"run_id": run_id, "lines": []})
        assert r.status_code == 403


async def test_server_chat_is_not_local(make_api, db_session):
    _, version = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        user = await user_by_login(db_session, "lina")
        chat = await make_chat(db_session, user=user, version=version, status="running")
        r = await c.post(f"/api/chats/{chat.id}/local/claim")
    assert r.status_code == 409 and r.json()["error"] == "not_local"


async def test_sweep_ends_abandoned_runs(db_session):
    _, version = await make_skill(db_session)
    user = await make_user(db_session)
    old = datetime.now(UTC) - timedelta(minutes=10)
    first = await make_chat(
        db_session, user=user, version=version, status="running", billing="local", last_activity_at=old
    )
    later = await make_chat(
        db_session, user=user, version=version, status="running", billing="local", last_activity_at=old, turn=2
    )
    fresh = await make_chat(
        db_session,
        user=user,
        version=version,
        status="running",
        billing="local",
        last_activity_at=datetime.now(UTC),
    )
    server = await make_chat(db_session, user=user, version=version, status="running", last_activity_at=old)
    ended = await local_runs.sweep(shared_sessionmaker(db_session), 120, datetime.now(UTC))
    assert set(ended) == {first.id, later.id}
    for chat in (first, later, fresh, server):
        await db_session.refresh(chat)
    assert first.status == "void" and first.failure == {"side": "both", "reason": "interrupted"}
    assert later.status == "ready"
    assert fresh.status == "running" and server.status == "running"


async def test_failure_message_is_kept(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("lina") as c:
        chat_id = await start(api, c, skill.id, mode="use")
        run_id = (await c.post(f"/api/chats/{chat_id}/local/claim")).json()["run_id"]
        done = {"run_id": run_id, "exit_code": 1, "error": "failed", "message": "You've hit your usage limit."}
        await c.post(f"/api/chats/{chat_id}/local/a/done", json=done)
        body = (await c.get(f"/api/chats/{chat_id}")).json()
    assert body["status"] == "void"
    errors = [e["payload"] for e in body["events"] if e["kind"] == "error"]
    assert errors == [{"message": "You've hit your usage limit."}]
