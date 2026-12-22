"""Shapes a turn's parsed events before they are stored and streamed to the browser: streamed text is batched, so a
turn writes a few rows a second and not one per token."""

import time
from collections.abc import Callable

from ggskills.harness.events import Event

FLUSH_S = 0.25


class EventStream:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.message = ""  # text streamed so far in the current message
        self.pending = ""  # streamed text not yet emitted
        self.last_flush = 0.0

    def feed(self, events: list[Event]) -> list[Event]:
        out: list[Event] = []
        for event in events:
            if event.kind == "text_delta":
                text = str(event.payload.get("text", ""))
                self.message += text
                self.pending += text
                if self.clock() - self.last_flush >= FLUSH_S:
                    self.last_flush = self.clock()
                    out.append(Event("text_delta", {"text": self.pending}))
                    self.pending = ""
                continue
            if event.kind == "text":
                # the whole message replaces its chunks
                self._reset()
            else:
                out.extend(self.finish())
            out.append(event)
        return out

    def finish(self) -> list[Event]:
        """Ends the current streamed message, if any, as one text event."""
        if not self.message:
            return []
        event = Event("text", {"text": self.message})
        self._reset()
        return [event]

    def _reset(self) -> None:
        self.message = ""
        self.pending = ""
