# What the agent CLIs print

gg-login runs `claude` and `codex` on the visitor's computer, and the server parses each line they print
(`server/src/ggskills/harness/`). The fixtures in `server/tests/fixtures/` came from Claude Code 2.1.333 and Codex
0.172.0, talking to a local mock of each provider's streaming protocol.

## Claude Code

- `system/init` supplies `session_id` and `claude_code_version`.
- `assistant` wraps `message.content` blocks such as `{"type":"text","text":"I wrote the bicycle haiku."}` and
  `tool_use`. `user` can wrap a `tool_result`.
- `result` with `subtype:"success"` and `is_error:false` ends the turn. It includes `duration_ms`.
- A first prompt that starts with `/<name>` runs the skill installed in `.claude/skills/<name>`.

[Claude Code headless docs](https://code.claude.com/docs/en/headless)

## Codex

- `{"type":"thread.started","thread_id":"…"}` supplies the thread ID.
- `turn.started` begins a turn. `item.started` can carry a command or another tool call.
- `item.completed` carries completed tool results or an `agent_message` with text.
- `turn.completed` signals success. An unsuccessful turn emits `turn.failed`.
- A first prompt that starts with `$<name>` runs the skill installed in `.agents/skills/<name>`.

[Codex JSON output docs](https://developers.openai.com/codex/noninteractive)
