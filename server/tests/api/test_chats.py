import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from typer.testing import CliRunner

from ggskills.api import chats as chats_api
from ggskills.api.chats import outcome_sentence
from ggskills.chats.files import file_key
from ggskills.cli import app as cli_app
from ggskills.db.models import Chat, ChatClosure, ChatEvent, ChatFile, ChatFollowup, ModerationAttempt
from ggskills.moderation import ModerationResult, ModerationUnavailable
from tests.api.helpers import (
    SECRET,
    Api,
    FakeModerator,
    add_event,
    api_settings,
    chat_body,
    make_chat,
    make_skill,
    make_user,
    parse_sse,
    shown,
    user_by_login,
)

pytestmark = pytest.mark.docker


async def chat_count(session) -> int:
    return int(await session.scalar(select(func.count()).select_from(Chat)) or 0)


async def attempts(session, login: str) -> list[bool]:
    user = await user_by_login(session, login)
    rows = await session.scalars(
        select(ModerationAttempt.allowed).where(ModerationAttempt.user_id == user.id).order_by(ModerationAttempt.id)
    )
    return list(rows.all())


def ids(text: str) -> list[int]:
    return [int(m["id"]) for m in parse_sse(text) if m["event"] == "chat"]


async def test_create_chat_queued(make_api, db_session, monkeypatch):
    skill, version = await make_skill(db_session)
    unlisted, _ = await make_skill(db_session, status="candidate")
    not_live, _ = await make_skill(db_session, version_status="pending")
    monkeypatch.setattr(chats_api.secrets, "choice", lambda options: options[-1])
    api = make_api()
    async with api.signed_in("carol") as c:
        r = await c.post("/api/chats", json=chat_body(skill.id))
        assert r.status_code == 201
        chat_id = uuid.UUID(r.json()["id"])

        for bad in (
            chat_body(uuid.uuid4()),
            chat_body(unlisted.id),
            chat_body(not_live.id),
            chat_body(skill.id, harness="aider"),
            chat_body(skill.id, model="GPT-9"),
            chat_body(skill.id, task=""),
            chat_body(skill.id, task="   "),
            chat_body(skill.id, task="x" * 4001),
            chat_body("not-a-uuid"),
            {"skill_id": str(skill.id)},
        ):
            r = await c.post("/api/chats", json=bad)
            assert r.status_code == 400, bad
        assert (await c.post("/api/chats", json=chat_body(skill.id, task="x" * 4000))).status_code == 201

        got = (await c.get(f"/api/chats/{chat_id}")).json()

    chat = await db_session.get(Chat, chat_id)
    user = await user_by_login(db_session, "carol")
    assert chat is not None
    assert (chat.status, chat.user_id, chat.skill_version_id) == ("queued", user.id, version.id)
    assert (chat.harness, chat.model, chat.model_id) == ("claude-code", "Sonnet 5.5", "claude-sonnet-5-5")
    assert chat.task == "Build a landing page for a bakery"
    assert chat.skill_side == "b"  # from secrets.choice
    assert api.moderator.seen == ["Build a landing page for a bakery", "x" * 4000]
    assert await attempts(db_session, "carol") == [True, True]

    assert got["id"] == str(chat_id)
    assert got["status"] == "queued"
    assert got["queue_position"] >= 1
    assert got["skill"] == {
        "id": str(skill.id),
        "name": skill.name,
        "repo": skill.repo,
        "source_url": f"https://github.com/{skill.repo}/tree/{version.commit_sha}/{skill.path}",
    }
    assert (got["harness"], got["harness_label"], got["model"]) == ("claude-code", "Claude Code", "Sonnet 5.5")
    assert (got["task"], got["turn"], got["max_turns"]) == ("Build a landing page for a bakery", 1, 5)
    assert (got["is_owner"], got["can_vote"]) == (True, False)
    assert got["events"] == []
    assert got["files"] == {"a": [], "b": []}
    assert (got["failure_side"], got["failure_reason"], got["vote"], got["reveal"]) == (None, None, None, None)


async def test_daily_limit(make_api, db_session):
    skill, _ = await make_skill(db_session)
    api = make_api()
    async with api.signed_in("dave") as c:
        for _ in range(20):
            assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 201
        r = await c.post("/api/chats", json=chat_body(skill.id))
        assert r.status_code == 429
        assert r.json() == {"error": "daily_limit"}
        assert len(api.moderator.seen) == 20  # rejected before moderation

        user = await user_by_login(db_session, "dave")
        await db_session.execute(
            update(Chat).where(Chat.user_id == user.id).values(created_at=datetime.now(UTC) - timedelta(hours=25))
        )
        assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 201


