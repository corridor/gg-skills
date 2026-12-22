# GG Skills

GG Skills is practice for coding interviews that hand over a real codebase, with AI skills to bring along, and a daily game about telling people and AI apart.

## What's in it

- **A daily game on the front page.** Four short rounds that take turns between two games. In **Imposter**, four people and one AI answer the same tech question, and the player gets two tries to find the AI. It had a skill for some players and not for others, so how often each is caught shows whether the skill makes AI pass as a person. In **Pick your partner**, the player picks the better of two answers by the same AI, then sees which one was written with a skill; the votes show whether the skill makes the answer better. Stars and votes earn points, a streak adds to them, and points decide the weekly leaderboard and each player's level, from Recruit to Legend.
- **Repo rounds.** Practice for the interviews where a company hands over a codebase. A visitor picks a company, gets a real repository with a real bug, and fixes it in an editor in the browser against the company's clock. Hidden tests grade it. An AI beside the editor works on the same files, with a skill picked for the round, any other, or none.
- **A skill library.** It holds thousands of agent skills from GitHub, imported into Postgres. Each skill has a category, its GitHub stars, and a **Source** link to its original folder on GitHub. The library filters by stars and category, and sorts by use, stars, newness, or name.

The site itself calls no model. A round's AI runs on the visitor's own computer, on their own Claude Code or Codex subscription, through [gg-login](https://github.com/corridor/gg-login).

## How it works

```mermaid
flowchart LR
    Page[GG Skills page] <--> API
    API <--> Postgres
    Worker <--> Postgres
    Worker --> Sandbox[Test sandbox]
    Page <--> Bridge[gg-login on the visitor's computer]
    Bridge --> CLI[Their Claude Code or Codex]
```

| Part | What it does |
|---|---|
| `web/` | React app: daily game, repo rounds with their editor, skill library, settings. |
| `server/` API | Sign-in, the game, the rounds, the skill catalog, and the live stream of a round's AI. |
| `server/` worker | Runs a round's tests, each run in a fresh sandbox, and ends AI turns whose page has gone away. |
| `sandbox/` | The image the tests run in. See [sandbox/README.md](sandbox/README.md). |
| Postgres | Users, games, rounds, skills, and AI conversations. Skill files are stored once per unique content (by SHA-256), so identical files across skills and versions cost nothing extra. |

## Run it locally

You need Docker with Compose, and Python with [uv](https://docs.astral.sh/uv/). For web development outside Docker, you also need Node with pnpm.

1. Create your `.env` and a secret key:

   ```sh
   cp .env.example .env
   openssl rand -hex 32
   ```

   Put the generated value in `GGSKILLS_SECRET_KEY`. No model provider key is needed.

2. Build the sandbox image, create its network, and start the stack:

   ```sh
   docker build -t ggskills-sandbox:dev sandbox
   (cd server && uv run --env-file ../.env ggskills sandbox setup)
   docker compose up --build -d
   ```

   Compose runs the database migrations before it starts the API and the worker.

3. Open [http://localhost:5173](http://localhost:5173). The local stack has a development login, so every way to sign in works with nothing set up: Google and GitHub sign in a stand-in, and the page shows the email code instead of sending it. If your `.env` has a GitHub app, **Continue with GitHub** goes to GitHub; start the API with `GGSKILLS_DEV=true docker compose up -d api` (or `ggskills api --dev`) and it signs in as the local tester instead. To sign in as a specific user, run this in the browser console. Add an `email` on the admin domain to sign in as an admin.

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
```

- **What it imports:** `import-all` searches GitHub for `SKILL.md` files and for repos tagged as agent skills. It imports every skill whose license allows it.
- **What it needs:** a GitHub token in `GH_TOKEN` or a `gh` login. `categorize` also needs `GGSKILLS_ANTHROPIC_API_KEY`; nothing else does. Because of GitHub's rate limits it takes hours, and you can stop it whenever you have enough. Run it again later and it skips repos that haven't changed.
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

## Repo rounds

Problems live only in Postgres. Never commit them: this repository is public, and they hold the hidden tests.

```sh
cd server
uv run --env-file ../.env ggskills rounds add ~/rounds/my-round  # or a new version of one already there
uv run --env-file ../.env ggskills rounds list
uv run --env-file ../.env ggskills rounds remove my-round        # off the list; nothing is deleted
```

A problem is a folder, named for the round's address. It holds `problem.yaml`, `repo/` with the starting code and its own tests, and `stage1/`, `stage2/` and so on with each part's hidden tests. A `solution/` folder is never read. Besides the title, language, difficulty, statement, and an entry per part, `problem.yaml` takes:

- **`interview`**: the `company`, the `round` it's like, and its `minutes`. `reports` and `url` go in only when candidates have said they were asked that very question: how many, and where.
- **`source`**: the project the code is from, with its `name`, `url`, and `license`, and if you like `about`, `stars`, and `fix`, the link to how the project fixed the bug. Visitors see `fix` once they've solved the round. Only use code whose license allows it.
- **`skills`**, in a part: names of catalog skills to offer first. The AI starts with the first one.

A hidden test that fails with a message like `Expected: a` and `Got: b`, on lines of their own, shows as just that.

- **Submitting** runs the repo's own tests and the hidden tests of every part so far, in a sandbox without internet. A part's text opens when the part before it passes.
- **The AI** works on a copy of the visitor's files on their own computer. The files are read-only until it's done, then each change can be looked at and undone.

## The AI in a round

A hosted service may not use a customer's Claude Code or Codex subscription for them. The CLI running on the customer's own computer may, so gg-login lets the site stay hosted while the agent runs there.

1. The visitor starts gg-login with the command the AI tab shows. The page checks `http://127.0.0.1:5180/health` until gg-login answers and says this site is allowed.
2. A message (`POST /api/rounds/{slug}/agent`) saves the files and opens a turn. The page claims it (`POST /api/rounds/chats/{id}/claim`) and gets the CLI, the model, the prompt, the files, and the skill. A turn can be claimed once. A second claim, after a reload in the middle of a turn, ends it as `interrupted`.
3. gg-login puts the files in a workspace of its own, installs the skill as a project skill (`.claude/skills/<name>` or `.agents/skills/<name>`), and runs the CLI in the CLI's own sandbox, without the visitor's settings, MCP servers, or web access.
4. The page forwards the CLI's lines (`POST …/lines`), which the server turns into the steps and text everyone sees, and at the end sends the files the turn left (`POST …/done`). They become the round's files.

- **Follow-ups** continue the same CLI session while the files are as the AI left them. After an edit, a run that opened a new part, or a change of model or skill, a new session starts with the files as they are now and the conversation so far.
- **A turn that fails** says why in the CLI's own words, such as a plan's limit.
- **A page that goes away** ends its turn: after `GGSKILLS_LOCAL_IDLE_S` (120 seconds by default) without a word from it, the worker closes the turn. The page sends an empty batch every 30 seconds while the CLI is quiet.
- **Models.** Claude Code's are in `server/src/ggskills/harness/claude_code.py`; `GGSKILLS_LOCAL_CODEX_MODELS` lists Codex's.

gg-login is its own project, [corridor/gg-login](https://github.com/corridor/gg-login); any app can use it. It answers only sites the visitor approved: the command passes `--allow <this site>`, and any other site has to be approved in gg-login's terminal first. `web/` depends on the `gg-login` package from its GitHub release tag (`github:corridor/gg-login#v0.2.0`) and uses its client to talk to it. Until it's on npm, the AI tab has visitors download it from that tag on GitHub: `curl -fsSL https://raw.githubusercontent.com/corridor/gg-login/v0.2.0/bin/gg-login.mjs | node --input-type=module - --allow https://ggskills.genguardx.ai`, with Node 18 or later. The site also serves the same file at `/gg-login.mjs`, but Cloudflare's browser check on the live site turns `curl` away. To change gg-login, change it in its own repository, publish a new version, and bump the dependency in `web/package.json`.

## Admins

Anyone who signs in with GitHub and either has a verified email on `GGSKILLS_ADMIN_EMAIL_DOMAIN` (`corridorplatforms.com`) or has a login listed in `GGSKILLS_ADMIN_GITHUB_LOGINS`, a JSON list such as `["octocat"]`, is an admin. The list is for a GitHub app that isn't allowed to read emails. Both are checked on every sign-in.

Admins see on the Settings page what the site spent on model calls, by day, month, and model. Nothing spends any more; the numbers are from the chats the site had before, whose rows stay in the database.

## Deploy

For a shared deployment:

- set `GGSKILLS_DEV_LOGIN=false`;
- set `GGSKILLS_PUBLIC_URL`;
- create a GitHub OAuth app with the callback `/auth/github/callback`, and set `GGSKILLS_GITHUB_CLIENT_ID` and `GGSKILLS_GITHUB_CLIENT_SECRET`. Sign-in asks GitHub only for the `user:email` permission, which it uses to recognize admins;
- for sign-in with Google, create an OAuth client (a web application) in Google Cloud with the redirect address `/auth/google/callback` on your public URL, and set `GGSKILLS_GOOGLE_CLIENT_ID` and `GGSKILLS_GOOGLE_CLIENT_SECRET`. It asks only for the name and email address. To go through an OpenID Connect service that signs people in with Google for you, set `GGSKILLS_GOOGLE_ISSUER` to its address and use the client ID it gave you, and the secret if there is one;
- for sign-in with an email code, set `GGSKILLS_SMTP_HOST`, `GGSKILLS_SMTP_PORT`, `GGSKILLS_SMTP_USER`, `GGSKILLS_SMTP_PASSWORD`, and `GGSKILLS_EMAIL_FROM` to any mail service that sends from your domain. At most `GGSKILLS_EMAIL_CODES_PER_DAY` codes go out per 24 hours.

A way to sign in that isn't set up isn't shown.

The local stack runs a single worker that uses the host's Docker socket. Sandboxes share one internal network with no internet access.

A server that ran an older version still has its `gateway` container. `docker compose up -d --remove-orphans` takes it away.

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
