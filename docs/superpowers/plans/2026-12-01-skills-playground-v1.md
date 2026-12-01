# Skills Playground v1 (local, end to end) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A self-hostable skills playground running locally with `docker compose up`. A signed-in visitor picks a skill, a harness (Claude Code or Codex) and a model, types a task, and watches two blind answers stream side by side: the same CLI with the skill and without it. They vote, the battle reveals which side had the skill, and votes feed a leaderboard of win rate against no skill. Battles run on Corridor's API keys. A visitor can sign in with ChatGPT to run Codex battles on their own plan; this is off until OpenAI approves Corridor.

**Architecture:**
- **api:** FastAPI app for pages' data, auth and SSE.
- **worker:** claims queued battles and runs each side's CLI headless in its own Docker sandbox.
- **gateway:** a small proxy. The sandboxes call it instead of Anthropic or OpenAI, and it swaps in the real keys.
- **Postgres:** holds everything, including the event stream the api relays.
- **web:** a React app in the approved chat style.

**Tech Stack:**
- Python 3.14 with uv, ruff and ty.
- FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, pydantic-settings, httpx, sse-starlette, typer, and the `anthropic` SDK.
- pytest, pytest-asyncio and testcontainers[postgres].
- React 19, TypeScript and Vite with pnpm, biome, vitest and Testing Library, plus react-router.
- Docker and Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-01-skills-playground-design.md`. **UI mock:** https://claude.ai/artifact/XrqTfKSW7UgTgUg96vBdzz

**Not in this plan.** A second plan, "production", comes after this one and covers:
- the E2B sandbox provider and its egress allowlist;
- S3 file storage;
- AWS ECS and Terraform hosting;
- the daily upstream-version sync job and admin review screen;
- the skill page with confidence range, failure rates and README badges;
- deleting battle content;
- the open dataset export.

This plan stores every field those features need.

## Global Constraints

- **Stack and tooling:**
  - Python 3.14; FastAPI, uv, ruff, ty, SQLAlchemy + Alembic, Postgres.
  - React + TypeScript (Vite), pnpm, biome.
  - Licence: Apache-2.0.
- **Battle rules:**
  - Every battle is **skill vs. no skill**: same sandbox image, same empty `/workspace`, same harness version, same model, same limits, started at the same time.
  - A/B placement is random per battle and stored.
  - **The skill side is always told to use the skill.** The task is prefixed with `/skill-name` for Claude Code and `$skill-name` for Codex. The visitor never sees the prefix.
  - The skill is installed in the harness's **user-level** folder, never the workspace. The no-skill side has no skills at all.
  - **The agent's own text is never edited.** Before the vote, events that load or read the skill are hidden. Each battle records whether the skill's name appeared in what the visitor saw (`name_leaked`).
- **Counting and failures:**
  - A vote counts only if the skill actually loaded.
  - Votes from GitHub accounts younger than **30 days**, or from the owner of the skill's repo, are stored but not counted.
  - **Infrastructure failure** (a sandbox didn't start, or the provider or gateway went down) voids the battle.
  - **Agent failure on one side** (timeout, token budget, CLI crash) makes the side that finished win automatically, and it counts.
  - Agent failure on both sides voids the battle.
- **Score and ranking:**
  - Score = (wins + ½ × ties) ÷ counted results, and "both bad" counts as a tie.
  - The range is a 95% Wilson interval. A skill is ranked at **20** counted results, sorted by the interval's lower end.
- **Limits:**
  - 10 minutes per side per turn.
  - Up to 5 turns, and the vote ends the battle.
  - A sandbox shuts down after the vote or 15 minutes after the last activity. A whole battle lasts at most 60 minutes.
  - 20 battles per user per day.
  - A global cap on battles running at once, with a queue.
  - A configurable daily spend ceiling that pauses new battles.
- **Secrets and publishing:**
  - Nothing secret goes inside a sandbox. Sandboxes get a per-battle gateway token that works only for that battle and only until it ends.
  - Only skills with an open-source licence (MIT, Apache-2.0, ISC, BSD-2/3-Clause, CC0-1.0, MPL-2.0, Unlicense) are listed. A licence file in the skill's own folder overrides the repo's licence. A skill whose licence can't be determined is excluded.
  - Before their first battle, the visitor agrees that tasks and answers are published after the vote and is told not to paste secrets.
- **Who pays:**
  - Claude Code battles always use Corridor's Anthropic API key.
  - Codex battles use Corridor's OpenAI API key unless the visitor chose to use their own ChatGPT plan (Sign in with ChatGPT, Task 17).
  - Sign in with ChatGPT is off unless `siwc_enabled`.
  - The visitor's ChatGPT token never enters a sandbox, is encrypted at rest, and is sent only by the gateway, with `store: false` and `stream: true` forced on Responses requests.
  - `Battle.billing` is `corridor` or `chatgpt`. The spend ceiling counts only `corridor`.
  - A ChatGPT plan usage limit voids the battle.
- **Models:**
  - Claude Code offers `Sonnet 5.5 → claude-sonnet-5-5`, `Opus 5.5 → claude-opus-5-5` and `Haiku 5.5 → claude-haiku-5-5`.
  - Codex models come only from the `CODEX_MODELS` setting. If it is empty, Codex is hidden.
- **UI copy** comes from the approved mock and is used verbatim where quoted below.

## Review Focus

1. **The skill's name leaking before the vote through tool events.** A Claude Code `Read` of `~/.claude/skills/<name>/SKILL.md`, or a Codex `cat ~/.agents/skills/<name>/...`, must not reach the visitor before the vote. Owned by Task 7 (`test_events_touching_skill_dir_are_hidden`) and Task 11 (`test_get_battle_hides_hidden_events_before_vote`).
2. **Reloading the page mid-battle.** The SSE stream resumes from `Last-Event-ID` with no duplicate or missing events. Owned by Task 11 (`test_stream_resumes_after_last_event_id`).
3. **Agent-made files that are huge, numerous or hostile.** Collection is capped at 50 files, 5 MB each and 20 MB in total. Previews are served with `Content-Security-Policy: sandbox allow-scripts` and never run on the app's origin. Owned by Task 5 (`test_collect_files_respects_caps`) and Task 11 (`test_file_preview_is_sandboxed`).
4. **Voting twice, voting by someone else, or voting on a running or void battle.** These return 409, 403 and 409, and nothing changes. Owned by Task 11 (`test_vote_rules`).
5. **A gateway token reused after its battle ends, or used past its budget.** These return 401 and 429, and streamed responses pass through without being buffered. Owned by Task 8 (`test_revoked_token_rejected`, `test_over_cap_rejected`, `test_streams_without_buffering`).

---

## File map

```
LICENSE                         Apache-2.0
README.md                       what it is, run locally, architecture
.env.example                    every setting, no real values
docker-compose.yml              db, api, worker, gateway, web; networks default + sandbox(internal)
data/seed-skills.json           the curated skill list the importer writes (repo, name, path, licence, commit)
sandbox/Dockerfile              image both sides run in; exact CLI pins in sandbox/VERSIONS
server/pyproject.toml
server/alembic.ini
server/src/ggskills/
  config.py                     Settings
  cli.py                        typer: api | worker | gateway | catalog {import,approve,list}
  db/models.py  db/session.py  db/migrations/
  scoring.py                    score(), verdict()
  catalog/licenses.py corpus.py github.py runnable.py categorize.py importer.py
  sandbox/base.py docker.py
  harness/events.py base.py claude_code.py codex.py registry.py
  gateway/tokens.py usage.py app.py
  battles/rules.py files.py runner.py
  moderation.py
  worker.py
  api/app.py auth.py battles.py catalog.py
