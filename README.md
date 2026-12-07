# GG Skills

GG Skills finds out which agent skills actually help. A visitor picks a skill and types a task. The same task runs twice, side by side, in two isolated sandboxes: one agent has the skill and the other doesn't. The visitor sees both answers without knowing which is which, votes for the better one, and the vote reveals the skill side. Counted votes feed a public skill leaderboard.

## What's in it

- **Blind side-by-side chats.** Claude Code, Codex, and Gemini CLI run in sandboxes with no internet access. Their output streams live into two answer columns as text, tool calls, and file changes. The skill's name is masked until the vote so it can't give the answer away.
- **Follow-ups.** After the first answers, the visitor can send more messages, and both sides get them, for up to `GGSKILLS_MAX_TURNS` turns.
- **A file canvas for nearly any file the agents make.** It shows code with syntax highlighting, rendered HTML, Markdown, and SVG pages. It also shows PDF, Word, Excel, CSV, PowerPoint, Jupyter notebooks, images, audio, video, zip archives, and fonts. Other files show as text, or as a hex dump if they aren't text.
- **A skill catalog from all of GitHub.** It holds thousands of skills, the most starred first, imported into Postgres. Each skill has a category, example tasks, its GitHub stars, and a **Source** link to its original folder on GitHub. The library filters by stars and sorts by use, stars, newness, or name.
- **A skill picker.** It has search, category filters, and a source link on every skill.
- **A skill finder.** A visitor describes their task and an agent suggests the three skills that fit it best, each with a reason. The agent searches the catalog by meaning with a small local embedding model, so searching costs no tokens.
- **A leaderboard.** It shows how often each skill's side wins, overall or per harness.
- **Usage limits.** Visitors get a daily budget, priced per model, and see it only as a 0–100% meter on the Settings page. Admins have no limit and see exact tokens and cost, their own and the whole site's.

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

| Part | What it does |
|---|---|
| `web/` | React app: start page, chat view, file canvas, leaderboard, settings. |
| `server/` API | Sign-in, the catalog, chats, votes, the live event stream, and file previews. |
| `server/` worker | Claims queued chats and runs both sides at once. It installs the skill on one side only and collects each side's files. |
| `server/` gateway | The only way out of a sandbox. It swaps the short-lived chat token for the real provider key, meters every token, and enforces caps. |
| `sandbox/` | The image both sides run in, with the agent CLIs pinned. See [sandbox/README.md](sandbox/README.md). |
| Postgres | Users, skills, chats, events, votes, and token usage. Skill files are stored once per unique content (by SHA-256), so identical files across skills and versions cost nothing extra. |

A chat's outcome is decided like this:

- If both sides finish, the visitor votes.
- If one side crashes or times out, the side that finished wins automatically.
- If the cause isn't the agent's fault, the chat is void and doesn't count. That includes a provider outage, a lost sandbox, or the visitor running out of their ChatGPT plan or daily budget.

## Run it locally

