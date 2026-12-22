from ggskills.harness.events import Event
from ggskills.rounds.stream import FLUSH_S, EventStream


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def delta(text: str) -> Event:
    return Event("text_delta", {"text": text})


def test_batches_deltas_and_keeps_the_whole_message():
    clock = Clock()
    stream = EventStream(clock)
    assert stream.feed([delta("Hel")]) == [delta("Hel")]
    assert stream.feed([delta("lo")]) == []  # within the flush window
    clock.now += FLUSH_S
    assert stream.feed([delta(" world")]) == [delta("lo world")]
    final = Event("text", {"text": "Hello world"})
    assert stream.feed([final]) == [final]
    assert stream.finish() == []


def test_a_message_never_finished_is_kept_before_the_next_event():
    stream = EventStream(Clock())
    stream.feed([delta("# Ti"), delta("tle\n\nBody")])
    done = Event("done", {"duration_ms": 1})
    assert stream.feed([done]) == [Event("text", {"text": "# Title\n\nBody"}), done]
    stream.feed([delta("partial")])
    assert stream.finish() == [Event("text", {"text": "partial"})]