server/tests/                   mirrors src; fixtures/ for recorded harness streams
web/                            Vite app (src/api.ts, styles/, components/, pages/)
```

---

### Task 1: Repository scaffold, settings and database schema

**Files:**
- Create: `LICENSE`, `.gitignore`, `.env.example`, `docker-compose.yml` (db service only for now: `postgres:17`, port 5432, volume `pgdata`)
- Create: `server/pyproject.toml`, `server/alembic.ini`, `server/src/ggskills/__init__.py`, `config.py`, `db/models.py`, `db/session.py`, `db/migrations/` (Alembic env + first revision)
- Test: `server/tests/conftest.py`, `server/tests/test_db.py`

**Interfaces:**
- Produces:
  - `ggskills.config.Settings` (pydantic-settings, env prefix `GGSKILLS_`). Fields:
    - `database_url: str`
    - `secret_key: str`
    - `anthropic_api_key: str = ""`
    - `openai_api_key: str = ""`
    - `codex_models: list[str] = []`
    - `gateway_internal_url: str = "http://gateway:8081"`
    - `public_url: str = "http://localhost:5173"`
    - `github_client_id: str = ""`
    - `github_client_secret: str = ""`
    - `dev_login: bool = False`
    - `max_concurrent_battles: int = 4`
    - `daily_spend_ceiling_usd: float = 50.0`
    - `battles_per_user_per_day: int = 20`
    - `turn_timeout_s: int = 600`
    - `battle_max_s: int = 3600`
    - `idle_shutdown_s: int = 900`
    - `max_turns: int = 5`
    - `sandbox_image: str = "ggskills-sandbox:dev"`
    - `sandbox_network: str = "ggskills_sandbox"`
    - `files_dir: str = "/data/files"`
    - `per_battle_token_cap: int = 400_000`
  - `ggskills.db.session`: `make_engine(url) -> AsyncEngine`, `make_sessionmaker(engine) -> async_sessionmaker[AsyncSession]`.
  - ORM models in `ggskills.db.models` (UUID primary keys unless noted; `created_at timestamptz default now()` on all):
    - `User`: `github_id: int` (unique), `login: str`, `github_created_at: datetime`, `is_admin: bool=False`, `consented_at: datetime | None`.
    - `Skill`:
      - `repo: str`, `name: str`, `path: str` (folder path in the repo), `license: str` (SPDX), `description: str`
      - `category: str | None`, `example_tasks: list[str]` (jsonb), `installs: int`
      - `status: str` in `candidate|listed|rejected`, `flags: list[str]` (jsonb)
      - unique `(repo, name)`
    - `SkillVersion`: `skill_id`, `commit_sha: str`, `status: str` in `pending|live|retired`. Unique `(skill_id, commit_sha)`.
    - `SkillFile`: `version_id`, `path: str`, `content: bytes`. Primary key `(version_id, path)`.
    - `Battle`:
      - Who and what: `user_id`, `skill_version_id`, `harness: str`, `model: str` (label), `model_id: str`, `task: str`, `skill_side: str` in `a|b`.
      - State: `status: str` in `queued|running|ready|voted|void|auto`, `turn: int=1`, `started_at`, `finished_at`, `last_activity_at`.
      - Result: `vote: str | None` in `a|b|tie|bad`, `result: str | None` in `skill|baseline|tie|bad`, `result_source: str | None` in `vote|auto`, `counted: bool=False`.
      - Recorded facts: `skill_loaded: bool | None`, `name_leaked: bool | None`, `failure: dict | None`, `sessions: dict` (jsonb `{"a": id, "b": id}`), `harness_versions: dict` (jsonb).
      - `hidden: bool=False`.
    - `BattleEvent`:
      - `id: int` (bigserial primary key; this is the SSE id), `battle_id`, `side: str`, `turn: int`, `kind: str`, `payload: dict` (jsonb), `hidden_before_vote: bool`.
      - Index on `(battle_id, id)`.
    - `BattleFile`: `battle_id`, `side`, `path`, `size: int`, `storage_key: str`. Primary key `(battle_id, side, path)`.
    - `GatewayToken`:
      - `token_hash: str` (primary key, sha256 hex), `battle_id`, `expires_at`, `revoked: bool=False`.
      - `input_tokens: int=0`, `output_tokens: int=0`, `upstream_errors: int=0`, `token_cap: int`.
  - Test fixture `db_session` in `conftest.py`: a testcontainers Postgres 17 for the whole session, `alembic upgrade head` once, and a transaction rolled back after each test. Mark tests that need Docker with `@pytest.mark.docker`, and skip them when Docker isn't reachable.

- [ ] **Step 1: Write the failing test.** `test_db.py::test_battle_round_trip` creates a User, Skill, SkillVersion and Battle (`skill_side="a"`, `status="queued"`), then reloads the Battle. Assert `status == "queued"`, `turn == 1`, `counted is False`, `sessions == {}`. Also `test_skill_unique_repo_name`: a second `Skill` with the same `(repo, name)` raises `IntegrityError`.
- [ ] **Step 2: Run it and check it fails.** `cd server && uv run pytest tests/test_db.py -v`. Expected: an import error for `ggskills.db.models`.
- [ ] **Step 3: Write the settings, models, session helpers and the first Alembic revision** (generated with `alembic revision --autogenerate -m "initial"`, then checked by hand). Add `[tool.pytest.ini_options] asyncio_mode = "auto"` and markers. Add ruff (line length 120) and ty config.
- [ ] **Step 4: Run the tests and check they pass.** `uv run pytest tests/test_db.py -v` → 2 passed. Then `uv run ruff check . && uv run ty check` → clean.
- [ ] **Step 5: Commit.** `git add -A && git commit -m "feat: scaffold server, settings and database schema"`

### Task 2: Scoring

**Files:** Create `server/src/ggskills/scoring.py`; Test `server/tests/test_scoring.py`

**Interfaces:**
- Produces:
  - `RANK_MIN_RESULTS = 20`
  - `@dataclass(frozen=True) class Score: n: int; wins: int; ties: int; rate: float; low: float; high: float`
  - `score(wins: int, ties: int, n: int, z: float = 1.96) -> Score`. Uses a Wilson interval on p = (wins + ½·ties)/n, clamped to [0, 1]. When `n == 0`, it returns rate 0.5 with range 0–1.
  - `verdict(s: Score) -> Literal["helps", "unclear", "hurts"]`: "helps" if low > 0.5, "hurts" if high < 0.5, otherwise "unclear".

- [ ] **Step 1: Write the failing tests.** Use `pytest.approx(abs=1e-3)` throughout.
  - `test_score_values`:
    - `score(15, 2, 20)` → rate 0.8, low 0.584, high 0.9193.
    - `score(10, 0, 20)` → 0.5, 0.2993, 0.7007.
    - `score(3, 0, 3)` → 1.0, 0.4385, 1.0.
    - `score(0, 0, 20)` → 0.0, 0.0, 0.1611.
    - `score(30, 10, 50)` → 0.7, 0.5625, 0.809.
  - `test_score_empty`: `score(0, 0, 0)` gives `(0.5, 0.0, 1.0)`.
  - `test_verdict`: `score(15,2,20)` → "helps", `score(10,0,20)` → "unclear", `score(0,0,20)` → "hurts".
- [ ] **Step 2: Run them and check they fail.** `uv run pytest tests/test_scoring.py -v` fails with an import error.
- [ ] **Step 3: Implement `score` and `verdict`.**
- [ ] **Step 4: Run the tests and check they pass.** 3 passed.
- [ ] **Step 5: Commit.** `git commit -am "feat: win-rate score with Wilson interval"` (after `git add`).

### Task 3: Catalog import (licences, corpus, GitHub fetch, runnable flags)

**Files:**
- Create: `server/src/ggskills/catalog/{licenses,corpus,github,runnable,importer}.py`; add `catalog import|approve|list` to `cli.py`
- Create (output): `data/seed-skills.json`
- Test: `server/tests/catalog/test_licenses.py`, `test_corpus.py`, `test_runnable.py`, `test_importer.py`

**Interfaces:**
- Consumes: the models from Task 1.
- Produces:
  - `licenses.OPEN_LICENSES: frozenset[str]` = {"MIT", "Apache-2.0", "ISC", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "MPL-2.0", "Unlicense"}.
  - `licenses.spdx_from_text(text: str) -> str | None`: recognises the opening lines of those licences, else None.
  - `licenses.effective_license(skill_files: Mapping[str, bytes], repo_spdx: str | None) -> str | None`: a `LICENSE*` file at the root of the skill folder wins, then the repo's licence. A skill folder whose `LICENSE*` exists but can't be recognised gives None, never the repo's licence.
  - `licenses.is_open(spdx: str | None) -> bool`
  - `corpus.CorpusSkill(source: str, name: str, installs: int, path: str)`. `path` is the `INDEX.csv` path, and the folder is its parent.
  - `corpus.read_corpus(corpus_dir: Path, limit: int | None) -> list[CorpusSkill]`: reads `INDEX.csv` (header `leaderboard_rank,source,skill,installs,path`) in rank order.
  - `github.GitHub(token: str | None)`, all async with httpx:
    - `repo_license(repo) -> str | None` (`GET /repos/{repo}`, `.license.spdx_id`; `NOASSERTION` counts as None)
    - `latest_commit_for_path(repo, path) -> str` (`GET /repos/{repo}/commits?path=&per_page=1`)
    - `fetch_folder(repo, path, sha) -> dict[str, bytes]` (the tarball at `sha`, filtered to `path/`, with paths relative to the skill folder; refuses folders over 2 MB)
    - `skill_folder_path(repo, skill_name) -> str | None` (finds the folder whose `SKILL.md` front matter `name` equals `skill_name`, using the git tree API)
  - `runnable.flags(skill_md: str, files: Mapping[str, bytes]) -> list[str]`. Returns any of `"mcp"`, `"needs-credentials"`, `"needs-account"`, `"external-binary"`:
    - `"mcp"`: case-insensitive "mcp server", `mcpServers` or `.mcp.json`.
    - `"needs-credentials"`: `API_KEY`, `_TOKEN`, `api key` or `access token`.
    - `"needs-account"`: "sign in", "log in to" or "your account".
    - `"external-binary"`: `brew install`, `apt-get install` or `docker run`.
  - `importer.import_skills(session, gh: GitHub, corpus: list[CorpusSkill], *, categorize: Callable | None) -> ImportReport(listed_candidates: int, excluded_license: int, missing_repo: int)`. It upserts `Skill` (status `candidate`) plus a `SkillVersion` (status `pending`) and its `SkillFile`s. Skills that fail the licence check are skipped and never stored.
  - The CLI:
    - `ggskills catalog import --corpus PATH [--limit N]`
    - `ggskills catalog approve REPO/NAME` sets the skill to `listed` and its newest version to `live`. It refuses a skill with flags unless `--force` is given.
    - `ggskills catalog list [--status S]`
    - `ggskills catalog export-seed` writes `data/seed-skills.json` (the list of listed skills: repo, name, path, licence, commit, category, example_tasks; no file contents).

- [ ] **Step 1: Write the failing tests.**
  - `test_effective_license_prefers_skill_file`: `{"LICENSE.txt": APACHE_HEADER}` with repo `None` → "Apache-2.0".
  - `test_unrecognised_skill_license_excludes`: `{"LICENSE.txt": b"Proprietary. All rights reserved."}` with repo "MIT" → None.
  - `test_repo_license_used_when_no_skill_file`: `{}` with repo "MIT" → "MIT".
  - `test_is_open`: true for "MIT" and "CC0-1.0"; false for None, "NOASSERTION" and "GPL-3.0-only".
  - `test_read_corpus_order_and_limit`: an inline 3-row CSV in tmp_path with limit 2 gives the first two, with the right `installs`.
  - `test_flags`: "Requires the GitHub MCP server" → ["mcp"]; "Set OPENAI_API_KEY first" → ["needs-credentials"]; a plain design skill → [].
  - `test_import_skips_closed_licenses`: a fake `GitHub` (a class with the same async methods) returns repo licence None and no skill LICENSE. The report has `excluded_license == 1` and no Skill row.
- [ ] **Step 2: Run them and check they fail.** `uv run pytest tests/catalog -v` gives import errors.
- [ ] **Step 3: Implement the four modules and the CLI commands.** Read the GitHub token from `GH_TOKEN` (falling back to `gh auth token` output when that is unset) and send it as a Bearer header. Retry 403 and 429 responses once, waiting the time `Retry-After` gives.
- [ ] **Step 4: Run the tests and check they pass.** All of `tests/catalog` passes.
- [ ] **Step 5: Do a real run, then commit.**
  1. Start the db: `docker compose up -d db && uv run alembic upgrade head`.
  2. Import: `uv run ggskills catalog import --corpus /Users/macbook/Mac/work/gglint/skills_corpus --limit 300`. The report prints. Expect most skills listed as candidates, and roughly 16% excluded for licence.
  3. Approve 3 known-good skills: `anthropics/skills/frontend-design`, `mattpocock/skills/tdd` and `vercel-labs/skills/find-skills`.
  4. Export: `uv run ggskills catalog export-seed`.
  5. Commit: `git add server data && git commit -m "feat: catalog import with open-licence filter"`

### Task 4: Categories and example tasks (Claude call)

**Files:** Create `server/src/ggskills/catalog/categorize.py`; Modify `importer.py` (call it when given); Test `server/tests/catalog/test_categorize.py`

**Interfaces:**
- Produces:
  - `CATEGORIES = ("Frontend", "Design", "Testing", "Debugging", "Code review", "Planning", "Docs", "Data", "DevOps", "Browser", "Media", "Meta", "Other")`
  - `class SkillMeta(BaseModel): category: Literal[*CATEGORIES]; example_tasks: list[str]`. A validator requires exactly 3 items, each 20–200 characters.
  - `async def categorize(client: anthropic.AsyncAnthropic, name: str, description: str) -> SkillMeta | None`. It calls `await client.messages.parse(model="claude-opus-5-5", max_tokens=2048, messages=[...], output_format=SkillMeta)`. If `response.stop_reason == "refusal"` or `parsed_output` is None, it returns None, and the admin fills the fields in.
  - The prompt asks for 3 tasks a visitor could type, that fit an empty workspace with no files or accounts, and that would show off what the skill does.

- [ ] **Step 1: Write the failing tests.** Use a fake client whose `messages.parse` returns an object with `stop_reason` and `parsed_output`.
  - `test_categorize_returns_meta`: stop_reason "end_turn" with a valid SkillMeta returns it.
  - `test_categorize_refusal_returns_none`: stop_reason "refusal" returns None.
  - `test_skillmeta_requires_three_tasks`: two tasks raise `ValidationError`.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.** Wire it into the importer: it runs for new skills when `GGSKILLS_ANTHROPIC_API_KEY` is set and leaves the fields empty otherwise.
- [ ] **Step 4: Run the tests and check they pass.** Then run the import again with the key set and check `catalog list` shows categories.
- [ ] **Step 5: Commit.** `git commit -m "feat: categorise skills and draft example tasks with Claude"` (after `git add`).

### Task 5: Sandbox image and Docker sandbox provider

**Files:**
- Create: `sandbox/Dockerfile`, `sandbox/VERSIONS`
- Create: `server/src/ggskills/sandbox/base.py`, `docker.py`
- Modify: `docker-compose.yml` (add the `sandbox` network, `internal: true`)
- Test: `server/tests/sandbox/test_docker_sandbox.py` (all `@pytest.mark.docker`)

**Interfaces:**
- Produces, in `ggskills.sandbox.base`:
  - `class SandboxError(Exception)` (infrastructure) and `class SandboxTimeout(Exception)`.
  - `class Sandbox(Protocol)`:
    - `id: str`
    - `async def write_files(self, files: Mapping[str, bytes]) -> None` (absolute paths; creates parent folders; files are owned by `agent`)
    - `def exec_lines(self, argv: Sequence[str], *, env: Mapping[str, str], cwd: str, timeout_s: float) -> AsyncIterator[str]` (yields stdout lines without the newline, keeps stderr separately for `last_stderr`, raises `SandboxTimeout` after `timeout_s`, raises `SandboxError` when the container is gone)
    - `last_exit_code: int | None`, `last_stderr: str`
    - `async def collect_files(self, root: str, *, max_files: int = 50, max_file_bytes: int = 5_000_000, max_total_bytes: int = 20_000_000) -> dict[str, bytes]` (relative paths; skips larger files; stops at the caps)
    - `async def close(self) -> None` (idempotent)
  - `class SandboxProvider(Protocol): async def create(self) -> Sandbox`
  - `DockerSandboxProvider(image: str, network: str)` in `docker.py`:
    - Drives the `docker` CLI through `asyncio.create_subprocess_exec`.
    - Runs `docker run -d --rm --network <network> --user agent --memory 4g --cpus 2 --pids-limit 512 <image> sleep infinity`, and `docker exec` for commands.
    - Writes files by piping a tar into `docker exec -i ... tar -x -C /`.
- `sandbox/Dockerfile`:
  - `FROM node:24-bookworm-slim`. Installs python3, python3-pip, git, curl and ca-certificates.
  - `npm i -g @anthropic-ai/claude-code@<exact> @openai/codex@<exact>`. Pin the versions current on the build day and write both in `sandbox/VERSIONS`.
  - Adds user `agent` (home `/home/agent`) and `WORKDIR /workspace` owned by `agent`. Sets `ENV DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`.
  - Build it with `docker build -t ggskills-sandbox:dev sandbox/`.

- [ ] **Step 1: Write the failing tests.**
  - `test_exec_streams_lines`: `exec_lines(["sh","-c","echo one; sleep 1; echo two"])` yields ["one", "two"], and the first line arrives before 1 s has passed.
  - `test_exec_timeout`: `["sleep","5"]` with `timeout_s=1` raises `SandboxTimeout`.
  - `test_write_then_collect`: write `/workspace/a/index.html`; `collect_files("/workspace")` == `{"a/index.html": b"..."}`.
  - `test_collect_files_respects_caps`: 60 small files gives exactly 50, and a 6 MB file is skipped.
  - `test_no_internet`: with the sandbox network, `curl -sS -m 5 https://example.com` exits non-zero.
