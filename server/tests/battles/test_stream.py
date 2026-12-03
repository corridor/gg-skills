from ggskills.battles.stream import FLUSH_S, SideStream
from ggskills.harness.events import Event

SKILL_DIR = "/home/agent/.claude/skills/frontend-design"


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def delta(text: str, hidden: bool = False) -> Event:
    return Event("text_delta", {"text": text}, hidden)


def test_batches_deltas_and_keeps_the_whole_message():
    clock = Clock()
    stream = SideStream(None, clock)
    first = stream.feed([delta("Hel")])
    assert [e.payload["text"] for e in first] == ["Hel"]
    assert stream.feed([delta("lo")]) == []  # within the flush window
    clock.now += FLUSH_S
    assert [e.payload["text"] for e in stream.feed([delta(" world")])] == ["lo world"]
    final = Event("text", {"text": "Hello world"})
    assert stream.feed([final]) == [final]
    assert stream.finish() == []


def test_joins_a_streamed_only_message_before_the_next_event():
    stream = SideStream(None, Clock())
    stream.feed([delta("# Ti"), delta("tle\n\nBody")])
    done = Event("done", {"duration_ms": 1})
    out = stream.feed([done])
    assert [(e.kind, e.payload) for e in out] == [("text", {"text": "# Title\n\nBody"}), ("done", {"duration_ms": 1})]


def test_finish_flushes_an_unfinished_message():
    stream = SideStream(None, Clock())
    stream.feed([delta("partial")])
    assert [(e.kind, e.payload["text"]) for e in stream.finish()] == [("text", "partial")]


def test_hides_a_message_once_its_text_mentions_the_skill_dir():
    clock = Clock()
    stream = SideStream(SKILL_DIR, clock)
    assert stream.feed([delta("Reading .claude/skills/front")])[0].hidden_before_vote is False
    clock.now += FLUSH_S
    assert stream.feed([delta("end-design/SKILL.md")])[0].hidden_before_vote is True
    assert stream.finish()[0].hidden_before_vote is True


def test_a_hidden_calls_result_is_hidden():
    stream = SideStream(SKILL_DIR, Clock())
    call = Event("tool_call", {"tool": "Skill", "summary": "Skill", "call_id": "t1", "input": {}}, True)
    shown = Event("tool_call", {"tool": "Bash", "summary": "ls", "call_id": "t2", "input": {}})
    out = stream.feed(
        [
            call,
            shown,
            Event("tool_result", {"is_error": False, "call_id": "t1", "output": "Launching skill: frontend-design"}),
            Event("tool_result", {"is_error": False, "call_id": "t2", "output": "index.html"}),
        ]
    )
    assert [e.hidden_before_vote for e in out] == [True, False, True, False]
