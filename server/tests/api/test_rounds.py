import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from ggskills.catalog.store import save_files
from ggskills.db.models import Chat, ChatFollowup, RoundAttempt, RoundRun
from ggskills.rounds import turns
from ggskills.rounds.store import ProblemSpec, add_problem
from tests.api.helpers import make_skill, parse_sse, shared_sessionmaker, user_by_login

pytestmark = pytest.mark.docker

FILES = {"README.md": "# Ledger\n", "ledger/core.py": "X = 1\n", "tests/test_core.py": "def test_x(): pass\n"}


def spec(slug: str = "ledger-refunds", **overrides) -> ProblemSpec:
    values: dict[str, Any] = {
        "slug": slug,
        "title": "Ledger refunds",
        "difficulty": "medium",
        "language": "python",
        "summary": "Fix refunds, then split them.",
        "statement": "A small ledger.",
        "stages": [
            {"title": "Fix it", "body": "Refunds count twice.", "question": "Why twice?", "answer": "SECRET ANSWER"},
            {"title": "Split it", "body": "SECRET PART"},
        ],
        "stage_tests": [{"test_s1.py": "HIDDEN ONE"}, {"test_s2.py": "HIDDEN TWO"}],
        "files": FILES,
        "tags": ["Bug fix", "Feature"],
    }
    values.update(overrides)
    return ProblemSpec(**values)


def agent_body(**overrides):
    model = {"id": "sonnet", "label": "Sonnet 5.6"}
    return {"text": "Find the bug", "harness": "claude-code", "model": model, **overrides}


async def test_the_list_and_a_round_show_open_parts_only_and_never_hidden_tests(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.client() as c:
        listed = (await c.get("/api/rounds")).json()["problems"]
        assert [(p["slug"], p["interview"], p["source"], p["started"], p["seconds"]) for p in listed] == [
            ("ledger-refunds", None, None, False, None)
        ]
        r = await c.get("/api/rounds/ledger-refunds")
    assert r.status_code == 200
    body = r.json()
    assert body["attempt"] is None
    assert body["problem"]["stages"] == [
        {"title": "Fix it", "body": "Refunds count twice.", "question": None, "answer": None},
        {"title": "Split it", "body": None, "question": None, "answer": None},
    ]
    assert body["problem"]["files"] == FILES
    assert "HIDDEN" not in r.text and "SECRET" not in r.text
    async with api.client() as c:
        assert (await c.get("/api/rounds/nope")).status_code == 404


async def test_how_the_project_fixed_the_bug_waits_for_the_solve(make_api, db_session):
    interview = {"company": "Stripe", "round": "Bug squash", "minutes": 45}
    source = {"name": "TinyDB", "url": "https://github.com/msiemens/tinydb", "license": "MIT"}
    fix = "https://github.com/msiemens/tinydb/pull/1"
    await add_problem(db_session, spec(interview=interview, source={**source, "fix": fix}))
    async with make_api().signed_in("ada") as c:
        listed = await c.get("/api/rounds")
        shown = await c.get("/api/rounds/ledger-refunds")
        for problem in (listed.json()["problems"][0], shown.json()["problem"]):
            assert (problem["interview"], problem["source"]) == (interview, source)
        assert fix not in listed.text + shown.text
        await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})
        await db_session.execute(update(RoundAttempt).values(unlocked=2, solved_at=datetime.now(UTC)))
        await db_session.commit()
        solved = (await c.get("/api/rounds/ledger-refunds")).json()["problem"]
    assert solved["source"] == {**source, "fix": fix}


async def test_a_new_version_retires_the_old_one_and_keeps_its_number(db_session):
    first = await add_problem(db_session, spec())
    second = await add_problem(db_session, spec(title="Ledger refunds v2"))
    assert second.number == first.number
    assert first.retired_at is not None and second.retired_at is None


async def test_saving_files_needs_sign_in_and_plain_paths(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.client() as c:
        assert (await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})).status_code == 401
    async with api.signed_in("ada") as c:
        bad = await c.put("/api/rounds/ledger-refunds/files", json={"files": {"../etc/passwd": "x"}})
        assert bad.status_code == 400 and bad.json()["error"] == "bad_path"
        big = await c.put("/api/rounds/ledger-refunds/files", json={"files": {"a.py": "x" * 2_000_001}})
        assert big.status_code == 413
        ok = await c.put("/api/rounds/ledger-refunds/files", json={"files": {**FILES, "ledger/new.py": "Y = 1\n"}})
        assert ok.status_code == 200
        mine = (await c.get("/api/rounds/ledger-refunds")).json()
        assert mine["attempt"]["files"]["ledger/new.py"] == "Y = 1\n"
        listed = (await c.get("/api/rounds")).json()["problems"][0]
        assert (listed["started"], listed["seconds"]) == (True, None)