- [ ] **Step 2: Run them and check they fail.** `docker compose up -d && docker build -t ggskills-sandbox:dev sandbox && uv run pytest tests/sandbox -v -m docker`.
- [ ] **Step 3: Implement `base.py` and `docker.py`.**
- [ ] **Step 4: Run the tests and check they pass.** 5 passed.
- [ ] **Step 5: Commit.** `git add sandbox server docker-compose.yml && git commit -m "feat: docker sandbox provider and agent image"`

### Task 6: Harness spike: record real event streams

This task settles what the plan can't know yet: the exact event shapes and how each CLI shows that a skill was loaded. It needs real API keys. They are used only here, passed straight into a throwaway container on the default network, and never committed.

**Files:** Create `server/tests/fixtures/claude_code/{with_skill,no_skill}.jsonl`, `server/tests/fixtures/codex/{with_skill,no_skill}.jsonl`, `docs/harness-notes.md`

- [ ] **Step 1: Record Claude Code.** In a container from the sandbox image:
  - Copy `anthropics/skills/frontend-design` into `/home/agent/.claude/skills/frontend-design/`.
  - Run `claude -p "/frontend-design Build a one-file landing page for a bike repair shop" --output-format stream-json --verbose --model claude-haiku-5-5 --permission-mode bypassPermissions`, saving stdout to `with_skill.jsonl`.
  - Repeat without the skill and without the prefix to get `no_skill.jsonl`.
