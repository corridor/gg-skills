# GG Skills

GG Skills finds out which agent skills actually help. A visitor picks a skill and types a task. The same task runs twice, side by side, in two isolated sandboxes: one agent has the skill and the other doesn't. The visitor sees both answers without knowing which is which, votes for the better one, and the vote reveals the skill side. Counted votes feed a public skill leaderboard.

## What's in it

- **A daily game on the front page.** Four short rounds that take turns between two games. In **Imposter**, four people and one AI answer the same tech question, and the player gets two tries to find the AI. It had a skill for some players and not for others, so how often each is caught shows whether the skill makes AI pass as a person. In **Pick your partner**, the player picks the better of two answers by the same AI, then sees which one was written with a skill; the votes show whether the skill makes the answer better. Stars and votes earn points, a streak adds to them, and points decide the weekly leaderboard and each player's level, from Recruit to Legend.
- **Blind side-by-side chats.** Claude Code, Codex, and Gemini CLI run in sandboxes with no internet access. Their output streams live into two answer columns as text, tool calls, and file changes. The skill's name is masked until the vote so it can't give the answer away.
- **Follow-ups.** After the first answers, the visitor can send more messages, and both sides get them, for up to `GGSKILLS_MAX_TURNS` turns.
- **A file canvas for nearly any file the agents make.** It shows code with syntax highlighting, rendered HTML, Markdown, and SVG pages. It also shows PDF, Word, Excel, CSV, PowerPoint, Jupyter notebooks, images, audio, video, zip archives, and fonts. Other files show as text, or as a hex dump if they aren't text.
- **A skill catalog from all of GitHub.** It holds thousands of skills, the most starred first, imported into Postgres. Each skill has a category, example tasks, its GitHub stars, and a **Source** link to its original folder on GitHub. The library filters by stars and sorts by use, stars, newness, or name.
- **A skill picker.** It has search, category filters, and a source link on every skill.
- **A skill finder.** A visitor describes their task and an agent suggests the three skills that fit it best, each with a reason. The agent searches the catalog by meaning with a small local embedding model, so searching costs no tokens.
- **A leaderboard.** It shows how often each skill's side wins, overall or per harness.
- **Chats on your own computer.** With [gg-login](https://github.com/corridor/gg-login) running (`curl -fsSL https://ggskills.genguardx.ai/gg-login.mjs | node --input-type=module - --allow https://ggskills.genguardx.ai`), a visitor can pick **Runs on: Local**. The chat then runs on the Claude Code or Codex CLI they're already signed in to, on their own subscription. Answers, files, and votes still land on GG Skills like any other chat.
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
| `web/` | React app: daily game, start page, chat view, file canvas, leaderboard, settings. |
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

4. Open [http://localhost:5173](http://localhost:5173). The local stack has a development login, so every way to sign in works with nothing set up: Google and GitHub sign in a stand-in, and the page shows the email code instead of sending it. If your `.env` has a GitHub app, **Continue with GitHub** goes to GitHub; start the API with `GGSKILLS_DEV=true docker compose up -d api` (or `ggskills api --dev`) and it signs in as the local tester instead. To sign in as a specific user, run this in the browser console. Add an `email` on the admin domain to sign in as an admin.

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

## Daily game

Puzzles live only in Postgres. Never commit them: this repository is public, and they hold the answers.

```sh
cd server
uv run --env-file ../.env ggskills game add days.json --start 2026-12-17  # or - to read standard input
uv run --env-file ../.env ggskills game list
uv run --env-file ../.env ggskills game remove 12 13                         # off the schedule; nothing is deleted
uv run --env-file ../.env ggskills game results                              # finds and votes, per skill
```

- **The file** is a JSON list of days. A day is a list of two to five rounds with the fields of `NewPuzzle` in `server/src/ggskills/game/store.py`, each with its own skill and category. A round's `kind` is `imposter` (the default), or `better` for Pick your partner, which has no `humans`, `year`, or source. Each day takes the next free date.
- **The history** is never edited or deleted. `game_puzzles` holds each question with every answer and the `prompt` the AI answers came from, `game_plays` what each player was shown and picked, and `game_events` every start, pause, resume and guess with its time. To change a question, remove its day and add a new one. A day can be removed until someone finishes a round of it, and players never lose points.
- **Days** change at 00:00 UTC. When games run out, the last one stays up.
- **The leaderboard** lists signed-in players by the name they chose, or their GitHub name. Anyone can play without signing in, and is asked to sign in once the day is done; what they played comes along.
- **Signing in** takes Google, GitHub, or a code sent by email. The same address through Google or a code is one account. Adding GitHub later keeps the account.

## Skill finder

The finder (`POST /api/skills/recommend`) gives a signed-in visitor up to three skills for their task.

- **Search.** `ggskills catalog embed` turns each listed skill's name, category, and description into a vector with `BAAI/bge-small-en-v1.5`, a small model that runs on the CPU. Run it after every import or categorize. The API keeps the vectors in memory and searches them by meaning.
- **Agent.** Gemini (`GGSKILLS_FINDER_MODEL`) searches with its own phrasings, up to four times, then picks the best three and says why each fits. Without a Gemini key, or if the model fails, the finder returns the closest skills to the task without reasons.
- **Model files.** The embedding model (about 130 MB) downloads on first use into `GGSKILLS_EMBEDDING_CACHE_DIR`.
- **Limits and cost.** Visitors get `GGSKILLS_FINDER_PER_USER_PER_DAY` finds a day (30 by default); admins have no limit. Admins see the finder's spending on the Settings page.

## Chats on your own computer

A hosted service may not use a customer's Claude Code or Codex subscription for them. The CLI running on the customer's own computer may. gg-login lets GG Skills stay hosted while the agents run on the visitor's computer:

```mermaid
flowchart LR
    Page[GG Skills page] -- claim turn, lines, files, done --> API
    Page -- run, files --> Bridge[gg-login on 127.0.0.1:5180]
    Bridge --> CLI[claude / codex, signed in by the visitor]
```

1. The visitor starts gg-login and picks **Runs on: Local** in the composer. The page checks `http://127.0.0.1:5180/health` until gg-login answers and says this site is allowed.
2. A local chat (`billing = "local"`) starts `running` straight away. No worker or sandbox is involved, and no daily chat cap, budget, or spend pause applies, because Corridor pays only for moderation.
3. The chat page claims the turn (`POST /api/chats/{id}/local/claim`). The claim returns, for each side, the CLI, model, and prompt, and for the skill side, the skill's files. A turn can be claimed once. A second claim, after a reload mid-turn, ends the turn as `interrupted`.
4. gg-login makes a fresh workspace per side. It installs the skill as a project skill (`.claude/skills/<name>` or `.agents/skills/<name>`) and runs the CLI with its own sandbox: Claude Code with `acceptEdits` and its Bash sandbox, Codex with `workspace-write`. Both run without the visitor's own settings or MCP servers and without web access. gg-login rewrites the workspace path to `/workspace` in every output line.
5. The page forwards the CLI's lines to `POST …/local/{side}/lines`. The server parses them with the same harness parsers a server sandbox uses, so hiding, masking, voting, and the reveal work unchanged. After the CLI exits, the page uploads the side's files (`PUT …/local/{side}/files/{path}`) and reports the exit (`POST …/local/{side}/done`). The last side's report saves the turn's outcome.

How it differs from a server chat:

- **Failures.** A side that fails on the visitor's computer voids the chat instead of losing it, because the usual cause is the visitor's plan limit, an expired sign-in, or gg-login stopping. The CLI's own error message is shown. Only a side that runs out of time loses to one that finished.
- **Skill loaded.** No gateway sees the skill reach the model. The first prompt invokes the skill explicitly, and the CLI expands it from the installed copy, so a skill side that finishes its first turn counts as having loaded it.
- **Abandoned runs.** If the page stops reporting for `GGSKILLS_LOCAL_IDLE_S` (120 seconds by default), the worker ends the turn. Lines arrive constantly, and the page sends an empty batch every 30 seconds as a heartbeat.
- **Codex models.** `GGSKILLS_LOCAL_CODEX_MODELS` lists the Codex models offered locally. Claude Code offers the same models as on the server.

gg-login is its own project, [corridor/gg-login](https://github.com/corridor/gg-login), published to npm as `gg-login`; any app can use it. It answers only sites the visitor approved: the command GG Skills shows passes `--allow <this site>`, and any other site has to be approved in gg-login's terminal first. It answers only on its own address, which blocks DNS rebinding, and it opts in to Chrome's Private Network Access. `web/` depends on the `gg-login` package and uses its client (`gg-login/client`) to talk to it. The site serves the package's own `bin/gg-login.mjs` at `/gg-login.mjs`: the web build copies it into `web/dist`, and the dev server serves it the same way. Visitors start it with `curl -fsSL https://ggskills.genguardx.ai/gg-login.mjs | node --input-type=module - --allow https://ggskills.genguardx.ai`, which needs Node 18 or later. Until gg-login is on npm, this download is how everyone gets it, other apps included: `web/` installs it from its GitHub release tag (`github:corridor/gg-login#v0.2.0`), and the site serves that copy. Once it is on npm, switch the dependency to the npm version; `npx gg-login --allow https://ggskills.genguardx.ai` then works too. To change gg-login, change it in its own repository, publish a new version, and bump the dependency in `web/package.json`.

## Limits and admins

| Who | Limit | Settings page shows |
|---|---|---|
| Visitors | Chats may cost up to `GGSKILLS_USER_DAILY_BUDGET_USD` per UTC day ($2 by default), priced per model, and up to `GGSKILLS_CHATS_PER_USER_PER_DAY` chats. | A daily-limit meter from 0 to 100% and when it resets. |
| Admins | None. | Their own cost and tokens today, this month, and all time, by model. Also the whole site's spending: today against the daily cap, this month, all time, by model, and the top-spending visitors this month. |

- **Who's an admin:** anyone who signs in with GitHub and either has a verified email on `GGSKILLS_ADMIN_EMAIL_DOMAIN` (`corridorplatforms.com`) or has a login listed in `GGSKILLS_ADMIN_GITHUB_LOGINS`, a JSON list such as `["octocat"]`. The list is for a GitHub app that isn't allowed to read emails. Both are checked on every sign-in.
- **When the budget runs out:** new chats are refused. A chat already running stops at the gateway and is void, so neither side is blamed.
- **Plan-billed chats:** chats billed to a visitor's own ChatGPT plan, or run on their own computer with gg-login, don't count against the budget.
- **Site-wide ceiling:** `GGSKILLS_DAILY_SPEND_CEILING_USD` pauses all new chats once the whole site has spent that much in a day.
- **Runaway guard:** `GGSKILLS_PER_SIDE_TOKEN_CAP` stops any single side that runs away with tokens.

## Deploy

For a shared deployment:

- set `GGSKILLS_DEV_LOGIN=false`;
- set `GGSKILLS_PUBLIC_URL`;
- create a GitHub OAuth app with the callback `/auth/github/callback`, and set `GGSKILLS_GITHUB_CLIENT_ID` and `GGSKILLS_GITHUB_CLIENT_SECRET`. Sign-in asks GitHub only for the `user:email` permission, which it uses to recognize admins;
- for sign-in with Google, create an OAuth client (a web application) in Google Cloud with the redirect address `/auth/google/callback` on your public URL, and set `GGSKILLS_GOOGLE_CLIENT_ID` and `GGSKILLS_GOOGLE_CLIENT_SECRET`. It asks only for the name and email address. To go through an OpenID Connect service that signs people in with Google for you, set `GGSKILLS_GOOGLE_ISSUER` to its address and use the client ID it gave you, and the secret if there is one;
- for sign-in with an email code, set `GGSKILLS_SMTP_HOST`, `GGSKILLS_SMTP_PORT`, `GGSKILLS_SMTP_USER`, `GGSKILLS_SMTP_PASSWORD`, and `GGSKILLS_EMAIL_FROM` to any mail service that sends from your domain. At most `GGSKILLS_EMAIL_CODES_PER_DAY` codes go out per 24 hours.

A way to sign in that isn't set up isn't shown.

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
