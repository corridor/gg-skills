# Pick a skill, then write the prompt; test it blind or just use it — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Separate finding a skill from writing the prompt, and let a chat run as a blind test (two agents, vote)
or as a plain use of the skill (one agent, no vote).

**Architecture:** A `mode` column on `chats` (`test` | `use`). The runner runs the chat's sides — two for `test`,
side `a` only for `use` — through the existing turn, follow-up, file and token code. The API shows `use` chats
unmasked but owner-only, and never votable. The start page becomes two steps; the chat page shows one column for
`use`.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, pytest + testcontainers (server); React 19, react-router,
Vitest + Testing Library, Biome (web).

**Spec:** `docs/superpowers/specs/2026-12-14-skill-use-mode-design.md`

## Global Constraints

- Step 1's box keeps today's wording: label "Task", placeholder "Describe the task you want an agent to do"
  (signed out: "Sign in with GitHub to start finding the best skills for your task").
- Mode values are exactly `test` and `use`; the default everywhere is `test`.
- Mode switch labels: "Blind test" and "Just use".
- No kept scripts in the repo (AGENTS.md). No commit until the user has verified the batch locally.

## Review Focus

- A `use` chat's events with `hidden_before_vote` (e.g. `skill_loaded`) are shown to its owner, and the skill name
  is not masked — API test.
- A stranger can't read a `use` chat even after it finishes — API test.
- Voting on a `use` chat is refused (409) even when it is `ready` — API test.
- A `use` follow-up resumes only side `a` and keeps one sandbox in the registry — runner test.
- Changing the skill in step 2 keeps the typed prompt and the earlier suggestions — Composer test.

---

### Task 1: Chat mode in the database and runner

**Files:**
- Modify: `server/src/ggskills/db/models.py` (Chat.mode + check constraint `chats_mode_check`)
- Create: `server/src/ggskills/db/migrations/versions/f6c2a8d4e1b7_chat_mode.py` (revises `e9a3c5b7d1f2`)
- Modify: `server/src/ggskills/chats/rules.py`, `server/src/ggskills/chats/runner.py`
- Test: `server/tests/chats/test_rules.py`, `server/tests/chats/test_runner.py`, `server/tests/chats/test_followup.py`,
  `server/tests/chats/conftest.py` (seed takes `mode`)

**Interfaces:**
- Produces: `Chat.mode: str` (`"test"` default, server default `'test'`); `rules.Mode = Literal["test", "use"]`;
  `rules.sides_for(mode: str) -> tuple[Side, ...]` (`("a", "b")` / `("a",)`);
  `rules.classify_single(outcome: SideOutcome) -> Outcome` (ok → `ready`, else `void`);
  `SandboxRegistry.put(chat_id, *boxes)` / `get(chat_id) -> tuple[Sandbox, ...] | None` (boxes in side order).

- [ ] Tests: `classify_single` cases; `sides_for`; runner `use` happy path (one sandbox, skill installed on it,
  status `ready`, sessions `{"a": …}`, one token, `counted` false, `name_leaked` None); `use` timeout → `void`,
  failure `{"side": "a", "reason": "timeout"}`; `use` follow-up resumes side `a` only and the registry holds one box.
- [ ] Run them: they fail.
- [ ] Implement: `_Plan.sides`, iterate `plan.sides` in `_first_turn`, `_followup`, `_play_turn`, `_failure`;
  `_finish` keeps whatever sandboxes the turn had, in side order.
- [ ] Run `uv run pytest tests/chats tests/test_worker.py tests/test_db.py`: pass.

### Task 2: API

**Files:** Modify `server/src/ggskills/api/chats.py`; Test `server/tests/api/test_chats.py`

**Interfaces:**
- Consumes: `Chat.mode`, `rules.Mode`.
- Produces: `POST /api/chats` body `mode` (`"test"` | `"use"`, default `"test"`, anything else → 400);
  `GET /api/chats/{id}` adds `"mode"`; `use` chats: `can_vote` false, `reveal` null, events unmasked with hidden
  ones shown, stream likewise; `POST …/vote` on a `use` chat → 409 `not_votable`.

- [ ] Tests: create with `mode: "use"` stores `use` and `skill_side "a"` whatever `secrets.choice` says; bad mode
  → 400; GET of a `use` chat shows hidden events and the unmasked name, `can_vote` false; vote → 409; stranger → 404.
- [ ] Implement, run `uv run pytest tests/api/test_chats.py`: pass.

### Task 3: Start page in two steps

**Files:** Modify `web/src/api.ts` (`Mode`, `NewChat.mode`, `Chat.mode`), `web/src/components/Composer.tsx`,
`web/src/pages/StartPage.tsx`, `web/src/styles/app.css`; Test `web/src/components/Composer.test.tsx`,
`web/src/pages/StartPage.test.tsx`

**Interfaces:**
- Produces: `ChatRequest.mode: Mode`; Composer step 2 controls: prompt box labelled "Prompt", radio group "Mode"
  with "Blind test" / "Just use", button "Change skill", submit button "Start →".

- [ ] Tests: picking a skill sends nothing and shows an empty "Prompt" box; Start sends the prompt (not the find
  text) with `mode: "test"`; choosing "Just use" sends `mode: "use"`; a Library skill opens on step 2; "Change
  skill" goes back to the suggestions and keeps the prompt.
- [ ] Implement, run `pnpm test` and `pnpm lint` in `web/`: pass.

### Task 4: Chat page for `use`

**Files:** Modify `web/src/pages/ChatPage.tsx`, `web/src/components/FollowUpBox.tsx`, `web/src/styles/app.css`;
Test `web/src/pages/ChatPage.test.tsx`

- [ ] Tests: a `use` chat shows one answer column tagged with the skill, no vote bar, the head says "Just use";
  "Run it again" keeps the mode; the follow-up box doesn't say "both".
- [ ] Implement, run `pnpm test`, `pnpm lint`, `pnpm build`: pass.

### Task 5: Check it in the browser

- [ ] With the local stack up and migrated, run the flow: find → pick → prompt → Blind test; and → Just use.