async def test_paused_returns_503(make_api, db_session):
    skill, _ = await make_skill(db_session)
    before = await chat_count(db_session)
    api = make_api(settings=api_settings(daily_spend_ceiling_usd=0.0))
    async with api.signed_in("erin") as c:
        r = await c.post("/api/chats", json=chat_body(skill.id))
    assert r.status_code == 503
    assert r.json() == {"error": "paused"}
    assert await chat_count(db_session) == before


async def test_moderation_rejects(make_api, db_session):
    skill, _ = await make_skill(db_session)
    before = await chat_count(db_session)
    api = make_api(moderator=FakeModerator(ModerationResult(allowed=False, reason="Asks for a keylogger.")))
    async with api.signed_in("frank") as c:
        r = await c.post("/api/chats", json=chat_body(skill.id, task="write a keylogger"))
    assert r.status_code == 422
    assert r.json() == {"error": "moderation", "reason": "Asks for a keylogger."}
    assert await chat_count(db_session) == before
    assert await attempts(db_session, "frank") == [False]


async def test_moderation_attempts_capped(make_api, db_session):
    """A rejected task makes no chat, so moderation calls have their own daily cap (default 40)."""
    skill, _ = await make_skill(db_session)
    api = make_api(moderator=FakeModerator(ModerationResult(allowed=False, reason="No.")))
    async with api.signed_in("fred") as c:
        for _ in range(40):
            assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 422
        r = await c.post("/api/chats", json=chat_body(skill.id))
        assert r.status_code == 429
        assert r.json() == {"error": "daily_limit"}
        assert len(api.moderator.seen) == 40  # the 41st never reached the moderator
        assert await attempts(db_session, "fred") == [False] * 40

        user = await user_by_login(db_session, "fred")
        await db_session.execute(
            update(ModerationAttempt)
            .where(ModerationAttempt.user_id == user.id)
            .values(created_at=datetime.now(UTC) - timedelta(hours=25))
        )
        assert (await c.post("/api/chats", json=chat_body(skill.id))).status_code == 422
        assert len(api.moderator.seen) == 41


async def test_moderation_unavailable_fails_closed(make_api, db_session):
    skill, _ = await make_skill(db_session)
    before = await chat_count(db_session)
    api = make_api(moderator=FakeModerator(error=ModerationUnavailable("api down")))
    async with api.signed_in("gina") as c:
        r = await c.post("/api/chats", json=chat_body(skill.id))
    assert r.status_code == 503
    assert r.json() == {"error": "moderation_unavailable"}
    assert await chat_count(db_session) == before
    assert await attempts(db_session, "gina") == [False]  # an attempt that got no verdict still counts


async def add_mixed_events(session, chat_id) -> list:
    """Visible events on both sides with init and hidden rows between them; returns the visible ones in order."""
    visible = []
    await add_event(session, chat_id, "a", "init", {"session_id": "sa"})
    await add_event(session, chat_id, "b", "init", {"session_id": "sb"})
    visible.append(await add_event(session, chat_id, "a", "text", {"text": "Starting."}))
    await add_event(session, chat_id, "b", "skill_loaded", {"skill": "frontend-design"}, hidden=True)
    await add_event(
        session, chat_id, "b", "tool_call", {"summary": "Read ~/.claude/skills/frontend-design"}, hidden=True
    )
    visible.append(await add_event(session, chat_id, "b", "text", {"text": "On it."}))
    await add_event(session, chat_id, "a", "tool_result", {"is_error": False}, hidden=True)
    visible.append(await add_event(session, chat_id, "a", "tool_call", {"summary": "Write index.html"}))
    await add_event(session, chat_id, "b", "tool_result", {"is_error": False}, hidden=True)
    visible.append(await add_event(session, chat_id, "b", "text", {"text": "Done."}))
    visible.append(await add_event(session, chat_id, "a", "text", {"text": "Here is a page."}))
    return visible


async def test_get_chat_hides_hidden_events_before_vote(make_api, db_session):
    api = make_api()
    async with api.signed_in("hank") as c:
        user = await user_by_login(db_session, "hank")
        skill, version = await make_skill(db_session, name="frontend-design")
        chat = await make_chat(db_session, user=user, version=version, status="ready", skill_side="b")
        visible = await add_mixed_events(db_session, chat.id)
        r = await c.get(f"/api/chats/{chat.id}")
    body = r.json()
    # ids are positions among visible events: no gaps that would show where hidden events sit
    assert [e["id"] for e in body["events"]] == [1, 2, 3, 4, 5]
    assert body["events"] == shown(visible)
    assert "frontend-design" not in json.dumps(body["events"])
    assert body["reveal"] is None
    assert body["can_vote"] is True
    assert r.headers["cache-control"] == "private, no-store"


