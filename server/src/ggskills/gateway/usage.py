import json
from typing import Any


class _Meter:
    """Incrementally parses an SSE stream (or a plain JSON body) and tracks token usage."""

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read_tokens = 0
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
    """Cache reads are reported apart from input: they are billed at a fraction of the input rate."""

    def _event(self, data: dict[str, Any]) -> None:
        kind = data.get("type")
        if kind == "message_start":
            self._usage((data.get("message") or {}).get("usage"))
        elif kind == "message_delta":
            out = (data.get("usage") or {}).get("output_tokens")
            if isinstance(out, int):
                self.output_tokens = out

    def _body(self, data: dict[str, Any]) -> None:
        usage = data.get("usage") or {}
        self._usage(usage)
        self.output_tokens = usage.get("output_tokens") or 0

    def _usage(self, usage: dict[str, Any] | None) -> None:
        usage = usage or {}
        self.input_tokens = (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
        self.cache_read_tokens = usage.get("cache_read_input_tokens") or 0


class OpenAIMeter(_Meter):
    def __init__(self) -> None:
        super().__init__()
        self.error_code: str | None = None

    def _event(self, data: dict[str, Any]) -> None:
        kind = data.get("type")
        response = data.get("response")
        if kind in ("response.completed", "response.failed") and isinstance(response, dict):
            self._body(response)
        elif kind == "error":
            self._record_error(data.get("error", data))

    def _record_error(self, error: Any) -> None:
        if isinstance(error, dict) and isinstance(error.get("code"), str):
            self.error_code = error["code"]

    def _body(self, data: dict[str, Any]) -> None:
        self._record_error(data.get("error"))
        usage = data.get("usage") or {}
        total_in = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
        details = usage.get("input_tokens_details") or usage.get("prompt_tokens_details") or {}
        cached = min(details.get("cached_tokens") or 0, total_in)
        self.input_tokens = total_in - cached
        self.cache_read_tokens = cached
        self.output_tokens = usage.get("output_tokens") or usage.get("completion_tokens") or 0


class GeminiMeter(_Meter):
    """Gemini usage is cumulative per response, with separately billed thinking and cache reads."""

    def _event(self, data: dict[str, Any]) -> None:
        self._body(data)

    def _body(self, data: dict[str, Any]) -> None:
        usage = data.get("usageMetadata")
        if not isinstance(usage, dict):
            return
        prompt = usage.get("promptTokenCount") or 0
        cached = min(usage.get("cachedContentTokenCount") or 0, prompt)
        self.input_tokens = prompt - cached + (usage.get("toolUsePromptTokenCount") or 0)
        self.cache_read_tokens = cached
        self.output_tokens = (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)
