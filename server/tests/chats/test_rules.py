from datetime import UTC, datetime, timedelta
from typing import Any

from ggskills.chats.rules import (
    Outcome,
    SideOutcome,
    classify_outcome,
    classify_single,
    is_counted,
    mask_skill,
    name_leaked,
    result_from_vote,
    sides_for,
    skill_name_pattern,
    visible_events,
)
from ggskills.db.models import ChatEvent

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def row(kind: str, *, hidden: bool = False, side: str = "a", **payload: Any) -> ChatEvent:
    return ChatEvent(side=side, turn=1, kind=kind, payload=payload, hidden_before_vote=hidden)


def test_result_from_vote():
    assert result_from_vote("a", "a") == "skill"
    assert result_from_vote("a", "b") == "baseline"
    assert result_from_vote("b", "b") == "skill"
    assert result_from_vote("b", "a") == "baseline"
    assert result_from_vote("tie", "a") == "tie"
    assert result_from_vote("tie", "b") == "tie"
    assert result_from_vote("bad", "a") == "bad"
    assert result_from_vote("bad", "b") == "bad"


# skill on side a
OUTCOMES: dict[tuple[SideOutcome, SideOutcome], Outcome] = {
    ("ok", "ok"): Outcome("ready", None),
    ("ok", "agent_failed"): Outcome("auto", "skill"),
    ("ok", "infra_failed"): Outcome("void", None),
    ("agent_failed", "ok"): Outcome("auto", "baseline"),
    ("agent_failed", "agent_failed"): Outcome("void", None),
    ("agent_failed", "infra_failed"): Outcome("void", None),
    ("infra_failed", "ok"): Outcome("void", None),
    ("infra_failed", "agent_failed"): Outcome("void", None),
    ("infra_failed", "infra_failed"): Outcome("void", None),
}


def test_classify_outcome_table():
    assert len(OUTCOMES) == 9
    for (a, b), expected in OUTCOMES.items():
        assert classify_outcome(a, b, "a") == expected, (a, b)
    # the same table with the skill on side b: auto results flip
    assert classify_outcome("ok", "agent_failed", "b") == Outcome("auto", "baseline")
    assert classify_outcome("agent_failed", "ok", "b") == Outcome("auto", "skill")
    assert classify_outcome("ok", "ok", "b") == Outcome("ready", None)
    assert classify_outcome("infra_failed", "ok", "b") == Outcome("void", None)


def test_classify_single_side():
    # a chat that just uses the skill has one side: it finishes and waits for follow-ups, or it fails and is void
    assert classify_single("ok") == Outcome("ready", None)
    assert classify_single("agent_failed") == Outcome("void", None)
    assert classify_single("infra_failed") == Outcome("void", None)


def test_sides_for_mode():
    assert sides_for("test") == ("a", "b")
    assert sides_for("use") == ("a",)


def test_is_counted():
    old = NOW - timedelta(days=400)
    # a 10-day-old account
    assert not is_counted(
        skill_loaded=True,
        voter_github_created_at=NOW - timedelta(days=10),
        voter_login="someone",
        skill_repo="anthropics/skills",
        now=NOW,
    )
    # the repo owner, compared case-insensitively
    assert not is_counted(
        skill_loaded=True,
        voter_github_created_at=old,
        voter_login="anthropics",
        skill_repo="anthropics/skills",
        now=NOW,
    )
    assert not is_counted(
        skill_loaded=True,
        voter_github_created_at=old,
        voter_login="Anthropics",
        skill_repo="anthropics/skills",
        now=NOW,
    )
    # the skill didn't load, or nobody knows whether it did
    assert not is_counted(
        skill_loaded=False, voter_github_created_at=old, voter_login="someone", skill_repo="anthropics/skills", now=NOW
    )
    assert not is_counted(
        skill_loaded=None, voter_github_created_at=old, voter_login="someone", skill_repo="anthropics/skills", now=NOW
    )
    # an ordinary 400-day-old account
    assert is_counted(
        skill_loaded=True, voter_github_created_at=old, voter_login="someone", skill_repo="anthropics/skills", now=NOW
    )
    # exactly 30 days old is old enough
    assert is_counted(
        skill_loaded=True,
        voter_github_created_at=NOW - timedelta(days=30),
        voter_login="someone",
        skill_repo="anthropics/skills",
        now=NOW,
    )