- [ ] **Step 2: Record Codex.** Copy the same skill into `/home/agent/.agents/skills/frontend-design/`. Run `codex exec --json --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check -C /workspace -m <a model from CODEX_MODELS> '$frontend-design Build a one-file landing page for a bike repair shop'`. Then record the no-skill run. If Codex doesn't pick up skills from `~/.agents/skills`, try `~/.codex/skills`, and record which folder worked.
- [ ] **Step 3: Write `docs/harness-notes.md`.** For each harness, record:
  - the CLI version;
  - the skill folder that worked;
  - the event types seen, with one example line each;
  - **the signature that proves the skill loaded.** For Claude Code, expect a `tool_use` named `Skill` with `input.skill`, or the slash command expanding into the prompt. For Codex, expect the explicit mention to inject the skill, or a command reading `SKILL.md`;
  - which events mention the skill's path or name;
  - how the session or thread id appears;
  - the follow-up command that resumes it.
- [ ] **Step 4: Trim and scrub the fixtures.** Shorten each fixture to at most 40 lines and scrub anything secret, keeping every distinct event type. Check with `grep -iE "sk-|api[_-]?key" server/tests/fixtures -r` → no matches.
- [ ] **Step 5: Commit.** `git add server/tests/fixtures docs/harness-notes.md && git commit -m "chore: record harness event streams"`

### Task 7: Harness adapters

**Files:** Create `server/src/ggskills/harness/{events,base,claude_code,codex,registry}.py`; Test `server/tests/harness/test_claude_code.py`, `test_codex.py`

**Interfaces:**
- Consumes: the fixtures and `docs/harness-notes.md` from Task 6.
- Produces:
  - `events.EventKind = Literal["init", "text", "tool_call", "tool_result", "skill_loaded", "done", "error"]`
  - `@dataclass(frozen=True) class Event: kind: EventKind; payload: dict[str, Any]; hidden_before_vote: bool = False`. The payload shapes are:
    - `init {"session_id": str, "version": str}`
    - `text {"text": str}`
    - `tool_call {"tool": str, "summary": str}`, where summary is the command, the file path, or the tool name
    - `tool_result {"is_error": bool}`
    - `skill_loaded {"skill": str}`
    - `done {"duration_ms": int | None}`
    - `error {"message": str}`
  - `base.Harness` (Protocol):
    - `id: str`, `label: str`, `models: dict[str, str]` (label → model id)
    - `def skill_dir(self, skill_name: str) -> str`
    - `def first_turn_argv(self, task: str, skill_name: str | None, model_id: str) -> list[str]`
    - `def resume_argv(self, session_id: str, message: str, model_id: str) -> list[str]`
    - `def env(self, gateway_url: str, token: str) -> dict[str, str]`
    - `def parse_line(self, line: str, skill_name: str | None) -> list[Event]`
  - `ClaudeCode()`:
    - `id="claude-code"`, `label="Claude Code"`, models `{"Sonnet 5.5": "claude-sonnet-5-5", "Opus 5.5": "claude-opus-5-5", "Haiku 5.5": "claude-haiku-5-5"}`
    - `skill_dir` = `/home/agent/.claude/skills/<name>`
    - the first turn prefixes `/<name> `
    - `env` = `{"ANTHROPIC_BASE_URL": f"{gateway_url}/anthropic", "ANTHROPIC_API_KEY": token}`
  - `Codex(models: dict[str, str])`:
    - `id="codex"`, `label="Codex"`
    - `skill_dir` is the folder Task 6 recorded
    - the first turn prefixes `$<name> `
    - `env` = `{"OPENAI_BASE_URL": f"{gateway_url}/openai/v1", "OPENAI_API_KEY": token, "CODEX_API_KEY": token}`
  - Both adapters:
    - mark every event whose raw line contains the skill folder path, or the skill's `SKILL.md` path, as `hidden_before_vote=True`;
    - emit `skill_loaded` (always hidden) on the signature from `harness-notes.md`;
    - turn lines that aren't JSON into `[]`.
  - `registry.harnesses(settings) -> dict[str, Harness]`: includes Codex only when `settings.codex_models` is non-empty, with each label equal to its id.

- [ ] **Step 1: Write the failing tests** (one module per harness).
  - `test_argv_with_skill_prefixes_mention`:
    - ClaudeCode: `first_turn_argv("Build X", "frontend-design", "claude-haiku-5-5")` contains `"/frontend-design Build X"`, `"--output-format"`, `"stream-json"`, `"--verbose"` and `"--model"`, `"claude-haiku-5-5"`.
    - Codex: contains `"$frontend-design Build X"`, `"--json"`, `"-m"`.
  - `test_argv_without_skill_is_plain_task`: `first_turn_argv("Build X", None, ...)` has `"Build X"` as the prompt.
  - `test_with_skill_fixture_emits_skill_loaded`: parsing every line of `with_skill.jsonl` gives exactly one or more `skill_loaded` events, all with `hidden_before_vote=True`.
  - `test_no_skill_fixture_has_no_skill_loaded`
  - `test_events_touching_skill_dir_are_hidden`: a synthetic tool line whose input path is `skill_dir("frontend-design") + "/SKILL.md"` gives events that are all hidden.
  - `test_fixture_has_init_text_done`: the fixture gives at least one `init` with a non-empty `session_id`, at least one `text`, and a final `done`.
  - `test_resume_argv`: it contains the session id and the message.
  - `test_registry_hides_codex_without_models`
- [ ] **Step 2: Run them and check they fail.** `uv run pytest tests/harness -v`.
- [ ] **Step 3: Implement the adapters** against the recorded event shapes.
- [ ] **Step 4: Run the tests and check they pass.**
- [ ] **Step 5: Commit.** `git commit -m "feat: claude code and codex harness adapters"` (after `git add`).

### Task 8: Model gateway

**Files:** Create `server/src/ggskills/gateway/{tokens,usage,app}.py`; add a `gateway` command to `cli.py` (uvicorn on port 8081); Test `server/tests/gateway/test_tokens.py`, `test_usage.py`, `test_app.py`

**Interfaces:**
- Consumes: `GatewayToken` and `Settings`.
- Produces:
  - `tokens`:
    - `async issue_token(session, battle_id, *, ttl_s: int, token_cap: int) -> str` (plaintext `ggb_` + 32 random url-safe bytes; stores the sha256)
    - `async revoke_tokens(session, battle_id) -> None`
    - `async check_token(session, plaintext) -> GatewayToken` (raises `TokenRejected(status: 401 | 429)`: unknown, revoked or expired → 401; `input_tokens + output_tokens >= token_cap` → 429)
    - `async add_usage(session, token_hash, input_tokens, output_tokens) -> None`
    - `async add_upstream_error(session, token_hash) -> None`
    - `async battle_usage(session, battle_id) -> Usage(input_tokens: int, output_tokens: int, upstream_errors: int)`
  - `usage`:
    - `class AnthropicMeter`: `feed(chunk: bytes)` parses SSE. `message_start.message.usage.input_tokens` plus `cache_creation_input_tokens` and `cache_read_input_tokens` count as input. The last `message_delta.usage.output_tokens` counts as output. `feed_json(body: bytes)` handles non-streaming responses.
    - `class OpenAIMeter`: the same, using `response.completed` → `response.usage.input_tokens` and `output_tokens`.
    - Both expose `.input_tokens` and `.output_tokens`.
  - `app.create_gateway_app(settings, sessionmaker, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI` with these routes:
    - `/{provider}/{path:path}` for any method. `provider` is `anthropic` (upstream `https://api.anthropic.com`, token read from `x-api-key`, real key sent as `x-api-key`) or `openai` (upstream `https://api.openai.com`, token read from `Authorization: Bearer`, real key sent the same way).
    - Every other request header is forwarded except `host` and `content-length`.
    - The upstream response is streamed back chunk by chunk with `StreamingResponse`, feeding the meter as it goes. Usage is stored when the stream closes.
    - An upstream status ≥ 500, or a connection error, calls `add_upstream_error` and returns 502.
    - `GET /healthz` → 200.