async def test_vote_rules(make_api, db_session):
    api = make_api()
    async with api.signed_in("ivan") as owner, api.signed_in("judy") as other, api.client() as anon:
        user = await user_by_login(db_session, "ivan")
        skill, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="running", skill_side="b")
        url = f"/api/chats/{chat.id}/vote"

        assert (await anon.post(url, json={"choice": "a"})).status_code == 401
        r = await other.post(url, json={"choice": "a"})
        assert r.status_code == 403
        r = await owner.post(url, json={"choice": "a"})
        assert r.status_code == 409
        assert (chat.vote, chat.status) == (None, "running")

        chat.status = "void"
        await db_session.flush()
        assert (await owner.post(url, json={"choice": "a"})).status_code == 409

        chat.status = "ready"
        await db_session.flush()
        assert (await owner.post(url, json={"choice": "maybe"})).status_code == 400
        r = await owner.post(url, json={"choice": "b"})
        assert r.status_code == 200
        body = r.json()
        assert body["reveal"]["skill_side"] == "b"
        assert body["reveal"]["skill_loaded"] is True
        assert body["reveal"]["outcome"] == f"That counts as a win for {skill.name}."
        assert (body["status"], body["vote"], body["can_vote"]) == ("voted", "b", False)

        assert (await owner.post(url, json={"choice": "a"})).status_code == 409
        assert (await other.post(url, json={"choice": "a"})).status_code == 403

    await db_session.refresh(chat)
    assert (chat.vote, chat.result, chat.result_source, chat.status) == ("b", "skill", "vote", "voted")
    assert chat.counted is True


async def test_every_vote_counts_if_the_skill_was_used(make_api, db_session):
    api = make_api()
    async with api.signed_in("acme-owner") as c:
        user = await user_by_login(db_session, "acme-owner")
        _, version = await make_skill(db_session, repo="ACME-OWNER/skills")
        chat = await make_chat(db_session, user=user, version=version, skill_side="a")
        r = await c.post(f"/api/chats/{chat.id}/vote", json={"choice": "bad"})
    assert r.json()["reveal"]["outcome"] == 'That counts as a tie, and as "both bad".'
    await db_session.refresh(chat)
    assert (chat.result, chat.counted) == ("bad", True)  # the repo owner's too


@pytest.mark.parametrize(
    ("result", "sentence"),
    [
        ("skill", "That counts as a win for frontend-design."),
        ("baseline", "That counts as a win for no skill."),
        ("tie", "That counts as a tie."),
        ("bad", 'That counts as a tie, and as "both bad".'),
    ],
)
def test_outcome_sentences(result, sentence):
    assert outcome_sentence(result, "frontend-design") == sentence


async def test_vote_reveals_hidden_events(make_api, db_session):
    api = make_api()
    async with api.signed_in("kate") as c:
        user = await user_by_login(db_session, "kate")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="ready", skill_side="a")
        await add_event(db_session, chat.id, "a", "init", {"session_id": "s1"})
        loaded = await add_event(db_session, chat.id, "a", "skill_loaded", {"skill": "x"}, hidden=True)
        text = await add_event(db_session, chat.id, "a", "text", {"text": "Hi"})
        before = (await c.get(f"/api/chats/{chat.id}")).json()
        assert before["events"] == shown([text])

        r = await c.post(f"/api/chats/{chat.id}/vote", json={"choice": "tie"})
        assert r.headers["cache-control"] == "private, no-store"
        voted = r.json()
        assert voted["events"] == shown([loaded, text])  # renumbered now that the hidden one is shown
        assert voted["reveal"] == {"skill_side": "a", "skill_loaded": True, "outcome": "That counts as a tie."}
        again = (await c.get(f"/api/chats/{chat.id}")).json()
        assert again["events"] == voted["events"]


async def test_stream_resumes_after_last_event_id(make_api, db_session):
    api = make_api()
    async with api.signed_in("liam") as c:
        user = await user_by_login(db_session, "liam")
        _, version = await make_skill(db_session)
        chat = await make_chat(
            db_session, user=user, version=version, status="voted", vote="a", result="skill", result_source="vote"
        )
        await add_event(db_session, chat.id, "a", "init", {"session_id": "s"})
        rows = [await add_event(db_session, chat.id, "ab"[i % 2], "text", {"text": f"line {i}"}) for i in range(2)]
        # revealed: a once-hidden event is shown now and takes a position
        rows.append(await add_event(db_session, chat.id, "a", "skill_loaded", {"skill": "x"}, hidden=True))
        rows += [await add_event(db_session, chat.id, "ab"[i % 2], "text", {"text": f"line {i}"}) for i in range(2)]
        url = f"/api/chats/{chat.id}/stream"
        async with asyncio.timeout(10):
            resumed = await c.get(url, headers={"Last-Event-ID": "3"})
            fresh = await c.get(url)
    assert resumed.status_code == 200
    assert resumed.headers["content-type"].startswith("text/event-stream")
    messages = parse_sse(resumed.text)
    sent = [m for m in messages if m["event"] == "chat"]
    assert [int(m["id"]) for m in sent] == [4, 5]
    assert [json.loads(m["data"]) for m in sent] == shown(rows)[3:]
    statuses = [json.loads(m["data"]) for m in messages if m["event"] == "status"]
    assert statuses == [{"status": "voted", "queue_position": 0}]
    assert ids(fresh.text) == [1, 2, 3, 4, 5]


