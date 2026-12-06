"""Shapes one side's parsed events before they are stored and streamed to the browser.

- Streamed text (text_delta) is batched so a turn writes a few rows a second, not one per token.
- A harness that only streams (Gemini) gets one text event per message, made from its chunks, so the
  answer reads the same as from a harness that sends whole messages (Claude Code, Codex).
- A tool result inherits its call's hidden flag: a hidden call's output would otherwise show what was hidden.
"""

import time
from collections.abc import Callable
from dataclasses import replace

from ggskills.harness.events import Event, mentions_skill_dir

FLUSH_S = 0.25


class SideStream:
    def __init__(self, skill_dir: str | None, clock: Callable[[], float] = time.monotonic) -> None:
        self.skill_dir = skill_dir
        self.clock = clock
        self.message = ""  # text streamed so far in the current message
        self.pending = ""  # streamed text not yet emitted
        self.hidden = False  # whether the current message is hidden
        self.last_flush = 0.0
        self.hidden_calls: set[str] = set()

    def feed(self, events: list[Event]) -> list[Event]:
        out: list[Event] = []
        for event in events:
            if event.kind == "text_delta":
                text = str(event.payload.get("text", ""))
                self.message += text
                self.pending += text
                self.hidden = (
                    self.hidden or event.hidden_before_vote or mentions_skill_dir(self.message, self.skill_dir)
                )
                if self.clock() - self.last_flush >= FLUSH_S:
                    out.extend(self._flush())
                continue
            if event.kind == "text":
                # The whole message supersedes its chunks.
                self._reset()
                out.append(event)
                continue
            out.extend(self.finish())
            out.append(self._tool_visibility(event))
        return out

    def finish(self) -> list[Event]:
        """Ends the current streamed message, if any, as one text event."""
        if not self.message:
            return []
        hidden = self.hidden or mentions_skill_dir(self.message, self.skill_dir)
        event = Event("text", {"text": self.message}, hidden)
        self._reset()
        return [event]

    def _flush(self) -> list[Event]:
        self.last_flush = self.clock()
        if not self.pending:
            return []
        event = Event("text_delta", {"text": self.pending}, self.hidden)
        self.pending = ""
        return [event]

    def _reset(self) -> None:
        self.message = ""
        self.pending = ""
        self.hidden = False

    def _tool_visibility(self, event: Event) -> Event:
        call_id = event.payload.get("call_id")
        if not call_id:
            return event
        if event.kind == "tool_call" and event.hidden_before_vote:
            self.hidden_calls.add(call_id)
        elif event.kind == "tool_result" and call_id in self.hidden_calls and not event.hidden_before_vote:
            return replace(event, hidden_before_vote=True)
        return event