- [ ] **Step 1: Write the failing tests.** The upstream is faked with `httpx.MockTransport`, and the db with the `db_session` fixture.
  - `test_issue_and_check_token`: a fresh token checks out, and the stored hash is not the plaintext.
  - `test_revoked_token_rejected`: after `revoke_tokens`, a proxied call returns 401 and the upstream is never called.
  - `test_over_cap_rejected`: with `token_cap=100` and usage at 100, the call returns 429.
  - `test_key_swapped`: the upstream sees `x-api-key == settings.anthropic_api_key` and never the battle token.
  - `test_anthropic_meter_sse`: a recorded 6-event SSE body gives input 25 (input 10 + cache 15) and output 42.
  - `test_openai_meter_sse`: a `response.completed` event with usage 30/7 gives 30 and 7.
  - `test_streams_without_buffering`: the upstream yields 3 chunks with 0.3 s gaps. The client gets its first chunk in under 0.25 s, and usage is stored after the close.
  - `test_upstream_5xx_counts_error`: an upstream 503 gives 502, and `upstream_errors == 1`.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and check they pass.**
- [ ] **Step 5: Commit.** `git commit -m "feat: model gateway with per-battle tokens and usage metering"` (after `git add`).

### Task 9: Battle rules and the first-turn runner

**Files:** Create `server/src/ggskills/battles/{rules,files,runner}.py`; Test `server/tests/battles/test_rules.py`, `test_runner.py`

**Interfaces:**
- Consumes: Sandbox and SandboxProvider (Task 5), Harness and Event (Task 7), tokens (Task 8), models (Task 1).
- Produces:
  - `rules`:
    - `Side = Literal["a", "b"]`, `Vote = Literal["a", "b", "tie", "bad"]`, `Result = Literal["skill", "baseline", "tie", "bad"]`, `SideOutcome = Literal["ok", "agent_failed", "infra_failed"]`
    - `result_from_vote(vote: Vote, skill_side: Side) -> Result`
    - `@dataclass Outcome: status: Literal["ready", "void", "auto"]; result: Result | None`
    - `classify_outcome(a: SideOutcome, b: SideOutcome, skill_side: Side) -> Outcome`:
      - both ok → ready/None
      - any infra failure → void/None
      - both agent_failed → void/None
      - one agent_failed → auto, with "skill" if the skill side finished and "baseline" otherwise
    - `is_counted(*, skill_loaded: bool | None, voter_github_created_at: datetime, voter_login: str, skill_repo: str, now: datetime) -> bool`. A vote counts only when the skill loaded, the account is at least 30 days old, and the voter isn't the repo owner. The owner is `skill_repo.split("/")[0]`, compared case-insensitively.
    - `visible_events(rows: Sequence[BattleEvent], *, revealed: bool) -> list[BattleEvent]`: drops `hidden_before_vote` rows until revealed, and drops `init` rows always.
    - `name_leaked(rows: Sequence[BattleEvent], skill_name: str) -> bool`: true if any visible text or tool_call summary contains the skill name, case-insensitively.
  - `files`: `class FileStore(Protocol): async put(key: str, data: bytes); async get(key: str) -> bytes` and `LocalFileStore(root: Path)`. The key is `f"{battle_id}/{side}/{path}"`, and `..` in a path is rejected.
  - `runner`:
    - `@dataclass RunnerDeps: sessionmaker; provider: SandboxProvider; harnesses: Mapping[str, Harness]; files: FileStore; settings: Settings`
    - `async def run_first_turn(battle_id: UUID, deps: RunnerDeps) -> None`. It:
      1. Loads the battle.
      2. Creates both sandboxes concurrently. A `SandboxError` here counts as infra failure for both sides.
      3. Writes the skill files into `harness.skill_dir(name)` on the skill side only.
      4. Issues one gateway token, with ttl `battle_max_s` and cap `per_battle_token_cap`.
      5. Runs both sides concurrently with `turn_timeout_s`. Each parsed Event is stored as a `BattleEvent(turn=1)` as it arrives, and `last_activity_at` is updated.
      6. Classifies each side:
         - ok: the CLI exited 0 and a `done` event arrived.
         - infra_failed: a `SandboxError`, or the CLI failed while `battle_usage.upstream_errors > 0`.
         - agent_failed: everything else, including `SandboxTimeout`.
      7. Collects files from `/workspace` into the FileStore and `BattleFile`.
      8. Sets `skill_loaded` (any `skill_loaded` event on the skill side), `name_leaked`, `sessions`, `harness_versions`, `failure`, `status` and `result`. When the status is `auto`, it also sets `result_source="auto"` and `counted = skill_loaded is True`.
      9. Revokes the token, closes both sandboxes, and sets `finished_at`.

- [ ] **Step 1: Write the failing tests.**
  - `test_rules.py`:
    - `test_result_from_vote`: (a, skill side a) → skill; (a, b) → baseline; tie → tie; bad → bad.
    - `test_classify_outcome_table`: covers all 9 combinations with the expected status and result.
    - `test_is_counted`: a 10-day-old account → False; the repo owner `anthropics` voting on `anthropics/skills` → False; `skill_loaded=False` → False; an ordinary 400-day-old account → True.
    - `test_visible_events_hides_until_reveal`
    - `test_name_leaked`
  - `test_runner.py` uses a `FakeProvider` and `FakeSandbox` (scripted lines, scripted exit code, scripted exceptions, recorded `write_files`) and a `FakeHarness` with a trivial `parse_line` (JSON → Event):
    - `test_happy_path_ready`: status ready, events stored for both sides, skill files written only on the skill side, token revoked, both sandboxes closed.
    - `test_skill_side_timeout_is_auto_loss`: status auto, result "baseline".
    - `test_sandbox_create_error_voids`: status void.
    - `test_files_collected`: the FileStore holds `a/index.html`.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement `rules.py`, `files.py` and `runner.py`.**
- [ ] **Step 4: Run the tests and check they pass.**
- [ ] **Step 5: Commit.** `git commit -m "feat: battle rules and first-turn runner"` (after `git add`).

### Task 10: Worker loop, queue and spend ceiling

**Files:** Create `server/src/ggskills/worker.py`; add a `worker` command to `cli.py`; Test `server/tests/test_worker.py`

**Interfaces:**
- Consumes: `run_first_turn` and `RunnerDeps` (Task 9), `battle_usage` (Task 8).
- Produces:
  - `PRICES_USD_PER_MTOK: dict[str, tuple[float, float]] = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}`, plus prices for Codex models from settings `codex_prices` (`model=in/out`). An unknown model is priced at the highest known rate.
  - `async claim_next(session) -> UUID | None`: `SELECT ... WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1`, then sets `running` and `started_at`.
  - `async queue_position(session, battle_id) -> int` (1-based among queued battles; 0 if not queued)
  - `async spend_today_usd(session) -> float` (gateway usage for battles created since midnight UTC × prices)
  - `async paused(session, settings) -> bool` (spend ≥ ceiling)
  - `async worker_loop(deps: RunnerDeps, *, poll_s: float = 1.0, stop: asyncio.Event) -> None`. It keeps at most `max_concurrent_battles` battles running as tasks, and claims new ones only when it isn't paused.

- [ ] **Step 1: Write the failing tests.**
  - `test_claim_next_skips_locked`: two concurrent sessions claim two different battles, and a third claim gets None.
  - `test_queue_position`
  - `test_spend_today_usd`: 1M input and 1M output tokens on `claude-sonnet-5-5` gives 12.0.
  - `test_loop_respects_concurrency`: with max 2 and 5 queued, and a fake runner that blocks, exactly 2 are running at once.
  - `test_loop_pauses_at_ceiling`
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and check they pass.**
- [ ] **Step 5: Commit.** `git commit -m "feat: worker loop with queue, concurrency cap and spend ceiling"` (after `git add`).

### Task 11: API (auth, battles, stream, vote, files, catalog, leaderboard, moderation)