async def test_stream_ignores_bad_last_event_id(make_api, db_session):
    api = make_api()
    async with api.signed_in("lena") as c:
        user = await user_by_login(db_session, "lena")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="void")
        for i in range(3):
            await add_event(db_session, chat.id, "a", "text", {"text": f"line {i}"})
        url = f"/api/chats/{chat.id}/stream"
        async with asyncio.timeout(10):
            # int64 overflow, Python's int() digit limit, negative, junk, non-ASCII digits (raw UTF-8 bytes), blank
            for bad in ("9223372036854775808", "9" * 5000, "-2", "abc", "1e3", "²".encode(), " "):
                r = await c.get(url, headers={"Last-Event-ID": bad})
                assert r.status_code == 200, bad
                assert ids(r.text) == [1, 2, 3], bad
            assert ids((await c.get(url, headers={"Last-Event-ID": "3"})).text) == []


async def test_stream_sends_only_visible_events(make_api, db_session):
    api = make_api()
    async with api.signed_in("mia") as owner, api.signed_in("ned") as other:
        user = await user_by_login(db_session, "mia")
        _, version = await make_skill(db_session)
        chat = await make_chat(
            db_session, user=user, version=version, status="void", failure={"side": "b", "reason": "infra"}
        )
        visible = await add_mixed_events(db_session, chat.id)
        url = f"/api/chats/{chat.id}/stream"
        async with asyncio.timeout(10):
            r = await owner.get(url)
            resumed = await owner.get(url, headers={"Last-Event-ID": "2"})
            assert (await other.get(url)).status_code == 404
        body = (await owner.get(f"/api/chats/{chat.id}")).json()
    sent = [m for m in parse_sse(r.text) if m["event"] == "chat"]
    assert [int(m["id"]) for m in sent] == [1, 2, 3, 4, 5]
    assert [json.loads(m["data"]) for m in sent] == shown(visible)
    assert ids(resumed.text) == [3, 4, 5]
    assert body["events"] == shown(visible)
    assert (body["failure_side"], body["failure_reason"], body["reveal"]) == ("b", "infra", None)


async def test_stream_follows_a_running_chat(committed):
    api = Api(committed.maker)
    login = committed.login()
    async with api.signed_in(login) as owner:
        async with committed.maker() as s:
            user = await user_by_login(s, login)
            _, version = await committed.skill(s)
            chat = await make_chat(s, user=user, version=version, status="running")
            await s.commit()

        async def run_chat() -> list:
            await asyncio.sleep(0.3)
            async with committed.maker() as s:
                first = await add_event(s, chat.id, "a", "text", {"text": "Working"})
                await add_event(s, chat.id, "a", "skill_loaded", {"skill": "x"}, hidden=True)
                await s.commit()
            await asyncio.sleep(0.6)
            async with committed.maker() as s:
                second = await add_event(s, chat.id, "b", "text", {"text": "Also working"})
                await s.commit()
            await asyncio.sleep(0.6)
            async with committed.maker() as s:
                await s.execute(update(Chat).where(Chat.id == chat.id).values(status="auto", result="skill"))
                await s.commit()
            return [first, second]

        async with asyncio.timeout(10):
            worker = asyncio.create_task(run_chat())
            r = await owner.get(f"/api/chats/{chat.id}/stream")
            visible = await worker

    messages = parse_sse(r.text)
    # positions continue across polls with no gap for the hidden event; it isn't sent when the reveal comes
    sent = [m for m in messages if m["event"] == "chat"]
    assert [json.loads(m["data"]) for m in sent] == shown(visible)
    assert [int(m["id"]) for m in sent] == [1, 2]
    statuses = [json.loads(m["data"]) for m in messages if m["event"] == "status"]
    assert statuses[-1] == {"status": "auto", "queue_position": 0}
    assert {s["status"] for s in statuses} <= {"running", "auto"}
    assert all(a != b for a, b in zip(statuses, statuses[1:], strict=False))


