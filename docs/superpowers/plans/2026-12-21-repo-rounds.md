# Repo Rounds Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A LeetCode-style section for repo rounds: a problem list, and a workspace with a real code editor where a visitor works through a small codebase in progressive parts, runs its tests, submits against hidden tests, and can work with an AI agent (with a skill of their choice, or none) that edits the same files.

**Architecture:** Problems (starting repo, parts, hidden tests) are loaded into Postgres with `ggskills rounds add <dir>` and never live in this public repo. A visitor's working copy is an attempt row. Run and Submit queue a `round_runs` row that the worker grades in a fresh sandbox (pytest or `node --test`, JUnit XML parsed per test). The AI agent is a chat with mode `round` linked to the attempt: the existing runner, gateway metering, budgets and event stream run it; before each turn the worker copies the attempt's files into the sandbox and after it copies them back.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, the existing worker and Docker sandboxes; React 19 with Monaco (`monaco-editor`, loaded on demand) for the editor and diff view.

**Spec:** the user's request on 2026-12-21: a "code repo round" section that gives a LeetCode-like experience for codebases, modeled on the AI-assisted repo rounds at large companies; good UI and a proper editor; the design was left to Claude.

**Changed since:** the list became a page of companies, rounds now use real open-source repositories with real bugs (`interview` and `source` in `problem.yaml`), and the workspace follows a later design: files, code with its tests below, and the question or the AI on the right. The AI runs on the visitor's own Claude Code or Codex through gg-login, with no gateway, sandbox or budget (`server/src/ggskills/rounds/turns.py`), and the skill-testing chats it was built on are gone.

## Global Constraints

- Hidden tests and reference solutions never enter `corridor/gg-skills` (a public repo): problems live in a folder outside it and reach the database only through `ggskills rounds add`.
- Problem rows are never edited: adding a problem whose slug exists inserts a new version and retires the old one, so every run keeps the exact tests that judged it.
- No new product rules: no moderation step, no chats-per-day cap and no turn cap on the round agent; the daily budget and spend pause still apply because they guard money, and the gateway enforces the budget on every model call anyway.
- Sandboxes have no internet: problem repos use the Python 3.11 standard library plus pytest, or Node 24 with type stripping and no packages. The sandbox image gains `pytest==9.2.0`.
- Grading commands, from the repo root: Python `python3 -m pytest -q -p no:cacheprovider --import-mode=importlib -o pythonpath=. --color=no -o junit_family=xunit1 --junitxml=<report> tests [_grader]`; TypeScript `node --test --test-reporter=spec --test-reporter-destination=stdout --test-reporter=junit --test-reporter-destination=<report> "tests/**/*.test.ts" ["_grader/**/*.test.ts"]`. Hidden tests for part N go to `_grader/stageN/`.
- Parts unlock one at a time: part N+1's text is sent to the browser only after a submission passed parts 1..N. A submission grades the visible tests plus parts 1..unlocked.
- Look: the game's palette (white cards on off-white, one yellow for the main action), dark code editor. No filler copy: one plain sentence on the list page, nothing else explanatory.
- No scripts kept in the repo (AGENTS.md).

## Review Focus

- A visitor edits while the agent is working: saves are refused (409 `agent_busy`) and the editor is read-only until the turn ends, then reloads the agent's files.
- Paths from the browser: reject absolute paths, `..`, backslashes, empty segments and anything over 200 characters; cap 300 files and 2 MB per working copy.
- User code that prints or crashes during grading: the run still finishes within its timeout with status `error` and the output tail, never hangs the worker.
- A test report that is missing or malformed (syntax error in user code): the run reports `error` with output, not a crash.
- The worker restarts mid-run: runs left `running` become `error` so the page stops waiting.

---

### Task 1: Data model and migration

**Files:** Modify `server/src/ggskills/db/models.py`; Create `server/src/ggskills/db/migrations/versions/d4b8f1a6c2e9_repo_rounds.py` (down_revision `c3a7e5d2b8f4`).

