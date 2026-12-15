# gg-login

Run [GG Skills](https://ggskills.genguardx.ai) chats on your own computer, using the Claude Code and Codex CLIs you're already signed in to. Model usage goes to your own subscription. GG Skills never sees your CLI credentials. gg-login has no dependencies.

## Usage

1. Install and sign in to [Claude Code](https://code.claude.com/docs) (`claude`) or the Codex CLI (`codex`), or both.
2. Start gg-login and keep it running:

   ```sh
   npx gg-login
   ```

   Or download it straight from GG Skills:

   ```sh
   curl -fsSL https://ggskills.genguardx.ai/gg-login.mjs | node --input-type=module
   ```

3. Open GG Skills, pick a skill, and set **Runs on** to **My computer**. If your browser asks to allow access to devices on your local network, allow it.

## How it works

- It listens only on `http://127.0.0.1:5180`, so nothing outside your computer can reach it. It answers only GG Skills pages.
- Each side of a chat gets a fresh folder under your temp directory. The skill is installed in that folder, never in your own `~/.claude` or `~/.codex`.
- The CLI runs in that folder with its own sandbox:
  - Claude Code: edits only inside the folder, with shell commands in Claude Code's sandbox.
  - Codex: `--sandbox workspace-write`.
  - Both run without your own settings, hooks, or MCP servers, and without web access, so both sides of a blind test start equal.
- The prompt goes in on stdin. Only fixed flags, a checked model name, and a checked session ID appear on the command line.
- Your folder's real path appears as `/workspace` in everything sent back, so your user name never leaves your computer.
- When the CLI finishes, your browser uploads the files it made to GG Skills, where they show in the chat. Folders are deleted after two hours unused.
- Closing the chat page, or pressing **Stop**, stops the CLI.

## Options

| Env var            | Default | Purpose                                         |
| ------------------ | ------- | ----------------------------------------------- |
| `GG_LOGIN_PORT`    | `5180`  | Port to listen on (GG Skills expects 5180)      |
| `GG_LOGIN_ORIGINS` |         | Extra allowed page origins, separated by commas |

Requires Node.js 18 or later.

## License

MIT