def test_visible_events_hides_until_reveal():
    rows = [
        row("init", session_id="s1", version="1.0"),
        row("skill_loaded", hidden=True, skill="frontend-design"),
        row("text", text="hello"),
        row("tool_call", hidden=True, tool="Read", summary="/home/agent/.claude/skills/frontend-design/SKILL.md"),
        row("tool_call", tool="Write", summary="index.html"),
        row("done", duration_ms=5),
    ]
    before = visible_events(rows, revealed=False)
    assert [r.kind for r in before] == ["text", "tool_call", "done"]
    assert all(not r.hidden_before_vote for r in before)
    after = visible_events(rows, revealed=True)
    assert [r.kind for r in after] == ["skill_loaded", "text", "tool_call", "tool_call", "done"]
    assert after[0] is rows[1]


def test_name_leaked():
    name = "frontend-design"
    quiet = [
        row("init", session_id="frontend-design", version="1"),  # init is never shown
        row("skill_loaded", hidden=True, skill=name),
        row("tool_call", hidden=True, tool="Read", summary=f"/home/agent/.claude/skills/{name}/SKILL.md"),
        row("text", text="Building the page now."),
        row("tool_call", tool="Bash", summary="npm run build"),
        row("tool_result", is_error=False),
        row("done", duration_ms=1),
    ]
    assert name_leaked(quiet, name) is False
    assert name_leaked([*quiet, row("text", text="I'll use the Frontend-Design skill.")], name) is True
    assert name_leaked([*quiet, row("tool_call", side="b", tool="Bash", summary=f"ls ~/{name}")], name) is True
    assert name_leaked([], name) is False


def test_name_leaked_in_file_path():
    files = {"index.html": b"<h1>hi</h1>", "docs/FRONTEND-DESIGN-notes.md": b"plain notes"}
    assert name_leaked([], "frontend-design", files) is True
    assert name_leaked([], "frontend-design", {"index.html": b"<h1>hi</h1>"}) is False


def test_name_leaked_in_file_content():
    files = {"index.html": b"<!-- built with the Frontend-Design skill -->\n<h1>hi</h1>"}
    assert name_leaked([], "frontend-design", files) is True
    assert name_leaked([], "frontend-design", {"index.html": "<h1>café</h1>".encode()}) is False


def test_name_leaked_ignores_binary_files():
    # not valid UTF-8, so nothing the visitor reads as text
    blob = b"\x89PNG\r\n\x1a\n\xff\xfe frontend-design \x00\xff"
    assert name_leaked([], "frontend-design", {"logo.png": blob}) is False


def test_name_leaked_in_tool_inputs_outputs_and_split_stream_chunks():
    name = "frontend-design"
    call = row("tool_call", tool="Write", summary="index.html", input={"content": "<!-- frontend-design -->"})
    assert name_leaked([call], name) is True
    assert name_leaked([row("tool_result", is_error=False, output="frontend-design loaded")], name) is True
    split = [row("text_delta", text="Using front"), row("text_delta", text="end-design now")]
    assert name_leaked(split, name) is True
    other_sides = [row("text_delta", text="Using front"), row("text_delta", side="b", text="end-design now")]
    assert name_leaked(other_sides, name) is False
    assert name_leaked([row("tool_result", hidden=True, output="frontend-design")], name) is False


def test_mask_skill_matches_the_name_as_a_word_in_any_form():
    pattern = skill_name_pattern("frontend-design")
    text = "Using Frontend Design (frontend_design) from skills/frontend-design/SKILL.md; not frontend-designer."
    assert mask_skill(text, pattern) == "Using [skill] ([skill]) from skills/[skill]/SKILL.md; not frontend-designer."
    tdd = skill_name_pattern("tdd")
    payload = {"title": "Activating TDD Skill", "input": {"command": "npm test"}, "n": 3, "list": ["tdd cycle"]}
    assert mask_skill(payload, tdd) == {
        "title": "Activating [skill] Skill",
        "input": {"command": "npm test"},
        "n": 3,
        "list": ["[skill] cycle"],
    }
    assert mask_skill("Stdd and tdds stay", tdd) == "Stdd and tdds stay"
    assert mask_skill("x", None) == "x"
