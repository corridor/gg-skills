# gg-skills

gg-skills runs blind coding-agent battles. It sends the same task to two isolated sandboxes, one with a skill and one without. The visitor votes on the answers to reveal which side had the skill. Eligible votes feed the skill leaderboard.

## Run locally

You’ll need Docker with Compose, Python with [uv](https://docs.astral.sh/uv/), and `curl` and `jq` for the smoke test.

```sh
cp .env.example .env
openssl rand -hex 32
```

Set `GGSKILLS_SECRET_KEY` in `.env` to the generated value. Set `GGSKILLS_ANTHROPIC_API_KEY` for Claude Code and task screening. To offer Codex, also set `GGSKILLS_OPENAI_API_KEY` and give `GGSKILLS_CODEX_MODELS` a JSON array of models your API key can access.

Set `GGSKILLS_GEMINI_API_KEY` to enable Gemini CLI with Gemini 4 Hydrogen, Neon, and Carbon. Hydrogen is the default and has a free API tier. Neon and Carbon require paid Gemini API access. You can change the model list with `GGSKILLS_GEMINI_MODELS`. An Anthropic key is optional when you run Gemini locally. Task screening uses Anthropic when configured. [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing/)

```sh
docker build -t ggskills-sandbox:dev sandbox
(cd server && uv run --env-file ../.env ggskills sandbox setup)
docker compose up --build -d
```

Open [the playground](http://localhost:5173). The web and database ports listen on loopback. Compose applies the database migrations before starting the API, worker, and gateway. The local stack has a development login enabled, so use `GGSKILLS_DEV_LOGIN=false` and configure the GitHub OAuth client for a shared deployment. The GitHub callback path is `/auth/github/callback`.

To sign in for a browser test without GitHub OAuth, run this in the browser console at `http://localhost:5173`:

```js
await fetch("/auth/dev-login", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ login: "local-tester" }),
});
location.reload();
```

Import skills from a corpus containing `INDEX.csv` and approve a candidate to make it playable. The import uses the current `gh` login or `GH_TOKEN`.

```sh
cd server
uv run --env-file ../.env ggskills catalog import --corpus /path/to/corpus
uv run --env-file ../.env ggskills catalog list
uv run --env-file ../.env ggskills catalog approve owner/repository/skill-name
```

From the repo root, run `scripts/smoke.sh`. It signs in through the development endpoint, starts a Claude Code battle, checks that both answers and `haiku.txt` arrive, then votes and checks the reveal. It uses the configured Anthropic key and requires one listed skill.

## How it works

```mermaid
flowchart LR
    Web --> API
    API <--> Postgres
    Worker <--> Postgres
    Worker --> A[Skill sandbox]
    Worker --> B[Baseline sandbox]
    A --> Gateway
    B --> Gateway
    Gateway --> Providers[Anthropic, OpenAI, and Gemini]
    Gateway --> Postgres
    Worker --> Files[Shared file volume]
    API --> Files
```

The worker starts both agent CLIs with short-lived gateway credentials. The gateway meters usage and supplies provider credentials for Anthropic, OpenAI, and Google Gemini. Sandbox containers use an internal Docker network. This local stack runs a single worker and mounts the Docker socket into it.

Sign in with ChatGPT is off by default. A hosted integration needs OpenAI approval and partner configuration before a visitor can use their ChatGPT plan for Codex battles. See [Sign in with ChatGPT notes](docs/siwc-notes.md).

## License

[Apache 2.0](LICENSE).