async def test_runs_snapshot_the_files_and_one_runs_at_a_time(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.signed_in("ada") as c:
        r = await c.post("/api/rounds/ledger-refunds/runs", json={"kind": "submit", "files": {"a.py": "1"}})
        assert r.status_code == 201, r.text
        run = r.json()
        assert run["status"] == "queued" and run["stages_graded"] == 1 and run["stages_total"] == 2
        again = await c.post("/api/rounds/ledger-refunds/runs", json={"kind": "run"})
        assert again.status_code == 409 and again.json()["error"] == "run_in_progress"
        got = await c.get(f"/api/rounds/runs/{run['id']}")
        assert got.status_code == 200 and got.json()["kind"] == "submit"
        subs = (await c.get("/api/rounds/ledger-refunds/submissions")).json()["submissions"]
        assert [s["id"] for s in subs] == [run["id"]]
    row = await db_session.get(RoundRun, uuid.UUID(run["id"]))
    assert row is not None and row.files == {"a.py": "1"}
    async with api.signed_in("bob") as c:
        assert (await c.get(f"/api/rounds/runs/{run['id']}")).status_code == 404


async def ask(c, **overrides):
    r = await c.post("/api/rounds/ledger-refunds/agent", json=agent_body(**overrides))
    assert r.status_code in (201, 202), r.text
    return r.json()["chat_id"]


def claude_lines(session_id: str, text: str = "Done.") -> list[str]:
    return [
        json.dumps({"type": "system", "subtype": "init", "session_id": session_id, "claude_code_version": "x"}),
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}),
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 5}),
    ]


async def claim(c, chat_id):
    """The turn as the visitor's browser gets it."""
    r = await c.post(f"/api/rounds/chats/{chat_id}/claim")
    assert r.status_code == 200, r.text
    return r.json()["run_id"], r.json()["run"]


async def finish(c, chat_id, run_id, files, *, session="s1", text="Done.", **done):
    """The browser's reports of a turn that ran: the CLI's lines, then how it ended and the files it left."""
    lines = {"run_id": run_id, "lines": claude_lines(session, text)}
    assert (await c.post(f"/api/rounds/chats/{chat_id}/lines", json=lines)).status_code == 200
    body = {"run_id": run_id, "exit_code": 0, "files": files, **done}
    r = await c.post(f"/api/rounds/chats/{chat_id}/done", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"again": False}


def decoded(files):
    return {path: base64.b64decode(data).decode() for path, data in files.items()}


async def my_files(c):
    return (await c.get("/api/rounds/ledger-refunds")).json()["attempt"]["files"]


async def test_the_agent_runs_on_the_visitors_computer_and_leaves_its_files(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        chat_id = await ask(c, files={"a.py": "1", "b.py": "2"})
        busy = await c.post("/api/rounds/ledger-refunds/agent", json=agent_body())
        assert busy.status_code == 409 and busy.json()["error"] == "agent_busy"
        saving = await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})
        assert saving.status_code == 409

        run_id, run = await claim(c, chat_id)
        assert (run["cli"], run["model"], run["skill"]) == ("claude", "sonnet", None)
        assert decoded(run["files"]) == {"a.py": "1", "b.py": "2"}
        assert "Part 1: Fix it" in run["prompt"] and "SECRET" not in run["prompt"]
        assert run["prompt"].endswith("Find the bug")

        left = {"a.py": "fixed", "__pycache__/a.pyc": "", "new.py": "3"}
        await finish(c, chat_id, run_id, left)
        # b.py is gone because the agent deleted it
        assert await my_files(c) == {"a.py": "fixed", "new.py": "3"}

        shown = (await c.get(f"/api/rounds/chats/{chat_id}")).json()
        assert (shown["status"], shown["agent"], shown["skill"]) == ("ready", "Claude Code", None)
        assert shown["messages"] == [{"turn": 1, "text": "Find the bug"}]
        assert [(e["turn"], e["kind"]) for e in shown["events"]] == [(1, "text"), (1, "done")]