async def test_stream_sends_a_sides_files_as_soon_as_they_are_stored(committed):
    api = Api(committed.maker)
    login = committed.login()
    async with api.signed_in(login) as owner:
        async with committed.maker() as s:
            user = await user_by_login(s, login)
            _, version = await committed.skill(s)
            chat = await make_chat(s, user=user, version=version, status="running")
            await s.commit()

        async def run_chat() -> None:
            await asyncio.sleep(0.4)
            async with committed.maker() as s:
                key = file_key(chat.id, "a", "deck.pptx")
                s.add(ChatFile(chat_id=chat.id, side="a", path="deck.pptx", size=2, storage_key=key))
                await s.commit()
            await asyncio.sleep(0.6)
            async with committed.maker() as s:
                await s.execute(update(Chat).where(Chat.id == chat.id).values(status="ready"))
                await s.commit()
            await asyncio.sleep(0.6)
            async with committed.maker() as s:
                await s.execute(update(Chat).where(Chat.id == chat.id).values(status="void"))
                await s.commit()

        async with asyncio.timeout(10):
            worker = asyncio.create_task(run_chat())
            r = await owner.get(f"/api/chats/{chat.id}/stream")
            await worker

    messages = parse_sse(r.text)
    files = [json.loads(m["data"]) for m in messages if m["event"] == "files"]
    assert files == [{"a": [], "b": []}, {"a": ["deck.pptx"], "b": []}]
    # the files came while the chat was still running
    order = [m["event"] if m["event"] != "status" else json.loads(m["data"])["status"] for m in messages]
    assert order.index("files", 1) < order.index("ready")


async def test_file_preview_is_sandboxed(make_api, db_session):
    api = make_api()
    async with api.signed_in("olga") as c, api.client() as anon:
        user = await user_by_login(db_session, "olga")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="ready")
        for side, path, data in (("a", "site/index.html", b"<h1>hi</h1>"), ("a", "logo.png", b"\x89PNG")):
            key = file_key(chat.id, side, path)
            await api.files.put(key, data)
            db_session.add(ChatFile(chat_id=chat.id, side=side, path=path, size=len(data), storage_key=key))
        await db_session.flush()
        base = f"/api/chats/{chat.id}/files"

        r = await c.get(f"{base}/a/site/index.html")
        assert r.status_code == 200
        assert r.content == b"<h1>hi</h1>"
        assert r.headers["content-security-policy"] == "sandbox allow-scripts"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["content-type"].startswith("text/html")
        assert r.headers["cache-control"] == "private, no-store"
        assert "content-disposition" not in r.headers

        png = await c.get(f"{base}/a/logo.png")
        assert png.status_code == 200
        assert png.headers["content-type"] == "image/png"
        assert png.headers["content-disposition"].startswith("attachment")
        assert png.headers["content-security-policy"] == "sandbox allow-scripts"
        assert png.headers["cache-control"] == "private, no-store"

        # httpx (like a browser) resolves a literal "../" before sending, so the dots are percent-encoded here;
        # the server then sees ".." in the path. "x/../site/index.html" would hit a real file if it normalised.
        for bad in (
            "a/x/%2e%2e/site/index.html",
            "a/%2e%2e/a/site/index.html",
            "a/site/%2e%2e/%2e%2e/secret",
            "a/..%2f..%2fetc/passwd",
            "c/site/index.html",
            "b/site/index.html",
            "a/missing.html",
        ):
            assert (await c.get(f"{base}/{bad}")).status_code == 404, bad
        assert (await anon.get(f"{base}/a/site/index.html")).status_code == 404  # not public before the vote

        body = (await c.get(f"/api/chats/{chat.id}")).json()
        assert body["files"] == {"a": ["logo.png", "site/index.html"], "b": []}


async def test_chat_visibility(committed):
    api = Api(committed.maker)
    login = committed.login()
    async with api.signed_in(login) as owner, api.client() as anon:
        async with committed.maker() as s:
            user = await user_by_login(s, login)
            _, version = await committed.skill(s)
            chat = await make_chat(s, user=user, version=version, status="ready")
            await s.commit()
        url = f"/api/chats/{chat.id}"

        assert (await anon.get(url)).status_code == 404
        assert (await anon.get(f"{url}/stream")).status_code == 404
        assert (await owner.get(url)).status_code == 200
        assert (await owner.post(f"{url}/vote", json={"choice": "a"})).status_code == 200

        public = await anon.get(url)
        assert public.status_code == 200
        body = public.json()
        assert (body["is_owner"], body["can_vote"], body["reveal"]["skill_side"]) == (False, False, "a")

        result = await asyncio.to_thread(
            CliRunner().invoke,
            cli_app,
            ["chat", "hide", str(chat.id)],
            env={"GGSKILLS_DATABASE_URL": committed.url, "GGSKILLS_SECRET_KEY": SECRET},
        )
        assert result.exit_code == 0, result.output
        assert (await anon.get(url)).status_code == 404
        async with asyncio.timeout(10):
            assert (await anon.get(f"{url}/stream")).status_code == 404
        assert (await owner.get(url)).status_code == 200  # the owner can always read it

    async with committed.maker() as s:
        assert (await s.get_one(Chat, chat.id)).hidden is True


