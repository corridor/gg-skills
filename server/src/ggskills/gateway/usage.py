import json
from typing import Any


class _Meter:
    """Incrementally parses an SSE stream (or a plain JSON body) and tracks token usage."""

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self._buf = b""

    def feed(self, chunk: bytes) -> None:
        self._buf += chunk
        *lines, self._buf = self._buf.split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(data, dict):
                    self._event(data)

    def feed_json(self, body: bytes) -> None:
        try:
            data = json.loads(body)
        except ValueError:
            return
        if isinstance(data, dict):
            self._body(data)

    def _event(self, data: dict[str, Any]) -> None:
        raise NotImplementedError

    def _body(self, data: dict[str, Any]) -> None:
        raise NotImplementedError


class AnthropicMeter(_Meter):
    def _event(self, data: dict[str, Any]) -> None:
        kind = data.get("type")
        if kind == "message_start":
            self.input_tokens = self._input((data.get("message") or {}).get("usage"))
        elif kind == "message_delta":
            out = (data.get("usage") or {}).get("output_tokens")
            if isinstance(out, int):
                self.output_tokens = out

    def _body(self, data: dict[str, Any]) -> None:
        usage = data.get("usage") or {}
        self.input_tokens = self._input(usage)
        self.output_tokens = usage.get("output_tokens") or 0

    @staticmethod
    def _input(usage: dict[str, Any] | None) -> int:
        usage = usage or {}
        return sum(
            usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )


class OpenAIMeter(_Meter):
    def _event(self, data: dict[str, Any]) -> None:
        if data.get("type") == "response.completed":
            self._body(data.get("response") or {})

    def _body(self, data: dict[str, Any]) -> None:
        usage = data.get("usage") or {}
        self.input_tokens = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
        self.output_tokens = usage.get("output_tokens") or usage.get("completion_tokens") or 0