async def test_a_follow_up_resumes_the_session_until_the_visitor_changes_something(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        chat_id = await ask(c, files=FILES)
        run_id, _ = await claim(c, chat_id)
        await finish(c, chat_id, run_id, {"a.py": "1"}, text="One key for both.")

        # nothing changed since: the same session goes on, with only the new message
        assert await ask(c, text="Now fix it", files={"a.py": "1"}) == chat_id
        run_id, run = await claim(c, chat_id)
        assert (run["resume"], run["prompt"]) == ("s1", "Now fix it") and "files" not in run
        await finish(c, chat_id, run_id, {"a.py": "2"}, text="Fixed.")

        # the visitor edited a file: a fresh workspace with it, told what was said
        assert await ask(c, text="Check my change", files={"a.py": "mine"}) == chat_id
        run_id, run = await claim(c, chat_id)
        assert "resume" not in run and decoded(run["files"]) == {"a.py": "mine"}
        assert "Developer: Find the bug\nYou: One key for both." in run["prompt"]
        assert "Developer: Now fix it\nYou: Fixed." in run["prompt"]
        await finish(c, chat_id, run_id, {"a.py": "mine"}, session="s2")

        # and that session is the one to go on with, until a new part opens
        await ask(c, text="Thanks", files={"a.py": "mine"})
        run_id, run = await claim(c, chat_id)
        assert run["resume"] == "s2"
        await finish(c, chat_id, run_id, {"a.py": "mine"}, session="s2")
        await db_session.execute(update(RoundAttempt).values(unlocked=2))
        await ask(c, text="Next part", files={"a.py": "mine"})
        _, run = await claim(c, chat_id)
        assert "resume" not in run and "Part 2: Split it" in run["prompt"]
    # the browser runs every turn: nothing is left for a worker
    followups = (await db_session.scalars(select(ChatFollowup))).all()
    assert {f.status for f in followups} == {"done"} and len(followups) == 4


async def test_a_lost_workspace_runs_the_same_message_in_a_fresh_one(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        chat_id = await ask(c, files={"a.py": "1"})
        run_id, _ = await claim(c, chat_id)
        await finish(c, chat_id, run_id, {"a.py": "1"})
        await ask(c, text="Now fix it", files={"a.py": "1"})
        run_id, run = await claim(c, chat_id)
        assert run["resume"] == "s1"
        gone = {"run_id": run_id, "exit_code": None, "error": "workspace_gone"}
        r = await c.post(f"/api/rounds/chats/{chat_id}/done", json=gone)
        assert r.json() == {"again": True}
        run_id, run = await claim(c, chat_id)
        assert "resume" not in run and run["prompt"].endswith("Now fix it")
        await finish(c, chat_id, run_id, {"a.py": "2"}, session="s2")
        assert await my_files(c) == {"a.py": "2"}


async def test_a_failed_turn_keeps_its_work_and_the_next_one_starts_a_new_chat(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        first = await ask(c, files={"a.py": "1"})
        run_id, _ = await claim(c, first)
        limit = {"exit_code": 1, "error": "failed", "message": "You've hit your usage limit."}
        await finish(c, first, run_id, {"a.py": "half"}, text="Working on it.", **limit)
        shown = (await c.get(f"/api/rounds/chats/{first}")).json()
        assert (shown["status"], shown["failure_reason"]) == ("void", "local_failed")
        assert shown["events"][-1]["payload"] == {"message": "You've hit your usage limit."}
        assert await my_files(c) == {"a.py": "half"}
        second = await ask(c, text="Go on", files={"a.py": "half"})
        assert second != first
        _, run = await claim(c, second)
        assert "You: Working on it." in run["prompt"]


async def test_the_agent_gets_the_skill_and_a_new_one_starts_a_new_chat(make_api, db_session):
    await add_problem(db_session, spec())
    skill, version = await make_skill(db_session, name="tdd")
    await save_files(db_session, version.id, {"SKILL.md": b"Tests first."})
    async with make_api().signed_in("ada") as c:
        plain = await ask(c)
        run_id, _ = await claim(c, plain)
        await finish(c, plain, run_id, FILES)
        chat_id = await ask(c, skill_id=str(skill.id))
        assert chat_id != plain
        _, run = await claim(c, chat_id)
        assert run["prompt"].startswith("/tdd ")
        assert (run["skill"]["name"], decoded(run["skill"]["files"])) == ("tdd", {"SKILL.md": "Tests first."})


async def test_a_turn_is_handed_out_once_and_only_to_its_owner(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.signed_in("ada") as c:
        chat_id = await ask(c, files={"a.py": "1"})
        run_id, _ = await claim(c, chat_id)
        async with api.signed_in("mallory") as other:
            assert (await other.get(f"/api/rounds/chats/{chat_id}")).status_code == 404
            assert (await other.get(f"/api/rounds/chats/{chat_id}/stream")).status_code == 404
            for step in ("claim", "stop"):
                assert (await other.post(f"/api/rounds/chats/{chat_id}/{step}")).status_code == 404
            r = await other.post(f"/api/rounds/chats/{chat_id}/lines", json={"run_id": run_id, "lines": []})
            assert r.status_code == 404
        r = await c.post(f"/api/rounds/chats/{chat_id}/lines", json={"run_id": "wrong", "lines": []})
        assert (r.status_code, r.json()["error"]) == (409, "run_over")
        # the page was reloaded mid-turn
        r = await c.post(f"/api/rounds/chats/{chat_id}/claim")
        assert (r.status_code, r.json()["error"]) == (409, "interrupted")
        shown = (await c.get(f"/api/rounds/chats/{chat_id}")).json()
        assert (shown["status"], shown["failure_reason"]) == ("void", "interrupted")


async def test_a_stopped_turn_leaves_the_files_alone(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        chat_id = await ask(c, files={"a.py": "1"})
        run_id, _ = await claim(c, chat_id)
        assert (await c.post(f"/api/rounds/chats/{chat_id}/stop")).status_code == 200
        assert (await c.post(f"/api/rounds/chats/{chat_id}/stop")).status_code == 409
        late = {"run_id": run_id, "exit_code": 0, "files": {"a.py": "2"}}
        assert (await c.post(f"/api/rounds/chats/{chat_id}/done", json=late)).status_code == 409
        assert await my_files(c) == {"a.py": "1"}
        # the stream says how it ended, and closes
        r = await c.get(f"/api/rounds/chats/{chat_id}/stream")
        assert [json.loads(m["data"]) for m in parse_sse(r.text)] == [{"status": "void"}]


async def test_the_stream_picks_up_after_the_last_event_it_sent(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        chat_id = await ask(c)
        run_id, _ = await claim(c, chat_id)
        await finish(c, chat_id, run_id, FILES, exit_code=1, error="failed", message="Signed out.")
        url = f"/api/rounds/chats/{chat_id}/stream"
        first = [m for m in parse_sse((await c.get(url)).text) if m["event"] == "chat"]
        assert [json.loads(m["data"])["kind"] for m in first] == ["text", "done", "error"]
        rest = parse_sse((await c.get(url, headers={"last-event-id": first[0]["id"]})).text)
        assert [m["id"] for m in rest if m["event"] == "chat"] == [m["id"] for m in first[1:]]


async def test_turns_whose_browser_went_away_are_ended(make_api, db_session):
    await add_problem(db_session, spec())
    await add_problem(db_session, spec("other"))
    async with make_api().signed_in("ada") as c:
        gone = await ask(c)
        r = await c.post("/api/rounds/other/agent", json=agent_body())
        fresh = r.json()["chat_id"]
        old = datetime.now(UTC) - timedelta(minutes=10)
        await db_session.execute(update(Chat).where(Chat.id == uuid.UUID(gone)).values(last_activity_at=old))
        ended = await turns.sweep(shared_sessionmaker(db_session), 120, datetime.now(UTC))
        assert [str(chat_id) for chat_id in ended] == [gone]
        assert (await c.get(f"/api/rounds/chats/{fresh}")).json()["status"] == "running"


async def test_the_agent_needs_consent_and_a_known_agent(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.signed_in("ada", consent=False) as c:
        r = await c.post("/api/rounds/ledger-refunds/agent", json=agent_body())
        assert r.status_code == 403 and r.json()["error"] == "consent_required"
    async with api.signed_in("bob") as c:
        r = await c.post("/api/rounds/ledger-refunds/agent", json=agent_body(harness="nope"))
        assert r.status_code == 400 and r.json()["error"] == "unknown_harness"
        # any model the visitor's CLI lists, as long as it can only be a model's name
        r = await c.post("/api/rounds/ledger-refunds/agent", json=agent_body(model={"id": "--help", "label": "x"}))
        assert r.status_code == 400


async def test_starting_over_restores_the_files_and_the_first_part(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.signed_in("ada") as c:
        await c.put("/api/rounds/ledger-refunds/files", json={"files": {"a.py": "1"}})
        user = await user_by_login(db_session, "ada")
        await db_session.execute(update(RoundAttempt).where(RoundAttempt.user_id == user.id).values(unlocked=2))
        r = await c.post("/api/rounds/ledger-refunds/reset")
        assert r.status_code == 200
        assert r.json()["files"] == FILES and r.json()["unlocked"] == 1


async def test_starting_a_solved_round_over_keeps_its_time(make_api, db_session):
    await add_problem(db_session, spec())
    api = make_api()
    async with api.signed_in("ada") as c:
        first = (await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})).json()
        assert first["started_at"] and first["solved_at"] is None and "files" not in first
        user = await user_by_login(db_session, "ada")
        attempt = await db_session.scalar(select(RoundAttempt).where(RoundAttempt.user_id == user.id))
        assert attempt is not None
        solved_at = attempt.started_at + timedelta(minutes=5)
        await db_session.execute(update(RoundAttempt).where(RoundAttempt.id == attempt.id).values(solved_at=solved_at))
        await db_session.commit()
        r = (await c.post("/api/rounds/ledger-refunds/reset")).json()
        assert r["started_at"] == first["started_at"]
        assert r["files"] == FILES and r["unlocked"] == 1


async def test_a_passed_part_shows_what_the_interviewer_asks_about_it(make_api, db_session):
    await add_problem(db_session, spec())
    async with make_api().signed_in("ada") as c:
        await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})
        await db_session.execute(update(RoundAttempt).values(unlocked=2))
        await db_session.commit()
        stages = (await c.get("/api/rounds/ledger-refunds")).json()["problem"]["stages"]
    assert stages == [
        {"title": "Fix it", "body": "Refunds count twice.", "question": "Why twice?", "answer": "SECRET ANSWER"},
        {"title": "Split it", "body": "SECRET PART", "question": None, "answer": None},
    ]


async def test_a_round_offers_the_skills_picked_for_its_open_part(make_api, db_session):
    skill, _ = await make_skill(db_session)
    stages = [
        {"title": "Fix it", "body": "One.", "skills": ["no-such-skill", skill.name]},
        {"title": "Split it", "body": "Two."},
    ]
    await add_problem(db_session, spec(stages=stages))
    async with make_api().signed_in("ada") as c:
        [offered] = (await c.get("/api/rounds/ledger-refunds")).json()["skills"]
        assert (offered["id"], offered["name"]) == (str(skill.id), skill.name)
        assert offered["source_url"].startswith("https://github.com/")
        await c.put("/api/rounds/ledger-refunds/files", json={"files": FILES})
        await db_session.execute(update(RoundAttempt).values(unlocked=2))
        await db_session.commit()
        assert (await c.get("/api/rounds/ledger-refunds")).json()["skills"] == []


async def test_the_result_and_the_fastest_solves_say_what_helped(make_api, db_session):
    problem = await add_problem(db_session, spec())
    api = make_api()
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    agents = {"agents": [{"harness": "codex", "model": "m", "skill": s} for s in (None, "tdd", "tdd")]}
    async with api.signed_in("ada") as c:
        assert (await c.get("/api/rounds/ledger-refunds/result")).status_code == 404
        for login, minutes, assist in (("ada", 20, agents), ("bob", 5, {})):
            if login == "bob":
                async with api.signed_in("bob"):
                    pass
            user = await user_by_login(db_session, login)
            attempt = RoundAttempt(
                user_id=user.id,
                slug="ledger-refunds",
                files=FILES,
                unlocked=2,
                started_at=now,
                solved_at=now + timedelta(minutes=minutes),
            )
            db_session.add(attempt)
            await db_session.flush()
            for at, graded, passed, by in [
                (-5, 1, True, {}),  # before they started over
                (minutes / 4, 1, False, {}),
                (minutes / 2, 1, True, {}),
                (minutes, 2, True, assist),
                (minutes + 9, 2, True, {"agents": [{"harness": "codex", "model": "m", "skill": "late"}]}),
            ]:
                when = now + timedelta(minutes=at)
                db_session.add(
                    RoundRun(
                        attempt_id=attempt.id,
                        problem_id=problem.id,
                        user_id=user.id,
                        kind="submit",
                        status="done",
                        files=FILES,
                        stages_graded=graded,
                        passed=passed,
                        assist=by,
                        created_at=when,
                        finished_at=when,
                    )
                )
        await db_session.commit()
        got = (await c.get("/api/rounds/ledger-refunds/result")).json()
        fastest = (await c.get("/api/rounds/ledger-refunds")).json()["fastest"]
        listed = (await c.get("/api/rounds")).json()["problems"][0]
    assert got == {
        "seconds": 1200,
        "parts": [
            {"title": "Fix it", "tries": [False, True], "seconds": 600},
            {"title": "Split it", "tries": [True], "seconds": 600},
        ],
        "agent": True,
        "skills": ["tdd"],
    }
    assert fastest == [
        {"name": "bob", "seconds": 300, "agent": False, "skills": []},
        {"name": "ada", "seconds": 1200, "agent": True, "skills": ["tdd"]},
    ]
    assert (listed["started"], listed["seconds"]) == (True, 1200)