async def test_unknown_chat_is_404(make_api):
    async with make_api().client() as c:
        assert (await c.get(f"/api/chats/{uuid.uuid4()}")).status_code == 404
        assert (await c.get("/api/chats/not-a-uuid")).status_code == 404
        assert (await c.get(f"/api/chats/{uuid.uuid4()}/stream")).status_code == 404


async def test_my_chats(make_api, db_session):
    api = make_api()
    async with api.signed_in("pete") as c, api.client() as anon:
        assert (await anon.get("/api/my/chats")).status_code == 401
        user = await user_by_login(db_session, "pete")
        stranger = await make_user(db_session)
        _, version = await make_skill(db_session)
        now = datetime.now(UTC)
        mine = [
            await make_chat(
                db_session,
                user=user,
                version=version,
                task=f"task {i} " + "y" * 80,
                created_at=now - timedelta(hours=i),
            )
            for i in range(32)
        ]
        await make_chat(db_session, user=stranger, version=version)
        r = await c.get("/api/my/chats")
        assert r.headers["cache-control"] == "private, no-store"
        body = r.json()
    assert [b["id"] for b in body] == [str(b.id) for b in mine[:30]]
    assert body[0]["title"] == ("task 0 " + "y" * 80)[:60]
    assert datetime.fromisoformat(body[0]["created_at"]) == mine[0].created_at


# --- follow-ups ----------------------------------------------------------------------------------------------------


async def followups(session, chat_id) -> list[tuple[int, str, str]]:
    rows = await session.scalars(
        select(ChatFollowup).where(ChatFollowup.chat_id == chat_id).order_by(ChatFollowup.created_at)
    )
    return [(f.turn, f.text, f.status) for f in rows.all()]


async def test_followup_rules(make_api, db_session):
    api = make_api()
    async with api.signed_in("olga") as owner, api.signed_in("pete") as other, api.client() as anon:
        user = await user_by_login(db_session, "olga")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="running")
        url = f"/api/chats/{chat.id}/messages"

        assert (await anon.post(url, json={"text": "Add a footer"})).status_code == 401
        assert (await other.post(url, json={"text": "Add a footer"})).status_code == 403
        r = await owner.post(url, json={"text": "Add a footer"})
        assert (r.status_code, r.json()) == (409, {"error": "not_ready"})

        chat.status = "ready"
        await db_session.flush()
        assert (await owner.post(url, json={"text": "   "})).status_code == 400
        r = await owner.post(url, json={"text": "Add a footer"})
        assert r.status_code == 202
        await db_session.refresh(chat)
        assert (chat.status, chat.turn) == ("running", 2)
        assert await followups(db_session, chat.id) == [(2, "Add a footer", "queued")]
        assert api.moderator.seen[-1] == "Add a footer"

        chat.status, chat.turn = "ready", 5  # max_turns is 5
        await db_session.flush()
        r = await owner.post(url, json={"text": "One more"})
        assert (r.status_code, r.json()) == (409, {"error": "max_turns"})

        chat.turn, chat.vote, chat.status = 2, "a", "voted"
        await db_session.flush()
        assert (await owner.post(url, json={"text": "One more"})).status_code == 409


async def test_chat_lists_the_follow_ups_sent(make_api, db_session):
    api = make_api()
    async with api.signed_in("ursa") as owner:
        user = await user_by_login(db_session, "ursa")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="ready")
        assert (await owner.get(f"/api/chats/{chat.id}")).json()["messages"] == []
        r = await owner.post(f"/api/chats/{chat.id}/messages", json={"text": "Make it a PDF instead"})
        assert r.json() == {"turn": 2}
        body = (await owner.get(f"/api/chats/{chat.id}")).json()
    assert body["task"] == chat.task
    assert body["messages"] == [{"turn": 2, "text": "Make it a PDF instead"}]


async def test_followup_closed_once_sandboxes_are_gone(make_api, db_session):
    api = make_api()
    async with api.signed_in("quin") as owner:
        user = await user_by_login(db_session, "quin")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, sandboxes_closed_at=datetime.now(UTC))
        r = await owner.post(f"/api/chats/{chat.id}/messages", json={"text": "Add a footer"})
    assert (r.status_code, r.json()) == (409, {"error": "follow_up_closed"})


