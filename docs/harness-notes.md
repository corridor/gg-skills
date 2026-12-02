# Harness event streams

The four fixtures in `server/tests/fixtures/` came from the pinned CLI binaries in the sandbox image. Both CLIs sent real requests to a local mock implementing each provider’s streaming protocol. The mock supplied the model replies and tool choices. The fixtures verify CLI output, skill injection, and sandbox behavior without provider credentials. Live Anthropic and OpenAI responses still need to be recorded and compared.

## Claude Code 2.1.333

Install the battle skill in `/home/agent/.claude/skills/<name>/SKILL.md`. As the `agent` user, launch from `/workspace` with:

```sh
claude -p --output-format stream-json --verbose --model claude-haiku-5-5 \
  --permission-mode bypassPermissions -- '/frontend-design Build a one-file landing page for a bike repair shop'
```

The baseline omits the slash command. For a follow-up, pass `--resume "$session_id"` and the new message.

- `system/init` supplies `session_id` and `claude_code_version`.
- `assistant` wraps `message.content` blocks such as `{"type":"text","text":"I wrote the bicycle haiku."}` and `tool_use`.
- `user` can wrap a `tool_result`. A successful Read of the installed skill returns `tool_use_result.file.filePath` pointing at its `SKILL.md`.
- `result` with `subtype:"success"` and `is_error:false` ends the turn. It includes `duration_ms`.

The gateway detects local slash expansion when the model request contains a command block for `/<name>` immediately followed by the skill instructions and their base-directory line. The stdout stream can omit this expansion. Skill-path tool events and the explicit Skill tool call for the selected skill stay hidden until reveal.

[Claude Code headless docs](https://code.claude.com/docs/en/headless)

## Codex 0.172.0

Install the battle skill in `/home/agent/.agents/skills/<name>/SKILL.md`. From `/workspace`, the first turn starts with `codex exec --json` and a prompt prefixed with `$<name>`. Resume with `codex exec resume "$thread_id" --json` and the new message, using the same working directory. Pass `-C /workspace` on first turns. The pinned resume subcommand uses its existing working directory.

Both commands configure a dedicated Responses provider pointed at the gateway, with `supports_websockets=false`. The pinned CLI otherwise attempts WebSockets before falling back to HTTP. The provider uses the sandbox’s `OPENAI_API_KEY`, which contains only the short-lived gateway token.

- `{"type":"thread.started","thread_id":"…"}` supplies the thread ID.
- `turn.started` begins a turn. `item.started` can carry a command or another tool call.
- `item.completed` carries completed tool results or an `agent_message` with text. A successful command reading the installed `SKILL.md` proves it was read. Both the command and matching result stay hidden until reveal.
- `turn.completed` supplies usage and signals success. An unsuccessful turn emits `turn.failed`.

The gateway also detects the separate `<skill>` input block carrying the selected name, the installed path, and the skill instructions. This covers runs where Codex already has the skill in context and never explicitly reads it from disk. For both providers, the gateway checks this only on the skill side’s first turn and stores a boolean.

[Codex JSON output docs](https://developers.openai.com/codex/noninteractive) · [OpenAI’s HTTP Responses provider configuration](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server)