**Files:** Create `server/src/ggskills/api/{app,auth,battles,catalog}.py`, `server/src/ggskills/moderation.py`; add an `api` command to `cli.py` (port 8080); Test `server/tests/api/test_auth.py`, `test_battles.py`, `test_catalog.py`, `test_moderation.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 7, 9 and 10.
- Produces `create_app(settings, sessionmaker, moderator: Moderator, files: FileStore, github_oauth: GitHubOAuth) -> FastAPI` and the HTTP contract below. The web app (Tasks 12–14) relies on these exact shapes.
  - **Auth.** Uses Starlette `SessionMiddleware` (cookie `ggs`, `secret_key`, same-site lax).
    - `GET /auth/github/login` → 302 to GitHub.
    - `GET /auth/github/callback` upserts the User, taking `github_created_at` from `GET /user` `.created_at`, and redirects to `public_url`.
    - `POST /auth/logout`.
    - `POST /auth/dev-login {login}` exists only if `dev_login`. It creates a user with `github_created_at` 400 days ago.
    - `GET /api/me` → `{login, consented: bool} | 401`.
    - `POST /api/me/consent` → 204.
  - **Options and skills.**
    - `GET /api/options` → `{harnesses: [{id, label, models: [label]}]}`
    - `GET /api/skills?q=&limit=20` → `[{id, name, repo, license, category, description, example_tasks}]`. These are listed skills with a live version, filtered by name or repo with `ILIKE`.
  - **Starting a battle.** `POST /api/battles {skill_id, harness, model, task}`.
    - The response is 201 `{id}`.
    - Errors: 401 not signed in; 403 `{"error": "consent_required"}`; 400 for an unknown skill, harness or model, or a task that isn't 1–4000 characters; 422 `{"error": "moderation", "reason"}`; 429 `{"error": "daily_limit"}` at `battles_per_user_per_day` in the last 24 h; 503 `{"error": "paused"}` when `paused()`.
    - It picks `skill_side` at random with `secrets.choice`.
  - **Reading a battle.** `GET /api/battles/{id}` → `{id, status, queue_position, skill: {name, repo}, harness, model, task, turn, max_turns, is_owner, can_vote, events: [{id, side, turn, kind, payload}], files: {a: [path], b: [path]}, failure_side: "a"|"b"|null, vote, reveal}`.
    - The owner can always read it. Anyone, signed in or not, can read it once the status is `voted` or `auto` and it isn't `hidden` (the public battle page). Anyone else gets 404. The same rule applies to the stream and file endpoints.
    - `can_vote` is `is_owner and status == "ready" and vote is None`.
    - `events` are `visible_events(revealed=status in (voted, auto))`.
    - `reveal` is `{skill_side, skill_loaded, outcome}` or null. `outcome` is one of the four sentences from the mock:
      - `"That counts as a win for {skill}."`
      - `"That counts as a win for no skill."`
      - `"That counts as a tie."`
      - `"That counts as a tie, and as \"both bad\"."`
  - **Streaming a battle.** `GET /api/battles/{id}/stream` is SSE via sse-starlette.
    - It sends `event: battle` with `id = BattleEvent.id` and data `{id, side, turn, kind, payload}` for visible events only.
    - It sends `event: status` with data `{status, queue_position}` whenever the status or queue position changes.
    - It polls the db every 0.5 s, honours `Last-Event-ID`, and closes after a final status.
  - **Voting.** `POST /api/battles/{id}/vote {choice}`.
    - 200 returns the GET body (now revealed).
    - Errors: 403 not the owner; 409 the status isn't ready or a vote already exists.
    - It sets `vote`, `result = result_from_vote(...)`, `result_source = "vote"`, `counted = is_counted(...)` and `status = "voted"`.
  - **Files.** `GET /api/battles/{id}/files/{side}/{path:path}`.
    - Only `a` or `b`, and 404 if the file is missing.
    - Headers `Content-Security-Policy: sandbox allow-scripts` and `X-Content-Type-Options: nosniff`, plus a guessed content type. A non-text file is served as an attachment.
  - **Lists.**
    - `GET /api/my/battles` → `[{id, title, created_at}]`. The title is the task's first 60 characters, newest first, at most 30.
    - `GET /api/leaderboard?harness=&model=` → `{ranked: [{name, repo, rate, low, high, results, verdict}], provisional: [{name, repo, results, needed}]}`. It aggregates counted battles by skill (all versions), uses `score()` and `RANK_MIN_RESULTS`, sorts ranked by `low` descending, and excludes `hidden` battles.
  - **Moderation.**
    - `class Moderator(Protocol): async def check(text: str) -> ModerationResult(allowed: bool, reason: str)`.
    - `ClaudeModerator(client: AsyncAnthropic)` uses `client.messages.parse(model="claude-opus-5-5", max_tokens=1024, output_format=ModerationVerdict)`, where `ModerationVerdict(allowed: bool, reason: str)`. A refusal stop reason means not allowed. The prompt blocks tasks asking for malware, attacks on others' systems, sexual content involving minors, harassment of real people, or credential theft. Ordinary coding and design tasks are allowed.
    - `AllowAllModerator` is used when no Anthropic key is set.

- [ ] **Step 1: Write the failing tests.** Use httpx `AsyncClient` with `ASGITransport`, sign in with dev-login, and seed with a factory helper.
  - `test_auth.py`: `test_me_requires_login`, `test_dev_login_then_me`, `test_consent_required_before_battle`.
  - `test_battles.py`:
    - `test_create_battle_queued`
    - `test_daily_limit` (the 21st battle returns 429)
    - `test_paused_returns_503`
    - `test_moderation_rejects` (a fake Moderator → 422)
    - `test_get_battle_hides_hidden_events_before_vote`
    - `test_vote_rules`: a non-owner gets 403; voting while running gets 409; the first vote gets 200 with `reveal.skill_side` set; a second vote gets 409.
    - `test_vote_reveals_hidden_events`
    - `test_stream_resumes_after_last_event_id`: insert 5 events, connect with `Last-Event-ID` = the 3rd id, and receive exactly events 4–5.
    - `test_file_preview_is_sandboxed`: the CSP header is present, and `../` in the path gives 404.
    - `test_battle_visibility`: a signed-out reader gets 404 while the battle is `ready`, and 200 once it is `voted`. It gets 404 again after `ggskills battle hide ID`, a CLI command this task adds that sets `hidden=True`.
  - `test_catalog.py`:
    - `test_options_hide_codex_without_models`
    - `test_skills_search`
    - `test_leaderboard_ranks_and_provisional`: skill X with 20 counted results (15 wins, 2 ties) is ranked with rate 0.8 and verdict "helps"; skill Y with 5 results is provisional, needing 15; uncounted battles are ignored.
  - `test_moderation.py`: a fake client with refusal → not allowed.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.** Mount the routers. Serve `/api/*` and `/auth/*` only, since the web app is separate.
- [ ] **Step 4: Run the tests and check they pass.** Then run the full suite: `uv run pytest -v` (the docker-marked tests too, with Docker running).
- [ ] **Step 5: Commit.** `git commit -m "feat: api for battles, voting, streaming, catalog and leaderboard"` (after `git add`).

### Task 12: Web app shell, tokens, sidebar and Start page

**Files:**
- Create: `web/` (Vite React-TS template, then trimmed), `web/biome.json`, `web/src/main.tsx`, `App.tsx` (routes `/`, `/b/:id`, `/leaderboard`)
- Create: `web/src/api.ts`, `web/src/styles/corridor-tokens.css`, `web/src/styles/app.css`
- Create: `web/src/components/{Sidebar,Composer,PillPicker}.tsx`, `web/src/pages/StartPage.tsx`
- Test: `web/src/components/Composer.test.tsx`

**Interfaces:**
- Consumes: the HTTP contract from Task 11.
- Produces:
  - `api.ts` holds typed fetchers for every endpoint above, with types `Battle`, `BattleEvent`, `Skill`, `Options`, `Leaderboard`, `Me` matching the JSON exactly. It also has `openBattleStream(id, onEvent, onStatus): () => void` (EventSource) and `ApiError(status, body)`.
  - The `Composer` props are `{skills: Skill[]; options: Options; onSubmit(v: {skillId: string; harness: string; model: string; task: string}): void; busy: boolean}`.
- Styles:
  - `corridor-tokens.css` is a copy of `project/colors_and_type.css` from the Corridor Core Platform UI Kit (https://claude.ai/artifact/Eyep42voCHqbtGN5hRT8Tm; read it with the Artifact tool), with the `@font-face` and `@import` lines removed. Dark mode is `[data-theme="dark"]`, set from `prefers-color-scheme`.
  - The font is `@fontsource/dm-sans` at weights 400, 500 and 600.
- Layout and copy follow the mock's "Start a battle" artboard:
  - The sidebar holds the "gg-skills" mark, **New battle**, **Leaderboard**, "Your battles" (from `/api/my/battles`), and **Sign in with GitHub** when signed out.
  - The headline is "Does this skill actually help?" with the sub-line "You get two answers, one with the skill and one without. Pick the better one."
  - The rounded composer holds the textarea (placeholder "Give the agent a task…"), the skill pill (with a searchable menu), the harness pill and the model pill, and a round send button with `aria-label="Start battle"`.
  - Example chips come from the chosen skill's `example_tasks`.
  - The footnote reads "Your task and both answers are made public after you vote. Don't paste secrets."
  - The first submit by an unconsented user shows a consent dialog with that same sentence and **I agree**, which posts `/api/me/consent`.
  - Submitting navigates to `/b/:id`.
- The dev server proxies `/api` and `/auth` to `http://localhost:8080`.

- [ ] **Step 1: Write the failing tests.**
  - `test("send is disabled until a task is typed")`
  - `test("clicking an example fills the task")`
  - `test("submits chosen skill, harness, model and task")`: render with 2 skills and the options; pick the second skill and type; click "Start battle"; `onSubmit` is called with `{skillId: "s2", harness: "claude-code", model: "Sonnet 5.5", task: "Build X"}`.
- [ ] **Step 2: Run them and check they fail.** `cd web && pnpm vitest run`.
- [ ] **Step 3: Implement the shell, tokens, sidebar, composer and Start page.**
- [ ] **Step 4: Check.** `pnpm vitest run` passes, `pnpm biome check .` is clean, and `pnpm tsc --noEmit` is clean.
- [ ] **Step 5: Commit.** `git add web && git commit -m "feat(web): shell, sidebar and start page"`

### Task 13: Web Battle page

**Files:** Create `web/src/pages/BattlePage.tsx`, `web/src/components/{AnswerColumn,VoteBar,FilePreview,FollowUpBox}.tsx`; Test `web/src/components/VoteBar.test.tsx`, `AnswerColumn.test.tsx`, `web/src/pages/BattlePage.test.tsx`

**Interfaces:**
- Consumes: `api.ts` (Task 12).
- Produces:
  - `AnswerColumn` props: `{label: "Answer A" | "Answer B"; events: BattleEvent[]; files: string[]; battleId: string; side: "a" | "b"; tag: string | null; failed: boolean}`
  - `VoteBar` props: `{onVote(choice: "a" | "b" | "tie" | "bad"): void; disabled: boolean}`
- Layout follows the mock's "Battle" artboard:
  - A top line with the skill name and "Claude Code · Sonnet 5.5".
  - The task in a right-aligned bubble.
  - Two columns, each with: its label; text events joined into paragraphs; a collapsible summary "Ran {n} commands, made {m} files" (n = `tool_call` count, m = files length) that expands to the list of tool_call summaries; and a `FilePreview` for each `.html` file. `FilePreview` is an `<iframe sandbox="allow-scripts">` pointing at the files URL, with an **Open** link.
  - While a column is still running, it shows a subtle "Working…" line.
  - While queued, it shows "Waiting for a free sandbox · {n} ahead of you".
  - While voting is open, the vote row shows "Which is better?" with **A is better**, **Tie**, **Both bad**, **B is better**.
  - After the vote:
    - The tags are "with {skill}" on the skill side and "no skill" on the other.
    - The line reads "You voted **{label}**. Answer {X} had {skill}, answer {Y} had no skill." followed by `reveal.outcome`.
    - The buttons are **New battle** and **Leaderboard**.
  - For `status == "auto"`, it shows "Answer {failed side} didn't finish ({reason}), so this battle was scored automatically."
  - For `void`, it shows "Something went wrong on our side. This battle doesn't count." with a **Run it again** button that posts the same skill, harness, model and task.
  - The follow-up box ("Ask both a follow-up…", with the hint "Both answers get the same follow-up. Voting ends the battle.") renders only when `can_vote` and `turn < max_turns`. It is disabled until Task 16 wires it.

- [ ] **Step 1: Write the failing tests.**
  - `VoteBar.test`: clicking "Both bad" calls `onVote("bad")`.
  - `AnswerColumn.test`: 4 `tool_call` events and 2 files show "Ran 4 commands, made 2 files"; text events render in order.
  - `BattlePage.test` (with mocked `api`):
    - "shows vote row when can_vote"
    - "after voting shows tags and outcome and hides vote row and follow-up box"
    - "queued shows queue position"
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and check they pass, along with biome and tsc.**
- [ ] **Step 5: Commit.** `git commit -m "feat(web): battle page with streaming, vote and reveal"` (after `git add`).

### Task 14: Web Leaderboard page

**Files:** Create `web/src/pages/LeaderboardPage.tsx`; Test `web/src/pages/LeaderboardPage.test.tsx`

**Interfaces:**
- Consumes: `api.leaderboard(harness?, model?)`.
- Layout follows the mock's "Leaderboard" artboard:
  - The title "Leaderboard" and the sub-line "How often a skill beats the same agent with no skill, in blind votes."
  - A harness toggle: All / Claude Code / Codex, where Codex appears only if the options include it.
  - A list with columns # / Skill (name with the repo under it) / Win rate vs no skill (a percentage and a thin bar with a tick at 50%) / Votes.
  - A dashed "No skill · 50%" divider sits before the first row whose `rate < 0.5`.
  - The footnote reads "A skill is ranked once it has 20 votes. Below 50% means the skill made answers worse. Only skills with an open-source licence are listed."
  - Provisional skills are listed below in a small "Not enough votes yet" section with "{needed} more votes needed".
  - Empty state: "No skill has 20 votes yet. Start a battle to get things going." with a **Start a battle** link.

- [ ] **Step 1: Write the failing tests.**
  - "renders divider between 50% rows": rows at rates 0.71, 0.55, 0.48 put the divider between rows 2 and 3.
  - "empty state"
  - "harness toggle refetches with harness param"
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and check they pass, along with biome and tsc.**
- [ ] **Step 5: Commit.** `git commit -m "feat(web): leaderboard page"` (after `git add`).

### Task 15: Full stack in Docker Compose and a smoke test

**Files:**
- Modify: `docker-compose.yml`. It adds:
  - `api`, `worker` and `gateway` services built from `server/Dockerfile`, each running a different command;
  - `web` running `pnpm dev --host`;
  - the `sandbox` internal network on `gateway` only;
  - `/var/run/docker.sock` mounted on `worker`;
  - a shared `files` volume on api and worker;
  - `GGSKILLS_DEV_LOGIN=1` by default.
- Create: `server/Dockerfile`, `scripts/smoke.sh`, `README.md` (what it is; quick start: `cp .env.example .env`, add keys, `docker build -t ggskills-sandbox:dev sandbox`, `docker compose up`, `uv run ggskills catalog import ...`, approve; how it works, with the spec's diagram; licence)

- [ ] **Step 1: Write `scripts/smoke.sh`.** Using `curl`, it:
  1. Dev-logs in and consents.
  2. Picks the first listed skill and Claude Code · Haiku 5.5, and posts the battle "Write a one-line haiku about bicycles to haiku.txt".
  3. Polls `GET /api/battles/{id}` until the status isn't queued or running, for up to 10 minutes.
  4. Asserts the status is `ready`, both sides have at least one `text` event, and `files.a` or `files.b` contains `haiku.txt`.
  5. Votes `a` and asserts `reveal.skill_side` is set.
- [ ] **Step 2: Run it and check it fails** before the compose wiring exists: `docker compose up -d && scripts/smoke.sh` → non-zero exit.
- [ ] **Step 3: Wire compose, the server Dockerfile and the README.**
- [ ] **Step 4: Run it again and check it passes.** `scripts/smoke.sh` → "smoke ok". Then open http://localhost:5173, run one battle by hand, and check it matches the mock.
- [ ] **Step 5: Commit.** `git commit -m "feat: full local stack and smoke test"` (after `git add`).

### Task 16: Follow-up turns (last)

**Files:** Modify `battles/runner.py` (`run_followup`, sandbox registry, idle reaper), `worker.py` (follow-up queue), `api/battles.py` (new endpoint), `web/src/components/FollowUpBox.tsx` (enable); Test `server/tests/battles/test_followup.py`, `server/tests/api/test_battles.py::test_followup_rules`, `web/src/components/FollowUpBox.test.tsx`

**Interfaces:**
- Consumes: `Harness.resume_argv` and `Battle.sessions`.
- Produces:
  - `runner.SandboxRegistry`:
    - `put(battle_id, a: Sandbox, b: Sandbox)`, `get(battle_id) -> tuple[Sandbox, Sandbox] | None`, `async close(battle_id)`.
    - `async reap(now, idle_s, max_s)` closes battles idle for 15 minutes or older than 60 minutes, and sets battles still `ready` to `void` with `failure = {"reason": "expired"}`.
  - `run_first_turn` now keeps the sandboxes in the registry when the status is ready, instead of closing them. The vote endpoint signals the worker to close them through a `battle_closures` row, polled by the worker.
  - `async run_followup(battle_id: UUID, message: str, deps: RunnerDeps) -> None` runs `resume_argv` on both sides with the stored session ids and stores events with `turn = n + 1`. The same failure rules apply. If the sandboxes are gone, the battle is voided.
  - `POST /api/battles/{id}/messages {text}`.
    - 202 means the message was accepted and the turn incremented.
    - Errors: 403 not the owner; 409 not ready, already voted, or `turn >= max_turns`; 422 moderation.
    - It sets the status to `running` and inserts a `battle_followups(battle_id, turn, text)` row that the worker claims like a battle.

- [ ] **Step 1: Write the failing tests.**
  - `test_followup_appends_turn_two_events`: fake sandboxes, after the first turn and a follow-up, give events with turn 2 on both sides, and `resume_argv` is called with each side's session id.
  - `test_reaper_voids_idle_ready_battle`
  - `test_followup_rules`: 403 / 409 at `max_turns` / 202.
  - `FollowUpBox.test`: sending calls the API and clears the box.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and check they pass.** Run the full suites: `uv run pytest -v`, `pnpm vitest run`, `scripts/smoke.sh`.
- [ ] **Step 5: Commit.** `git commit -m "feat: follow-up turns for both sides"` (after `git add`).

### Task 17: Sign in with ChatGPT for Codex (off by default)

**Files:**
- Create: `docs/siwc-notes.md`, `server/src/ggskills/siwc/{crypto,oauth,store}.py`, `server/src/ggskills/api/siwc.py`, an Alembic revision
- Modify: `config.py`, `gateway/app.py`, `gateway/tokens.py` (plan-limit flag), `battles/runner.py`, `worker.py` (`spend_today_usd`), `api/battles.py`, `api/catalog.py` (`/api/options`), `api/auth.py` (`/api/me`)
- Modify (web): `web/src/api.ts`, `components/Composer.tsx`, `components/Sidebar.tsx`, `pages/BattlePage.tsx`; Create `web/src/components/ChatGPTConnect.tsx`
- Test: `server/tests/siwc/test_crypto.py`, `test_oauth.py`, `test_store.py`; `server/tests/api/test_siwc.py`; `server/tests/gateway/test_chatgpt_billing.py`; `server/tests/battles/test_chatgpt_battle.py`; `web/src/components/ChatGPTConnect.test.tsx`

**Interfaces:**
- Consumes: Tasks 1, 8, 9, 10, 11 and 12–13.
- Produces:
  - Settings:
    - `siwc_enabled: bool = False`
    - `siwc_client_id: str = ""`
    - `siwc_client_secret: str = ""`
    - `siwc_authorize_url: str = ""`
    - `siwc_token_url: str = ""`
    - `siwc_scopes: list[str] = []`
    - `token_encryption_key: str = ""` (a Fernet key, required when `siwc_enabled`; startup fails without it)
  - Database (new revision):
    - `chatgpt_connections(user_id pk/fk, access_token_enc bytea, refresh_token_enc bytea, expires_at timestamptz, account_id text null, created_at, updated_at)`
    - `battles.billing text not null default 'corridor'`, checked to be one of `corridor|chatgpt`
    - `gateway_tokens.plan_limited bool not null default false`
  - `siwc.crypto`: `encrypt(key: str, plaintext: str) -> bytes` and `decrypt(key: str, blob: bytes) -> str`, using `cryptography.fernet`.
  - `siwc.oauth`:
    - `TokenSet(access_token: str, refresh_token: str, expires_at: datetime, account_id: str | None)`
    - `SIWCClient(settings, transport: httpx.AsyncBaseTransport | None = None)`:
      - `authorize_url(state: str, code_challenge: str) -> str` (authorization code + PKCE S256)
      - `async exchange_code(code: str, code_verifier: str) -> TokenSet`
      - `async refresh(refresh_token: str) -> TokenSet`
  - `siwc.store`:
    - `async save_connection(session, user_id, tokens: TokenSet, key: str) -> None`
    - `async get_fresh_access_token(session, user_id, client: SIWCClient, key: str, *, min_valid_s: int) -> str`. It refreshes when the token expires within `min_valid_s`, and raises `ChatGPTDisconnected` when there is no connection or the refresh fails.
    - `async delete_connection(session, user_id) -> None`
  - HTTP:
    - `GET /auth/chatgpt/login` → 302 (state and verifier kept in the session).
    - `GET /auth/chatgpt/callback` → stores the tokens and redirects to `public_url`.
    - `DELETE /api/me/chatgpt` → 204.
    - All three return 404 when disabled.
    - `GET /api/me` gains `chatgpt_connected: bool`, and `GET /api/options` gains `siwc_enabled: bool`.
    - `POST /api/battles` takes an optional `billing` (default `corridor`). `chatgpt` returns 400 `{"error": "billing"}` unless the harness is `codex`, `siwc_enabled` is on, and the user is connected.
    - `GET /api/battles/{id}` gains `billing`.
  - Runner: for a `chatgpt` battle, before creating sandboxes, calls `get_fresh_access_token(min_valid_s=battle_max_s)`. On `ChatGPTDisconnected` the battle is `void` with failure reason `chatgpt_disconnected`. A side whose gateway token row has `plan_limited` is `infra_failed`, and the battle is void with reason `plan_limit`.
  - Gateway: for `/openai/...` calls on a `chatgpt` battle, it gets the visitor's token with `get_fresh_access_token(min_valid_s=60)` and sends `Authorization: Bearer <it>` (never Corridor's key). On `POST .../responses` it rewrites the JSON body so `store` is false and `stream` is true. When OpenAI reports a usage limit (the shape recorded in `docs/siwc-notes.md`), it sets `plan_limited` and passes the error through.
  - Worker: `spend_today_usd` counts only `billing = 'corridor'` battles.
  - Web:
    - When Codex is the selected harness and `siwc_enabled` is on, the composer shows **Sign in with ChatGPT**, with the line "Run Codex battles on your own ChatGPT plan" (button styling per OpenAI's UI guidelines in the notes). Once connected, it shows a pill "Your ChatGPT plan" (on by default, and clicking it switches to Corridor's key).
    - The sidebar account area gets **Disconnect ChatGPT**.
    - The battle top line adds "· your ChatGPT plan" for `chatgpt` battles.
    - A `plan_limit` void shows "Your ChatGPT plan's usage limit was reached. This battle doesn't count."

- [ ] **Step 1: Write `docs/siwc-notes.md` from OpenAI's docs.** Read https://developers.openai.com/siwc and its sign-in, token-reference, profiles-and-sessions, self-hosted-vms, errors-and-recovery, ui-ux-guidelines and Codex app-server pages. Record:
  - the authorize and token URLs;
  - the scopes needed to use the user's plan for Responses requests;
  - the PKCE and refresh rules, and token lifetimes;
  - account or workspace ids, and what `ext_agent_host_id` means for a hosted app;
  - the usage-limit error shape;
  - the request constraints (`store: false`, `stream: true`, unsupported tools);
  - the sign-in button guidelines.

  Mark anything the docs reserve for approved partners as "pending OpenAI partner docs", and use settings for those values, not constants. Commit the notes.
- [ ] **Step 2: Write the failing tests.**
  - `test_crypto.py`: `test_round_trip`; `test_wrong_key_fails`.
  - `test_oauth.py` (with a `MockTransport` token endpoint):
    - `test_authorize_url_has_pkce_and_state`: the query has `code_challenge_method=S256`, `state`, `client_id` and the scopes.
    - `test_exchange_code`
    - `test_refresh`
  - `test_store.py`:
    - `test_saved_tokens_are_encrypted`: the stored bytes don't contain the access token.
    - `test_fresh_token_refreshes_when_expiring`
    - `test_disconnected_raises`
  - `test_siwc.py`:
    - `test_disabled_returns_404`
    - `test_login_callback_connects` (fake client)
    - `test_disconnect_deletes_tokens`
    - `test_create_chatgpt_battle_rules`: Claude Code → 400; not connected → 400; disabled → 400; Codex and connected → 201 with `billing == "chatgpt"`.
  - `test_chatgpt_billing.py`:
    - `test_gateway_uses_visitor_token_and_forces_store_false`: the upstream sees `Bearer <visitor token>` and a body with `store` false and `stream` true. Corridor's key never appears.
    - `test_usage_limit_sets_plan_limited`
    - `test_corridor_battle_unchanged`
  - `test_chatgpt_battle.py`:
    - `test_visitor_token_never_reaches_sandbox`: the FakeSandbox records every env and every file written; the visitor's token string appears in none.
    - `test_disconnected_voids_battle`
    - `test_plan_limit_voids_battle`
    - `test_spend_excludes_chatgpt_billing`
  - `ChatGPTConnect.test.tsx`: the sign-in button shows for Codex when enabled and disconnected; it's hidden for Claude Code; when connected, the "Your ChatGPT plan" pill shows and is on by default.
- [ ] **Step 3: Run them and check they fail.** `uv run pytest tests/siwc tests/api/test_siwc.py tests/gateway/test_chatgpt_billing.py tests/battles/test_chatgpt_battle.py -v` and `pnpm vitest run src/components/ChatGPTConnect.test.tsx`.
- [ ] **Step 4: Implement it.** Add `cryptography` to the server dependencies.
- [ ] **Step 5: Run the tests and check they pass.** Then run the full suites, `uv run pytest -v` and `pnpm vitest run`, and `scripts/smoke.sh` with `siwc_enabled` off, which must be unchanged.
- [ ] **Step 6: Commit.** `git commit -m "feat: sign in with ChatGPT for Codex battles (off by default)"` (after `git add`).