async def test_followup_is_moderated_like_a_new_chat(make_api, db_session):
    rejecting = make_api(moderator=FakeModerator(ModerationResult(allowed=False, reason="Asks for malware.")))
    async with rejecting.signed_in("rita") as owner:
        user = await user_by_login(db_session, "rita")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version)
        r = await owner.post(f"/api/chats/{chat.id}/messages", json={"text": "now add a keylogger"})
    assert (r.status_code, r.json()) == (422, {"error": "moderation", "reason": "Asks for malware."})
    await db_session.refresh(chat)
    assert (chat.status, chat.turn) == ("ready", 1)
    assert await followups(db_session, chat.id) == []
    assert await attempts(db_session, "rita") == [False]

    down = make_api(moderator=FakeModerator(error=ModerationUnavailable("api down")))
    async with down.signed_in("rita") as owner:
        r = await owner.post(f"/api/chats/{chat.id}/messages", json={"text": "Add a footer"})
    assert (r.status_code, r.json()) == (503, {"error": "moderation_unavailable"})


async def test_followup_paused_at_spend_ceiling(make_api, db_session):
    api = make_api(settings=api_settings(daily_spend_ceiling_usd=0.0))
    async with api.signed_in("sam") as owner:
        user = await user_by_login(db_session, "sam")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version)
        r = await owner.post(f"/api/chats/{chat.id}/messages", json={"text": "Add a footer"})
    assert (r.status_code, r.json()) == (503, {"error": "paused"})


async def test_can_follow_up(make_api, db_session):
    api = make_api()
    async with api.signed_in("tina") as owner, api.signed_in("uma") as other:
        user = await user_by_login(db_session, "tina")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version)
        url = f"/api/chats/{chat.id}"
        assert (await owner.get(url)).json()["can_follow_up"] is True

        chat.status, chat.vote = "auto", None
        await db_session.flush()
        assert (await other.get(url)).json()["can_follow_up"] is False  # public after a final status, never theirs
        chat.status = "ready"
        chat.turn = 5
        await db_session.flush()
        assert (await owner.get(url)).json()["can_follow_up"] is False
        chat.turn, chat.sandboxes_closed_at = 1, datetime.now(UTC)
        await db_session.flush()
        assert (await owner.get(url)).json()["can_follow_up"] is False


async def test_vote_asks_the_worker_to_close_the_sandboxes(make_api, db_session):
    api = make_api()
    async with api.signed_in("vera") as owner:
        user = await user_by_login(db_session, "vera")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version)
        assert (await owner.post(f"/api/chats/{chat.id}/vote", json={"choice": "a"})).status_code == 200
    assert await db_session.get(ChatClosure, chat.id) is not None


async def test_preview_link_serves_files_without_a_cookie(make_api, db_session):
    api = make_api()
    async with api.signed_in("pia") as c, api.client() as anon:
        user = await user_by_login(db_session, "pia")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="ready")
        for path, data in (("index.html", b'<script type="module" src="src/app.js"></script>'), ("src/app.js", b"1")):
            key = file_key(chat.id, "b", path)
            await api.files.put(key, data)
            db_session.add(ChatFile(chat_id=chat.id, side="b", path=path, size=len(data), storage_key=key))
        await db_session.flush()

        preview = (await c.get(f"/api/chats/{chat.id}")).json()["preview"]
        js = await anon.get(f"{preview['b']}/src/app.js")
        assert js.status_code == 200
        assert js.headers["content-type"].startswith("text/javascript")
        assert js.headers["access-control-allow-origin"] == "*"
        page = await anon.get(f"{preview['b']}/index.html")
        assert page.headers["content-security-policy"] == "sandbox allow-scripts"
        assert "content-disposition" not in page.headers

        # The link is for one side, and a forged or expired key gets nothing.
        assert (await anon.get(preview["b"].replace("/b/", "/a/") + "/index.html")).status_code == 404
        forged = preview["b"].rsplit("-", 1)[0] + "-" + "0" * 32
        assert (await anon.get(f"{forged}/index.html")).status_code == 404
        expired = f"/api/preview/{chat.id}/b/1-{'0' * 32}/index.html"
        assert (await anon.get(expired)).status_code == 404


async def test_skill_name_is_masked_until_the_vote(make_api, db_session):
    api = make_api()
    async with api.signed_in("quinn") as c:
        user = await user_by_login(db_session, "quinn")
        _, version = await make_skill(db_session, name="frontend-design")
        chat = await make_chat(db_session, user=user, version=version, status="ready")
        db_session.add_all(
            [
                ChatEvent(chat_id=chat.id, side="a", turn=1, kind="text", payload={"text": "Frontend Design done"}),
                ChatEvent(
                    chat_id=chat.id,
                    side="b",
                    turn=1,
                    kind="tool_call",
                    payload={"tool": "Bash", "summary": "ls", "input": {"description": "frontend-design check"}},
                ),
            ]
        )
        await db_session.flush()

        before = (await c.get(f"/api/chats/{chat.id}")).json()["events"]
        assert before[0]["payload"]["text"] == "[skill] done"
        assert before[1]["payload"]["input"]["description"] == "[skill] check"

        await db_session.execute(update(Chat).where(Chat.id == chat.id).values(status="voted", vote="a"))
        await db_session.flush()
        after = (await c.get(f"/api/chats/{chat.id}")).json()["events"]
        assert after[0]["payload"]["text"] == "Frontend Design done"