- `RoundProblem` (`round_problems`): id, slug, number, title, difficulty, language, tags (JSONB list), summary, statement, stages (JSONB list of `{title, body}`), stage_tests (JSONB list of `{path: content}`, one per stage), files (JSONB `{path: content}`), created_at, retired_at; unique index on slug where retired_at is null.
- `RoundAttempt` (`round_attempts`): id, user_id (FK users, cascade), slug, files (JSONB), started_at, updated_at, solved_at, unlocked (int, default 1), created_at; unique (user_id, slug).
- `RoundRun` (`round_runs`): id, attempt_id (FK, cascade), problem_id (FK round_problems), user_id, kind (`run`|`submit`), status (`queued`|`running`|`done`|`error`), files (JSONB snapshot), stages_graded (int), results (JSONB), output (text), passed (bool), assist (JSONB), created_at, started_at, finished_at; index (status, created_at).
- `Chat`: `skill_version_id` nullable; `round_attempt_id` nullable FK to round_attempts (set null); mode check gains `round`.

### Task 2: Grading (`server/src/ggskills/rounds/grading.py`)

- `test_argv(language, with_hidden, report) -> list[str]` per Global Constraints.
- `parse_junit(xml: bytes) -> list[TestResult]` (`name, file, stage, status in pass|fail|error|skip, message, duration_ms`); stage from `_grader/stageN/` in the file path, else 0.
- `summarize(tests, stage_titles, graded) -> dict` (`stages: [{stage, title, passed, total}]`, `passed`).
- `async grade(provider, run, problem) -> dict` creates a sandbox, writes files (+ hidden tests for submit), runs the command with a 90 s timeout, collects the report, closes the sandbox.
- Tests: `server/tests/rounds/test_grading.py` (pytest xunit1 and node JUnit samples, stage mapping, missing report).

### Task 3: Worker and runner hooks

- `server/src/ggskills/rounds/worker.py`: `claim_next_run`, `run_round(run_id, deps)`, `recover_round_runs`; `worker_loop` claims runs alongside chats with its own limit (`max_concurrent_round_runs`, default 4).
- On a passing submission: attempt `unlocked` moves past the graded parts; `solved_at` is set when the last part passes.
- `chats/runner.py`: `_Plan.skill_name` optional; mode `round` uses one side; before every turn of a round chat the workspace is emptied and the attempt's files written; after the turn side a's files are written back to the attempt (skipping caches).
- `chats/rules.py`: `sides_for("round") == ("a",)`. `api/chats.py`: round chats show all events, have no skill block when there is none, are left out of "Your chats" and the chats-per-day count.

### Task 4: Rounds API (`server/src/ggskills/api/rounds.py`)

`GET /api/rounds`, `GET /api/rounds/{slug}`, `PUT /api/rounds/{slug}/files`, `POST /api/rounds/{slug}/reset`, `POST /api/rounds/{slug}/runs`, `GET /api/rounds/runs/{id}`, `GET /api/rounds/{slug}/submissions`, `POST /api/rounds/{slug}/agent`. Tests in `server/tests/api/test_rounds.py`.

### Task 5: CLI

`ggskills rounds add <dir>` (reads `problem.yaml`, `repo/`, `stageN/`; never `solution/`), `ggskills rounds list`.

### Task 6: Web

- `web/src/rounds.ts`: API client and types.
- `web/src/pages/RoundsPage.tsx`: list with progress, filters by language and difficulty.
- `web/src/pages/RoundPage.tsx`: workspace: problem and parts, file tree, Monaco editor with tabs, test console, agent panel, submissions, diff view of the agent's changes.
- `web/src/components/CodeEditor.tsx` (Monaco, lazy), `web/src/styles/rounds.css`, a Sidebar link, routes in `App.tsx`. Tests with the editor mocked.

### Task 7: Problems and checks

Load the six problems from their folder, rebuild the sandbox image, run the stack in dev mode and work through a round in the browser.