You need Docker with Compose, and Python with [uv](https://docs.astral.sh/uv/). For web development outside Docker, you also need Node with pnpm.

1. Create your `.env` and a secret key:

   ```sh
   cp .env.example .env
   openssl rand -hex 32
   ```

   Put the generated value in `GGSKILLS_SECRET_KEY`.

2. Add at least one model provider key:

   - `GGSKILLS_ANTHROPIC_API_KEY` adds Claude Code, and also turns on task screening.
   - `GGSKILLS_GEMINI_API_KEY` adds Gemini CLI. Gemini 4 Hydrogen has a free tier; Neon and Carbon need paid access. See [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing/).
   - `GGSKILLS_OPENAI_API_KEY` adds Codex, together with `GGSKILLS_CODEX_MODELS`: a JSON array of models your key can use, priced in `GGSKILLS_CODEX_PRICES`.

3. Build the sandbox image, create its network, and start the stack:

   ```sh
   docker build -t ggskills-sandbox:dev sandbox
   (cd server && uv run --env-file ../.env ggskills sandbox setup)
   docker compose up --build -d
   ```

   Compose runs the database migrations before it starts the API, worker, and gateway.

4. Open [http://localhost:5173](http://localhost:5173). The local stack has a development login, so **Sign in** works without a GitHub app. If your `.env` has a GitHub app, **Sign in** goes to GitHub; start the API with `GGSKILLS_DEV=true docker compose up -d api` (or `ggskills api --dev`) and it signs in as the local tester instead. To sign in as a specific user, run this in the browser console. Add an `email` on the admin domain to sign in as an admin.

   ```js
   await fetch("/auth/dev-login", {
     method: "POST",
     headers: { "Content-Type": "application/json" },
     body: JSON.stringify({ login: "local-tester" }),
   });
   location.reload();
   ```

## Fill the skill catalog

The catalog is filled once and then lives in Postgres. The app never searches GitHub on its own.

```sh
cd server
uv run --env-file ../.env ggskills catalog import-all              # every skill on GitHub, one time
uv run --env-file ../.env ggskills catalog import owner/repository  # add or refresh one repo
uv run --env-file ../.env ggskills catalog categorize              # label categories and example tasks
uv run --env-file ../.env ggskills catalog embed                   # fingerprint skills for the skill finder
```

On an Intel Mac the embedding runtime isn't available, so run `embed` in the API container instead: `docker compose exec api ggskills catalog embed`.

- **What it imports:** `import-all` searches GitHub for `SKILL.md` files and for repos tagged as agent skills. It imports every skill whose license allows it.
- **What it needs:** a GitHub token in `GH_TOKEN` or a `gh` login. Because of GitHub's rate limits it takes hours, and you can stop it whenever you have enough. Run it again later and it skips repos that haven't changed.
- **When skills appear:** a skill goes live right away unless the runnable check flags it, for example because it needs an MCP server or an API key. Flagged skills wait for `ggskills catalog approve owner/repo/skill`.
- **Removing a skill:** set its `status` to `rejected`. A later import won't list it again.

## Skill finder

The finder (`POST /api/skills/recommend`) gives a signed-in visitor up to three skills for their task.

- **Search.** `ggskills catalog embed` turns each listed skill's name, category, and description into a vector with `BAAI/bge-small-en-v1.5`, a small model that runs on the CPU. Run it after every import or categorize. The API keeps the vectors in memory and searches them by meaning.
- **Agent.** Gemini (`GGSKILLS_FINDER_MODEL`) searches with its own phrasings, up to four times, then picks the best three and says why each fits. Without a Gemini key, or if the model fails, the finder returns the closest skills to the task without reasons.
- **Model files.** The embedding model (about 130 MB) downloads on first use into `GGSKILLS_EMBEDDING_CACHE_DIR`.
- **Limits and cost.** Visitors get `GGSKILLS_FINDER_PER_USER_PER_DAY` finds a day (30 by default); admins have no limit. Admins see the finder's spending on the Settings page.

## Limits and admins

| Who | Limit | Settings page shows |
|---|---|---|
| Visitors | Chats may cost up to `GGSKILLS_USER_DAILY_BUDGET_USD` per UTC day ($2 by default), priced per model, and up to `GGSKILLS_CHATS_PER_USER_PER_DAY` chats. | A daily-limit meter from 0 to 100% and when it resets. |
| Admins | None. | Their own cost and tokens today, this month, and all time, by model. Also the whole site's spending: today against the daily cap, this month, all time, by model, and the top-spending visitors this month. |

- **Who's an admin:** anyone who signs in with GitHub and either has a verified email on `GGSKILLS_ADMIN_EMAIL_DOMAIN` (`corridorplatforms.com`) or has a login listed in `GGSKILLS_ADMIN_GITHUB_LOGINS`, a JSON list such as `["octocat"]`. The list is for a GitHub app that isn't allowed to read emails. Both are checked on every sign-in.
- **When the budget runs out:** new chats are refused. A chat already running stops at the gateway and is void, so neither side is blamed.
- **Plan-billed chats:** chats billed to a visitor's own ChatGPT plan don't count against the budget.
- **Site-wide ceiling:** `GGSKILLS_DAILY_SPEND_CEILING_USD` pauses all new chats once the whole site has spent that much in a day.
- **Runaway guard:** `GGSKILLS_PER_SIDE_TOKEN_CAP` stops any single side that runs away with tokens.

## Deploy

For a shared deployment:

- set `GGSKILLS_DEV_LOGIN=false`;
- set `GGSKILLS_PUBLIC_URL`;
- create a GitHub OAuth app with the callback `/auth/github/callback`, and set `GGSKILLS_GITHUB_CLIENT_ID` and `GGSKILLS_GITHUB_CLIENT_SECRET`. Sign-in asks GitHub only for the `user:email` permission, which it uses to recognize admins.

The local stack runs a single worker that uses the host's Docker socket. Sandboxes share one internal network with no internet access.

Sign in with ChatGPT, which lets visitors run Codex chats on their own ChatGPT plan, is off by default. It needs OpenAI's approval first. See [Sign in with ChatGPT notes](docs/siwc-notes.md).

## Development

```sh
cd server
uv run pytest                       # tests that need Docker are marked `docker`
uv run ruff check . && uv run ruff format --check . && uv run ty check
```

```sh
cd web
pnpm install
pnpm test
pnpm lint
pnpm build
```

The repository contains no helper scripts. Write any one-off script on the spot outside the repo, and delete it when you're done. See [AGENTS.md](AGENTS.md).

## License

[Apache 2.0](LICENSE).