async def test_stop_ends_a_running_chat_without_counting_it(make_api, db_session):
    api = make_api()
    async with api.signed_in("sami") as owner, api.signed_in("other") as stranger:
        user = await user_by_login(db_session, "sami")
        _, version = await make_skill(db_session)
        chat = await make_chat(db_session, user=user, version=version, status="running", turn=2)
        db_session.add(ChatFollowup(chat_id=chat.id, turn=2, text="Add a footer"))
        await db_session.flush()

        assert (await stranger.post(f"/api/chats/{chat.id}/stop")).status_code == 403
        r = await owner.post(f"/api/chats/{chat.id}/stop")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "void" and body["failure_reason"] == "stopped"
        assert body["can_vote"] is False and body["can_follow_up"] is False

        await db_session.refresh(chat)
        assert chat.counted is False
        followups = (await db_session.scalars(select(ChatFollowup.status).where(ChatFollowup.chat_id == chat.id))).all()
        assert followups == ["done"]
        assert await db_session.get(ChatClosure, chat.id) is not None
        # a finished chat can't be stopped
        assert (await owner.post(f"/api/chats/{chat.id}/stop")).json()["error"] == "not_running"


async def test_create_a_chat_that_just_uses_the_skill(make_api, db_session, monkeypatch):
    skill, _ = await make_skill(db_session)
    monkeypatch.setattr(chats_api.secrets, "choice", lambda options: options[-1])
    api = make_api()
    async with api.signed_in("uma") as c:
        used = await c.post("/api/chats", json=chat_body(skill.id, mode="use"))
        tested = await c.post("/api/chats", json=chat_body(skill.id, mode="test"))
        plain = await c.post("/api/chats", json=chat_body(skill.id))
        assert (await c.post("/api/chats", json=chat_body(skill.id, mode="maybe"))).status_code == 400
        got = (await c.get(f"/api/chats/{used.json()['id']}")).json()
    assert (used.status_code, tested.status_code, plain.status_code) == (201, 201, 201)

    chats = {
        name: await db_session.get(Chat, uuid.UUID(r.json()["id"]))
        for name, r in (("used", used), ("tested", tested), ("plain", plain))
    }
    # the one agent of a chat that uses the skill is side a, whatever the draw would have said
    assert (chats["used"].mode, chats["used"].skill_side) == ("use", "a")
    assert (chats["tested"].mode, chats["tested"].skill_side) == ("test", "b")
    assert chats["plain"].mode == "test"
    assert (got["mode"], got["can_vote"], got["reveal"]) == ("use", False, None)


async def test_a_use_chat_shows_everything_to_its_owner_and_nothing_to_others(make_api, db_session):
    api = make_api()
    async with api.signed_in("vera") as owner, api.signed_in("walt") as other, api.client() as anon:
        user = await user_by_login(db_session, "vera")
        _, version = await make_skill(db_session, name="frontend-design")
        chat = await make_chat(db_session, user=user, version=version, status="ready", skill_side="a", mode="use")
        rows = [
            await add_event(db_session, chat.id, "a", "init", {"session_id": "sa"}),
            await add_event(db_session, chat.id, "a", "skill_loaded", {"skill": "frontend-design"}, hidden=True),
            await add_event(db_session, chat.id, "a", "text", {"text": "Using frontend-design now."}),
        ]
        body = (await owner.get(f"/api/chats/{chat.id}")).json()
        vote = await owner.post(f"/api/chats/{chat.id}/vote", json={"choice": "a"})
        assert (await other.get(f"/api/chats/{chat.id}")).status_code == 404
        assert (await anon.get(f"/api/chats/{chat.id}")).status_code == 404

        chat.status = "void"
        chat.failure = {"side": "a", "reason": "timeout"}
        await db_session.flush()
        async with asyncio.timeout(10):
            streamed = await owner.get(f"/api/chats/{chat.id}/stream")
            assert (await other.get(f"/api/chats/{chat.id}/stream")).status_code == 404

    # nothing is hidden or masked: the skill isn't a secret when you chose to use it
    assert body["events"] == shown(rows[1:])
    assert body["mode"] == "use"
    assert (body["can_vote"], body["can_follow_up"], body["reveal"]) == (False, True, None)
    assert vote.status_code == 409
    assert [json.loads(m["data"]) for m in parse_sse(streamed.text) if m["event"] == "chat"] == shown(rows[1:])
    await db_session.refresh(chat)
    assert (chat.vote, chat.counted) == (None, False)
